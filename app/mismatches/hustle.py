"""Signals for steals, blocks and double-/triple-doubles.

steal   Ball hawk vs turnover-prone offense. Player: mean of percentiles of steals/game and deflections/game
        (hustle) among rotation players. Defense: mean of percentiles of steals the opponent gives up per game
        (team_opp OPP_STL) and its turnover rate (team_adv TM_TOV_PCT).
block   Rim protector vs a team that gets blocked. Player: mean of percentiles of blocks/game and contested
        2-pointers/game. Defense: percentile of shots the opponent has blocked per game (team_opp OPP_BLK).
stuff   Stat-sheet stuffer vs a stat-friendly game. Player: percentile of his double-double rate (DD2 / GP),
        triple-double rate as a tiebreak. Defense: the opponent's percentile in allowing the stat that gates his
        double-double (his second-best of pts/reb/ast: OPP_PTS / OPP_REB / OPP_AST), blended 50/50 with pace.
        defense_pcts() (used for "games like tonight") = mean of rebounds-allowed, assists-allowed and pace pcts.
"""
from __future__ import annotations

import pandas as pd

from app.mismatches.base import Context, Scorer, ScoreResult, geo_score, ordinal, pct_label, percentile, qualifies, team_pct_dict
from app.mismatches.shotloc import ROTATION_MIN_GP, ROTATION_MIN_MPG, pool_percentile
from app.mismatches.size_personnel import _one_per_player, _roster, metric

STUFF_PACE_WEIGHT = 0.5
OPP_COL = {"pts": "OPP_PTS", "reb": "OPP_REB", "ast": "OPP_AST"}
CAT_WORD = {"pts": "points", "reb": "rebounds", "ast": "assists"}


def _nth(rank: int, word: str) -> str:
    return f"the {word}" if rank == 1 else f"the {ordinal(rank)}-{word}"


