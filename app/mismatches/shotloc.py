"""Shot-location mismatches: #3 rim attacker and #4 volume shooter (brief section 5).

Data notes (verified against the cache):
- Every player/team table used here is pulled PerGame (see app/data/nba.py), so values are already
  per game; no division by GP is needed.
- `player_shot_loc` / `team_shot_loc_opp` have flattened 'Zone|COL' headers, e.g.
  'Restricted Area|FGA' and 'Restricted Area|OPP_FGA'. ID columns (PLAYER_ID, TEAM_ID, ...) are not
  prefixed. TEAM_ID survives flattening, so ctx.table() adds TEAM_ABBREVIATION.
- `team_adv.POSS` is a season TOTAL (e.g. 2549 over 25 GP) even though the endpoint is PerGame, so
  possessions per game = POSS / GP (~99, close to PACE).
"""
from __future__ import annotations

import pandas as pd

from app.mismatches.base import (
    Context, ScoreResult, Scorer, geo_score, ordinal, pct_label, percentile, qualifies, rank_desc,
    team_pct_dict,
)

# Rotation pool for player-side percentiles: >= 15 minutes per game AND >= 5 games played.
ROTATION_MIN_MPG = 15.0
ROTATION_MIN_GP = 5
# Catch-and-shoot threes count 1.5x: those are the looks a defense concedes by scheme.
CS_WEIGHT = 1.5

RA_FGA = "Restricted Area|FGA"
RA_OPP_FGA = "Restricted Area|OPP_FGA"


# ---------------------------------------------------------------- pure helpers
def rotation_mask(base: pd.DataFrame) -> pd.Series:
    return (base["MIN"] >= ROTATION_MIN_MPG) & (base["GP"] >= ROTATION_MIN_GP)


def pool_percentile(df: pd.DataFrame, value_col: str) -> pd.DataFrame:
    """Add pct / rank / of columns. Percentiles are computed among rotation players only; a
    non-rotation player is placed against that same pool (share of pool he matches or beats,
    ties counted half) so his evidence still reads sensibly. NaN values stay NaN."""
    df = df.copy()
    pool = df.loc[df["rotation"] & df[value_col].notna(), value_col]
    n = len(pool)
    df["pct"] = float("nan")
    df["rank"] = pd.NA
    df.loc[pool.index, "pct"] = percentile(pool)
    if n:
        srt = pool.sort_values().to_numpy()
        other = df.index[~df["rotation"] & df[value_col].notna()]
        for i in other:
            v = df.at[i, value_col]
            below = (srt < v).sum()
            equal = (srt == v).sum()
            df.at[i, "pct"] = (below + 0.5 * equal) / n if n else float("nan")
        df.loc[pool.index, "rank"] = pool.rank(ascending=False, method="min").astype(int)
    df["of"] = n
    return df


def rim_player_table(shot_loc: pd.DataFrame, base: pd.DataFrame) -> pd.DataFrame:
    """PLAYER_ID, ra_fga, fta, rim_vol (= RA FGA/g + FTA/g), MIN, GP, rotation, pct, rank, of."""
    b = base[["PLAYER_ID", "MIN", "GP", "FTA"]].rename(columns={"FTA": "fta"})
    s = shot_loc[["PLAYER_ID", RA_FGA]].rename(columns={RA_FGA: "ra_fga"})
    df = b.merge(s, on="PLAYER_ID", how="inner")
    df["rim_vol"] = df["ra_fga"] + df["fta"]
    df["rotation"] = rotation_mask(df)
    return pool_percentile(df, "rim_vol")


def three_player_table(base: pd.DataFrame, catchshoot: pd.DataFrame, cs_weight: float = CS_WEIGHT) -> pd.DataFrame:
    """PLAYER_ID, fg3a, cs_fg3a, weighted (= (FG3A - CS) + w*CS), MIN, GP, rotation, pct, rank, of.
    A player missing from the catch-and-shoot table is treated as 0 C&S 3PA."""
    b = base[["PLAYER_ID", "MIN", "GP", "FG3A"]].rename(columns={"FG3A": "fg3a"})
    cs = catchshoot[["PLAYER_ID", "CATCH_SHOOT_FG3A"]].rename(columns={"CATCH_SHOOT_FG3A": "cs_fg3a"})
    df = b.merge(cs, on="PLAYER_ID", how="left")
    df["cs_fg3a"] = df["cs_fg3a"].fillna(0.0).clip(upper=df["fg3a"])
    df["weighted"] = (df["fg3a"] - df["cs_fg3a"]) + cs_weight * df["cs_fg3a"]
    df["rotation"] = rotation_mask(df)
    return pool_percentile(df, "weighted")


