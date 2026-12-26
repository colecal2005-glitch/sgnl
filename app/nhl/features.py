"""NHL per-game rows + everything known BEFORE each game (no lookahead), from the stats service files
(app/nhl/download.py). Used by the app (this season) and the backtest (scripts/nhl_backtest.py).

Per player-game (skaters and goalies):
    goals, ast, pts, sog, blk, ppp, hits, saves, shots_against, min (time on ice, minutes), pp_min, started

Per team-game, before puck drop, ranked across the league on that date (pct: 1.0 = most):
    sa_pct     shots on goal it allows a game          att_pct   shot attempts it allows a game
    sf_pct     shots on goal it takes a game           pen_pct   minor penalties it takes a game (PP chances)
    ga_pct     goals it allows a game                  xgf       expected goals for (own GF + opp GA) / 2
    b2b        played the day before                   rest      days since its last game
The opposing starter's save % before the game (shrunk to the league), and whether he's the team's usual
starter (backup = started under 40% of the team's games so far this season).

Rolling windows: the team's last 20 games this season, blended with last season early on
(weight = games played / 20). Ranks use each team's numbers as of that date, so a game in November is
compared with what was known in November.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from app.nhl import download as D

MARKETS = ["goals", "ast", "pts", "sog", "blk", "ppp", "saves"]
SKATER_MARKETS = ["goals", "ast", "pts", "sog", "blk", "ppp"]
TEAM_WIN = 20
SV_PRIOR_SHOTS = 1500       # save % is noisy: shrink a goalie's to the league with this many shots
BACKUP_SHARE = 0.40
TOI_UP_MIN = 2.0            # minutes: last 3 games vs the 10 before


def _sec(v) -> float:
    try:
        return float(v) / 60.0
    except (TypeError, ValueError):
        return np.nan


def load_logs(seasons: list[str] | None = None) -> pd.DataFrame:
    """One row per player-game: skaters (3 reports joined) + goalies."""
    s = D.load("skater", "summary", seasons)
    if not len(s):
        return pd.DataFrame()
    t = D.load("skater", "timeonice", seasons)
    r = D.load("skater", "realtime", seasons)
    k = ["playerId", "gameId"]
    s = s.merge(t[k + ["ppTimeOnIce", "shTimeOnIce", "shifts"]].drop_duplicates(k), on=k, how="left")
    s = s.merge(r[k + ["blockedShots", "hits", "totalShotAttempts"]].drop_duplicates(k), on=k, how="left")
    sk = pd.DataFrame({
        "player_id": s["playerId"].astype(int), "name": s["skaterFullName"], "game_id": s["gameId"].astype(str),
        "game_date": s["gameDate"].astype(str).str[:10], "season": s["season"].astype(int),
        "team_abbr": s["teamAbbrev"], "opp_abbr": s["opponentTeamAbbrev"], "home": (s["homeRoad"] == "H").astype(int),
        "position": s["positionCode"], "min": s["timeOnIcePerGame"].map(_sec),
        "goals": s["goals"], "ast": s["assists"], "pts": s["points"], "sog": s["shots"],
        "ppp": s["ppPoints"], "blk": s["blockedShots"], "hits": s["hits"], "att": s["totalShotAttempts"],
        "pp_min": s["ppTimeOnIce"].map(_sec), "sh_min": s["shTimeOnIce"].map(_sec),
        "saves": np.nan, "shots_against": np.nan, "started": np.nan})
    g = D.load("goalie", "summary", seasons)
    gl = pd.DataFrame()
    if len(g):
        gl = pd.DataFrame({
            "player_id": g["playerId"].astype(int), "name": g["goalieFullName"], "game_id": g["gameId"].astype(str),
            "game_date": g["gameDate"].astype(str).str[:10], "season": g["season"].astype(int),
            "team_abbr": g["teamAbbrev"], "opp_abbr": g["opponentTeamAbbrev"], "home": (g["homeRoad"] == "H").astype(int),
            "position": "G", "min": g["timeOnIce"].map(_sec), "goals": 0, "ast": g["assists"], "pts": g["points"],
            "sog": np.nan, "ppp": np.nan, "blk": np.nan, "hits": np.nan, "att": np.nan, "pp_min": np.nan,
            "sh_min": np.nan, "saves": g["saves"], "shots_against": g["shotsAgainst"],
            "started": g["gamesStarted"].fillna(0).astype(int), "goals_against": g["goalsAgainst"]})
    L = pd.concat([sk, gl], ignore_index=True)
    return L.drop_duplicates(["player_id", "game_id"]).sort_values(["game_date", "game_id"]).reset_index(drop=True)


def load_team_games(seasons: list[str] | None = None) -> pd.DataFrame:
    """One row per team-game: goals, shots, attempts and penalties, for and against."""
    s = D.load("team", "summary", seasons)
    if not len(s):
        return pd.DataFrame()
    rt = D.load("team", "realtime", seasons)
    pn = D.load("team", "penalties", seasons)
    k = ["teamId", "gameId"]
    s = s.merge(rt[k + ["totalShotAttempts", "blockedShots", "hits"]].drop_duplicates(k), on=k, how="left")
    s = s.merge(pn[k + ["minors", "benchMinorPenalties", "majors", "totalPenaltiesDrawn"]].drop_duplicates(k),
                on=k, how="left")
    s["gameId"] = s["gameId"].astype(str)
    # the team's own abbreviation is the other row's opponent
    opp_of = s.set_index(["gameId", "teamId"])["opponentTeamAbbrev"]
    other = s[["gameId", "teamId", "opponentTeamAbbrev"]].rename(columns={"teamId": "oid", "opponentTeamAbbrev": "me"})
    s = s.merge(other, on="gameId")
    s = s[s["teamId"] != s["oid"]].copy()
    del opp_of
    tg = pd.DataFrame({
        "game_id": s["gameId"], "game_date": s["gameDate"].astype(str).str[:10], "season": s["season"].astype(int),
        "team": s["me"], "opp": s["opponentTeamAbbrev"], "home": (s["homeRoad"] == "H").astype(int),
        "gf": s["goalsFor"], "ga": s["goalsAgainst"], "sf": s["shotsForPerGame"], "sa": s["shotsAgainstPerGame"],
        "att_for": s["totalShotAttempts"], "pen": s["minors"].fillna(0) + s["benchMinorPenalties"].fillna(0),
        "pen_drawn": s["totalPenaltiesDrawn"]})
    att = tg.set_index(["game_id", "team"])["att_for"]
    tg["att_against"] = [att.get((g, o), np.nan) for g, o in zip(tg["game_id"], tg["opp"])]
    return tg.sort_values(["game_date", "game_id"]).reset_index(drop=True)


# ---------------------------------------------------------------- pre-game team ranks
def _rolling_pre(tg: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    """Each team's per-game average of `cols` over its previous TEAM_WIN games this season, blended with
    last season's average early on (weight = games so far / TEAM_WIN). Values known before each game."""
    out = []
    for team, g in tg.groupby("team", sort=False):
        g = g.sort_values("game_date")
        for season, gs in g.groupby("season"):
            prev = g[g["season"] == season - 1][cols].mean()
            cur = gs[cols].shift(1).rolling(TEAM_WIN, min_periods=1).mean()
            n = gs[cols[0]].shift(1).rolling(TEAM_WIN, min_periods=1).count().fillna(0)
            w = (n / TEAM_WIN).clip(upper=1.0)
            pv = pd.DataFrame([prev.values] * len(gs), index=gs.index, columns=cols)
            blend = cur.mul(w, axis=0) + pv.mul(1 - w, axis=0)
            blend = blend.fillna(cur).fillna(pv)            # no last season: this season alone (and vice versa)
            blend.columns = [c + "_pre" for c in cols]
            blend["n_pre"] = n.values
            blend["game_id"], blend["team"] = gs["game_id"].values, team
            out.append(blend)
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame()


