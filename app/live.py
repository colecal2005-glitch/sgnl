"""Live tracking for My Board: in-game stats from the NBA's public live box scores (cdn.nba.com).

Each call returns, for every board leg still waiting: the player's current number, the game clock,
a simple on-pace projection, and whether the leg has already cleared (an Over can't un-clear) or is
dead (game over, or he's out). When a game goes final, its legs are graded right away from the final
box score, so the board settles without waiting for the next morning's game logs.
"""
from __future__ import annotations

import json
import math
import os
import re
import tempfile
import threading
import time
import unicodedata

from app import sport, store

TTL_S = 15                       # refresh live numbers at most this often (shared by every server on this PC)
FAIL_TTL_S = 90                  # a failed fetch (game not started, 404) isn't retried for this long
STALE_OK_S = 1800                # while blocked, keep showing the last numbers up to 30 min old
SB_URL = "https://cdn.nba.com/static/json/liveData/scoreboard/todaysScoreboard_00.json"
BOX_URL = "https://cdn.nba.com/static/json/liveData/boxscore/boxscore_{}.json"
ESPN_SB = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={}"
ESPN_SUM = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={}"
ESPN_TRI = {"GS": "GSW", "NY": "NYK", "SA": "SAS", "NO": "NOP", "UTAH": "UTA", "WSH": "WAS"}
# One cache on disk for every copy of the app on this machine (main + play), so they don't double the traffic.
CACHE_DIR = os.path.join(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir(), "LayBuilder", "livecache")
_mem: dict[str, dict] = {}
_lock = threading.Lock()

STAT = {"pts": ("points",), "reb": ("reboundsTotal",), "ast": ("assists",), "3pm": ("threePointersMade",),
        "pra": ("points", "reboundsTotal", "assists"), "stl": ("steals",), "blk": ("blocks",)}
TENS = {"dd2": 2, "td3": 3}   # double-/triple-double: 10+ in that many of these
TEN_KEYS = ("points", "reboundsTotal", "assists", "steals", "blocks")
PART_NAMES = ("pts", "reb", "ast", "stl", "blk")


def stat_value(s: dict, market: str) -> float:
    if market in TENS:
        return float(sum((s.get(k) or 0) >= 10 for k in TEN_KEYS) >= TENS[market])
    return float(sum(s.get(k) or 0 for k in _stat_keys(market)))


class Blocked(Exception):
    """A source answered 403 Access Denied to its scoreboard: we're being rate-limited. Back off."""


def _path(key: str) -> str:
    return os.path.join(CACHE_DIR, re.sub(r"[^\w.-]", "_", key) + ".json")


def _load(key: str) -> dict | None:
    with _lock:
        m = _mem.get(key)
    if m and time.time() - m["t"] < 5:
        return m
    try:
        with open(_path(key), encoding="utf-8") as f:
            d = json.load(f)
        if not m or d["t"] >= m["t"]:
            m = d
            with _lock:
                _mem[key] = d
    except (OSError, ValueError, KeyError):
        pass
    return m


def _save(key: str, d: dict) -> None:
    with _lock:
        _mem[key] = d
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        tmp = f"{_path(key)}.{os.getpid()}.{threading.get_ident()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, _path(key))
    except OSError:
        pass


def _block_left(src: str = "nba") -> float:
    b = _load("blocked_" + src)
    return max(0.0, (b or {}).get("until", 0) - time.time())


def _note_block(src: str, blocked: bool) -> None:
    b = _load("blocked_" + src) or {}
    if blocked:
        n = int(b.get("n", 0)) + 1
        _save("blocked_" + src, {"t": time.time(), "until": time.time() + min(900, 120 * 2 ** (n - 1)), "n": n})
    elif b.get("n"):
        _save("blocked_" + src, {"t": time.time(), "until": 0, "n": 0})


def _get(url: str, block_src: str | None) -> dict:
    import requests
    r = requests.get(url, timeout=15)
    if r.status_code in (403, 429) and block_src:
        raise Blocked()
    r.raise_for_status()
    return r.json()


