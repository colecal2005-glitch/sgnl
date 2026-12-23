"""Extra mismatches beyond the brief's original 7.

pace        Pace-up spot (Game script). Player: workload = USG_PCT x (L10 minutes / 48), percentile among
            rotation players; must average >= PACE_MIN_MPG_L10 over the last 10 to qualify.
            Defense: tonight's opponent's PACE percentile (team_adv), blended 50/50 with the expected
            game pace ((team PACE + opp PACE) / 2) placed against the 30 team paces. defense_pcts()
            returns the opponent-only PACE percentile (no matchup), so "friendliest third" = fastest third.
playmaker   Player: mean of percentiles of AST_PCT and assists/game among rotation players.
            Defense: opponent assists allowed per game (team_opp OPP_AST) percentile — volume.
iso         Synergy Isolation, same method as PnR (70/30 volume / shrunk PPP). Player >= ISO_MIN_POSS.
transition  Synergy Transition; defense = transition possessions faced per game, VOLUME ONLY
            (brief: transition PPP allowed is noise). Player >= TRANSITION_MIN_POSS.
post        Synergy Postup, 70/30 like PnR. Player >= POSTUP_MIN_POSS.
"""
from __future__ import annotations

import pandas as pd

from app.config import ISO_MIN_POSS, PACE_MIN_MPG_L10, POSTUP_MIN_POSS, TRANSITION_MIN_POSS
from app.mismatches.base import (
    Context, Scorer, ScoreResult, geo_score, ordinal, pct_label, percentile, qualifies, team_pct_dict,
)
from app.mismatches.playtype import _make
from app.mismatches.shotloc import ROTATION_MIN_GP, ROTATION_MIN_MPG, pool_percentile
from app.mismatches.size_personnel import _one_per_player, _roster, metric

PACE_GAME_WEIGHT = 0.5          # weight of expected game pace vs opponent pace in the pace defense pct


# ---------------------------------------------------------------- pure helpers (unit-tested)
def placement(value: float, pool: pd.Series) -> float:
    """Share of `pool` that `value` beats (ties count half) — percentile of an outside value in a pool."""
    p = pool.dropna().to_numpy()
    if not len(p) or pd.isna(value):
        return float("nan")
    return float(((p < value).sum() + 0.5 * (p == value).sum()) / len(p))


def pace_player_table(adv: pd.DataFrame, min_l10: dict[int, float],
                      min_mpg_l10: float = PACE_MIN_MPG_L10) -> pd.DataFrame:
    """PLAYER_ID-indexed: USG, MIN_L10, LOAD (= USG x MIN_L10/48), rotation, pct/rank/of, HEAVY (>= min mpg)."""
    a = _one_per_player(adv)[["PLAYER_ID", "USG_PCT", "MIN", "GP"]].copy()
    a["USG"] = a["USG_PCT"].astype(float)
    a["MIN"] = a["MIN"].astype(float)
    a["MIN_L10"] = a["PLAYER_ID"].map(lambda p: min_l10.get(int(p)))
    a["MIN_L10"] = a["MIN_L10"].astype(float)
    a["LOAD"] = a["USG"] * a["MIN_L10"] / 48
    a["rotation"] = (a["MIN"] >= ROTATION_MIN_MPG) & (a["GP"] >= ROTATION_MIN_GP)
    a = pool_percentile(a.reset_index(drop=True), "LOAD")
    a["HEAVY"] = a["MIN_L10"] >= min_mpg_l10
    return a.set_index("PLAYER_ID")


def pace_defense_table(team_adv: pd.DataFrame) -> pd.DataFrame:
    """TEAM_ABBREVIATION-indexed: PACE, pct (faster = higher), rank (1 = fastest)."""
    df = team_adv.set_index("TEAM_ABBREVIATION")[["PACE"]].astype(float).copy()
    df["pct"] = percentile(df["PACE"])
    df["rank"] = df["PACE"].rank(ascending=False, method="min").astype(int)
    return df


def pace_matchup_pct(dtab: pd.DataFrame, team: str, opp: str,
                     w_game: float = PACE_GAME_WEIGHT) -> tuple[float, float, float]:
    """(defense pct, expected game pace, game-pace pct). Game pace = mean of both teams' PACE, placed
    against the 30 team paces; blended with the opponent's own PACE pct."""
    opp_pct = float(dtab.at[opp, "pct"])
    if team not in dtab.index:
        return opp_pct, float(dtab.at[opp, "PACE"]), float("nan")
    gp = (float(dtab.at[team, "PACE"]) + float(dtab.at[opp, "PACE"])) / 2
    gpct = placement(gp, dtab["PACE"])
    return (1 - w_game) * opp_pct + w_game * gpct, gp, gpct