def team_context(tg: pd.DataFrame) -> pd.DataFrame:
    """(game_id, team) -> his team's and its OPPONENT's pre-game numbers and league ranks, plus rest."""
    cols = ["gf", "ga", "sf", "sa", "att_against", "att_for", "pen", "pen_drawn"]
    tg = tg.merge(_rolling_pre(tg, cols), on=["game_id", "team"])
    tg = _rank_against_league(tg, cols)
    tg = tg.sort_values(["team", "game_date"])
    tg["rest"] = pd.to_datetime(tg["game_date"]).groupby(tg["team"]).diff().dt.days
    tg["b2b"] = (tg["rest"] == 1).astype(int)
    me = tg.set_index(["game_id", "team"])
    keep = ["sa_pct", "att_against_pct", "ga_pct", "pen_pct", "sf_pct", "att_for_pct", "gf_pct", "b2b", "rest",
            "gf_pre", "ga_pre", "sa_pre", "sf_pre", "pen_pre", "att_against_pre", "att_for_pre"]
    o = tg.set_index(["game_id", "opp"])[keep].add_prefix("opp_")     # the opponent's, keyed by who faces it
    o.index = o.index.set_names(["game_id", "team"])
    res = me[["opp", "home", "season", "game_date", "rest", "b2b", "gf_pre", "ga_pre", "sa_pre", "sf_pre",
              "sa_pct", "sf_pct", "gf_pct", "ga_pct", "pen_drawn_pct"]].join(o)
    res["xgf"] = (res["gf_pre"] + res["opp_ga_pre"]) / 2          # expected goals for, before the game
    res = res.reset_index()
    res["xgf_pct"] = _date_pct(res, "xgf")
    return res