def rim_defense_table(shot_opp: pd.DataFrame, adv: pd.DataFrame, ff: pd.DataFrame) -> pd.DataFrame:
    """Per team: ra_per100 (opp RA FGA per 100 poss), opp_fta_rate, their percentiles + ranks, and
    pct = mean of the two percentiles (higher = friendlier to rim attackers)."""
    s = shot_opp[["TEAM_ID", "TEAM_ABBREVIATION", RA_OPP_FGA]].rename(columns={RA_OPP_FGA: "opp_ra_fga"})
    a = adv[["TEAM_ID", "POSS", "GP"]]
    f = ff[["TEAM_ID", "OPP_FTA_RATE"]].rename(columns={"OPP_FTA_RATE": "opp_fta_rate"})
    df = s.merge(a, on="TEAM_ID").merge(f, on="TEAM_ID").set_index("TEAM_ABBREVIATION")
    df["poss_pg"] = df["POSS"] / df["GP"]          # POSS is a season total
    df["ra_per100"] = df["opp_ra_fga"] / df["poss_pg"] * 100
    df["pct_ra"] = percentile(df["ra_per100"])
    df["pct_ft"] = percentile(df["opp_fta_rate"])
    df["rank_ra"] = df["ra_per100"].rank(ascending=False, method="min").astype(int)
    df["rank_ft"] = df["opp_fta_rate"].rank(ascending=False, method="min").astype(int)
    df["pct"] = (df["pct_ra"] + df["pct_ft"]) / 2
    return df


def three_defense_table(team_opp: pd.DataFrame) -> pd.DataFrame:
    """Per team: opp_3pa_rate = OPP_FG3A / OPP_FGA, pct (higher = concedes more threes), rank."""
    df = team_opp[["TEAM_ABBREVIATION", "OPP_FG3A", "OPP_FGA"]].set_index("TEAM_ABBREVIATION").copy()
    df["opp_3pa_rate"] = df["OPP_FG3A"] / df["OPP_FGA"]
    df["pct"] = percentile(df["opp_3pa_rate"])
    df["rank"] = df["opp_3pa_rate"].rank(ascending=False, method="min").astype(int)
    return df


def _metric(label, value, unit, pct=None, rank=None, of=None, league_avg=None) -> dict:
    f = lambda x: None if x is None or pd.isna(x) else float(x)
    return {"label": label, "value": f(value), "unit": unit, "pct": f(pct),
            "rank": None if rank is None or pd.isna(rank) else int(rank),
            "of": None if of is None else int(of), "league_avg": f(league_avg)}


def _most(rank: int) -> str:
    return "the most" if rank == 1 else f"the {ordinal(rank)}-most"


def _results(ctx: Context, ptab: pd.DataFrame, dtab: pd.DataFrame, build) -> dict[int, ScoreResult]:
    tp = ctx.tonight_players
    ptab = ptab.set_index("PLAYER_ID")
    out: dict[int, ScoreResult] = {}
    for r in tp.itertuples():
        pid = int(r.player_id)
        if ctx.is_out(pid) or pid not in ptab.index:
            continue
        opp = ctx.opponent.get(r.team_abbr)
        if opp is None or opp not in dtab.index:
            continue
        p, d = ptab.loc[pid], dtab.loc[opp]
        if pd.isna(p["pct"]):
            continue
        pp, dp = float(p["pct"]), float(d["pct"])
        notes = [] if p["rotation"] else [
            f"outside rotation pool (<{ROTATION_MIN_MPG:g} min/g or <{ROTATION_MIN_GP} GP)"]
        reason, pm, dm = build(p, d, opp, ptab, dtab)
        out[pid] = ScoreResult(
            player_id=pid, team_abbr=r.team_abbr, opp_abbr=opp, score=geo_score(pp, dp),
            player_pct=pp, defense_pct=dp, qualifies=bool(p["rotation"]) and qualifies(pp, dp),
            reason=reason, player_metrics=pm, defense_metrics=dm, notes=notes)
    return out


# ---------------------------------------------------------------- #3 rim attacker
def _rim_tables(ctx: Context):
    ptab = rim_player_table(ctx.table("player_shot_loc"), ctx.table("player_base"))
    dtab = rim_defense_table(ctx.table("team_shot_loc_opp"), ctx.table("team_adv"), ctx.table("team_ff"))
    return ptab, dtab


