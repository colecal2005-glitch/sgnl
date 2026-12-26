"""NHL tables (data/nhl.db) from free public sources: no key, no account.

    python -m app.nhl.data [--force]

    NHL stats service   per-game player and team stats (app/nhl/download.py), this season and last
    NHL schedule        api-web.nhle.com/v1/schedule: the next week's games and puck-drop times
    ESPN injuries       site.api.espn.com (public JSON): Out / Injured Reserve / Day-To-Day

Tables:
    games          one row per game; game_date = the ET date (slates are nights, like the NBA)
    game_logs      one row per player-game, this season and last, with the pre-game features
                   (app/nhl/features.py); `min` = time on ice, minutes
    players        player_id (NHL id), name, team, position (C / L / R / D / G)
    injuries       ESPN's current list, one copy per upcoming slate date
    nhl_team_today each team's numbers as of now (last 20 games blended with last season) and league ranks
    nhl_goalies    each team's goalies: starts, save % (shrunk), and the expected starter
    nhl_mates_out  every team-game this season and last: which regulars were missing
"""
from __future__ import annotations

import argparse
import datetime as dt
import logging
import re
import sys
import unicodedata
from zoneinfo import ZoneInfo

import httpx
import numpy as np
import pandas as pd

from app import sport, store
from app.nhl import download as D
from app.nhl import features as F

log = logging.getLogger("nhl")
ET = ZoneInfo("America/New_York")
SCHEDULE = "https://api-web.nhle.com/v1/schedule/{d}"
ESPN_INJ = "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/injuries"
MAX_AGE_H = 6
INJ_STATUS = {"out": "Out", "injured reserve": "Out", "injured-reserve": "Out", "long term injured reserve": "Out",
              "suspension": "Out", "day-to-day": "Questionable"}


def today_et() -> dt.date:
    return dt.datetime.now(ET).date()


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z ]", "", s).strip()


# ---------------------------------------------------------------- schedule
def schedule_rows(days: int = 8, client: httpx.Client | None = None) -> list[dict]:
    """Regular-season and playoff games from today through `days` ahead (the NHL returns a week a call)."""
    c = client or httpx.Client(timeout=30)
    rows, seen, d = [], set(), today_et() - dt.timedelta(days=1)
    end = today_et() + dt.timedelta(days=days)
    while d <= end:
        j = c.get(SCHEDULE.format(d=d.isoformat())).json()
        for day in j.get("gameWeek", []):
            for g in day.get("games", []):
                if g.get("gameType") not in (2, 3) or g["id"] in seen:
                    continue
                seen.add(g["id"])
                tip = g.get("startTimeUTC")
                et = dt.datetime.fromisoformat(tip.replace("Z", "+00:00")).astimezone(ET).date() if tip else None
                state = g.get("gameState") or ""
                rows.append({"game_id": str(g["id"]), "game_date": (et or dt.date.fromisoformat(day["date"])).isoformat(),
                             "tip_utc": tip, "home_id": g["homeTeam"].get("id"), "home_abbr": g["homeTeam"]["abbrev"],
                             "away_id": g["awayTeam"].get("id"), "away_abbr": g["awayTeam"]["abbrev"],
                             "status_text": "Final" if state in ("FINAL", "OFF") else ("Live" if state in ("LIVE", "CRIT") else "")})
        d += dt.timedelta(days=7)
    return rows


# ---------------------------------------------------------------- team numbers as of now
def team_today(tg: pd.DataFrame, season: int) -> pd.DataFrame:
    """team -> last-20 averages (blended with last season early on) and ranks among all 32 teams."""
    cols = ["gf", "ga", "sf", "sa", "att_against", "att_for", "pen", "pen_drawn"]
    rows = []
    for team, g in tg.groupby("team"):
        cur = g[g["season"] == season].sort_values("game_date")
        prev = g[g["season"] == season - 1][cols].mean()
        last = cur.tail(F.TEAM_WIN)[cols].mean()
        w = min(len(cur) / F.TEAM_WIN, 1.0)
        v = (last * w + prev * (1 - w)) if len(cur) and prev.notna().all() else (last if len(cur) else prev)
        rows.append({"team": team, **v.to_dict(), "games": len(cur),
                     "last_game": cur["game_date"].max() if len(cur) else None})
    T = pd.DataFrame(rows).set_index("team")
    for c in cols:
        T[c + "_pct"] = T[c].rank(pct=True)
    return T.reset_index()