def _date_pct(df: pd.DataFrame, col: str) -> pd.Series:
    """Rank within each season's whole history up to that date would need a loop; teams playing the same
    night are a fair sample of the league for a derived number like xgf. 1.0 = highest."""
    return df.groupby("game_date")[col].rank(pct=True)


def _rank_against_league(tg: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    """Percentile of each team-game's pre-game number against every team's most recent pre-game number
    as of that date (all 32 teams, not just the ones playing that night)."""
    tg = tg.sort_values("game_date").copy()
    dates = sorted(tg["game_date"].unique())
    latest: dict[str, pd.Series] = {}
    by_date = {d: g for d, g in tg.groupby("game_date")}
    out = {c: pd.Series(np.nan, index=tg.index) for c in cols}
    season_of = {}
    for d in dates:
        g = by_date[d]
        s = int(g["season"].iloc[0])
        if season_of.get("s") != s:
            latest, season_of["s"] = {}, s
        for r in g.itertuples():
            latest[r.team] = pd.Series({c: getattr(r, c + "_pre") for c in cols})
        table = pd.DataFrame(latest).T
        for c in cols:
            col = table[c].astype(float)
            for idx, v in zip(g.index, g[c + "_pre"]):
                out[c][idx] = (col < v).mean() + 0.5 * (col == v).mean() if pd.notna(v) and len(col) else np.nan
    for c in cols:
        tg[c + "_pct"] = out[c]
    return tg


# ---------------------------------------------------------------- goalies
def goalie_context(L: pd.DataFrame) -> pd.DataFrame:
    """(game_id, team) -> that team's starting goalie in the game, his pre-game save % (shrunk) and
    whether he was the team's usual starter so far this season."""
    G = L[(L["position"] == "G") & (L["started"] == 1)].sort_values("game_date").copy()
    if not len(G):
        return pd.DataFrame(columns=["game_id", "team", "goalie_id", "goalie", "sv_pre", "backup"])
    lg = G["saves"].sum() / G["shots_against"].sum()
    rows = []
    for pid, g in G.groupby("player_id", sort=False):
        sv = g["saves"].shift(1).cumsum().fillna(0)
        sa = g["shots_against"].shift(1).cumsum().fillna(0)
        # last season's work counts too (it carries the most information about a goalie)
        rows.append(pd.DataFrame({"game_id": g["game_id"], "player_id": pid, "sv_pre": (sv + SV_PRIOR_SHOTS * lg) /
                                  (sa + SV_PRIOR_SHOTS)}))
    sv = pd.concat(rows)
    G = G.merge(sv, on=["game_id", "player_id"])
    # starter share: his starts / team games so far this season
    G = G.sort_values("game_date")
    G["team_gp"] = G.groupby(["team_abbr", "season"]).cumcount()
    G["my_starts"] = G.groupby(["team_abbr", "season", "player_id"]).cumcount()
    G["backup"] = ((G["team_gp"] >= 8) & (G["my_starts"] / G["team_gp"].clip(lower=1) < BACKUP_SHARE)).astype(int)
    G["sv_pct"] = G.groupby("season")["sv_pre"].rank(pct=True)
    return G.rename(columns={"team_abbr": "team", "player_id": "goalie_id", "name": "goalie"})[
        ["game_id", "team", "goalie_id", "goalie", "sv_pre", "sv_pct", "backup"]]


# ---------------------------------------------------------------- player roles
def roles(L: pd.DataFrame) -> pd.DataFrame:
    """Per skater-game, before it: TOI over his last 10, last 3 vs the 10 before (rising), share of the
    team's power-play time (PP1 = 50%+), and games played this season."""
    S = L[L["position"] != "G"].sort_values("game_date").copy()
    team_pp = S.groupby(["game_id", "team_abbr"])["pp_min"].transform("max")      # ~ the team's PP time
    S["pp_share"] = (S["pp_min"] / team_pp.where(team_pp > 0)).fillna(0)
    g = S.groupby("player_id", sort=False)
    S["toi10"] = g["min"].transform(lambda x: x.shift(1).rolling(10, min_periods=3).mean())
    S["toi3"] = g["min"].transform(lambda x: x.shift(1).rolling(3, min_periods=3).mean())
    S["toi_prev10"] = g["min"].transform(lambda x: x.shift(4).rolling(10, min_periods=5).mean())
    S["toi_up"] = ((S["toi3"] - S["toi_prev10"]) >= TOI_UP_MIN).astype(int)
    S["pp_share10"] = g["pp_share"].transform(lambda x: x.shift(1).rolling(10, min_periods=3).mean())
    S["pp1"] = (S["pp_share10"] >= 0.5).astype(int)
    return S[["player_id", "game_id", "toi10", "toi_up", "pp_share10", "pp1"]]


def key_mates(L: pd.DataFrame) -> pd.DataFrame:
    """Per team-game: which regulars were missing. Regular = in the team's top 6 forwards or top 4 D by
    ice time over its last 10 games, or on its first power-play unit, with 5+ games for the team this
    season. -> rows (game_id, team, player_id, role: F / D / PP)."""
    S = L[L["position"] != "G"].copy()
    S["grp"] = np.where(S["position"] == "D", "D", "F")
    out = []
    for (team, season), g in S.groupby(["team_abbr", "season"]):
        games = g.drop_duplicates("game_id").sort_values("game_date")[["game_id", "game_date"]]
        played = g.groupby("player_id")["game_id"].apply(set)
        ids = list(games["game_id"])
        mins = g.pivot_table(index="game_id", columns="player_id", values="min", aggfunc="first").reindex(ids)
        pps = g.pivot_table(index="game_id", columns="player_id", values="pp_min", aggfunc="first").reindex(ids)
        grp = g.drop_duplicates("player_id").set_index("player_id")["grp"]
        for i, gid in enumerate(ids):
            if i < 5:
                continue
            win = ids[max(0, i - 10):i]
            m = mins.loc[win].fillna(0).mean()
            gp = mins.loc[ids[:i]].notna().sum()
            p = pps.loc[win].fillna(0).mean()
            regs = {}
            for gname, top in (("F", 6), ("D", 4)):
                cand = m[grp.reindex(m.index) == gname]
                cand = cand[gp.reindex(cand.index) >= 5].sort_values(ascending=False).head(top)
                regs.update({int(pid): gname for pid in cand.index})
            pp = p[gp.reindex(p.index) >= 5].sort_values(ascending=False).head(5)
            for pid in pp.index[pp.values > 0.5]:
                regs.setdefault(int(pid), "PP")
            for pid, role in regs.items():
                if gid not in played.get(pid, set()):
                    out.append({"game_id": gid, "team": team, "player_id": pid, "role": role,
                                "toi": round(float(m.get(pid, 0)), 1), "pp_toi": round(float(p.get(pid, 0)), 1)})
    return pd.DataFrame(out, columns=["game_id", "team", "player_id", "role", "toi", "pp_toi"])


# ---------------------------------------------------------------- rinks
def rink_sog(tg: pd.DataFrame) -> pd.DataFrame:
    """Home rink's shot recording, before each game: shots on goal (both teams) in the arena's previous
    40 home games over what those same teams recorded on the road. > 1 = a rink that counts generously."""
    tg = tg.sort_values("game_date").copy()
    road = tg[tg["home"] == 0]
    road_sf = road.groupby("team")["sf"].transform(lambda x: x.shift(1).rolling(40, min_periods=10).mean())
    tg.loc[road.index, "road_sf_pre"] = road_sf
    tg["road_sf_pre"] = tg.groupby("team")["road_sf_pre"].ffill()
    home = tg[tg["home"] == 1].copy()
    opp_road = tg[["game_id", "team", "road_sf_pre"]].rename(columns={"team": "opp", "road_sf_pre": "opp_road"})
    home = home.merge(opp_road, on=["game_id", "opp"], how="left")
    home["ratio"] = (home["sf"] + home["sa"]) / (home["road_sf_pre"] + home["opp_road"])
    home["rink_pre"] = home.groupby("team")["ratio"].transform(lambda x: x.shift(1).rolling(40, min_periods=10).mean())
    return home[["game_id", "rink_pre"]]


def build(seasons: list[str] | None = None) -> dict[str, pd.DataFrame]:
    """Every table the app and the backtest need, for the seasons on disk."""
    L = load_logs(seasons)
    tg = load_team_games(seasons)
    if not len(L) or not len(tg):
        return {"logs": L, "team_games": tg}
    tc = team_context(tg)
    gc = goalie_context(L)
    ro = roles(L)
    km = key_mates(L)
    rk = rink_sog(tg)
    X = L.merge(tc.drop(columns=["opp", "home", "season", "game_date"]).rename(columns={"team": "team_abbr"}),
                on=["game_id", "team_abbr"], how="left")
    og = gc.rename(columns={"team": "opp_abbr", "goalie_id": "opp_goalie_id", "goalie": "opp_goalie",
                            "sv_pre": "opp_sv_pre", "sv_pct": "opp_sv_pct", "backup": "opp_backup"})
    X = X.merge(og, on=["game_id", "opp_abbr"], how="left")
    X = X.merge(ro, on=["player_id", "game_id"], how="left")
    X = X.merge(rk, on="game_id", how="left")
    return {"logs": X, "team_games": tg, "team_context": tc, "goalies": gc, "mates_out": km}
