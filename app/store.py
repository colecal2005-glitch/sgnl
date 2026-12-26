"""SQLite cache. One file: data/cache.db.

Two kinds of tables:
  * Fixed-schema tables below (games, game_logs, injuries, lineups, props, refresh_log, ...).
  * "Stat tables": raw nba_api result sets stored as-is via pandas (replace on refresh),
    named in STAT_TABLES. Scorers read them with read_df().
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

import pandas as pd

from app import sport
from app.config import DB_PATH, NFL_DB_PATH, NHL_DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS refresh_log (
    source TEXT PRIMARY KEY,          -- nba | injuries | lineups | odds
    last_ok TEXT,                     -- ISO UTC of last successful pull
    last_attempt TEXT,
    status TEXT,                      -- ok | failed
    message TEXT
);
CREATE TABLE IF NOT EXISTS games (
    game_id TEXT PRIMARY KEY,
    game_date TEXT,                   -- YYYY-MM-DD (US/Eastern)
    tip_utc TEXT,
    home_id INTEGER, home_abbr TEXT,
    away_id INTEGER, away_abbr TEXT,
    status_text TEXT
);
CREATE TABLE IF NOT EXISTS players (
    player_id INTEGER PRIMARY KEY,
    name TEXT,
    team_id INTEGER,
    team_abbr TEXT,
    position TEXT                     -- roster position (G, F, C, G-F ...)
);
CREATE TABLE IF NOT EXISTS game_logs (
    player_id INTEGER, game_id TEXT, game_date TEXT,
    team_id INTEGER, team_abbr TEXT, opp_abbr TEXT, home INTEGER,
    min REAL, pts REAL, reb REAL, ast REAL, fg3m REAL, fg3a REAL,
    fga REAL, fta REAL, stl REAL, blk REAL, tov REAL,
    PRIMARY KEY (player_id, game_id)
);
CREATE INDEX IF NOT EXISTS ix_logs_player_date ON game_logs(player_id, game_date);
CREATE TABLE IF NOT EXISTS injuries (
    game_date TEXT, game_time TEXT, matchup TEXT,
    team_abbr TEXT, team_name TEXT,
    player TEXT, player_id INTEGER,   -- player_id NULL if unmatched
    status TEXT, reason TEXT, report_url TEXT
);
CREATE TABLE IF NOT EXISTS lineups (
    game_id TEXT, team_id INTEGER, team_abbr TEXT,
    player_id INTEGER, player_name TEXT,
    position TEXT,                    -- PG/SG/SF/PF/C for starters, '' otherwise
    lineup_status TEXT,               -- Expected | Confirmed | Fallback
    is_starter INTEGER,
    roster_status TEXT
);
CREATE TABLE IF NOT EXISTS props (
    prop_id TEXT PRIMARY KEY,         -- f"{game_id}:{player_id or name}:{market}:{line}"
    event_id TEXT, game_id TEXT,
    player_name_raw TEXT, player_id INTEGER,
    team_abbr TEXT, opp_abbr TEXT,
    market TEXT,                      -- pts | reb | ast | 3pm | pra | stl | blk | dd2 | td3
    line REAL, over_odds INTEGER, under_odds INTEGER,
    fetched_at TEXT,
    is_alt INTEGER DEFAULT 0          -- 1 = alternate-line ladder (Over only)
);
CREATE TABLE IF NOT EXISTS unmatched_props (
    player_name_raw TEXT, event_id TEXT, market TEXT, logged_at TEXT
);
"""

# NFL: same app tables (games = one week's slate, props, injuries, refresh_log, ...), its own game_logs.
NFL_SCHEMA = SCHEMA.replace("""CREATE TABLE IF NOT EXISTS game_logs (
    player_id INTEGER, game_id TEXT, game_date TEXT,
    team_id INTEGER, team_abbr TEXT, opp_abbr TEXT, home INTEGER,
    min REAL, pts REAL, reb REAL, ast REAL, fg3m REAL, fg3a REAL,
    fga REAL, fta REAL, stl REAL, blk REAL, tov REAL,
    PRIMARY KEY (player_id, game_id)
);""", """CREATE TABLE IF NOT EXISTS game_logs (
    player_id INTEGER, game_id TEXT, game_date TEXT, season INTEGER, week INTEGER,
    team_abbr TEXT, opp_abbr TEXT, home INTEGER, position TEXT,
    min REAL, pass_yds REAL, pass_td REAL, rush_yds REAL, rec_yds REAL, rec REAL, rr_yds REAL, td REAL,
    PRIMARY KEY (player_id, game_id)
);""").replace("""    status_text TEXT
);""", """    status_text TEXT,
    season INTEGER, week INTEGER, kick_date TEXT, espn_id TEXT
);""", 1)
NFL_TABLES = {"game_logs", "players", "nfl_situation", "nfl_defense", "nfl_mates_out"}