def goalies_today(L: pd.DataFrame, season: int) -> pd.DataFrame:
    """Each team's goalies this season: starts (season, last 10 team games), save % shrunk to the league
    over this season and last, and who's expected to start (most of the last 10 starts)."""
    G = L[(L["position"] == "G") & (L["started"] == 1)]
    if not len(G):
        return pd.DataFrame(columns=["team", "player_id", "name", "starts", "starts10", "sv", "sv_pct", "expected"])
    lg = G["saves"].sum() / G["shots_against"].sum()
    two = G[G["season"] >= season - 1]
    sv = two.groupby("player_id").agg(saves=("saves", "sum"), sa=("shots_against", "sum"))
    sv["sv"] = (sv["saves"] + F.SV_PRIOR_SHOTS * lg) / (sv["sa"] + F.SV_PRIOR_SHOTS)
    cur = G[G["season"] == season].sort_values("game_date")
    rows = []
    for team, g in cur.groupby("team_abbr"):
        last10 = g.tail(10)
        st = g.groupby("player_id").agg(name=("name", "last"), starts=("game_id", "count"))
        st["starts10"] = last10.groupby("player_id")["game_id"].count().reindex(st.index).fillna(0).astype(int)
        st["last_start"] = g.groupby("player_id")["game_date"].max()
        for pid, r in st.iterrows():
            rows.append({"team": team, "player_id": int(pid), "name": r["name"], "starts": int(r["starts"]),
                         "starts10": int(r["starts10"]), "last_start": r["last_start"],
                         "sv": float(sv.at[pid, "sv"]) if pid in sv.index else float(lg)})
    out = pd.DataFrame(rows)
    out["sv_pct"] = out["sv"].rank(pct=True)
    out["expected"] = 0
    for team, g in out.groupby("team"):
        out.loc[g.sort_values(["starts10", "starts"], ascending=False).index[0], "expected"] = 1
    return out


# ---------------------------------------------------------------- injuries
def injury_rows(dates: list[str], players: pd.DataFrame, team_names: dict[str, str]) -> list[dict]:
    """ESPN's NHL injury list -> injuries rows for each upcoming slate date."""
    from app.names import match_player, norm_name
    try:
        j = httpx.get(ESPN_INJ, timeout=30).json()
    except Exception as exc:  # noqa: BLE001
        log.warning("ESPN injuries: %s", exc)
        return []
    by_team = {t: {norm_name(n): int(p) for n, p in zip(g["name"], g["player_id"])}
               for t, g in players.groupby("team_abbr")}
    out = []
    for team in j.get("injuries", []):
        abbr = team_names.get(_norm(team.get("displayName", "")))
        for i in team.get("injuries", []):
            st = INJ_STATUS.get((i.get("status") or "").strip().lower())
            if not st:
                continue
            name = (i.get("athlete") or {}).get("displayName") or ""
            pid = match_player(name, by_team.get(abbr, {})) if abbr else None
            for d in dates:
                out.append({"game_date": d, "game_time": None, "matchup": None, "team_abbr": abbr,
                            "team_name": team.get("displayName"), "player": name, "player_id": pid, "status": st,
                            "reason": i.get("shortComment") or i.get("status"), "report_url": "ESPN"})
    return out


