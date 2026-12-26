"""NHL live numbers from the league's public game center (api-web.nhle.com, no key), in the shape
app/live.py builds for the NBA (gameStatus 1/2/3, period, gameClock, home/awayTeam with players[].statistics).

Players carry their NHL id as personId (our player_id), so matching is exact. Power-play points aren't in
the box score: they're counted from the game's scoring summary (goals at "pp" strength, scorer + assists).
A player missing from a final box score didn't dress (scratched): the leg is void.
"""
from __future__ import annotations

from app import store

SCORE = "https://api-web.nhle.com/v1/score/{d}"
BOX = "https://api-web.nhle.com/v1/gamecenter/{g}/boxscore"
LANDING = "https://api-web.nhle.com/v1/gamecenter/{g}/landing"
STAT = {"goals": ("goals",), "ast": ("assists",), "pts": ("points",), "sog": ("sog",), "blk": ("blockedShots",),
        "ppp": ("ppp",), "saves": ("saves",)}
STATE = {"FUT": 1, "PRE": 1, "LIVE": 2, "CRIT": 2, "FINAL": 3, "OFF": 3}


def _mmss(s: str | None) -> float:
    try:
        m, sec = str(s or "0:00").split(":")
        return int(m) + int(sec) / 60
    except ValueError:
        return 0.0


def header(g: dict) -> dict:
    status = STATE.get(g.get("gameState"), 1)
    pd_ = g.get("periodDescriptor") or {}
    period = int(pd_.get("number") or g.get("period") or 0)
    clock = (g.get("clock") or {})
    left = clock.get("timeRemaining") or "20:00"
    typ = pd_.get("periodType") or "REG"
    if status == 1:
        text = "Not started"
    elif status == 3:
        text = "Final" + ("" if typ == "REG" else f" {typ}")
    elif clock.get("inIntermission"):
        text = f"End P{period}" if period <= 3 else "End OT"
    else:
        text = (f"P{period}" if period <= 3 else ("SO" if typ == "SO" else "OT")) + f" {left}"
    m = _mmss(left)
    teams = {side: {"teamTricode": (g.get(side) or {}).get("abbrev"), "score": int((g.get(side) or {}).get("score") or 0)}
             for side in ("homeTeam", "awayTeam")}
    return {"nhlId": str(g["id"]), "gameStatus": status, "gameStatusText": text, "period": period,
            "gameClock": f"PT{int(m):02d}M{(m % 1) * 60:05.2f}S", **teams}


def scoreboard(raw: dict) -> list[dict]:
    return [header(g) for g in raw.get("games", [])]


def pp_points(landing: dict) -> dict[int, int]:
    """player_id -> power-play points, from the scoring summary."""
    out: dict[int, int] = {}
    for per in ((landing.get("summary") or {}).get("scoring") or []):
        for goal in per.get("goals") or []:
            if (goal.get("strength") or "").lower() != "pp":
                continue
            for pid in [goal.get("playerId")] + [a.get("playerId") for a in goal.get("assists") or []]:
                if pid:
                    out[int(pid)] = out.get(int(pid), 0) + 1
    return out


def box(raw: dict, ppp: dict[int, int] | None = None) -> dict:
    out = header(raw)
    stats = raw.get("playerByGameStats") or {}
    for side in ("homeTeam", "awayTeam"):
        players = []
        t = stats.get(side) or {}
        for grp in ("forwards", "defense", "goalies"):
            for p in t.get(grp) or []:
                toi = _mmss(p.get("toi"))
                pid = int(p["playerId"])
                players.append({
                    "personId": pid, "name": (p.get("name") or {}).get("default", ""), "status": "ACTIVE",
                    "played": "1" if toi > 0 or grp != "goalies" else "0", "oncourt": "0",
                    "statistics": {"goals": float(p.get("goals") or 0), "assists": float(p.get("assists") or 0),
                                   "points": float(p.get("points") or 0), "sog": float(p.get("sog") or 0),
                                   "blockedShots": float(p.get("blockedShots") or 0),
                                   "ppp": float((ppp or {}).get(pid, 0)), "saves": float(p.get("saves") or 0),
                                   "minutes": f"PT{int(toi)}M{(toi % 1) * 60:05.2f}S"}})
        out[side]["players"] = players
    return out


def load(legs: list[dict]) -> tuple[dict, dict, list[float]]:
    """our game_id -> header, our game_id -> box (live/final only), data ages."""
    from app import live
    gids = sorted({str(l["game_id"]) for l in legs})
    if not gids:
        return {}, {}, []
    games = store.query(f"SELECT game_id, game_date FROM games WHERE game_id IN ({','.join('?' * len(gids))})", tuple(gids))
    need_ppp = {str(l["game_id"]) for l in legs if l.get("market") == "ppp"}
    sb, boxes, ages = {}, {}, []
    for day in sorted({g["game_date"] for g in games}):
        heads, age = live._fetch("nhl_score_" + day, SCORE.format(d=day), "nhl", is_scoreboard=True,
                                 transform=scoreboard, done=lambda v: bool(v) and all(g["gameStatus"] == 3 for g in v))
        ages.append(age)
        by_id = {h["nhlId"]: h for h in heads}
        for g in games:
            if g["game_date"] == day and str(g["game_id"]) in by_id:
                sb[g["game_id"]] = by_id[str(g["game_id"])]
    for gid, g in sb.items():
        if g["gameStatus"] < 2:
            continue
        try:
            ppp = None
            if gid in need_ppp:
                ppp, a1 = live._fetch("nhl_landing_" + gid, LANDING.format(g=gid), "nhl", transform=pp_points,
                                      done=lambda v, g=g: g["gameStatus"] == 3)
                ages.append(a1)
            b, age = live._fetch("nhl_box_" + gid, BOX.format(g=gid), "nhl",
                                 transform=lambda raw, ppp=ppp: box(raw, ppp), done=lambda v: v.get("gameStatus") == 3)
            boxes[gid] = b
            ages.append(age)
        except Exception:  # noqa: BLE001  (skip this game this time)
            pass
    return sb, boxes, ages


def elapsed(period: int, clock_minutes: float) -> float:
    """Game minutes played (3 x 20, OT 5)."""
    if not period:
        return 0.0
    if period <= 3:
        return (period - 1) * 20 + (20 - clock_minutes)
    return 60 + (5 - clock_minutes)