def playmaker_player_table(adv: pd.DataFrame, base: pd.DataFrame) -> pd.DataFrame:
    """PLAYER_ID-indexed: AST_PCT, AST (per game), rotation, pct_astpct, pct_ast, pct (mean), rank_ast, of."""
    a = _one_per_player(adv)[["PLAYER_ID", "AST_PCT"]]
    b = _one_per_player(base)[["PLAYER_ID", "AST", "MIN", "GP"]]
    df = b.merge(a, on="PLAYER_ID", how="inner")
    for c in ("AST", "AST_PCT", "MIN", "GP"):
        df[c] = df[c].astype(float)
    df["rotation"] = (df["MIN"] >= ROTATION_MIN_MPG) & (df["GP"] >= ROTATION_MIN_GP)
    p1 = pool_percentile(df, "AST_PCT")
    p2 = pool_percentile(df, "AST")
    df["pct_astpct"] = p1["pct"]
    df["pct_ast"] = p2["pct"]
    df["rank_ast"] = p2["rank"]
    df["of"] = p2["of"]
    df["pct"] = (df["pct_astpct"] + df["pct_ast"]) / 2
    return df.set_index("PLAYER_ID")


def playmaker_defense_table(team_opp: pd.DataFrame) -> pd.DataFrame:
    """TEAM_ABBREVIATION-indexed: OPP_AST (per game), pct (more allowed = higher), rank (1 = most)."""
    df = team_opp.set_index("TEAM_ABBREVIATION")[["OPP_AST"]].astype(float).copy()
    df["pct"] = percentile(df["OPP_AST"])
    df["rank"] = df["OPP_AST"].rank(ascending=False, method="min").astype(int)
    return df


def _nth(rank: int, word: str) -> str:
    return f"the {word}" if rank == 1 else f"the {ordinal(rank)}-{word}"


# ---------------------------------------------------------------- pace
def _pace_tables(ctx: Context):
    c = ctx.__dict__.setdefault("_extra_cache", {})
    if "pace" not in c:
        c["pace"] = (pace_player_table(ctx.table("player_adv"), ctx.min_l10), pace_defense_table(ctx.table("team_adv")))
    return c["pace"]


def pace_defense_pcts(ctx: Context) -> dict[str, float]:
    _, d = _pace_tables(ctx)
    return team_pct_dict(pd.Series(d.index), d["pct"].reset_index(drop=True))


def score_pace(ctx: Context) -> dict[int, ScoreResult]:
    ptab, dtab = _pace_tables(ctx)
    rot = ptab[ptab["rotation"]]
    out: dict[int, ScoreResult] = {}
    for r in _roster(ctx).itertuples():
        pid, team = int(r.player_id), r.team
        opp = ctx.opponent.get(team)
        if ctx.is_out(pid) or pid not in ptab.index or opp not in dtab.index:
            continue
        p = ptab.loc[pid]
        if pd.isna(p["pct"]):
            continue
        ppct = float(p["pct"])
        dpct, game_pace, gpct = pace_matchup_pct(dtab, team, opp)
        d = dtab.loc[opp]
        notes = []
        if not p["HEAVY"]:
            notes.append(f"ineligible: {p['MIN_L10']:.1f} min over last 10 (< {PACE_MIN_MPG_L10})")
        if not p["rotation"]:
            notes.append(f"outside rotation pool (<{ROTATION_MIN_MPG:g} min/g or <{ROTATION_MIN_GP} GP)")
        reason = (f"Plays {p['MIN_L10']:.0f} min with {p['USG'] * 100:.0f}% usage ({pct_label(ppct)}); "
                  f"{opp} plays at {_nth(int(d['rank']), 'fastest')} pace ({d['PACE']:.1f} possessions/48)"
                  + (f" and tonight projects to about {game_pace:.1f}" if pd.notna(gpct) else "")
                  + ", so there are extra possessions to go around.")
        out[pid] = ScoreResult(
            player_id=pid, team_abbr=team, opp_abbr=opp, score=geo_score(ppct, dpct), player_pct=ppct,
            defense_pct=dpct, qualifies=bool(p["HEAVY"]) and bool(p["rotation"]) and qualifies(ppct, dpct),
            reason=reason,
            player_metrics=[
                metric("Usage x minutes share (L10)", p["LOAD"], "", ppct, p["rank"] if pd.notna(p["rank"]) else None,
                       p["of"], rot["LOAD"].mean()),
                metric("Usage rate", p["USG"], "%", league_avg=rot["USG"].mean()),
                metric("Minutes (L10)", p["MIN_L10"], "min", league_avg=rot["MIN_L10"].mean()),
            ],
            defense_metrics=[
                metric(f"{opp} pace", d["PACE"], "poss/48", d["pct"], d["rank"], len(dtab), dtab["PACE"].mean()),
                metric("Expected game pace", game_pace, "poss/48", gpct, league_avg=dtab["PACE"].mean()),
            ],
            notes=notes,
        )
    return out