def _fetch(key: str, url: str, src: str, is_scoreboard: bool = False, transform=None, done=None) -> tuple[dict, float]:
    """(data, age in seconds). Shared disk cache; finished data (done(v) true) is kept for good; failures are
    remembered briefly; while a source is blocking us nothing is requested from it and the last good copy is served."""
    now = time.time()
    good = _load(key)
    if good and done and done(good["v"]):
        return good["v"], 0.0                 # finished (a final box score): not stale, it won't change
    if good and now - good["t"] < TTL_S:
        return good["v"], now - good["t"]
    bad = _load(key + ".err")
    if bad and now - bad["t"] < FAIL_TTL_S and not good:
        raise LookupError(bad.get("err") or "not available")
    if _block_left(src) > 0:
        if good and now - good["t"] < STALE_OK_S:
            return good["v"], now - good["t"]
        raise Blocked()
    try:
        v = _get(url, src if is_scoreboard else None)
        if transform:
            v = transform(v)
    except Blocked:
        _note_block(src, True)
        if good and now - good["t"] < STALE_OK_S:
            return good["v"], now - good["t"]
        raise
    except Exception as exc:  # noqa: BLE001
        _save(key + ".err", {"t": now, "err": str(exc)[:200]})
        if good and now - good["t"] < STALE_OK_S:
            return good["v"], now - good["t"]
        raise
    if is_scoreboard:
        _note_block(src, False)
    _save(key, {"t": time.time(), "v": v})
    return v, 0.0


# ---- ESPN (main source): its scoreboard + per-game summary, turned into the same shape as NBA.com's feed
def _tri(abbr: str) -> str:
    return ESPN_TRI.get(abbr, abbr)


def _num(v) -> float:
    try:
        return float(str(v).split("-")[0])
    except (TypeError, ValueError):
        return 0.0


def _espn_header(ev: dict) -> dict:
    c = ev["competitions"][0]
    st = c["status"]
    state = st["type"]["state"]
    status = {"pre": 1, "in": 2, "post": 3}.get(state, 1)
    period = int(st.get("period") or 0)
    clock = str(st.get("displayClock") or "0:00")
    m, s = clock.split(":") if ":" in clock else ("0", clock)
    clock = f"{int(_num(m))}:{int(_num(s)):02d}"            # ESPN writes the last minute as "7.7"
    detail = st["type"].get("shortDetail") or ""
    if status == 1:
        text = detail
    elif status == 3:
        text = "Final"
    elif "half" in detail.lower():
        text = "Half"
    else:
        text = (f"Q{period}" if period <= 4 else f"OT{period - 4}") + (" End" if "end" in detail.lower() else f" {clock}")
    teams = {t["homeAway"]: {"teamTricode": _tri(t["team"]["abbreviation"]), "score": int(_num(t.get("score"))),
                             "name": t["team"].get("shortDisplayName") or t["team"].get("name"),
                             "logo": t["team"].get("logo"), "color": t["team"].get("color"), "alt": t["team"].get("alternateColor"),
                             "record": ((t.get("records") or [{}])[0] or {}).get("summary")}
             for t in c["competitors"]}
    tv = {"national": [], "away": [], "home": []}
    for b in c.get("broadcasts") or []:
        k = b.get("market") if b.get("market") in ("away", "home") else "national"
        tv[k] += [n for n in b.get("names") or [] if n not in tv[k]]
    return {"espnId": ev["id"], "tv": tv, "gameStatus": status, "gameStatusText": text, "period": period,
            "gameClock": f"PT{int(_num(m)):02d}M{_num(s):05.2f}S", "homeTeam": teams.get("home", {}),
            "awayTeam": teams.get("away", {})}


def _espn_scoreboard(raw: dict) -> list[dict]:
    return [_espn_header(ev) for ev in raw.get("events", [])]


