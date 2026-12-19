"""nflverse files -> one row per player-game with everything the NFL signals need.

Pure pandas, no database: the live app (app/nfl/data.py) and the backtest (scripts/nfl_backtest.py)
both call build(), so a signal means the same thing in both places.

Every situation flag is known BEFORE the game: defense ranks use only earlier games (season to date,
shrunk toward last season early on), roles use earlier games, and the game script comes from the
closing spread and total. The player's own stat line in that game is never used to label it.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ET = ZoneInfo("America/New_York")
SKILL = {"QB", "RB", "WR", "TE", "FB"}
POS_GROUP = {"FB": "RB", "HB": "RB"}
MARKETS = ["pass_yds", "pass_td", "rush_yds", "rec_yds", "rec", "rr_yds", "td"]
DEF_PRIOR_GAMES = 4          # early-season defense ranks: last season counts like this many games
KEY_TGT_SHARE = 0.18         # a teammate is a key target if he gets >= 18% of the team's targets...
KEY_CARRY_SHARE = 0.40       # ...or a key runner at >= 40% of the carries (season to date, >= 2 games)
KEY_MIN_GAMES = 2
SNAP_UP_PTS = 12             # snap share trend: last 2 games >= 12 points above the 6 before
RZ_YARDS = 20


def pid_int(gsis: str) -> int:
    """'00-0034796' -> 34796 (the app's player ids are integers)."""
    return int(str(gsis).replace("-", ""))


def _num(df: pd.DataFrame, col: str) -> pd.Series:
    return pd.to_numeric(df[col], errors="coerce").fillna(0.0) if col in df else pd.Series(0.0, index=df.index)


# ---------------------------------------------------------------- loading
def load_raw(raw: Path, seasons: list[int]) -> dict[str, pd.DataFrame]:
    """Read the nflverse files that data.py / the backtest downloaded into `raw`."""
    def cat(fmt, **kw):
        parts = [pd.read_csv(raw / fmt.format(y), low_memory=False, **kw) for y in seasons if (raw / fmt.format(y)).exists()]
        return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    out = {
        "stats": cat("stats_week_{}.csv"),
        "snaps": cat("snaps_{}.csv"),
        "injuries": cat("injuries_{}.csv"),
        "sched": pd.read_csv(raw / "games.csv", low_memory=False),
        "players": pd.read_csv(raw / "players.csv", low_memory=False,
                               usecols=["gsis_id", "display_name", "position", "pfr_id", "espn_id", "latest_team",
                                        "status"]),
    }
    pbp = []
    for y in seasons:
        f = raw / f"pbp_{y}.parquet"
        if f.exists():
            pbp.append(pd.read_parquet(f, columns=["game_id", "posteam", "defteam", "yardline_100", "play_type",
                                                   "rusher_player_id", "receiver_player_id", "season_type"]))
    out["pbp"] = pd.concat(pbp, ignore_index=True) if pbp else pd.DataFrame()
    out["sched"] = out["sched"][out["sched"]["season"].isin(seasons)]
    return out


# ---------------------------------------------------------------- schedule
def kick_utc(gameday: str, gametime) -> str | None:
    try:
        hh, mm = str(gametime).split(":")[:2]
        d = datetime.fromisoformat(f"{gameday}T{int(hh):02d}:{int(mm):02d}:00").replace(tzinfo=ET)
        return d.astimezone(ZoneInfo("UTC")).isoformat(timespec="seconds").replace("+00:00", "Z")
    except (ValueError, TypeError):
        return None


def team_games(sched: pd.DataFrame) -> pd.DataFrame:
    """One row per team per game: who, when, the game script (spread/total), roof, weather, rest."""
    s = sched[sched["game_type"] == "REG"].copy()
    rows = []
    for side, other in (("home", "away"), ("away", "home")):
        t = pd.DataFrame({
            "game_id": s["game_id"], "season": s["season"], "week": s["week"], "gameday": s["gameday"],
            "gametime": s["gametime"], "weekday": s["weekday"], "team": s[f"{side}_team"], "opp": s[f"{other}_team"],
            "home": int(side == "home"),
            # spread_line = expected home margin; flip it for the away team. + means favored.
            "spread": s["spread_line"] * (1 if side == "home" else -1),
            "total": s["total_line"], "roof": s["roof"], "temp": s["temp"], "wind": s["wind"],
            "rest": s[f"{side}_rest"], "div_game": s["div_game"], "espn": s["espn"],
            "pts_for": s[f"{side}_score"], "pts_against": s[f"{other}_score"],
        })
        rows.append(t)
    tg = pd.concat(rows, ignore_index=True)
    tg["implied"] = (tg["total"] + tg["spread"]) / 2
    tg["kick_utc"] = [kick_utc(d, t) for d, t in zip(tg["gameday"], tg["gametime"])]
    tg["indoor"] = tg["roof"].isin(["dome", "closed"]).astype(int)
    return tg


# ---------------------------------------------------------------- player games
def player_games(stats: pd.DataFrame, snaps: pd.DataFrame, players: pd.DataFrame) -> pd.DataFrame:
    """Every skill-player game: the stat rows plus games he played snaps in but had no stats (0s).
    Without those 0-stat games his hit rates would be too high."""
    st = stats[(stats["season_type"] == "REG") & stats["position"].isin(SKILL)].copy()
    out = pd.DataFrame({
        "gsis": st["player_id"], "name": st["player_display_name"], "position": st["position"].replace(POS_GROUP),
        "season": st["season"], "week": st["week"], "game_id": st["game_id"], "team": st["team"], "opp": st["opponent_team"],
        "pass_att": _num(st, "attempts"), "pass_yds": _num(st, "passing_yards"), "pass_td": _num(st, "passing_tds"),
        "sacks": _num(st, "sacks_suffered"),
        "carries": _num(st, "carries"), "rush_yds": _num(st, "rushing_yards"), "rush_td": _num(st, "rushing_tds"),
        "rec": _num(st, "receptions"), "targets": _num(st, "targets"), "rec_yds": _num(st, "receiving_yards"),
        "rec_td": _num(st, "receiving_tds"), "st_td": _num(st, "special_teams_tds"),
        "air_yds": _num(st, "receiving_air_yards"),
    })
    if len(snaps):
        sn = snaps[(snaps["game_type"] == "REG")].merge(players[["pfr_id", "gsis_id"]].dropna(), left_on="pfr_player_id",
                                                         right_on="pfr_id", how="inner")
        sn = sn[["gsis_id", "game_id", "offense_snaps", "offense_pct", "position", "player", "team", "opponent",
                 "season", "week"]]
        out = out.merge(sn[["gsis_id", "game_id", "offense_snaps", "offense_pct"]], left_on=["gsis", "game_id"],
                        right_on=["gsis_id", "game_id"], how="left").drop(columns="gsis_id")
        # snap rows with no stat row: he played and recorded nothing -> a real 0 game
        have = set(zip(out["gsis"], out["game_id"]))
        extra = sn[sn["position"].isin(SKILL) & (sn["offense_snaps"] > 0)
                   & np.array([(g, i) not in have for g, i in zip(sn["gsis_id"], sn["game_id"])], dtype=bool)]
        if len(extra):
            z = pd.DataFrame({"gsis": extra["gsis_id"], "name": extra["player"],
                              "position": extra["position"].replace(POS_GROUP), "season": extra["season"],
                              "week": extra["week"], "game_id": extra["game_id"], "team": extra["team"],
                              "opp": extra["opponent"], "offense_snaps": extra["offense_snaps"],
                              "offense_pct": extra["offense_pct"]})
            out = pd.concat([out, z], ignore_index=True)
        # a stat row with 0 offensive snaps (special teams only) isn't an offensive game
        out = out[~((out["offense_snaps"].fillna(1) == 0) & (out["targets"].fillna(0) + out["carries"].fillna(0)
                                                              + out["pass_att"].fillna(0) == 0))]
    else:
        out["offense_snaps"] = np.nan
        out["offense_pct"] = np.nan
    stat_cols = ["pass_att", "pass_yds", "pass_td", "sacks", "carries", "rush_yds", "rush_td", "rec", "targets",
                 "rec_yds", "rec_td", "st_td", "air_yds"]
    out[stat_cols] = out[stat_cols].fillna(0.0)
    out["rr_yds"] = out["rush_yds"] + out["rec_yds"]
    out["td"] = out["rush_td"] + out["rec_td"] + out["st_td"]
    out["player_id"] = out["gsis"].map(pid_int)
    out["min"] = (out["offense_pct"] * 100).round(1)          # the app's "minutes" column = offensive snap share
    return out


def add_shares(pg: pd.DataFrame) -> pd.DataFrame:
    """Team totals and each player's share of them in that game."""
    tot = pg.groupby(["game_id", "team"])[["targets", "carries", "pass_att", "sacks"]].sum()
    tot.columns = ["team_targets", "team_carries", "team_pass_att", "team_sacks"]
    pg = pg.merge(tot, left_on=["game_id", "team"], right_index=True, how="left")
    pg["tgt_share"] = pg["targets"] / pg["team_targets"].replace(0, np.nan)
    pg["carry_share"] = pg["carries"] / pg["team_carries"].replace(0, np.nan)
    pg["team_plays"] = pg["team_pass_att"] + pg["team_carries"] + pg["team_sacks"]
    return pg


def redzone(pbp: pd.DataFrame) -> pd.DataFrame:
    """Per player-game red-zone looks (targets + carries inside the 20), and per team-game red-zone plays."""
    if pbp is None or not len(pbp):
        return pd.DataFrame(columns=["game_id", "gsis", "rz_looks"])
    p = pbp[(pbp["season_type"] == "REG") & (pbp["yardline_100"] <= RZ_YARDS) & pbp["play_type"].isin(["pass", "run"])]
    who = pd.concat([p[["game_id", "receiver_player_id"]].rename(columns={"receiver_player_id": "gsis"}),
                     p[["game_id", "rusher_player_id"]].rename(columns={"rusher_player_id": "gsis"})]).dropna()
    return who.groupby(["game_id", "gsis"]).size().rename("rz_looks").reset_index()


def redzone_team(pbp: pd.DataFrame) -> pd.DataFrame:
    if pbp is None or not len(pbp):
        return pd.DataFrame(columns=["game_id", "team", "rz_plays", "rz_plays_allowed"])
    p = pbp[(pbp["season_type"] == "REG") & (pbp["yardline_100"] <= RZ_YARDS) & pbp["play_type"].isin(["pass", "run"])]
    off = p.groupby(["game_id", "posteam"]).size().rename("rz_plays").reset_index().rename(columns={"posteam": "team"})
    dfn = p.groupby(["game_id", "defteam"]).size().rename("rz_plays_allowed").reset_index().rename(columns={"defteam": "team"})
    return off.merge(dfn, on=["game_id", "team"], how="outer")


# ---------------------------------------------------------------- defense ranks (no lookahead)
FACETS = {   # facet -> (position, stat). The stat a defense allows to that position, per game.
    "QB_pass_yds": ("QB", "pass_yds"), "QB_pass_td": ("QB", "pass_td"), "QB_rush_yds": ("QB", "rush_yds"),
    "RB_rush_yds": ("RB", "rush_yds"), "RB_rec_yds": ("RB", "rec_yds"), "RB_rec": ("RB", "rec"),
    "RB_rr_yds": ("RB", "rr_yds"), "RB_td": ("RB", "td"),
    "WR_rec_yds": ("WR", "rec_yds"), "WR_rec": ("WR", "rec"), "WR_td": ("WR", "td"),
    "TE_rec_yds": ("TE", "rec_yds"), "TE_rec": ("TE", "rec"), "TE_td": ("TE", "td"),
}


def allowed_by_game(pg: pd.DataFrame, tg: pd.DataFrame, rzt: pd.DataFrame | None = None) -> pd.DataFrame:
    """Per defense per game: what it allowed to each position (FACETS), plays faced, red-zone plays faced."""
    games = tg[["game_id", "season", "week", "team", "opp"]].rename(columns={"team": "defense", "opp": "offense"})
    played = set(pg["game_id"])
    games = games[games["game_id"].isin(played)]
    agg = pg.groupby(["game_id", "team", "position"])[["pass_yds", "pass_td", "rush_yds", "rec_yds", "rec", "rr_yds", "td"]].sum()
    out = games.copy()
    for f, (pos, stat) in FACETS.items():
        s = agg[stat].xs(pos, level="position") if pos in agg.index.get_level_values("position") else pd.Series(dtype=float)
        out[f] = [float(s.get((g, o), 0.0)) for g, o in zip(out["game_id"], out["offense"])]
    plays = pg.groupby(["game_id", "team"])["team_plays"].first()
    out["plays"] = [float(plays.get((g, o), np.nan)) for g, o in zip(out["game_id"], out["offense"])]
    if rzt is not None and len(rzt):
        rz = rzt.set_index(["game_id", "team"])["rz_plays_allowed"]
        out["rz_allowed"] = [float(rz.get((g, d), 0.0)) for g, d in zip(out["game_id"], out["defense"])]
    else:
        out["rz_allowed"] = np.nan
    return out


def defense_ranks(allowed: pd.DataFrame, k: float = DEF_PRIOR_GAMES) -> pd.DataFrame:
    """(season, week, team) -> pre-game value and percentile (1.0 = gives up the most) for every facet.

    Value before week w = (this season's games before w + k x last season's per-game average) / (n + k).
    Rows exist for every week 1..23 for every team, so a bye week still has a value."""
    facets = [*FACETS, "plays", "rz_allowed"]
    res = []
    seasons = sorted(allowed["season"].unique())
    full = allowed.groupby(["season", "defense"])[facets].mean()
    league = allowed.groupby("season")[facets].mean()
    teams = sorted(set(allowed["defense"]))
    for season in seasons:
        a = allowed[allowed["season"] == season]
        prev = season - 1
        for team in teams:
            g = a[a["defense"] == team].set_index("week")[facets].sort_index()
            if (prev, team) in full.index:
                prior = full.loc[(prev, team)]
            elif prev in league.index:
                prior = league.loc[prev]
            else:
                prior = league.loc[season]
            weeks = pd.Index(range(1, 24), name="week")
            sums = g.reindex(weeks).fillna(0).cumsum().shift(1).fillna(0)
            cnt = g[facets[0]].reindex(weeks).notna().astype(int).cumsum().shift(1).fillna(0)
            val = sums.add(k * prior.fillna(0), axis=1).div(cnt + k, axis=0)
            val["season"], val["team"], val["n_games"] = season, team, cnt.values
            res.append(val.reset_index())
    out = pd.concat(res, ignore_index=True)
    for f in facets:
        out[f + "_pct"] = out.groupby(["season", "week"])[f].rank(pct=True, method="average")
    return out


# ---------------------------------------------------------------- roles, teammates, trends
def prior_roles(pg: pd.DataFrame) -> pd.DataFrame:
    """Per player-game, his season-to-date role BEFORE the game: target share, carry share, red-zone share."""
    pg = pg.sort_values(["gsis", "season", "week"]).copy()
    grp = pg.groupby(["gsis", "season", "team"], sort=False)
    for col in ("targets", "team_targets", "carries", "team_carries", "rz_looks", "team_rz"):
        pg["_c_" + col] = grp[col].transform(lambda s: s.cumsum().shift(1).fillna(0))
    pg["games_before"] = grp.cumcount()
    pg["tgt_share_pre"] = pg["_c_targets"] / pg["_c_team_targets"].replace(0, np.nan)
    pg["carry_share_pre"] = pg["_c_carries"] / pg["_c_team_carries"].replace(0, np.nan)
    pg["rz_share_pre"] = pg["_c_rz_looks"] / pg["_c_team_rz"].replace(0, np.nan)
    pg = pg.drop(columns=[c for c in pg.columns if c.startswith("_c_")])
    # snap trend: last 2 games vs the 6 before them (any season)
    g2 = pg.groupby("gsis", sort=False)["min"]
    last2 = g2.transform(lambda s: s.shift(1).rolling(2, min_periods=2).mean())
    prev6 = g2.transform(lambda s: s.shift(3).rolling(6, min_periods=3).mean())
    pg["snap_l2"], pg["snap_prev6"] = last2, prev6
    pg["snap_up"] = ((last2 - prev6) >= SNAP_UP_PTS).astype(int)
    return pg


def key_teammates_out(pg: pd.DataFrame, tg: pd.DataFrame) -> pd.DataFrame:
    """For every team-game: which key players (as of before that game) didn't play it.
    Returns rows (game_id, team, gsis_out, role) with role 'target' or 'carry'."""
    pg = pg.sort_values(["season", "week"])
    key = pg[(pg["games_before"] >= KEY_MIN_GAMES)
             & ((pg["tgt_share_pre"] >= KEY_TGT_SHARE) | (pg["carry_share_pre"] >= KEY_CARRY_SHARE))]
    # roles known at each player's last game; carry them forward to the team's next games
    rows = []
    tgs = tg[tg["game_id"].isin(set(pg["game_id"]))].sort_values(["season", "week"])
    played = pg.groupby(["game_id", "team"])["gsis"].apply(set).to_dict()
    played_any = pg.groupby(["season", "week"])["gsis"].apply(set).to_dict()      # traded: playing elsewhere
    last_role: dict = {}
    for (season, team), games in tgs.groupby(["season", "team"], sort=False):
        roles: dict[str, str] = {}
        absent: dict[str, int] = {}
        kk = key[(key["season"] == season) & (key["team"] == team)]
        by_game = {g: d for g, d in kk.groupby("game_id")}
        all_rows = pg[(pg["season"] == season) & (pg["team"] == team)]
        rows_by_game = {g: d for g, d in all_rows.groupby("game_id")}
        for r in games.itertuples():
            here = played.get((r.game_id, team), set())
            if not here:
                continue                       # game not played yet
            for gsis, role in list(roles.items()):
                if gsis in here:
                    absent[gsis] = 0
                    continue
                if gsis in played_any.get((season, r.week), set()):
                    roles.pop(gsis, None)      # played for someone else: traded
                    continue
                absent[gsis] = absent.get(gsis, 0) + 1
                rows.append({"game_id": r.game_id, "team": team, "gsis_out": gsis, "role": role,
                             "season": season, "week": r.week})
            # update roles from this game's pre-game shares of those who played
            d = rows_by_game.get(r.game_id)
            if d is not None:
                for p in d.itertuples():
                    tr = p.tgt_share_pre if p.games_before >= KEY_MIN_GAMES else np.nan
                    cr = p.carry_share_pre if p.games_before >= KEY_MIN_GAMES else np.nan
                    if tr >= KEY_TGT_SHARE:
                        roles[p.gsis] = "target"
                    elif cr >= KEY_CARRY_SHARE:
                        roles[p.gsis] = "carry"
                    elif p.gsis in roles and p.games_before >= KEY_MIN_GAMES:
                        roles.pop(p.gsis, None)
        last_role[(season, team)] = dict(roles)
    out = pd.DataFrame(rows, columns=["game_id", "team", "gsis_out", "role", "season", "week"])
    out.attrs["roles_now"] = last_role
    return out


# ---------------------------------------------------------------- everything
def build(raw: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """-> {'logs': player-game rows with situation + no-lookahead opponent ranks, 'teams': team-games,
    'defense': (season, week, team) ranks, 'mates_out': key teammates missing per team-game}."""
    tg = team_games(raw["sched"])
    pg = add_shares(player_games(raw["stats"], raw["snaps"], raw["players"]))
    rz = redzone(raw.get("pbp"))
    rzt = redzone_team(raw.get("pbp"))
    pg = pg.merge(rz, on=["game_id", "gsis"], how="left")
    pg["rz_looks"] = pg["rz_looks"].fillna(0)
    pg = pg.merge(rzt[["game_id", "team", "rz_plays"]].rename(columns={"rz_plays": "team_rz"}), on=["game_id", "team"],
                  how="left")
    pg["team_rz"] = pg["team_rz"].fillna(0)
    pg = prior_roles(pg)
    ctx_cols = ["game_id", "team", "gameday", "gametime", "home", "spread", "total", "implied", "roof", "indoor",
                "temp", "wind", "rest", "div_game", "kick_utc", "espn"]
    pg = pg.merge(tg[ctx_cols], on=["game_id", "team"], how="left")
    allowed = allowed_by_game(pg, tg, rzt)
    dr = defense_ranks(allowed)
    pcts = [c for c in dr.columns if c.endswith("_pct")]
    pg = pg.merge(dr[["season", "week", "team", *pcts]].rename(columns={"team": "opp", **{c: "opp_" + c for c in pcts}}),
                  on=["season", "week", "opp"], how="left")
    mo = key_teammates_out(pg, tg)
    return {"logs": pg, "teams": tg, "defense": dr, "mates_out": mo}


# ---------------------------------------------------------------- per-game situation flags
def facet_for(position: str, market: str) -> str | None:
    """Which defense facet matters for this player and bet type."""
    pos = POS_GROUP.get(position, position)
    if market in ("pass_yds", "pass_td"):
        return "QB_" + market if pos == "QB" else None
    if market == "td":
        return f"{pos}_td" if pos in ("RB", "WR", "TE") else None
    if market == "rr_yds":
        return "RB_rr_yds" if pos == "RB" else None
    f = f"{pos}_{market}"
    return f if f in FACETS else None


def mates_out_by_game(mo: pd.DataFrame) -> dict[tuple, list[tuple[str, str]]]:
    """(game_id, team) -> [(gsis_out, role)]."""
    out: dict = {}
    for r in mo.itertuples():
        out.setdefault((r.game_id, r.team), []).append((r.gsis_out, r.role))
    return out
