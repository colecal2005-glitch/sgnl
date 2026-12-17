"""Milestone 1 probe: hit every NBA.com endpoint the brief (section 3a) needs.

For each call prints endpoint, exact params, OK/fail, row count, columns and
2 sample rows; saves the raw JSON to data/raw/nba/<name>.json; prints a summary.

Run:  .venv\\Scripts\\python.exe scripts\\probe_nba.py
"""
from __future__ import annotations

import json
import sys
import time
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import (  # noqa: E402
    NBA_MIN_INTERVAL_S,
    NBA_RETRIES,
    NBA_TIMEOUT_S,
    SEASON,
    SEASON_TYPE,
)
from nba_api.live.nba.endpoints import scoreboard as live_scoreboard  # noqa: E402
from nba_api.stats import endpoints as ep  # noqa: E402

warnings.simplefilter("ignore", DeprecationWarning)

RAW_DIR = ROOT / "data" / "raw" / "nba"
RAW_DIR.mkdir(parents=True, exist_ok=True)

GAME_DATE = "2026-12-17"
FALLBACK_TEAM_ID = 1610612747  # LAL

_last_call = 0.0
summary: list[tuple[str, str, str]] = []  # (name, status, detail)
tonight_team_ids: list[int] = []


def _throttle() -> None:
    global _last_call
    wait = NBA_MIN_INTERVAL_S - (time.monotonic() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()


def _call_with_retry(factory):
    last_exc = None
    for attempt in range(1, NBA_RETRIES + 1):
        _throttle()
        try:
            return factory()
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            print(f"   attempt {attempt}/{NBA_RETRIES} failed: {type(exc).__name__}: {str(exc)[:200]}")
            if attempt < NBA_RETRIES:
                time.sleep(2 ** attempt)  # 2s, 4s backoff
    raise last_exc


def _tables_from_raw(d: dict) -> list[tuple[str, list[str], list[list]]]:
    """Return [(set_name, columns, rows)] for stats.nba.com-style payloads.

    Handles 'resultSets' (list), 'resultSet' (single dict, as used by shot
    location endpoints with multi-level headers).
    """
    out = []
    rs = d.get("resultSets", d.get("resultSet"))
    if rs is None:
        return out
    if isinstance(rs, dict):
        rs = [rs]
    for s in rs:
        headers = s.get("headers")
        if isinstance(headers, list) and headers and isinstance(headers[0], dict):
            # multi-level header: last level is per-column; upper levels span
            levels = headers
            base = levels[-1]["columnNames"]
            cols = list(base)
            for lvl in levels[:-1]:
                span = lvl.get("columnSpan", 1)
                skip = lvl.get("columnsToSkip", 0)
                for i, top in enumerate(lvl["columnNames"]):
                    for j in range(span):
                        k = skip + i * span + j
                        if k < len(cols):
                            cols[k] = f"{top}|{cols[k]}"
            out.append((s.get("name", "?"), cols, s.get("rowSet", [])))
        else:
            out.append((s.get("name", "?"), headers or [], s.get("rowSet", [])))
    return out


def probe(name: str, label: str, params: dict, factory, inspect=None) -> dict | None:
    print("\n" + "=" * 100)
    print(f"[{name}] {label}")
    print(f"   params: {params}")
    t0 = time.monotonic()
    try:
        obj = _call_with_retry(factory)
        raw = obj.get_dict()
    except Exception as exc:  # noqa: BLE001
        reason = f"{type(exc).__name__}: {str(exc)[:160]}"
        print(f"   FAIL ({time.monotonic() - t0:.1f}s) {reason}")
        summary.append((name, "FAILED", reason))
        return None

    (RAW_DIR / f"{name}.json").write_text(json.dumps(raw, indent=1), encoding="utf-8")
    print(f"   OK ({time.monotonic() - t0:.1f}s)  raw -> data/raw/nba/{name}.json")
    detail = ""
    tables = _tables_from_raw(raw)
    if tables:
        parts = []
        for set_name, cols, rows in tables:
            print(f"   -- set '{set_name}': rows={len(rows)} cols={len(cols)}")
            print(f"      columns: {cols}")
            for r in rows[:2]:
                print(f"      sample: {r}")
            parts.append(f"{set_name}={len(rows)}")
        detail = ", ".join(parts[:4]) + (" ..." if len(parts) > 4 else "")
    else:
        print(f"   top-level keys: {list(raw.keys())}")
    if inspect:
        try:
            extra = inspect(raw)
            if extra:
                detail = (detail + " | " if detail else "") + extra
        except Exception as exc:  # noqa: BLE001
            print(f"   inspect error: {exc}")
    empty = tables and all(len(rows) == 0 for _, _, rows in tables)
    summary.append((name, "OK (EMPTY)" if empty else "OK", detail))
    return raw


# ---------- scoreboards ----------
def inspect_v3(raw: dict) -> str:
    sb = raw.get("scoreboard", {})
    games = sb.get("games", [])
    print(f"   scoreboard keys: {list(sb.keys())}")
    if games:
        print(f"   game keys: {list(games[0].keys())}")
        print(f"   homeTeam keys: {list(games[0].get('homeTeam', {}).keys())}")
    for g in games:
        h, a = g.get("homeTeam", {}), g.get("awayTeam", {})
        tonight_team_ids.extend([h.get("teamId"), a.get("teamId")])
        print(f"   game {g.get('gameId')} {a.get('teamTricode')} @ {h.get('teamTricode')} "
              f"timeUTC={g.get('gameTimeUTC')} et={g.get('gameEt')} status={g.get('gameStatusText')}")
    return f"gameDate={sb.get('gameDate')} games={len(games)}"


def inspect_live(raw: dict) -> str:
    sb = raw.get("scoreboard", {})
    games = sb.get("games", [])
    for g in games:
        h, a = g.get("homeTeam", {}), g.get("awayTeam", {})
        print(f"   game {g.get('gameId')} {a.get('teamTricode')} @ {h.get('teamTricode')} "
              f"timeUTC={g.get('gameTimeUTC')} et={g.get('gameEt')} status={g.get('gameStatusText')}")
    return f"gameDate={sb.get('gameDate')} games={len(games)}"


def main() -> None:
    S, ST = SEASON, SEASON_TYPE
    T = NBA_TIMEOUT_S

    probe("scoreboard_v2", "ScoreboardV2", {"game_date": GAME_DATE},
          lambda: ep.ScoreboardV2(game_date=GAME_DATE, timeout=T))
    probe("scoreboard_v3", "ScoreboardV3", {"game_date": GAME_DATE},
          lambda: ep.ScoreboardV3(game_date=GAME_DATE, timeout=T), inspect_v3)
    probe("live_scoreboard", "live.nba.endpoints.scoreboard.ScoreBoard (cdn.nba.com todaysScoreboard_00.json)",
          {}, lambda: live_scoreboard.ScoreBoard(timeout=T), inspect_live)

    probe("player_game_logs", "PlayerGameLogs",
          {"season_nullable": S, "season_type_nullable": ST},
          lambda: ep.PlayerGameLogs(season_nullable=S, season_type_nullable=ST, timeout=T))

    for play in ("PRBallHandler", "PRRollman"):
        for grp in ("offensive", "defensive"):
            for pt in ("P", "T"):
                params = dict(season=S, season_type_all_star=ST, per_mode_simple="PerGame",
                              player_or_team_abbreviation=pt, play_type_nullable=play,
                              type_grouping_nullable=grp)
                probe(f"synergy_{play}_{grp}_{pt}", "SynergyPlayTypes", params,
                      lambda p=params: ep.SynergyPlayTypes(**p, timeout=T))

    params = dict(season=S, season_type_all_star=ST, measure_type_simple="Opponent",
                  distance_range="By Zone", per_mode_detailed="PerGame")
    probe("team_shot_locations_opponent", "LeagueDashTeamShotLocations", params,
          lambda: ep.LeagueDashTeamShotLocations(**params, timeout=T))

    params2 = dict(season=S, season_type_all_star=ST, measure_type_simple="Base",
                   distance_range="By Zone", per_mode_detailed="PerGame")
    probe("player_shot_locations", "LeagueDashPlayerShotLocations", params2,
          lambda: ep.LeagueDashPlayerShotLocations(**params2, timeout=T))

    for mt in ("Opponent", "Advanced", "Four Factors"):
        p = dict(season=S, season_type_all_star=ST, measure_type_detailed_defense=mt,
                 per_mode_detailed="PerGame")
        probe(f"team_stats_{mt.replace(' ', '_').lower()}", "LeagueDashTeamStats", p,
              lambda p=p: ep.LeagueDashTeamStats(**p, timeout=T))

    for mt, pm in (("Advanced", "PerGame"), ("Base", "Per36")):
        p = dict(season=S, season_type_all_star=ST, measure_type_detailed_defense=mt,
                 per_mode_detailed=pm)
        probe(f"player_stats_{mt.lower()}_{pm.lower()}", "LeagueDashPlayerStats", p,
              lambda p=p: ep.LeagueDashPlayerStats(**p, timeout=T))

    for mt in ("Rebounding", "CatchShoot"):
        p = dict(season=S, season_type_all_star=ST, pt_measure_type=mt,
                 player_or_team="Player", per_mode_simple="PerGame")
        probe(f"ptstats_{mt.lower()}_player", "LeagueDashPtStats", p,
              lambda p=p: ep.LeagueDashPtStats(**p, timeout=T))

    p = dict(season=S, season_type_all_star=ST, per_mode_time="PerGame")
    probe("hustle_player", "LeagueHustleStatsPlayer", p,
          lambda: ep.LeagueHustleStatsPlayer(**p, timeout=T))

    team_id = next((t for t in tonight_team_ids if t), FALLBACK_TEAM_ID)
    p = dict(team_id=team_id, season=S)
    probe("common_team_roster", "CommonTeamRoster", p,
          lambda: ep.CommonTeamRoster(**p, timeout=T))

    print("\n" + "=" * 100)
    print("SUMMARY")
    w = max(len(n) for n, _, _ in summary)
    for n, status, detail in summary:
        print(f"  {n:<{w}}  {status:<10}  {detail}")


if __name__ == "__main__":
    main()