def _espn_box(raw: dict, head: dict) -> dict:
    out = dict(head)
    teams, box, names = {}, {}, {}
    for t in (raw.get("boxscore") or {}).get("players", []):
        st = (t.get("statistics") or [{}])[0]
        keys = st.get("keys") or []
        players = []
        for a in st.get("athletes", []):
            vals = dict(zip(keys, a.get("stats") or []))
            dnp = bool(a.get("didNotPlay")) or not a.get("stats")
            mins = _num(vals.get("minutes"))
            aid = str(a["athlete"].get("id") or "")
            names[aid] = a["athlete"].get("shortName") or a["athlete"]["displayName"]
            box.setdefault(_tri(t["team"]["abbreviation"]), []).append({
                "id": aid, "name": a["athlete"]["displayName"], "short": names[aid], "pos": (a["athlete"].get("position") or {}).get("abbreviation"),
                "starter": bool(a.get("starter")), "dnp": dnp, "on": bool(a.get("active")),
                "min": int(mins), "pts": int(_num(vals.get("points"))), "reb": int(_num(vals.get("rebounds"))),
                "ast": int(_num(vals.get("assists"))), "stl": int(_num(vals.get("steals"))), "blk": int(_num(vals.get("blocks"))),
                "to": int(_num(vals.get("turnovers"))), "pf": int(_num(vals.get("fouls"))),
                "fg": vals.get("fieldGoalsMade-fieldGoalsAttempted"), "tp": vals.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted"),
                "ft": vals.get("freeThrowsMade-freeThrowsAttempted"), "pm": vals.get("plusMinus")})
            players.append({
                "personId": -1, "espnId": aid, "name": a["athlete"]["displayName"],
                "status": "INACTIVE" if dnp and "COACH" not in (a.get("reason") or "").upper() else "ACTIVE",
                "played": "1" if not dnp and mins > 0 else "0", "oncourt": "1" if a.get("active") else "0",
                "statistics": {"points": _num(vals.get("points")), "reboundsTotal": _num(vals.get("rebounds")),
                               "assists": _num(vals.get("assists")),
                               "threePointersMade": _num(vals.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted")),
                               "steals": _num(vals.get("steals")), "blocks": _num(vals.get("blocks")),
                               "minutes": f"PT{int(mins)}M00.00S"}})
        teams[_tri(t["team"]["abbreviation"])] = players
    for side in ("homeTeam", "awayTeam"):
        out[side] = {**out.get(side, {}), "players": teams.get(out.get(side, {}).get("teamTricode"), [])}
    out["box"] = box
    out["plays"] = _espn_plays(raw, out, names)
    # The summary's own header is fresher than the scoreboard's: use its clock/score when present.
    try:
        hdr = _espn_header({"id": head["espnId"], "competitions": raw["header"]["competitions"]})
        for k in ("gameStatus", "gameStatusText", "period", "gameClock"):
            out[k] = hdr[k]
        for side in ("homeTeam", "awayTeam"):
            out[side]["score"] = hdr[side].get("score", out[side].get("score"))
    except (KeyError, IndexError, TypeError):
        pass
    return out


def play_changes(p: dict) -> list[tuple[str, str, int]]:
    """What one ESPN play adds to the box score: (athlete id, stat, amount). Shooter gets the points (and a 3PM),
    the second name an assist / steal / block when the text says so, a rebound goes to its rebounder."""
    ath = [str((x.get("athlete") or {}).get("id")) for x in p.get("participants") or [] if (x.get("athlete") or {}).get("id")]
    if not ath:
        return []
    txt = (p.get("text") or "").lower()
    kind = ((p.get("type") or {}).get("text") or "").lower()
    out = []
    if p.get("scoringPlay") and p.get("scoreValue"):
        out.append((ath[0], "pts", int(p["scoreValue"])))
        if int(p["scoreValue"]) == 3:
            out.append((ath[0], "3pm", 1))
        if len(ath) > 1 and "assist" in txt:
            out.append((ath[1], "ast", 1))
    elif "rebound" in kind:
        out.append((ath[0], "reb", 1))
    if len(ath) > 1 and "steal" in txt:
        out.append((ath[1], "stl", 1))
    if len(ath) > 1 and "block" in txt:
        out.append((ath[1], "blk", 1))
    return out


def _espn_plays(raw: dict, head: dict, names: dict | None = None, keep: int = 40) -> list[dict]:
    """The game's latest plays, oldest first: what happened, game clock, score, who was in it (ESPN athlete ids), and
    what it added to whose line, with his running total after the play (counted from the whole game's plays)."""
    away = (head.get("awayTeam") or {}).get("teamTricode") or ""
    home = (head.get("homeTeam") or {}).get("teamTricode") or ""
    names = names or {}
    plays = raw.get("plays") or []
    tally: dict[tuple[str, str], int] = {}
    chg = []
    for p in plays:
        row = []
        for a, st, n in play_changes(p):
            tally[(a, st)] = tally.get((a, st), 0) + n
            row.append({"a": a, "n": names.get(a, ""), "s": st, "d": n, "t": tally[(a, st)]})
        chg.append(row)
    out = []
    for i in range(max(0, len(plays) - keep), len(plays)):
        p = plays[i]
        per = (p.get("period") or {}).get("number")
        clock = (p.get("clock") or {}).get("displayValue")
        out.append({"id": str(p.get("id") or p.get("sequenceNumber") or ""), "text": p.get("text") or (p.get("type") or {}).get("text") or "",
                    "clock": (f"Q{per}" if per and per <= 4 else f"OT{per - 4}" if per else "") + (f" {clock}" if clock else ""),
                    "score": f"{away} {p.get('awayScore', '')} - {home} {p.get('homeScore', '')}" if p.get("awayScore") is not None else None,
                    "scoring": bool(p.get("scoringPlay")), "wall": p.get("wallclock"),
                    "ath": [str((x.get("athlete") or {}).get("id")) for x in p.get("participants") or [] if (x.get("athlete") or {}).get("id")],
                    "chg": chg[i], "team": ((p.get("team") or {}).get("id"))})
    return out


def _load_espn(legs: list[dict]) -> tuple[dict, dict, list[float]]:
    """NBA gameId -> game header, NBA gameId -> box (live/final only), and data ages. Games are matched by teams."""
    sb, boxes, ages = {}, {}, []
    for day in sorted({l["slate_date"] for l in legs}):
        heads, age = _fetch("espn_sb_" + day, ESPN_SB.format(day.replace("-", "")), "espn", is_scoreboard=True,
                            transform=_espn_scoreboard, done=lambda v: bool(v) and all(g["gameStatus"] == 3 for g in v))
        ages.append(age)
        by_teams = {frozenset((g["homeTeam"].get("teamTricode"), g["awayTeam"].get("teamTricode"))): g for g in heads}
        for l in legs:
            if l["slate_date"] == day and l["game_id"] not in sb:
                g = by_teams.get(frozenset((l["team_abbr"], l["opp_abbr"])))
                if g:
                    sb[l["game_id"]] = g
    for gid, g in sb.items():
        if g["gameStatus"] < 2:
            continue
        try:
            b, age = _fetch("espn_box_" + g["espnId"], ESPN_SUM.format(g["espnId"]), "espn",
                            transform=lambda raw, g=g: _espn_box(raw, g), done=lambda v: v.get("gameStatus") == 3)
            boxes[gid] = b
            ages.append(age)
        except Exception:  # noqa: BLE001  (skip this game this time)
            pass
    return sb, boxes, ages


def _load_nba(legs: list[dict]) -> tuple[dict, dict, list[float]]:
    raw, sb_age = _fetch("scoreboard", SB_URL, "nba", is_scoreboard=True)
    sb = {g["gameId"]: g for g in raw["scoreboard"].get("games", [])}
    boxes, ages = {}, [sb_age]
    for gid in {l["game_id"] for l in legs}:
        g = sb.get(gid)
        if g is None or g.get("gameStatus", 1) >= 2:            # live / final (or not on today's board: yesterday)
            try:
                b, age = _fetch("box_" + gid, BOX_URL.format(gid), "nba",
                                transform=lambda r: r.get("game"), done=lambda v: (v or {}).get("gameStatus") == 3)
                if b:
                    boxes[gid] = b
                    sb[gid] = b
                    ages.append(age)
            except Exception:  # noqa: BLE001  (not started yet, or blocked -> skip this game for now)
                pass
    return sb, boxes, ages


def _norm(name: str) -> str:
    n = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower().replace("-", " ")
    n = re.sub(r"[^a-z ]", "", n)
    return " ".join(w for w in n.split() if w not in ("jr", "sr", "ii", "iii", "iv"))


def _find_player(box: dict, leg: dict) -> dict | None:
    ps = [p for t in ("homeTeam", "awayTeam") for p in (box.get(t) or {}).get("players", [])]
    hit = next((p for p in ps if int(p.get("personId") or -1) == int(leg["player_id"])), None)
    if hit or not ps or ps[0].get("personId", -1) != -1:
        return hit
    want = _norm(leg.get("player_name") or "")
    hit = next((p for p in ps if _norm(p.get("name", "")) == want), None)
    if hit or not want:
        return hit
    w = want.split()                       # same last name + first initial, if that's unique
    cands = [p for p in ps if (lambda n: n and n[-1] == w[-1] and n[0][:1] == w[0][:1])(_norm(p.get("name", "")).split())]
    return cands[0] if len(cands) == 1 else None


def _minutes(iso: str | None) -> float:
    m = re.match(r"PT(\d+)M([\d.]+)S", iso or "")
    return int(m[1]) + float(m[2]) / 60 if m else 0.0


def _elapsed(period: int, clock: str | None) -> float:
    """Game minutes played so far (regulation 4x12, OT 5)."""
    if not period:
        return 0.0
    left = _minutes(clock)
    if period <= 4:
        return (period - 1) * 12 + (12 - left)
    return 48 + (period - 5) * 5 + (5 - left)


def _clock_text(g: dict) -> str:
    st = g.get("gameStatus")
    if st == 3:
        return "Final"
    if st == 1:
        return g.get("gameStatusText") or "Not started"
    txt = (g.get("gameStatusText") or "").strip()
    return txt or f"Q{g.get('period')}"


def _loaders():
    if sport.is_nfl():
        from app.nfl.live import load_espn
        return (("ESPN", load_espn),)
    if sport.is_nhl():
        from app.nhl.live import load as load_nhl
        return (("NHL.com", load_nhl),)
    return (("ESPN", _load_espn), ("NBA.com", _load_nba))


def _stat_keys(market: str):
    if sport.is_nfl():
        from app.nfl.live import STAT as NFL_STAT
        return NFL_STAT[market]
    if sport.is_nhl():
        from app.nhl.live import STAT as NHL_STAT
        return NHL_STAT[market]
    return STAT[market]


def _game_elapsed(g: dict) -> float:
    if sport.is_nfl():
        from app.nfl.live import elapsed
        return elapsed(g.get("period") or 0, _minutes(g.get("gameClock")))
    if sport.is_nhl():
        from app.nhl.live import elapsed as nhl_elapsed
        return nhl_elapsed(g.get("period") or 0, _minutes(g.get("gameClock")))
    return _elapsed(g.get("period") or 0, g.get("gameClock"))


def _since(today: str) -> str:
    """Oldest slate still worth tracking: last night for the NBA, the week before for the NFL."""
    from datetime import date, timedelta
    return (date.fromisoformat(today) - timedelta(days=7 if sport.is_nfl() else 1)).isoformat()


def _poisson_cdf(k: int, mu: float) -> float:
    """P(X <= k) for X ~ Poisson(mu)."""
    if k < 0:
        return 0.0
    if mu <= 0:
        return 1.0
    term = total = math.exp(-mu)
    for i in range(1, k + 1):
        term *= mu / i
        total += term
    return min(1.0, total)


def live_chance(l: dict, v: float, elapsed: float, full: float, state: str) -> float | None:
    """Rough live chance this leg wins, from where he is and his pace. The rest of the game is modeled as Poisson with a
    mean that blends tonight's pace with the line's pace (pace counts for more as the game goes), and the result is
    blended with the pregame chance the same way. Double/triple-doubles keep the pregame chance until decided."""
    if state == "cleared":
        return 1.0
    if state == "dead":
        return 0.0
    pre = l.get("our_chance")
    if elapsed <= 0 or l["market"] not in STAT:
        return pre
    w = min(1.0, elapsed / full)
    left = max(0.0, full - elapsed)
    rate = w * (v / elapsed) + (1 - w) * (float(l["line"]) / full)
    mu = rate * left
    if l.get("side") == "under":
        p = _poisson_cdf(int(math.floor(float(l["line"]) - v)), mu)       # stays at or under the line
    else:
        need = int(math.floor(float(l["line"]) - v)) + 1                    # more to clear it
        p = 1.0 - _poisson_cdf(need - 1, mu)
    if pre is None:
        return round(p, 4)
    return round(w * p + (1 - w) * pre, 4)


def board_live(today: str) -> dict:
    from app import board
    board.init()
    nfl = sport.is_nfl()
    full = 60 if nfl or sport.is_nhl() else 48
    since = _since(today)
    legs = store.query(
        "SELECT l.*, e.slate_date FROM board_leg l JOIN board_entry e ON e.id=l.entry_id "
        "WHERE e.slate_date>=? AND (e.result IS NULL OR l.result IS NULL OR e.slate_date>=?) ORDER BY l.entry_id, l.idx",
        (since, today))   # tonight's legs stay tracked after they settle early, so their numbers keep moving
    if not legs:
        return {"legs": {}, "games": {}, "settled": 0, "any_live": False}
    src, errs = None, []
    for name, loader in _loaders():     # ESPN first; NBA.com if ESPN is down
        try:
            sb, boxes, ages = loader(legs)
            if sb:
                src = name
                break
            errs.append(f"{name}: no games found")
        except Blocked:
            errs.append(f"{name} is rate-limiting us")
        except Exception as exc:  # noqa: BLE001
            errs.append(f"{name}: {exc}")
    if src is None:
        return {"legs": {}, "games": {}, "settled": 0, "any_live": False,
                "error": "Live stats unavailable right now (" + "; ".join(errs) + "). Retrying automatically."}
    games = {}
    for gid in {l["game_id"] for l in legs}:
        g = boxes.get(gid) or sb.get(gid)
        if g is None:
            continue
        games[gid] = {"status": g.get("gameStatus"), "text": _clock_text(g), "period": g.get("period"),
                      "elapsed": round(_game_elapsed(g), 1),
                      "score": f"{g['awayTeam']['teamTricode']} {g['awayTeam'].get('score', 0)} - "
                               f"{g['homeTeam']['teamTricode']} {g['homeTeam'].get('score', 0)}"
                      if g.get("awayTeam") and g.get("homeTeam") else None,
                      "away": (g.get("awayTeam") or {}).get("teamTricode"), "home": (g.get("homeTeam") or {}).get("teamTricode"),
                      "away_score": (g.get("awayTeam") or {}).get("score"), "home_score": (g.get("homeTeam") or {}).get("score"),
                      "plays": (g.get("plays") or [])[-40:],   # the Live tab shows a game's recent play-by-play
                      "tv": g.get("tv"),
                      "teams": {side: {k: (g.get(key) or {}).get(k) for k in ("name", "logo", "color", "alt", "record")}
                                for side, key in (("away", "awayTeam"), ("home", "homeTeam"))},
                      "box": {side: (g.get("box") or {}).get((g.get(key) or {}).get("teamTricode"), [])
                              for side, key in (("away", "awayTeam"), ("home", "homeTeam"))}}
    out, to_grade, early = {}, [], []
    for l in legs:
        gid, g = l["game_id"], games.get(l["game_id"])
        row = {"status": "pre", "value": None, "minutes": None, "on_court": None, "proj": None, "state": "waiting",
               "leg": {k: l.get(k) for k in ("entry_id", "idx", "player_id", "player_name", "game_id", "team_abbr", "opp_abbr",
                                             "market", "line", "side", "slate_date")}}
        if g and g["status"] >= 2 and gid in boxes:
            b = boxes[gid]
            by_name = src == "ESPN"
            p = _find_player(b, l)
            final = g["status"] == 3
            row["status"] = "final" if final else "live"
            if nfl and p is None:
                # ESPN lists a player only once he has a stat line: no line yet is 0, not "out".
                # At the final it's left for the nflverse game logs (snap counts tell 0 from inactive).
                row.update(value=0.0, state="nostats" if final else "alive")
            elif p is None or p.get("status") == "INACTIVE" or (final and p.get("played") != "1"):
                row["state"] = "out" if p is None or p.get("status") == "INACTIVE" else "dnp"
                # Don't void a leg just because a name didn't match ESPN's spelling: the nightly grading settles it.
                if final and not (by_name and p is None):
                    to_grade.append((l, None))
            else:
                s = p["statistics"]
                v = stat_value(s, l["market"])
                row.update(value=v, minutes=None if nfl else round(_minutes(s.get("minutes")), 1),
                           on_court=None if nfl else p.get("oncourt") == "1", person=str(p.get("espnId") or p.get("personId") or ""))
                if l["market"] in TENS:           # double/triple-double: the five counting stats behind it
                    row["parts"] = {k: float(s.get(src_k) or 0) for k, src_k in zip(PART_NAMES, TEN_KEYS)}
                if g["elapsed"] >= (8 if nfl else 6) and not final and l["market"] not in ("td", "pass_td", "dd2", "td3", "goals", "ppp"):
                    row["proj"] = round(v * max(full, g["elapsed"]) / g["elapsed"], 1)
                if l.get("side") == "under":      # No: alive while he's under, dead the moment he passes it
                    row["state"] = "dead" if v > l["line"] else ("cleared" if final else "alive")
                else:
                    row["state"] = "cleared" if v > l["line"] else ("dead" if final else "alive")
                if not final:
                    row["p_live"] = live_chance(l, v, g["elapsed"], full, row["state"])
                if final:
                    to_grade.append((l, v))
                elif row["state"] in ("cleared", "dead"):
                    early.append((l, v))      # decided already: an Over past the line, or an Under that went over it
        out[f"{l['entry_id']}|{l['idx']}"] = row
    settled = _grade_finals(to_grade) + _grade_finals(early)
    stale = max(ages) if ages else 0
    return {"legs": out, "games": games, "settled": settled, "source": src, "stale_s": round(stale),
            "note": f"Live numbers are {round(stale / 60)} min old ({src} is slowing us down)." if stale > 90 else None,
            "any_live": any(g["status"] == 2 for g in games.values()) or
                        any(g["status"] == 1 for g in games.values())}


def grade_picks(today: str) -> int:
    """Daily auto picks: grade them from the final box score the moment a game ends,
    instead of waiting hours for the official game logs (Refresh scores still re-checks them later)."""
    since = _since(today)
    try:
        picks = store.query("SELECT * FROM pick_log WHERE result IS NULL AND slate_date BETWEEN ? AND ?", (since, today))
    except Exception:  # noqa: BLE001  (table not made yet)
        return 0
    if not picks:
        return 0
    boxes, by_name = None, False
    for name, loader in _loaders():
        try:
            sb, boxes, _ = loader(picks)
            if sb:
                by_name = name == "ESPN"
                break
        except Exception:  # noqa: BLE001
            boxes = None
    if not boxes:
        return 0
    n = 0
    with store.db() as con:
        for p in picks:
            b = boxes.get(p["game_id"])
            if not b or b.get("gameStatus") != 3:
                continue
            pl = _find_player(b, p)
            if pl is None and by_name:
                continue                      # name didn't match ESPN's spelling: leave it for the game logs
            if pl is None or pl.get("status") == "INACTIVE" or pl.get("played") != "1":
                actual, hit, result = None, None, "void"
            else:
                actual = stat_value(pl["statistics"], p["market"])
                hit = int(actual < p["line"]) if p.get("side") == "under" else int(actual > p["line"])
                result = "hit" if hit else "miss"
            con.execute("UPDATE pick_log SET actual=?, hit=?, result=? WHERE slate_date=? AND player_id=? AND market=? "
                        "AND result IS NULL", (actual, hit, result, p["slate_date"], p["player_id"], p["market"]))
            n += 1
    return n


def _grade_finals(rows: list[tuple[dict, float | None]]) -> int:
    """Final box score in hand: grade those legs now (void if he didn't play), then settle their entries."""
    from app import board
    # legs that settled early: once the final is in, keep their stat line current (the result can't change)
    fix = [(l, v) for l, v in rows if l["result"] in ("hit", "miss") and v is not None and l.get("actual") != v]
    rows = [(l, v) for l, v in rows if l["result"] is None]
    if fix:
        with store.db() as con:
            for l, v in fix:
                con.execute("UPDATE board_leg SET actual=? WHERE entry_id=? AND idx=?", (v, l["entry_id"], l["idx"]))
    if not rows:
        return 0
    with store.db() as con:
        for l, v in rows:
            if v is None:
                con.execute("UPDATE board_leg SET actual=NULL, hit=NULL, result='void' WHERE entry_id=? AND idx=?",
                            (l["entry_id"], l["idx"]))
            else:
                hit = board.hit_of(v, l["line"], l.get("side"))
                con.execute("UPDATE board_leg SET actual=?, hit=?, result=? WHERE entry_id=? AND idx=?",
                            (v, hit, "hit" if hit else "miss", l["entry_id"], l["idx"]))
        for eid in {l["entry_id"] for l, _ in rows}:
            board._settle(con, eid)
    return len(rows)
