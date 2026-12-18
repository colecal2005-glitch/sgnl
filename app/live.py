"""Live tracking for My Board: in-game stats from the NBA's public live box scores (cdn.nba.com).

Each call returns, for every board leg still waiting: the player's current number, the game clock,
a simple on-pace projection, and whether the leg has already cleared (an Over can't un-clear) or is
dead (game over, or he's out). When a game goes final, its legs are graded right away from the final
box score, so the board settles without waiting for the next morning's game logs.
"""
from __future__ import annotations

import re
import threading
import time

from app import store

TTL_S = 20                       # don't hit the NBA feed more than this often per game
_cache: dict[str, tuple[float, dict]] = {}
_lock = threading.Lock()

STAT = {"pts": ("points",), "reb": ("reboundsTotal",), "ast": ("assists",), "3pm": ("threePointersMade",),
        "pra": ("points", "reboundsTotal", "assists")}


def _cached(key: str, fn):
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < TTL_S:
            return hit[1]
    val = fn()
    with _lock:
        _cache[key] = (time.time(), val)
    return val


def _scoreboard() -> dict[str, dict]:
    from nba_api.live.nba.endpoints import scoreboard
    sb = scoreboard.ScoreBoard(timeout=15).get_dict()["scoreboard"]
    return {g["gameId"]: g for g in sb.get("games", [])}


def _box(game_id: str) -> dict:
    from nba_api.live.nba.endpoints import boxscore
    return boxscore.BoxScore(game_id, timeout=15).get_dict()["game"]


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


def board_live(today: str) -> dict:
    from app import board
    from datetime import date, timedelta
    board.init()
    since = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
    legs = store.query(
        "SELECT l.*, e.slate_date FROM board_leg l JOIN board_entry e ON e.id=l.entry_id "
        "WHERE e.slate_date>=? AND (e.result IS NULL OR l.result IS NULL) ORDER BY l.entry_id, l.idx", (since,))
    if not legs:
        return {"legs": {}, "games": {}, "settled": 0, "any_live": False}
    try:
        sb = _cached("scoreboard", _scoreboard)
    except Exception as exc:  # noqa: BLE001
        return {"legs": {}, "games": {}, "settled": 0, "any_live": False, "error": f"Live feed unavailable: {exc}"}
    games, boxes = {}, {}
    for gid in {l["game_id"] for l in legs}:
        g = sb.get(gid)
        if g is None or g.get("gameStatus", 1) >= 2:            # live / final (or not on today's board: yesterday)
            try:
                b = _cached("box:" + gid, lambda gid=gid: _box(gid))
            except Exception:  # noqa: BLE001  (not started yet -> the feed 403s/404s)
                b = None
            if b:
                boxes[gid] = b
                g = b
        if g is None:
            continue
        games[gid] = {"status": g.get("gameStatus"), "text": _clock_text(g), "period": g.get("period"),
                      "elapsed": round(_elapsed(g.get("period") or 0, g.get("gameClock")), 1),
                      "score": f"{g['awayTeam']['teamTricode']} {g['awayTeam'].get('score', 0)} - "
                               f"{g['homeTeam']['teamTricode']} {g['homeTeam'].get('score', 0)}"
                      if g.get("awayTeam") and g.get("homeTeam") else None}
    out, to_grade = {}, []
    for l in legs:
        gid, g = l["game_id"], games.get(l["game_id"])
        row = {"status": "pre", "value": None, "minutes": None, "on_court": None, "proj": None, "state": "waiting"}
        if g and g["status"] >= 2 and gid in boxes:
            b = boxes[gid]
            p = next((p for t in ("homeTeam", "awayTeam") for p in b[t].get("players", [])
                      if int(p["personId"]) == int(l["player_id"])), None)
            final = g["status"] == 3
            row["status"] = "final" if final else "live"
            if p is None or p.get("status") == "INACTIVE" or (final and p.get("played") != "1"):
                row["state"] = "out" if p is None or p.get("status") == "INACTIVE" else "dnp"
                if final:
                    to_grade.append((l, None))
            else:
                s = p["statistics"]
                v = float(sum(s.get(k) or 0 for k in STAT[l["market"]]))
                row.update(value=v, minutes=round(_minutes(s.get("minutes")), 1), on_court=p.get("oncourt") == "1")
                if g["elapsed"] >= 6 and not final:
                    row["proj"] = round(v * max(48, g["elapsed"]) / g["elapsed"], 1)
                row["state"] = "cleared" if v > l["line"] else ("dead" if final else "alive")
                if final:
                    to_grade.append((l, v))
        out[f"{l['entry_id']}|{l['idx']}"] = row
    settled = _grade_finals(to_grade)
    return {"legs": out, "games": games, "settled": settled,
            "any_live": any(g["status"] == 2 for g in games.values()) or
                        any(g["status"] == 1 for g in games.values())}


def _grade_finals(rows: list[tuple[dict, float | None]]) -> int:
    """Final box score in hand: grade those legs now (void if he didn't play), then settle their entries."""
    from app import board
    rows = [(l, v) for l, v in rows if l["result"] is None]
    if not rows:
        return 0
    with store.db() as con:
        for l, v in rows:
            if v is None:
                con.execute("UPDATE board_leg SET actual=NULL, hit=NULL, result='void' WHERE entry_id=? AND idx=?",
                            (l["entry_id"], l["idx"]))
            else:
                hit = int(v > l["line"])
                con.execute("UPDATE board_leg SET actual=?, hit=?, result=? WHERE entry_id=? AND idx=?",
                            (v, hit, "hit" if hit else "miss", l["entry_id"], l["idx"]))
        for eid in {l["entry_id"] for l, _ in rows}:
            board._settle(con, eid)
    return len(rows)
