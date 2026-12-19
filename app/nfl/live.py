"""NFL live numbers from ESPN's public scoreboard + game summary, in the same shape app/live.py builds
for the NBA (gameStatus 1/2/3, period, gameClock, home/awayTeam with players[].statistics).

Games are matched by the ESPN event id stored in `games.espn_id`; players by ESPN athlete id
(players.espn_id), so personId is our own player_id. A player shows up in ESPN's box score only once he
has a passing, rushing or receiving line: missing from a final box score means no stat, not "didn't
play", so those are left for the nflverse game logs to settle (app/tracker.py).
"""
from __future__ import annotations

from app import store

ESPN_SB = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard?dates={}"
ESPN_SUM = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary?event={}"
STAT = {"pass_yds": ("passYds",), "pass_td": ("passTd",), "rush_yds": ("rushYds",), "rec_yds": ("recYds",),
        "rec": ("rec",), "rr_yds": ("rushYds", "recYds"), "td": ("rushTd", "recTd")}
GAME_MIN = 60


def _num(v) -> float:
    """'71' -> 71, '-2' -> -2 (lost yards count), '18/27' -> 18."""
    try:
        return float(str(v).split("/")[0])
    except (TypeError, ValueError):
        return 0.0


def header(ev: dict) -> dict:
    c = ev["competitions"][0]
    st = c["status"]
    status = {"pre": 1, "in": 2, "post": 3}.get(st["type"]["state"], 1)
    period = int(st.get("period") or 0)
    clock = str(st.get("displayClock") or "0:00")
    m, s = clock.split(":") if ":" in clock else ("0", clock)
    detail = st["type"].get("shortDetail") or ""
    if status == 1:
        text = detail
    elif status == 3:
        text = "Final" + (" OT" if period > 4 else "")
    elif "half" in detail.lower():
        text = "Half"
    else:
        text = (f"Q{period}" if period <= 4 else "OT") + (" End" if "end" in detail.lower() else f" {int(_num(m))}:{int(_num(s)):02d}")
    teams = {t["homeAway"]: {"teamTricode": t["team"]["abbreviation"], "score": int(_num(t.get("score")))}
             for t in c["competitors"]}
    return {"espnId": str(ev["id"]), "gameStatus": status, "gameStatusText": text, "period": period,
            "gameClock": f"PT{int(_num(m)):02d}M{_num(s):05.2f}S", "homeTeam": teams.get("home", {}),
            "awayTeam": teams.get("away", {})}


def scoreboard(raw: dict) -> list[dict]:
    return [header(ev) for ev in raw.get("events", [])]


def box(raw: dict, head: dict, pid_of_espn: dict[str, int]) -> dict:
    out = dict(head)
    want = {"passing": {"passingYards": "passYds", "passingTouchdowns": "passTd"},
            "rushing": {"rushingYards": "rushYds", "rushingTouchdowns": "rushTd", "rushingAttempts": "car"},
            "receiving": {"receptions": "rec", "receivingYards": "recYds", "receivingTouchdowns": "recTd",
                          "receivingTargets": "tgt"}}
    teams = {}
    for t in (raw.get("boxscore") or {}).get("players", []):
        players: dict[str, dict] = {}
        for st in t.get("statistics") or []:
            names = want.get(st.get("name"))
            if not names:
                continue
            keys = st.get("keys") or []
            for a in st.get("athletes", []):
                aid = str(a["athlete"]["id"])
                p = players.setdefault(aid, {"personId": pid_of_espn.get(aid, -1), "name": a["athlete"]["displayName"],
                                             "status": "ACTIVE", "played": "1", "oncourt": "0",
                                             "statistics": {k: 0.0 for k in ("passYds", "passTd", "rushYds", "rushTd",
                                                                             "rec", "recYds", "recTd", "car", "tgt")}})
                for k, v in zip(keys, a.get("stats") or []):
                    if k in names:
                        p["statistics"][names[k]] = _num(v)
        teams[t["team"]["abbreviation"]] = list(players.values())
    for side in ("homeTeam", "awayTeam"):
        out[side] = {**out.get(side, {}), "players": teams.get(out.get(side, {}).get("teamTricode"), [])}
    try:
        hdr = header({"id": head["espnId"], "competitions": raw["header"]["competitions"]})
        for k in ("gameStatus", "gameStatusText", "period", "gameClock"):
            out[k] = hdr[k]
        for side in ("homeTeam", "awayTeam"):
            out[side]["score"] = hdr[side].get("score", out[side].get("score"))
    except (KeyError, IndexError, TypeError):
        pass
    return out


def load_espn(legs: list[dict]) -> tuple[dict, dict, list[float]]:
    """our game_id -> header, our game_id -> box (live/final only), data ages."""
    from app import live
    gids = sorted({l["game_id"] for l in legs})
    if not gids:
        return {}, {}, []
    games = store.query(f"SELECT game_id, kick_date, espn_id FROM games WHERE game_id IN ({','.join('?' * len(gids))})",
                        tuple(gids))
    pid_of_espn = {str(r["espn_id"]): int(r["player_id"]) for r in
                   store.query("SELECT player_id, espn_id FROM players WHERE espn_id IS NOT NULL")}
    pid_of_espn = {k.split(".")[0]: v for k, v in pid_of_espn.items()}
    sb, boxes, ages = {}, {}, []
    for day in sorted({g["kick_date"] for g in games if g.get("kick_date")}):
        heads, age = live._fetch("espn_nfl_sb_" + day, ESPN_SB.format(day.replace("-", "")), "espn", is_scoreboard=True,
                                 transform=scoreboard, done=lambda v: bool(v) and all(g["gameStatus"] == 3 for g in v))
        ages.append(age)
        by_id = {h["espnId"]: h for h in heads}
        for g in games:
            e = str(g.get("espn_id") or "").split(".")[0]
            if g["kick_date"] == day and e in by_id:
                sb[g["game_id"]] = by_id[e]
    for gid, g in sb.items():
        if g["gameStatus"] < 2:
            continue
        try:
            b, age = live._fetch("espn_nfl_box_" + g["espnId"], ESPN_SUM.format(g["espnId"]), "espn",
                                 transform=lambda raw, g=g: box(raw, g, pid_of_espn), done=lambda v: v.get("gameStatus") == 3)
            boxes[gid] = b
            ages.append(age)
        except Exception:  # noqa: BLE001  (skip this game this time)
            pass
    return sb, boxes, ages


def elapsed(period: int, clock_minutes: float) -> float:
    """Game minutes played (4 x 15, OT 10)."""
    if not period:
        return 0.0
    if period <= 4:
        return (period - 1) * 15 + (15 - clock_minutes)
    return 60 + (10 - clock_minutes)
