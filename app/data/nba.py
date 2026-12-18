"""NBA.com stats via nba_api -> SQLite cache (games, game_logs, players, STAT_TABLES)."""
from __future__ import annotations

import datetime as dt
import logging
import time
import warnings
from datetime import timezone
from typing import Callable
from zoneinfo import ZoneInfo

import pandas as pd
from nba_api.live.nba.endpoints import scoreboard as live_scoreboard
from nba_api.stats import endpoints as ep
from nba_api.stats.static import players as static_players

from app import store
from app.config import (
    NBA_MIN_INTERVAL_S,
    NBA_REFRESH_HOURS,
    NBA_RETRIES,
    NBA_TIMEOUT_S,
    PREV_PREFIX,
    PREV_SEASON,
    SEASON,
    SEASON_TYPE,
)

warnings.simplefilter("ignore", DeprecationWarning)
log = logging.getLogger(__name__)
ET = ZoneInfo("America/New_York")

_last_call = 0.0


def today_et() -> dt.date:
    return dt.datetime.now(ET).date()


# --------------------------------------------------------------------------- polite fetch
def _throttle() -> None:
    global _last_call
    wait = NBA_MIN_INTERVAL_S - (time.monotonic() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()


def fetch(factory: Callable[[], object], label: str = "") -> object:
    """Call `factory()` (an nba_api endpoint constructor) with throttle + retry/backoff."""
    last_exc: Exception | None = None
    for attempt in range(1, NBA_RETRIES + 1):
        _throttle()
        try:
            return factory()
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            log.warning("%s attempt %d/%d failed: %s", label, attempt, NBA_RETRIES, exc)
            if attempt < NBA_RETRIES:
                time.sleep(2 ** attempt)  # 2s, 4s, ...
    raise last_exc  # type: ignore[misc]


def _flatten_result_set(rs: dict) -> pd.DataFrame:
    """stats.nba.com result set -> DataFrame; multi-level headers flattened to 'Zone|COL'."""
    headers = rs.get("headers") or []
    if headers and isinstance(headers[0], dict):
        cols = list(headers[-1]["columnNames"])
        for lvl in headers[:-1]:
            span, skip = lvl.get("columnSpan", 1), lvl.get("columnsToSkip", 0)
            for i, top in enumerate(lvl["columnNames"]):
                for j in range(span):
                    k = skip + i * span + j
                    if k < len(cols):
                        cols[k] = f"{top}|{cols[k]}"
    else:
        cols = list(headers)
    return pd.DataFrame(rs.get("rowSet", []), columns=cols)


def _first_df(obj) -> pd.DataFrame:
    raw = obj.get_dict()
    rs = raw.get("resultSets", raw.get("resultSet"))
    if isinstance(rs, list):
        rs = rs[0]
    return _flatten_result_set(rs)


# --------------------------------------------------------------------------- games
def _pull_games(day: dt.date) -> int:
    T = NBA_TIMEOUT_S
    games: list[dict] = []
    try:
        raw = fetch(lambda: ep.ScoreboardV3(game_date=day.isoformat(), timeout=T),
                    "ScoreboardV3").get_dict()
        games = raw.get("scoreboard", {}).get("games", [])
    except Exception as exc:  # noqa: BLE001
        log.warning("ScoreboardV3 failed (%s); falling back to live scoreboard", exc)
    if not games:
        raw = fetch(lambda: live_scoreboard.ScoreBoard(timeout=T), "live scoreboard").get_dict()
        sb = raw.get("scoreboard", {})
        if sb.get("gameDate") == day.isoformat():
            games = sb.get("games", [])
    rows = []
    for g in games:
        h, a = g.get("homeTeam", {}), g.get("awayTeam", {})
        rows.append({
            "game_id": g.get("gameId"), "game_date": day.isoformat(),
            "tip_utc": g.get("gameTimeUTC"),
            "home_id": h.get("teamId"), "home_abbr": h.get("teamTricode"),
            "away_id": a.get("teamId"), "away_abbr": a.get("teamTricode"),
            "status_text": (g.get("gameStatusText") or "").strip(),
        })
    return store.replace_rows("games", rows, "game_date=?", (day.isoformat(),))


def refresh_games(day: dt.date) -> dict:
    """Pull just the schedule for one date (e.g. tomorrow). Cheap: one scoreboard call."""
    store.init_db()
    try:
        n = _pull_games(day)
        return {"ok": True, "message": f"{day}: {n} games"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"games for {day}: {type(exc).__name__}: {exc}"}


def games_today(day: dt.date | None = None) -> list[dict]:
    day = day or today_et()
    return store.query("SELECT * FROM games WHERE game_date=? ORDER BY tip_utc, game_id",
                       (day.isoformat(),))


# --------------------------------------------------------------------------- game logs
def _game_log_rows(season: str) -> tuple[pd.DataFrame, list[dict]]:
    df = _first_df(fetch(lambda: ep.PlayerGameLogs(
        season_nullable=season, season_type_nullable=SEASON_TYPE, timeout=NBA_TIMEOUT_S),
        f"PlayerGameLogs {season}"))
    df = df[pd.to_numeric(df["MIN"], errors="coerce").fillna(0) > 0].copy()  # skip DNPs
    m = df["MATCHUP"].astype(str)
    df["home"] = m.str.contains(" vs. ").astype(int)
    df["opp_abbr"] = m.str.split().str[-1]
    df["game_date"] = df["GAME_DATE"].astype(str).str[:10]
    rows = [{
        "player_id": int(r.PLAYER_ID), "game_id": r.GAME_ID, "game_date": r.game_date,
        "team_id": int(r.TEAM_ID), "team_abbr": r.TEAM_ABBREVIATION, "opp_abbr": r.opp_abbr,
        "home": int(r.home), "min": float(r.MIN), "pts": r.PTS, "reb": r.REB, "ast": r.AST,
        "fg3m": r.FG3M, "fg3a": r.FG3A, "fga": r.FGA, "fta": r.FTA,
        "stl": r.STL, "blk": r.BLK, "tov": r.TOV,
    } for r in df.itertuples(index=False)]
    return df, rows


def _pull_game_logs() -> pd.DataFrame:
    df, rows = _game_log_rows(SEASON)
    store.replace_rows("game_logs", rows)
    return df


# --------------------------------------------------------------------------- players
def _pull_players(logs: pd.DataFrame | None, today_team_ids: list[int]) -> tuple[int, list[str]]:
    failed: list[str] = []
    players: dict[int, dict] = {}
    for p in static_players.get_active_players():
        players[p["id"]] = {"player_id": p["id"], "name": p["full_name"],
                            "team_id": None, "team_abbr": None, "position": None}
    if logs is not None and not logs.empty:
        latest = logs.sort_values("GAME_DATE").groupby("PLAYER_ID").tail(1)
        for r in latest.itertuples(index=False):
            pid = int(r.PLAYER_ID)
            d = players.setdefault(pid, {"player_id": pid, "name": r.PLAYER_NAME, "position": None})
            d.update(name=r.PLAYER_NAME, team_id=int(r.TEAM_ID), team_abbr=r.TEAM_ABBREVIATION)
    from nba_api.stats.static import teams as static_teams
    abbr_by_id = {t["id"]: t["abbreviation"] for t in static_teams.get_teams()}
    for tid in today_team_ids:
        try:
            ros = _first_df(fetch(lambda t=tid: ep.CommonTeamRoster(
                team_id=t, season=SEASON, timeout=NBA_TIMEOUT_S), f"CommonTeamRoster {tid}"))
        except Exception as exc:  # noqa: BLE001
            failed.append(f"roster {abbr_by_id.get(tid, tid)}: {exc}")
            continue
        for r in ros.itertuples(index=False):
            pid = int(r.PLAYER_ID)
            d = players.setdefault(pid, {"player_id": pid, "name": r.PLAYER})
            d.update(team_id=int(tid), team_abbr=abbr_by_id.get(tid), position=r.POSITION or None)
            d.setdefault("name", r.PLAYER)
    # keep positions from a previous refresh for teams not playing today
    old_pos = {r["player_id"]: r["position"] for r in
               store.query("SELECT player_id, position FROM players WHERE position IS NOT NULL")}
    for pid, d in players.items():
        if not d.get("position") and pid in old_pos:
            d["position"] = old_pos[pid]
    n = store.replace_rows("players", list(players.values()))
    return n, failed


# --------------------------------------------------------------------------- stat tables
def _stat_pulls(season: str = SEASON) -> dict[str, Callable[[], pd.DataFrame]]:
    S, ST, T = season, SEASON_TYPE, NBA_TIMEOUT_S
    common = dict(season=S, season_type_all_star=ST, timeout=T)

    def synergy() -> pd.DataFrame:
        frames = []
        for play in ("PRBallHandler", "PRRollman", "Isolation", "Transition", "Postup"):
            for grp in ("offensive", "defensive"):
                for lvl in ("P", "T"):
                    df = _first_df(fetch(lambda: ep.SynergyPlayTypes(
                        **common, per_mode_simple="PerGame", player_or_team_abbreviation=lvl,
                        play_type_nullable=play, type_grouping_nullable=grp),
                        f"Synergy {play} {grp} {lvl}"))
                    df["LEVEL"] = lvl
                    frames.append(df)
        return pd.concat(frames, ignore_index=True)

    def team_stats(mt):
        return lambda: _first_df(fetch(lambda: ep.LeagueDashTeamStats(
            **common, measure_type_detailed_defense=mt, per_mode_detailed="PerGame"),
            f"LeagueDashTeamStats {mt}"))

    def player_stats(mt, pm):
        return lambda: _first_df(fetch(lambda: ep.LeagueDashPlayerStats(
            **common, measure_type_detailed_defense=mt, per_mode_detailed=pm),
            f"LeagueDashPlayerStats {mt} {pm}"))

    def pt(mt):
        return lambda: _first_df(fetch(lambda: ep.LeagueDashPtStats(
            **common, pt_measure_type=mt, player_or_team="Player", per_mode_simple="PerGame"),
            f"LeagueDashPtStats {mt}"))

    return {
        "synergy": synergy,
        "team_shot_loc_opp": lambda: _first_df(fetch(lambda: ep.LeagueDashTeamShotLocations(
            **common, measure_type_simple="Opponent", distance_range="By Zone",
            per_mode_detailed="PerGame"), "LeagueDashTeamShotLocations")),
        "player_shot_loc": lambda: _first_df(fetch(lambda: ep.LeagueDashPlayerShotLocations(
            **common, measure_type_simple="Base", distance_range="By Zone",
            per_mode_detailed="PerGame"), "LeagueDashPlayerShotLocations")),
        "team_opp": team_stats("Opponent"),
        "team_adv": team_stats("Advanced"),
        "team_ff": team_stats("Four Factors"),
        "player_adv": player_stats("Advanced", "PerGame"),
        "player_base": player_stats("Base", "PerGame"),
        "player_per36": player_stats("Base", "Per36"),
        "pt_reb": pt("Rebounding"),
        "pt_catchshoot": pt("CatchShoot"),
        "hustle": lambda: _first_df(fetch(lambda: ep.LeagueHustleStatsPlayer(
            **common, per_mode_time="PerGame"), "LeagueHustleStatsPlayer")),
    }


# --------------------------------------------------------------------------- last season
def refresh_prev_season(force: bool = False) -> dict:
    """Last season's game logs + team/player stat tables, stored once as prev_* (a finished season
    never changes, so this only runs again with force or after a failure)."""
    store.init_db()
    if not force and store.last_ok("nba_prev"):
        return {"ok": True, "skipped": True, "message": f"{PREV_SEASON} already cached"}
    failed: list[str] = []
    counts: dict[str, int] = {}
    try:
        _, rows = _game_log_rows(PREV_SEASON)
        store.write_df(PREV_PREFIX + "game_logs", pd.DataFrame(rows))
        counts["game_logs"] = len(rows)
    except Exception as exc:  # noqa: BLE001
        failed.append(f"game_logs: {exc}")
    for name, pull in _stat_pulls(PREV_SEASON).items():
        try:
            df = pull()
            store.write_df(PREV_PREFIX + name, df)
            counts[name] = len(df)
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{name}: {str(exc)[:150]}")
    ok = "game_logs" in counts and not failed
    msg = f"{PREV_SEASON}: " + ", ".join(f"{k}={v}" for k, v in counts.items())
    if failed:
        msg += " | FAILED: " + "; ".join(failed)
    store.mark_refresh("nba_prev", ok, msg)
    return {"ok": ok, "skipped": False, "message": msg}


# --------------------------------------------------------------------------- refresh
def refresh_nba(force: bool = False) -> dict:
    store.init_db()
    last = store.last_ok("nba")
    if not force and last and dt.datetime.now(timezone.utc) - last < dt.timedelta(hours=NBA_REFRESH_HOURS):
        return {"ok": True, "skipped": True, "message": f"fresh (last ok {last.isoformat()})"}

    day = today_et()
    failed: list[str] = []
    counts: dict[str, int] = {}
    games_ok = logs_ok = False
    logs: pd.DataFrame | None = None

    try:
        counts["games"] = _pull_games(day)
        games_ok = True
    except Exception as exc:  # noqa: BLE001
        failed.append(f"games: {exc}")
    try:
        logs = _pull_game_logs()
        counts["game_logs"] = len(logs)
        logs_ok = True
    except Exception as exc:  # noqa: BLE001
        failed.append(f"game_logs: {exc}")
    try:
        team_ids = sorted({g[k] for g in games_today(day) for k in ("home_id", "away_id") if g[k]})
        counts["players"], roster_fail = _pull_players(logs, team_ids)
        failed += roster_fail
    except Exception as exc:  # noqa: BLE001
        failed.append(f"players: {exc}")
    for name, pull in _stat_pulls().items():
        try:
            df = pull()
            store.write_df(name, df)
            counts[name] = len(df)
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{name}: {str(exc)[:150]}")

    ok = games_ok and logs_ok
    msg = f"{day}: " + ", ".join(f"{k}={v}" for k, v in counts.items())
    if failed:
        msg += " | FAILED: " + "; ".join(failed)
    store.mark_refresh("nba", ok, msg)
    return {"ok": ok, "skipped": False, "message": msg, "counts": counts, "failed": failed}
