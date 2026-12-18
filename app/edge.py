"""Line-relative edge + backtest for one prop.

The question we answer, in plain terms:
    "The book set his line X above/below what he usually does. In past games that looked like
     tonight, did he beat his usual by MORE than that?"

Definitions (stat = the prop's stat, e.g. points):
    usual_g      = his average over the BASELINE_GAMES games *before* game g (what a line would
                   roughly have been that night; we don't have historical DK lines)
    beat_g       = stat_g - usual_g                     (how much he beat his usual that night)
    usual_now    = his average over his last BASELINE_GAMES games
    gap          = line - usual_now                     (how far the book moved the line off his usual)
    lift         = mean(beat_g over similar games), shrunk toward 0 for small samples:
                   lift = mean * n / (n + SHRINK_GAMES)
    projection   = usual_now + lift
    edge         = projection - line = lift - gap
    backtest     = in similar games, how often beat_g > gap, i.e. he would have cleared a line set as
                   far from his usual as tonight's line is.
    our_chance   = backtest rate, blended with (a) his all-games rate at the same gap and (b) the price
                   itself, which is real information too:
                   (beats + K * p_all + M * book_chance) / (n + K + M)     K=EDGE_SHRINK_GAMES, M=EDGE_MARKET_GAMES
    book_chance  = probability implied by the over price (vig included, so this is conservative)
    EDGE         = our_chance - book_chance            (percentage points; the tier is based on this)

So if he averages 10 more vs these defenses but the line is already 10 above his usual, the backtest
won't show him clearing it, and there's no edge. And a far-below-usual alt line priced at -400 only
shows an edge if he clears it even more often than the 80% the price implies.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from app.config import (BASELINE_GAMES, EDGE_MARKET_GAMES, EDGE_MIN_SAMPLE, EDGE_SHRINK_GAMES, EDGE_SOLID_PTS,
                        EDGE_STRONG_PTS)
from app.hitrates import STAT_COL

STAT_NAME = {"pts": "points", "reb": "rebounds", "ast": "assists", "3pm": "threes", "pra": "pts+reb+ast"}
TIERS = ("None", "Lean", "Solid", "Strong")
TIER_RANK = {t: i for i, t in enumerate(TIERS)}
FRIENDLY_THIRD = 2 / 3


def with_usual(logs: pd.DataFrame, market: str, n: int = BASELINE_GAMES) -> pd.DataFrame:
    """Chronological logs with `stat`, `usual` (avg of prior n games, needs >= 3) and `beat`."""
    col = STAT_COL[market]
    df = logs.sort_values("game_date").copy()
    if col not in df.columns:  # pra
        df["pra"] = df["pts"] + df["reb"] + df["ast"]
    df["stat"] = df[col].astype(float)
    df["usual"] = df["stat"].shift(1).rolling(n, min_periods=3).mean()
    df["beat"] = df["stat"] - df["usual"]
    return df


def default_similar(dpct: dict[str, float], logs: pd.DataFrame, label: str) -> tuple[pd.Series, str]:
    mask = logs["opp_abbr"].map(dpct).fillna(0) >= FRIENDLY_THIRD
    return mask, label


def implied_prob(american: float) -> float:
    return 100 / (american + 100) if american > 0 else abs(american) / (abs(american) + 100)


def tier_for(edge_pts: float | None, n: int) -> str:
    """edge_pts: our chance minus the book's chance, as a fraction (0.05 = 5 percentage points)."""
    if edge_pts is None or edge_pts <= 0:
        return "None"
    if n >= EDGE_MIN_SAMPLE and edge_pts >= EDGE_STRONG_PTS:
        return "Strong"
    if n >= EDGE_MIN_SAMPLE and edge_pts >= EDGE_SOLID_PTS:
        return "Solid"
    return "Lean"