def _rim_build(p, d, opp, ptab, dtab):
    rot = ptab[ptab["rotation"]]
    reason = (f"Takes {p['ra_fga']:.1f} shots at the rim + {p['fta']:.1f} FTA per game ({pct_label(p['pct'])}); "
              f"{opp} allows {_most(int(d['rank_ra']))} rim attempts per 100 possessions "
              f"({d['ra_per100']:.1f}) and a {d['opp_fta_rate']:.2f} FT rate ({ordinal(int(d['rank_ft']))}-highest).")
    pm = [_metric("Rim FGA + FTA per game", p["rim_vol"], "/g", p["pct"], p["rank"], p["of"], rot["rim_vol"].mean()),
          _metric("Restricted-area FGA per game", p["ra_fga"], "/g", league_avg=rot["ra_fga"].mean()),
          _metric("FTA per game", p["fta"], "/g", league_avg=rot["fta"].mean())]
    n = len(dtab)
    dm = [_metric("Opp restricted-area FGA per 100 poss", d["ra_per100"], "/100", d["pct_ra"], d["rank_ra"], n,
                  dtab["ra_per100"].mean()),
          _metric("Opp FT rate (FTA/FGA)", d["opp_fta_rate"], "", d["pct_ft"], d["rank_ft"], n,
                  dtab["opp_fta_rate"].mean())]
    return reason, pm, dm


def rim_score(ctx: Context) -> dict[int, ScoreResult]:
    ptab, dtab = _rim_tables(ctx)
    return _results(ctx, ptab, dtab, _rim_build)


def rim_defense_pcts(ctx: Context) -> dict[str, float]:
    _, dtab = _rim_tables(ctx)
    return team_pct_dict(pd.Series(dtab.index), dtab["pct"].reset_index(drop=True))


RIM = Scorer(
    key="rim", label="Rim attacker vs rim-friendly defense", group="Shot location", markets={"pts"},
    score=rim_score, defense_pcts=rim_defense_pcts,
    player_side="Restricted-area shots + free-throw attempts per game, vs rotation players.",
    defense_side="Opponent rim attempts allowed per 100 possessions and opponent FT rate (avg of percentiles).",
    data_source="NBA.com shot locations (by zone), player base stats, team advanced + four factors.",
    plain="He gets to the basket and the free-throw line a lot, and tonight's opponent lets teams get "
          "close shots and free throws.",
)


# ---------------------------------------------------------------- #4 volume shooter
def _three_tables(ctx: Context):
    ptab = three_player_table(ctx.table("player_base"), ctx.table("pt_catchshoot"))
    dtab = three_defense_table(ctx.table("team_opp"))
    return ptab, dtab


def _three_build(p, d, opp, ptab, dtab):
    rot = ptab[ptab["rotation"]]
    reason = (f"Takes {p['fg3a']:.1f} threes per game, {p['cs_fg3a']:.1f} of them catch-and-shoot "
              f"({pct_label(p['pct'])}); {opp} lets opponents take {d['opp_3pa_rate'] * 100:.1f}% of their shots "
              f"from three ({'most' if int(d['rank']) == 1 else ordinal(int(d['rank'])) + '-most'}).")
    pm = [_metric(f"Weighted 3PA per game (C&S x{CS_WEIGHT:g})", p["weighted"], "/g", p["pct"], p["rank"], p["of"],
                  rot["weighted"].mean()),
          _metric("3PA per game", p["fg3a"], "/g", league_avg=rot["fg3a"].mean()),
          _metric("Catch-and-shoot 3PA per game", p["cs_fg3a"], "/g", league_avg=rot["cs_fg3a"].mean())]
    dm = [_metric("Opp 3PA rate (3PA/FGA)", d["opp_3pa_rate"], "", d["pct"], d["rank"], len(dtab),
                  dtab["opp_3pa_rate"].mean())]
    return reason, pm, dm


def three_score(ctx: Context) -> dict[int, ScoreResult]:
    ptab, dtab = _three_tables(ctx)
    return _results(ctx, ptab, dtab, _three_build)


def three_defense_pcts(ctx: Context) -> dict[str, float]:
    dtab = three_defense_table(ctx.table("team_opp"))
    return team_pct_dict(pd.Series(dtab.index), dtab["pct"].reset_index(drop=True))


THREE = Scorer(
    key="three", label="Volume shooter vs three-conceding defense", group="Shot location", markets={"3pm", "pts"},
    score=three_score, defense_pcts=three_defense_pcts,
    player_side=f"3PA per game with catch-and-shoot threes weighted {CS_WEIGHT:g}x, vs rotation players.",
    defense_side="Share of opponent shots that are threes (3PA/FGA). Not opponent 3P%.",
    data_source="NBA.com player base stats, catch-and-shoot tracking, team opponent stats.",
    plain="He shoots a lot of threes, and tonight's opponent lets teams take a lot of three-pointers.",
)