# ---------------------------------------------------------------- playmaker
def _pm_tables(ctx: Context):
    c = ctx.__dict__.setdefault("_extra_cache", {})
    if "pm" not in c:
        c["pm"] = (playmaker_player_table(ctx.table("player_adv"), ctx.table("player_base")),
                   playmaker_defense_table(ctx.table("team_opp")))
    return c["pm"]


def playmaker_defense_pcts(ctx: Context) -> dict[str, float]:
    _, d = _pm_tables(ctx)
    return team_pct_dict(pd.Series(d.index), d["pct"].reset_index(drop=True))


def score_playmaker(ctx: Context) -> dict[int, ScoreResult]:
    ptab, dtab = _pm_tables(ctx)
    rot = ptab[ptab["rotation"]]
    out: dict[int, ScoreResult] = {}
    for r in _roster(ctx).itertuples():
        pid, team = int(r.player_id), r.team
        opp = ctx.opponent.get(team)
        if ctx.is_out(pid) or pid not in ptab.index or opp not in dtab.index:
            continue
        p, d = ptab.loc[pid], dtab.loc[opp]
        if pd.isna(p["pct"]):
            continue
        ppct, dpct = float(p["pct"]), float(d["pct"])
        notes = [] if p["rotation"] else [
            f"outside rotation pool (<{ROTATION_MIN_MPG:g} min/g or <{ROTATION_MIN_GP} GP)"]
        reason = (f"Averages {p['AST']:.1f} assists with a {p['AST_PCT'] * 100:.0f}% assist rate "
                  f"({pct_label(ppct)}); {opp} allows {_nth(int(d['rank']), 'most')} assists per game "
                  f"({d['OPP_AST']:.1f}).")
        out[pid] = ScoreResult(
            player_id=pid, team_abbr=team, opp_abbr=opp, score=geo_score(ppct, dpct), player_pct=ppct,
            defense_pct=dpct, qualifies=bool(p["rotation"]) and qualifies(ppct, dpct), reason=reason,
            player_metrics=[
                metric("Assists per game", p["AST"], "/g", p["pct_ast"],
                       p["rank_ast"] if pd.notna(p["rank_ast"]) else None, p["of"], rot["AST"].mean()),
                metric("Assist %", p["AST_PCT"], "%", p["pct_astpct"], league_avg=rot["AST_PCT"].mean()),
            ],
            defense_metrics=[metric("Opp assists allowed per game", d["OPP_AST"], "/g", dpct, d["rank"], len(dtab),
                                    dtab["OPP_AST"].mean())],
            notes=notes,
        )
    return out


# ---------------------------------------------------------------- scorers
PACE = Scorer(
    key="pace", label="Pace-up spot", group="Game script",
    markets={"pts", "reb", "ast", "pra", "stl", "blk", "dd2", "td3"},
    score=score_pace, defense_pcts=pace_defense_pcts,
    player_side=f"Usage rate x share of minutes (L10 min / 48) vs rotation players; must average "
                f">= {PACE_MIN_MPG_L10} min over the last 10.",
    defense_side=f"Opponent PACE percentile, blended {1 - PACE_GAME_WEIGHT:.0%}/{PACE_GAME_WEIGHT:.0%} with "
                 "the expected game pace (average of both teams' PACE) placed against the league.",
    data_source="NBA.com team advanced (PACE), player advanced (USG%), game logs (L10 minutes).",
    plain="He plays big minutes and the offense runs through him, and tonight's opponent plays fast, so "
          "there should be more trips down the floor and more chances to rack up stats.",
)

PLAYMAKER = Scorer(
    key="playmaker", label="Playmaker vs assist-friendly defense", group="Play type", markets={"ast", "pra", "dd2", "td3"},
    score=score_playmaker, defense_pcts=playmaker_defense_pcts,
    player_side="Average of percentiles of assist % and assists per game, vs rotation players.",
    defense_side="Opponent assists allowed per game (volume).",
    data_source="NBA.com player advanced + base stats, team opponent stats.",
    plain="He sets up a lot of his teammates' baskets, and tonight's opponent gives up a lot of assists.",
)

ISO = _make("iso", "Isolation scorer vs iso-friendly defense", "Isolation", "isolation", "Isolation",
            "isolation", ISO_MIN_POSS, {"pts", "pra"},
            plain="He likes to go one-on-one against his defender, and tonight's opponent lets teams do that a lot.")
TRANSITION = _make("transition", "Transition runner vs team that gives up transition", "Transition",
                   "transition", "Transition", "transition", TRANSITION_MIN_POSS, {"pts", "pra"}, ppp_weight=0.0,
                   plain="He scores a lot on fast breaks, and tonight's opponent gives up a lot of fast-break chances.")
POST = _make("post", "Post-up big vs post-friendly defense", "Postup", "post-up", "Post-up", "post-up",
             POSTUP_MIN_POSS, {"pts", "reb", "pra"},
             plain="He likes to back his man down near the basket, and tonight's opponent lets teams do that a lot.")