def compute_edge(logs: pd.DataFrame, market: str, line: float, over_odds: float, similar_mask_fn,
                 similar_label: str) -> dict:
    """similar_mask_fn(df) -> bool Series on df.index. Returns the edge dict (see module doc)."""
    df = with_usual(logs, market)
    stat = STAT_NAME[market]
    if df.empty:
        return {"tier": "None", "edge": None, "edge_pct": None, "edge_pts": None, "n_similar": 0,
                "summary": ["Not enough games to judge this one."]}
    recent = df["stat"].tail(BASELINE_GAMES)
    usual_now = float(recent.mean())
    n_base = len(recent)
    gap = line - usual_now

    mask = similar_mask_fn(df).reindex(df.index).fillna(False).astype(bool)
    sim = df[mask & df["beat"].notna()]
    allg = df[df["beat"].notna()]
    n = len(sim)
    raw_lift = float(sim["beat"].mean()) if n else 0.0
    lift = raw_lift * n / (n + EDGE_SHRINK_GAMES) if n else 0.0
    projection = usual_now + lift
    edge = projection - line
    beats = int((sim["beat"] > gap).sum())
    beats_all = int((allg["beat"] > gap).sum())
    p_all = (beats_all + 1) / (len(allg) + 2)
    book = implied_prob(over_odds)
    our = (beats + EDGE_SHRINK_GAMES * p_all + EDGE_MARKET_GAMES * book) / (n + EDGE_SHRINK_GAMES + EDGE_MARKET_GAMES)
    edge_pts = our - book
    tier = tier_for(edge_pts, n)

    # ---------- plain-English walk-through (the UI shows these lines as-is)
    above = "above" if gap > 0 else "below"
    s = [
        f"Tonight's line is over {line:g} {stat}.",
        f"Over his last {n_base} games he's averaged {usual_now:.1f}, so the book set the line "
        f"{abs(gap):.1f} {above} what he usually does."
        + (" That means he has to beat his usual to cash this." if gap > 0 else
           " He can cash it with a normal night."),
    ]
    if n:
        s.append(f"In {n} past game{'s' if n != 1 else ''} that looked like tonight ({similar_label}), "
                 f"he {'beat' if raw_lift >= 0 else 'fell short of'} his usual by {abs(raw_lift):.1f} {stat} on average.")
        if n < EDGE_MIN_SAMPLE + 3:
            s.append(f"That's a small sample, so we only count {n}/{n + EDGE_SHRINK_GAMES} of it: "
                     f"a matchup boost of {lift:+.1f}.")
        s.append(f"Our projection: {usual_now:.1f} (his usual) {lift:+.1f} (matchup) = {projection:.1f}, "
                 f"which is {abs(edge):.1f} {'over' if edge >= 0 else 'under'} the line.")
        s.append(f"Backtest: in those {n} games he cleared a line set this far from his usual "
                 f"{beats} time{'s' if beats != 1 else ''} ({beats / n:.0%}). "
                 f"Across all his games it's {beats_all} of {len(allg)} ({beats_all / max(len(allg), 1):.0%}).")
        s.append(f"We don't trust {n} games on their own, so we blend in his all-games rate and give the "
                 f"sportsbook's price a vote too. That gives our estimate: {our:.0%}.")
    else:
        s.append(f"He hasn't had a game this season that looked like tonight ({similar_label}), "
                 "so there's no matchup boost to count.")
        s.append(f"Our projection is just his usual, {usual_now:.1f}, which is "
                 f"{abs(edge):.1f} {'over' if edge >= 0 else 'under'} the line.")
    odds_txt = f"{int(over_odds):+d}"
    s.append(f"The price ({odds_txt}) says he cashes this {book:.0%} of the time. "
             f"Our estimate is {our:.0%}. The difference, {edge_pts * 100:+.0f} points, is the edge.")
    verdict = {
        "Strong": "Strong edge: he has cleared this kind of line in matchups like this far more often than the price assumes.",
        "Solid": "Solid edge: the matchup history beats the price by a fair margin.",
        "Lean": "Slight lean: a small edge over the price, or one built on only a few games.",
        "None": "No edge: the price already accounts for this matchup (or more).",
    }[tier]
    s.append(verdict)

    return {
        "tier": tier,
        "edge_pts": round(edge_pts, 4),        # our chance - book chance (fraction)
        "our_chance": round(our, 4),
        "book_chance": round(book, 4),
        "edge": round(edge, 2),                # projection - line, in stat units
        "edge_pct": round(edge_pts, 4),        # kept for sorting: same as edge_pts
        "usual": round(usual_now, 2),
        "usual_games": n_base,
        "gap": round(gap, 2),
        "raw_lift": round(raw_lift, 2),
        "lift": round(lift, 2),
        "projection": round(projection, 2),
        "n_similar": n,
        "beats": beats,
        "beat_rate": round(beats / n, 3) if n else None,
        "n_all": len(allg),
        "beats_all": beats_all,
        "beat_rate_all": round(beats_all / len(allg), 3) if len(allg) else None,
        "similar_label": similar_label,
        "small_sample": n < EDGE_MIN_SAMPLE,
        "summary": s,
        "similar_game_ids": list(sim["game_id"]) if "game_id" in sim else [],
    }


def edge_for(ctx, scorer, player_id: int, market: str, line: float, over_odds: float) -> dict:
    """Edge for one prop under one mismatch, using the scorer's similar_games hook if it has one."""
    cache = ctx.__dict__.setdefault("_edge_masks", {})
    logs = ctx.player_logs(player_id)
    key = (scorer.key, int(player_id))
    if key not in cache:
        if scorer.similar_games is not None:
            mask, label = scorer.similar_games(ctx, int(player_id), logs)
        else:
            dcache = ctx.__dict__.setdefault("_dpcts", {})
            if scorer.key not in dcache:
                dcache[scorer.key] = scorer.defense_pcts(ctx)
            mask, label = default_similar(dcache[scorer.key], logs,
                                          "against the 10 teams most open to this kind of matchup")
        cache[key] = (set(logs.loc[mask.reindex(logs.index).fillna(False).astype(bool), "game_id"]), label)
    ids, label = cache[key]
    return compute_edge(logs, market, line, over_odds, lambda df: df["game_id"].isin(ids), label)


def meets(tier: str, minimum: str) -> bool:
    """minimum: 'any' | 'lean' | 'solid' | 'strong'."""
    if minimum in (None, "", "any"):
        return True
    return TIER_RANK.get(tier, 0) >= TIER_RANK[minimum.capitalize()]
