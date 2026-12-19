"""nflverse -> the NFL tables (data/nfl.db). Free public files on GitHub releases: no key, no account.

    python -m app.nfl.data [--force]

Tables (same names the NBA side uses, so the shared code reads them unchanged):
    games        every regular-season game this season; game_date = the SLATE key, which for the NFL is
                 the week's first game day (e.g. Thu 2026-12-17 for week 15). kick_date = the real day.
    game_logs    one row per player-game, this season and last, with the situation columns the
                 signals use (app/nfl/features.py). `min` = offensive snap share (0-100).
    players      player_id (int of the gsis id), name, team, position, espn_id
    injuries     the current week's official injury report (Out / Doubtful / Questionable)
    nfl_defense  defense ranks before every week (no lookahead), nfl_situation team-game script,
    nfl_mates_out key players who missed each team-game
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pandas as pd

from app import sport, store
from app.config import ROOT

log = logging.getLogger(__name__)
ET = ZoneInfo("America/New_York")
RAW = ROOT / "data" / "raw" / "nfl"
REL = "https://github.com/nflverse/nflverse-data/releases/download"
FILES = {   # local name -> url (per season where {y} appears)
    "stats_week_{y}.csv": REL + "/stats_player/stats_player_week_{y}.csv",
    "snaps_{y}.csv": REL + "/snap_counts/snap_counts_{y}.csv",
    "injuries_{y}.csv": REL + "/injuries/injuries_{y}.csv",
    "pbp_{y}.parquet": REL + "/pbp/play_by_play_{y}.parquet",
    "games.csv": "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv",
    "players.csv": REL + "/players/players.csv",
}
CURRENT_MAX_AGE_H = 12          # this season's files are re-pulled at most this often (unless forced)
PLAYERS_MAX_AGE_H = 24 * 7


def today_et() -> dt.date:
    return dt.datetime.now(ET).date()


def season_for(day: dt.date) -> int:
    """The NFL season a date belongs to (Jan/Feb games are last year's season)."""
    return day.year if day.month >= 3 else day.year - 1


# ---------------------------------------------------------------- downloads
def _download(url: str, dest: Path, client: httpx.Client) -> None:
    tmp = dest.with_suffix(dest.suffix + ".part")
    with client.stream("GET", url) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_bytes(1 << 16):
                f.write(chunk)
    tmp.replace(dest)


def ensure_files(season: int, force: bool = False) -> list[str]:
    """Download what's missing or stale. Past seasons are fetched once; this season's refresh every 12h."""
    RAW.mkdir(parents=True, exist_ok=True)
    pulled = []
    now = time.time()
    with httpx.Client(timeout=120, follow_redirects=True) as c:
        for name, url in FILES.items():
            years = [None] if "{y}" not in name else [season - 2, season - 1, season]
            for y in years:
                fn = name.format(y=y) if y else name
                dest = RAW / fn
                current = y is None or y == season
                max_age = PLAYERS_MAX_AGE_H if fn == "players.csv" else CURRENT_MAX_AGE_H
                fresh = dest.exists() and (not current or now - dest.stat().st_mtime < max_age * 3600)
                if fresh and not (force and current):
                    continue
                try:
                    _download(url.format(y=y) if y else url, dest, c)
                    pulled.append(fn)
                except httpx.HTTPError as e:
                    if not dest.exists():
                        raise
                    log.warning("nflverse %s: %s (keeping the cached copy)", fn, e)
    return pulled


# ---------------------------------------------------------------- slates (weeks)
def week_slates(games: pd.DataFrame) -> pd.DataFrame:
    """(season, week) -> slate key (first game day), last game day."""
    g = games[games["game_type"] == "REG"]
    return (g.groupby(["season", "week"])["gameday"].agg(first="min", last="max").reset_index()
            .sort_values(["season", "week"]))


def current_slate(today: dt.date | None = None) -> dict | None:
    """The week we're in (or the next one): its first game day is the slate key."""
    today = today or today_et()
    rows = store.query("SELECT game_date, MAX(kick_date) AS last, MIN(week) AS week, MIN(season) AS season "
                       "FROM games GROUP BY game_date ORDER BY game_date")
    for r in rows:
        if r["last"] and r["last"] >= today.isoformat():
            return {"date": r["game_date"], "week": r["week"], "season": r["season"], "last": r["last"]}
    return {"date": rows[-1]["game_date"], "week": rows[-1]["week"], "season": rows[-1]["season"],
            "last": rows[-1]["last"]} if rows else None


def slate_key(today: dt.date | None = None) -> str:
    with sport.use("nfl"):
        cur = current_slate(today)
    return cur["date"] if cur else (today or today_et()).isoformat()


# ---------------------------------------------------------------- build + write
LOG_COLS = ["player_id", "gsis", "name", "game_id", "game_date", "season", "week", "team_abbr", "opp_abbr", "home",
            "position", "min", "pass_yds", "pass_td", "rush_yds", "rec_yds", "rec", "rr_yds", "td",
            "pass_att", "carries", "targets", "rz_looks", "tgt_share", "carry_share",
            "tgt_share_pre", "carry_share_pre", "rz_share_pre", "games_before", "snap_up",
            "spread", "total", "implied", "indoor", "rest", "kick_utc"]


def build_tables(season: int) -> dict[str, pd.DataFrame]:
    from app.nfl import features as F
    raw = F.load_raw(RAW, [season - 2, season - 1, season])
    b = F.build(raw)
    L = b["logs"]
    L = L[L["season"] >= season - 1].copy()
    L = L.rename(columns={"team": "team_abbr", "opp": "opp_abbr", "gameday": "game_date"})
    pct_cols = [c for c in L.columns if c.startswith("opp_") and c.endswith("_pct")]
    logs = L[[c for c in LOG_COLS if c in L.columns] + pct_cols].copy()

    sched = raw["sched"]
    sched = sched[(sched["season"] == season) & (sched["game_type"] == "REG")]
    sl = week_slates(sched).set_index("week")["first"]
    tg = F.team_games(sched)
    games = pd.DataFrame({
        "game_id": sched["game_id"], "game_date": sched["week"].map(sl), "tip_utc": [
            F.kick_utc(d, t) for d, t in zip(sched["gameday"], sched["gametime"])],
        "home_id": None, "home_abbr": sched["home_team"], "away_id": None, "away_abbr": sched["away_team"],
        "status_text": ["Final" if pd.notna(h) else "" for h in sched["home_score"]],
        "season": sched["season"], "week": sched["week"], "kick_date": sched["gameday"],
        "espn_id": sched["espn"].astype("Int64").astype(str),
    })
    # players: everyone with a game this season or last, on his latest team
    latest = L.sort_values(["season", "week"]).groupby("player_id").tail(1)
    pl = raw["players"].set_index("gsis_id")
    players = pd.DataFrame({
        "player_id": latest["player_id"].astype(int), "name": latest["name"], "team_id": None,
        "team_abbr": latest["team_abbr"], "position": latest["position"], "gsis": latest["gsis"],
        "espn_id": [str(int(pl.at[g, "espn_id"])) if g in pl.index and pd.notna(pl.at[g, "espn_id"]) else None
                    for g in latest["gsis"]],
        "last_season": latest["season"], "last_week": latest["week"],
    })
    # a released / traded player: trust nflverse's latest_team when it disagrees with his last game
    lt = players["gsis"].map(pl["latest_team"]) if "latest_team" in pl else None
    if lt is not None:
        players["team_abbr"] = [t if isinstance(t, str) and t else a for t, a in zip(lt, players["team_abbr"])]
    dr = b["defense"]
    dr = dr[dr["season"] == season]
    mo = b["mates_out"]
    mo = mo[mo["season"] >= season - 1]
    sit = tg[tg["season"] == season][["game_id", "season", "week", "team", "opp", "home", "spread", "total",
                                       "implied", "indoor", "roof", "rest", "kick_utc"]]
    return {"game_logs": logs, "games": games, "players": players, "nfl_defense": dr,
            "nfl_mates_out": mo, "nfl_situation": sit, "injuries_raw": raw["injuries"]}


def injury_rows(inj: pd.DataFrame, season: int, week: int, slate: str, players: pd.DataFrame) -> list[dict]:
    """The week's official report -> injuries rows (player_id matched through the gsis id)."""
    if inj is None or not len(inj):
        return []
    w = inj[(inj["season"] == season) & (inj["week"] == week) & (inj["game_type"] == "REG")]
    ids = dict(zip(players["gsis"], players["player_id"]))
    out = []
    for r in w.itertuples():
        st = r.report_status if isinstance(r.report_status, str) and r.report_status else None
        if st not in ("Out", "Doubtful", "Questionable"):
            continue
        out.append({"game_date": slate, "game_time": None, "matchup": None, "team_abbr": r.team, "team_name": r.team,
                    "player": r.full_name, "player_id": ids.get(r.gsis_id), "status": st,
                    "reason": r.report_primary_injury if isinstance(r.report_primary_injury, str) else None,
                    "report_url": "nflverse"})
    return out


def refresh_nfl(force: bool = False) -> dict:
    """Pull nflverse (cached: past seasons once, this season every 12h) and rebuild the NFL tables."""
    with sport.use("nfl"):
        store.init_db()
        season = season_for(today_et())
        last = store.last_ok("nfl")
        have = store.query("SELECT COUNT(*) n FROM game_logs")[0]["n"]
        if not force and last and have and dt.datetime.now(dt.timezone.utc) - last < dt.timedelta(hours=CURRENT_MAX_AGE_H):
            return {"ok": True, "message": f"cached (built {last.isoformat(timespec='minutes')})", "skipped": True}
        pulled = ensure_files(season, force=force)
        t = build_tables(season)
        store.write_df("game_logs", t["game_logs"])
        store.write_df("players", t["players"])
        store.replace_rows("games", t["games"].to_dict("records"))
        for name in ("nfl_defense", "nfl_mates_out", "nfl_situation"):
            store.write_df(name, t[name])
        try:
            from app.nfl import gameflags
            gf = gameflags.refresh(RAW, [season - 1, season])
            store.mark_refresh("game_marks", True, f"{gf['weather_new']} new game-weather rows")
        except Exception as exc:  # noqa: BLE001  (marks are extra; never fail the refresh)
            log.warning("game marks: %s", exc)
        cur = current_slate()
        n_inj = 0
        if cur:
            rows = injury_rows(t["injuries_raw"], cur["season"], cur["week"], cur["date"], t["players"])
            store.replace_rows("injuries", rows, "game_date=?", (cur["date"],))
            n_inj = len(rows)
            store.mark_refresh("injuries", True, f"week {cur['week']}: {n_inj} on the report (nflverse)")
        lg = t["game_logs"]
        msg = (f"{len(lg)} player-games ({lg['season'].min()}-{lg['season'].max()}, through week "
               f"{int(lg[lg['season'] == season]['week'].max()) if (lg['season'] == season).any() else 0}); "
               f"{len(t['players'])} players" + (f"; pulled {len(pulled)} files" if pulled else ""))
        store.mark_refresh("nfl", True, msg)
        return {"ok": True, "message": msg}


def refresh_stats_for_grading() -> None:
    """Grading hook (tracker): re-pull this season's box scores and rebuild game_logs."""
    refresh_nfl(force=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    logging.basicConfig(level=logging.INFO)
    print(refresh_nfl(force=a.force))


if __name__ == "__main__":
    main()