def _team_table(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    out = df.set_index("TEAM_ABBREVIATION")[cols].astype(float).copy()
    for c in cols:
        out[f"pct_{c}"] = percentile(out[c])
        out[f"rank_{c}"] = out[c].rank(ascending=False, method="min").astype(int)
    return out


# ---------------------------------------------------------------- pure tables (unit-testable)
def steal_player_table(base: pd.DataFrame, hustle: pd.DataFrame) -> pd.DataFrame:
    b = _one_per_player(base)[["PLAYER_ID", "STL", "MIN", "GP"]]
    h = _one_per_player(hustle, "G")[["PLAYER_ID", "DEFLECTIONS"]] if len(hustle) else pd.DataFrame(columns=["PLAYER_ID", "DEFLECTIONS"])
    df = b.merge(h, on="PLAYER_ID", how="left")
    for c in ("STL", "DEFLECTIONS", "MIN", "GP"):
        df[c] = df[c].astype(float)
    df["rotation"] = (df["MIN"] >= ROTATION_MIN_MPG) & (df["GP"] >= ROTATION_MIN_GP)
    p1, p2 = pool_percentile(df, "STL"), pool_percentile(df, "DEFLECTIONS")
    df["pct_stl"], df["rank"], df["of"] = p1["pct"], p1["rank"], p1["of"]
    df["pct_defl"] = p2["pct"]
    df["pct"] = df[["pct_stl", "pct_defl"]].mean(axis=1)      # deflections missing -> steals alone
    return df.set_index("PLAYER_ID")


def steal_defense_table(team_opp: pd.DataFrame, team_adv: pd.DataFrame) -> pd.DataFrame:
    a = _team_table(team_opp, ["OPP_STL"])
    t = _team_table(team_adv, ["TM_TOV_PCT"])
    df = a.join(t, how="left")
    df["pct"] = df[["pct_OPP_STL", "pct_TM_TOV_PCT"]].mean(axis=1)
    return df


def block_player_table(base: pd.DataFrame, hustle: pd.DataFrame) -> pd.DataFrame:
    b = _one_per_player(base)[["PLAYER_ID", "BLK", "MIN", "GP"]]
    h = _one_per_player(hustle, "G")[["PLAYER_ID", "CONTESTED_SHOTS_2PT"]] if len(hustle) else \
        pd.DataFrame(columns=["PLAYER_ID", "CONTESTED_SHOTS_2PT"])
    df = b.merge(h, on="PLAYER_ID", how="left")
    for c in ("BLK", "CONTESTED_SHOTS_2PT", "MIN", "GP"):
        df[c] = df[c].astype(float)
    df["rotation"] = (df["MIN"] >= ROTATION_MIN_MPG) & (df["GP"] >= ROTATION_MIN_GP)
    p1, p2 = pool_percentile(df, "BLK"), pool_percentile(df, "CONTESTED_SHOTS_2PT")
    df["pct_blk"], df["rank"], df["of"] = p1["pct"], p1["rank"], p1["of"]
    df["pct_c2"] = p2["pct"]
    df["pct"] = df[["pct_blk", "pct_c2"]].mean(axis=1)
    return df.set_index("PLAYER_ID")


def block_defense_table(team_opp: pd.DataFrame) -> pd.DataFrame:
    df = _team_table(team_opp, ["OPP_BLK"])
    df["pct"] = df["pct_OPP_BLK"]
    return df


def stuff_player_table(base: pd.DataFrame) -> pd.DataFrame:
    b = _one_per_player(base)[["PLAYER_ID", "PTS", "REB", "AST", "DD2", "TD3", "MIN", "GP"]].copy()
    for c in ("PTS", "REB", "AST", "DD2", "TD3", "MIN", "GP"):
        b[c] = b[c].astype(float)
    b["rotation"] = (b["MIN"] >= ROTATION_MIN_MPG) & (b["GP"] >= ROTATION_MIN_GP)
    gp = b["GP"].where(b["GP"] > 0)
    b["DD_RATE"] = b["DD2"] / gp
    b["TD_RATE"] = b["TD3"] / gp
    b["SCORE"] = b["DD_RATE"] + b["TD_RATE"] / 2
    p = pool_percentile(b, "SCORE")
    b["pct"], b["rank"], b["of"] = p["pct"], p["rank"], p["of"]
    # the category that decides his double-double: second-best of pts/reb/ast, the third for a triple-double
    order = b[["PTS", "REB", "AST"]].rename(columns=str.lower)
    ranked = order.apply(lambda r: list(r.sort_values(ascending=False).index), axis=1)
    b["GATE"] = ranked.map(lambda x: x[1])
    b["GATE3"] = ranked.map(lambda x: x[2])
    return b.set_index("PLAYER_ID")


def stuff_defense_table(team_opp: pd.DataFrame, team_adv: pd.DataFrame) -> pd.DataFrame:
    df = _team_table(team_opp, ["OPP_PTS", "OPP_REB", "OPP_AST"])
    df = df.join(_team_table(team_adv, ["PACE"]), how="left")
    df["pct"] = df[["pct_OPP_REB", "pct_OPP_AST", "pct_PACE"]].mean(axis=1)
    return df


# ---------------------------------------------------------------- context-backed
def _tables(ctx: Context, key: str):
    c = ctx.__dict__.setdefault("_hustle_cache", {})
    if key not in c:
        hustle = ctx.table("hustle") if key in ("steal", "block") else None
        if key == "steal":
            c[key] = (steal_player_table(ctx.table("player_base"), hustle),
                      steal_defense_table(ctx.table("team_opp"), ctx.table("team_adv")))
        elif key == "block":
            c[key] = (block_player_table(ctx.table("player_base"), hustle), block_defense_table(ctx.table("team_opp")))
        else:
            c[key] = (stuff_player_table(ctx.table("player_base")),
                      stuff_defense_table(ctx.table("team_opp"), ctx.table("team_adv")))
    return c[key]


def _dpcts(key: str):
    def fn(ctx: Context) -> dict[str, float]:
        _, d = _tables(ctx, key)
        return team_pct_dict(pd.Series(d.index), d["pct"].reset_index(drop=True))
    return fn


def _rows(ctx: Context, key: str):
    ptab, dtab = _tables(ctx, key)
    for r in _roster(ctx).itertuples():
        pid, team = int(r.player_id), r.team
        opp = ctx.opponent.get(team)
        if ctx.is_out(pid) or pid not in ptab.index or opp not in dtab.index:
            continue
        p = ptab.loc[pid]
        if pd.isna(p["pct"]):
            continue
        yield pid, team, opp, p, dtab.loc[opp], ptab[ptab["rotation"]], dtab


def _notes(p) -> list[str]:
    return [] if p["rotation"] else [f"outside rotation pool (<{ROTATION_MIN_MPG:g} min/g or <{ROTATION_MIN_GP} GP)"]


def _rank(p):
    return p["rank"] if pd.notna(p["rank"]) else None


def score_steal(ctx: Context) -> dict[int, ScoreResult]:
    out = {}
    for pid, team, opp, p, d, rot, dtab in _rows(ctx, "steal"):
        ppct, dpct = float(p["pct"]), float(d["pct"])
        defl = f" and {p['DEFLECTIONS']:.1f} deflections" if pd.notna(p["DEFLECTIONS"]) else ""
        reason = (f"Averages {p['STL']:.1f} steals{defl} a game ({pct_label(ppct)}); {opp} gives up "
                  f"{_nth(int(d['rank_OPP_STL']), 'most')} steals ({d['OPP_STL']:.1f} a game) and turns it over on "
                  f"{d['TM_TOV_PCT'] * 100 if d['TM_TOV_PCT'] < 1 else d['TM_TOV_PCT']:.1f}% of trips.")
        out[pid] = ScoreResult(
            player_id=pid, team_abbr=team, opp_abbr=opp, score=geo_score(ppct, dpct), player_pct=ppct, defense_pct=dpct,
            qualifies=bool(p["rotation"]) and qualifies(ppct, dpct), reason=reason,
            player_metrics=[metric("Steals per game", p["STL"], "/g", p["pct_stl"], _rank(p), p["of"], rot["STL"].mean()),
                            metric("Deflections per game", p["DEFLECTIONS"], "/g", p["pct_defl"],
                                   league_avg=rot["DEFLECTIONS"].mean())],
            defense_metrics=[metric(f"Steals {opp} gives up per game", d["OPP_STL"], "/g", d["pct_OPP_STL"],
                                    d["rank_OPP_STL"], len(dtab), dtab["OPP_STL"].mean()),
                             metric(f"{opp} turnover rate", d["TM_TOV_PCT"], "%", d["pct_TM_TOV_PCT"],
                                    d["rank_TM_TOV_PCT"], len(dtab), dtab["TM_TOV_PCT"].mean())],
            notes=_notes(p))
    return out


def score_block(ctx: Context) -> dict[int, ScoreResult]:
    out = {}
    for pid, team, opp, p, d, rot, dtab in _rows(ctx, "block"):
        ppct, dpct = float(p["pct"]), float(d["pct"])
        con = f" and contests {p['CONTESTED_SHOTS_2PT']:.1f} twos" if pd.notna(p["CONTESTED_SHOTS_2PT"]) else ""
        reason = (f"Averages {p['BLK']:.1f} blocks{con} a game ({pct_label(ppct)}); {opp} gets "
                  f"{_nth(int(d['rank_OPP_BLK']), 'most')} shots blocked ({d['OPP_BLK']:.1f} a game).")
        out[pid] = ScoreResult(
            player_id=pid, team_abbr=team, opp_abbr=opp, score=geo_score(ppct, dpct), player_pct=ppct, defense_pct=dpct,
            qualifies=bool(p["rotation"]) and qualifies(ppct, dpct), reason=reason,
            player_metrics=[metric("Blocks per game", p["BLK"], "/g", p["pct_blk"], _rank(p), p["of"], rot["BLK"].mean()),
                            metric("Contested 2s per game", p["CONTESTED_SHOTS_2PT"], "/g", p["pct_c2"],
                                   league_avg=rot["CONTESTED_SHOTS_2PT"].mean())],
            defense_metrics=[metric(f"{opp} shots blocked per game", d["OPP_BLK"], "/g", d["pct_OPP_BLK"],
                                    d["rank_OPP_BLK"], len(dtab), dtab["OPP_BLK"].mean())],
            notes=_notes(p))
    return out


def score_stuff(ctx: Context) -> dict[int, ScoreResult]:
    out = {}
    for pid, team, opp, p, d, rot, dtab in _rows(ctx, "stuff"):
        ppct = float(p["pct"])
        gate = p["GATE"]
        col = OPP_COL[gate]
        dpct = (1 - STUFF_PACE_WEIGHT) * float(d[f"pct_{col}"]) + STUFF_PACE_WEIGHT * float(d["pct_PACE"])
        reason = (f"Gets a double-double in {p['DD_RATE'] * 100:.0f}% of games"
                  + (f" and a triple-double in {p['TD_RATE'] * 100:.0f}%" if p["TD_RATE"] > 0 else "")
                  + f" ({pct_label(ppct)}); {CAT_WORD[gate]} decide it ({p[gate.upper()]:.1f} a game), and {opp} allows "
                  f"{_nth(int(d[f'rank_{col}']), 'most')} {CAT_WORD[gate]} and plays at {_nth(int(d['rank_PACE']), 'fastest')} pace.")
        out[pid] = ScoreResult(
            player_id=pid, team_abbr=team, opp_abbr=opp, score=geo_score(ppct, dpct), player_pct=ppct, defense_pct=dpct,
            qualifies=bool(p["rotation"]) and qualifies(ppct, dpct), reason=reason,
            player_metrics=[metric("Double-double rate", p["DD_RATE"], "%", ppct, _rank(p), p["of"], rot["DD_RATE"].mean()),
                            metric("Triple-double rate", p["TD_RATE"], "%", league_avg=rot["TD_RATE"].mean()),
                            metric(f"{CAT_WORD[gate].capitalize()} per game (his deciding stat)", p[gate.upper()], "/g")],
            defense_metrics=[metric(f"{CAT_WORD[gate].capitalize()} {opp} allows per game", d[col], "/g", d[f"pct_{col}"],
                                    d[f"rank_{col}"], len(dtab), dtab[col].mean()),
                             metric(f"{opp} pace", d["PACE"], "poss/48", d["pct_PACE"], d["rank_PACE"], len(dtab),
                                    dtab["PACE"].mean())],
            notes=_notes(p))
    return out


STEAL = Scorer(
    key="steal", label="Ball hawk vs turnover-prone offense", group="Hustle", markets={"stl"},
    score=score_steal, defense_pcts=_dpcts("steal"),
    player_side="Average of percentiles of steals and deflections per game, vs rotation players.",
    defense_side="Average of percentiles of steals the opponent gives up per game and its turnover rate.",
    data_source="NBA.com player base + hustle stats, team opponent + advanced stats.",
    plain="He gets his hands on a lot of passes, and tonight's opponent turns the ball over a lot.",
)
BLOCK = Scorer(
    key="block", label="Rim protector vs team that gets blocked", group="Hustle", markets={"blk"},
    score=score_block, defense_pcts=_dpcts("block"),
    player_side="Average of percentiles of blocks and contested 2-pointers per game, vs rotation players.",
    defense_side="Opponent shots blocked per game (team_opp OPP_BLK).",
    data_source="NBA.com player base + hustle stats, team opponent stats.",
    plain="He swats a lot of shots, and tonight's opponent gets its shots blocked a lot.",
)
STUFF = Scorer(
    key="stuff", label="Stat-sheet stuffer in a stat-friendly game", group="Game script", markets={"dd2", "td3"},
    score=score_stuff, defense_pcts=_dpcts("stuff"),
    player_side="Double-double rate (plus half the triple-double rate), percentile among rotation players.",
    defense_side="Opponent's percentile allowing his deciding stat (second-best of pts/reb/ast), blended 50/50 with pace.",
    data_source="NBA.com player base (DD2, TD3), team opponent + advanced stats.",
    plain="He fills up the box score most nights, and tonight's opponent gives up a lot of the stat he usually "
          "comes up short in, in a fast game.",
)