# NHL: the NBA's daily tables; game_logs and the NHL context tables are written whole by app/nhl/data.py.
NHL_SCHEMA = SCHEMA.replace("""CREATE TABLE IF NOT EXISTS game_logs (
    player_id INTEGER, game_id TEXT, game_date TEXT,
    team_id INTEGER, team_abbr TEXT, opp_abbr TEXT, home INTEGER,
    min REAL, pts REAL, reb REAL, ast REAL, fg3m REAL, fg3a REAL,
    fga REAL, fta REAL, stl REAL, blk REAL, tov REAL,
    PRIMARY KEY (player_id, game_id)
);""", "").replace("CREATE INDEX IF NOT EXISTS ix_logs_player_date ON game_logs(player_id, game_date);", "")
NHL_TABLES = {"game_logs", "players", "nhl_team_today", "nhl_goalies", "nhl_mates_out", "nhl_hist"}

# Raw nba_api result sets, stored with pandas.to_sql(if_exists="replace").
STAT_TABLES = {
    "synergy",              # all 8 SynergyPlayTypes calls concatenated; cols PLAY_TYPE, TYPE_GROUPING, LEVEL ('P'|'T')
    "team_shot_loc_opp",    # LeagueDashTeamShotLocations Opponent By Zone, flattened "Zone|COL" headers
    "player_shot_loc",      # LeagueDashPlayerShotLocations Base By Zone, flattened
    "team_opp",             # LeagueDashTeamStats Opponent
    "team_adv",             # LeagueDashTeamStats Advanced
    "team_ff",              # LeagueDashTeamStats Four Factors
    "player_adv",           # LeagueDashPlayerStats Advanced PerGame
    "player_base",          # LeagueDashPlayerStats Base PerGame
    "player_per36",         # LeagueDashPlayerStats Base Per36
    "pt_reb",               # LeagueDashPtStats Rebounding Player
    "pt_catchshoot",        # LeagueDashPtStats CatchShoot Player
    "hustle",               # LeagueHustleStatsPlayer PerGame
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def db_path():
    """Each sport keeps its own file: NBA data/cache.db, NFL data/nfl.db, NHL data/nhl.db."""
    return NFL_DB_PATH if sport.is_nfl() else NHL_DB_PATH if sport.is_nhl() else DB_PATH


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    return con


@contextmanager
def db():
    con = connect()
    try:
        yield con
        con.commit()
    finally:
        con.close()


MIGRATIONS = [("props", "is_alt", "INTEGER DEFAULT 0"),
              ("board_leg", "side", "TEXT DEFAULT 'over'"), ("pick_log", "side", "TEXT DEFAULT 'over'")]


def init_db() -> None:
    with db() as con:
        con.executescript(NFL_SCHEMA if sport.is_nfl() else NHL_SCHEMA if sport.is_nhl() else SCHEMA)
        for table, col, decl in MIGRATIONS:
            cols = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
            if cols and col not in cols:          # (a table made later gets the column from its own schema)
                con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")


def replace_rows(table: str, rows: list[dict], where: str | None = None, params: tuple = ()) -> int:
    """Delete (all rows, or rows matching `where`) then insert `rows`."""
    with db() as con:
        con.execute(f"DELETE FROM {table}" + (f" WHERE {where}" if where else ""), params)
        if rows:
            cols = list(rows[0].keys())
            con.executemany(
                f"INSERT OR REPLACE INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                [tuple(r.get(c) for c in cols) for r in rows],
            )
    return len(rows)


def write_df(name: str, df: pd.DataFrame) -> None:
    allowed = NFL_TABLES if sport.is_nfl() else NHL_TABLES if sport.is_nhl() else STAT_TABLES | {"game_logs"}
    assert name in allowed or name.removeprefix("prev_") in allowed, name
    with db() as con:
        df.to_sql(name, con, if_exists="replace", index=False)


def read_df(sql_or_table: str, params: tuple = ()) -> pd.DataFrame:
    sql = sql_or_table if " " in sql_or_table else f"SELECT * FROM {sql_or_table}"
    with db() as con:
        return pd.read_sql_query(sql, con, params=params)


def query(sql: str, params: tuple = ()) -> list[dict]:
    with db() as con:
        return [dict(r) for r in con.execute(sql, params).fetchall()]


def mark_refresh(source: str, ok: bool, message: str = "") -> None:
    ts = now_iso()
    with db() as con:
        prev = con.execute("SELECT last_ok FROM refresh_log WHERE source=?", (source,)).fetchone()
        last_ok = ts if ok else (prev["last_ok"] if prev else None)
        con.execute(
            "INSERT OR REPLACE INTO refresh_log VALUES (?,?,?,?,?)",
            (source, last_ok, ts, "ok" if ok else "failed", message),
        )


def refresh_status() -> dict[str, dict]:
    return {r["source"]: r for r in query("SELECT * FROM refresh_log")}


def last_ok(source: str) -> datetime | None:
    r = query("SELECT last_ok FROM refresh_log WHERE source=?", (source,))
    return datetime.fromisoformat(r[0]["last_ok"]) if r and r[0]["last_ok"] else None