# ---------------------------------------------------------------- refresh
LOG_COLS = ["player_id", "name", "game_id", "game_date", "season", "team_abbr", "opp_abbr", "home", "position",
            "min", "goals", "ast", "pts", "sog", "blk", "ppp", "hits", "saves", "shots_against", "started",
            "pp_min", "toi10", "toi_up", "pp_share10", "pp1", "b2b", "opp_b2b", "rest",
            "opp_sa_pct", "opp_att_against_pct", "opp_ga_pct", "opp_pen_pct", "opp_sf_pct", "opp_att_for_pct",
            "opp_gf_pct", "sa_pct", "sf_pct", "xgf", "xgf_pct", "opp_goalie", "opp_goalie_id", "opp_sv_pre",
            "opp_sv_pct", "opp_backup", "rink_pre"]


def refresh_nhl(force: bool = False) -> dict:
    """Pull this season's newest games (the current month again), rebuild the NHL tables."""
    with sport.use("nhl"):
        store.init_db()
        last = store.last_ok("nhl")
        have = store.query("SELECT name FROM sqlite_master WHERE type='table' AND name='game_logs'")
        if not force and last and have and dt.datetime.now(dt.timezone.utc) - last < dt.timedelta(hours=MAX_AGE_H):
            return {"ok": True, "message": f"cached (built {last.isoformat(timespec='minutes')})", "skipped": True}
        cur = D.current_season()
        prev = f"{int(cur[:4]) - 1}{cur[:4]}"
        D.download([prev, cur], refresh_current=True)
        season = int(cur[:4])
        b = F.build([prev, cur])
        X = b["logs"]
        if not len(X):
            store.mark_refresh("nhl", False, "no NHL games downloaded yet")
            return {"ok": False, "message": "no NHL games downloaded yet"}
        logs = X[[c for c in LOG_COLS if c in X.columns]].copy()
        latest = X.sort_values("game_date").groupby("player_id").tail(1)
        players = pd.DataFrame({"player_id": latest["player_id"].astype(int), "name": latest["name"],
                                "team_id": None, "team_abbr": latest["team_abbr"], "position": latest["position"],
                                "last_game": latest["game_date"], "season": latest["season"]})
        with httpx.Client(timeout=30) as c:
            sched = schedule_rows(client=c)
        tg = b["team_games"]
        # full team names (for ESPN's injury list): the stats service's team rows, matched on game + home/road
        ts = D.load("team", "summary", [prev, cur])
        names = {}
        if len(ts):
            ts = ts.assign(game_id=ts["gameId"].astype(str), home=(ts["homeRoad"] == "H").astype(int))
            m = tg[["game_id", "home", "team"]].merge(ts[["game_id", "home", "teamFullName"]], on=["game_id", "home"])
            names = {_norm(n): t for n, t in zip(m["teamFullName"], m["team"])}
        store.write_df("game_logs", logs)
        store.write_df("players", players)
        store.replace_rows("games", sched, "game_date>=?", (min(g["game_date"] for g in sched),) if sched else ("9999",))
        store.write_df("nhl_team_today", team_today(tg, season))
        store.write_df("nhl_goalies", goalies_today(X, season))
        mo = b["mates_out"]
        store.write_df("nhl_mates_out", mo[mo["game_id"].isin(set(logs["game_id"]))])
        dates = sorted({g["game_date"] for g in sched if g["game_date"] >= today_et().isoformat()})[:3]
        inj = injury_rows(dates, players, names)
        if dates:
            store.replace_rows("injuries", inj, f"game_date IN ({','.join('?' * len(dates))})", tuple(dates))
        store.mark_refresh("injuries", True, f"ESPN: {len({(r['player'], r['team_abbr']) for r in inj})} on the list")
        n_cur = int((logs["season"] == season).sum())
        msg = (f"{len(logs)} player-games ({n_cur} this season, through {logs['game_date'].max()}); "
               f"{len(players)} players; {len(sched)} games scheduled")
        store.mark_refresh("nhl", True, msg)
        return {"ok": True, "message": msg}


def refresh_stats_for_grading() -> None:
    """Grading hook (tracker): pull the newest box scores and rebuild game_logs."""
    refresh_nhl(force=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    print(refresh_nhl(force=a.force))


if __name__ == "__main__":
    main()
