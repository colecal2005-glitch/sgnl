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

from app import sport
from app.config import (BASELINE_GAMES, EDGE_L20_WEIGHT, EDGE_MARKET_GAMES, EDGE_MIN_SAMPLE, EDGE_SHRINK_GAMES,
                        EDGE_SOLID_PTS, EDGE_STRONG_DIFF, EDGE_STRONG_PTS)
from app.hitrates import STAT_COL, YES_NO, add_derived

STAT_NAME = {"pts": "points", "reb": "rebounds", "ast": "assists", "3pm": "threes", "pra": "pts+reb+ast",
             "stl": "steals", "blk": "blocks", "dd2": "double-doubles", "td3": "triple-doubles",
             "pass_yds": "passing yards", "pass_td": "passing TDs", "rush_yds": "rushing yards",
             "rec_yds": "receiving yards", "rec": "catches", "rr_yds": "rush+rec yards", "td": "touchdowns",
             "goals": "goals", "sog": "shots on goal", "ppp": "power-play points", "saves": "saves"}
TIERS = ("None", "Lean", "Solid", "Strong")

# What "games like tonight" means for each mismatch, in plain words (the 10 teams = top third of 30).
SIMILAR_LABEL = {
    "pnr": "games against the 10 teams that see the most pick-and-rolls",
    "roll": "games against the 10 teams that give up the most rolls to the rim",
    "rim": "games against the 10 teams that allow the most shots at the rim and free throws",
    "three": "games against the 10 teams that let opponents shoot the most threes",
    "reb": "games against the 10 weakest rebounding teams",
    "pace": "games against the 10 fastest-paced teams",
    "playmaker": "games against the 10 teams that allow the most assists",
    "iso": "games against the 10 teams that face the most one-on-one plays",
    "transition": "games against the 10 teams that allow the most fast breaks",
    "post": "games against the 10 teams that face the most post-ups",
    "steal": "games against the 10 teams that give up the most steals",
    "block": "games against the 10 teams that get the most shots blocked",
    "stuff": "games against the 10 teams that give up the most rebounds and assists in fast games",
}
TIER_RANK = {t: i for i, t in enumerate(TIERS)}
FRIENDLY_THIRD = 2 / 3


_USUAL: dict[int, tuple[pd.DataFrame, dict]] = {}


def with_usual(logs: pd.DataFrame, market: str, n: int | None = None) -> pd.DataFrame:
    """Memoized per logs object (the context hands out the same frame per player), so the many lines and signals
    of one player and stat share one rolling average. Callers treat the result as read-only."""
    hit = _USUAL.get(id(logs))
    if hit is None or hit[0] is not logs:
        if len(_USUAL) > 4000:
            _USUAL.clear()
        hit = _USUAL[id(logs)] = (logs, {})
    key = (market, n)
    if key not in hit[1]:
        hit[1][key] = _with_usual(logs, market, n)
    return hit[1][key]


def _with_usual(logs: pd.DataFrame, market: str, n: int | None = None) -> pd.DataFrame:
    """Chronological logs with `stat`, `usual` (avg of prior n games, needs >= 3) and `beat`.
    n defaults to the sport's baseline (NBA BASELINE_GAMES = 10, NFL 8)."""
    if n is None:
        from app import sport
        n = sport.tuning().baseline_games if sport.is_nfl() else BASELINE_GAMES
    col = STAT_COL[market]
    df = add_derived(logs.sort_values("game_date"))
    df["stat"] = df[col].astype(float)
    df["usual"] = df["stat"].shift(1).rolling(n, min_periods=3).mean()
    df["beat"] = df["stat"] - df["usual"]
    return df


def default_similar(dpct: dict[str, float], logs: pd.DataFrame, label: str) -> tuple[pd.Series, str]:
    mask = logs["opp_abbr"].map(dpct).fillna(0) >= FRIENDLY_THIRD
    return mask, label


def implied_prob(american: float) -> float:
    return 100 / (american + 100) if american > 0 else abs(american) / (abs(american) + 100)


def fair_american(p: float) -> int:
    """Break-even American odds for probability p."""
    p = min(max(p, 0.01), 0.99)
    return int(round(-100 * p / (1 - p))) if p >= 0.5 else int(round(100 * (1 - p) / p))


def tier_for(edge_pts: float | None, n: int, diff_pct: float | None = None) -> str:
    """edge_pts: our chance minus the book's chance, as a fraction (0.05 = 5 percentage points).
    diff_pct: (his average vs these teams - his average in other games) / line.
    He must do BETTER against these teams than in his other games, or there's no edge at all."""
    if edge_pts is None or edge_pts <= 0:
        return "None"
    if diff_pct is not None and n >= 2 and diff_pct <= 0:
        return "None"
    if n >= EDGE_MIN_SAMPLE and edge_pts >= EDGE_STRONG_PTS and (diff_pct is None or diff_pct >= EDGE_STRONG_DIFF):
        return "Strong"
    if n >= EDGE_MIN_SAMPLE and edge_pts >= EDGE_SOLID_PTS:
        return "Solid"
    return "Lean"


def compute_edge(logs: pd.DataFrame, market: str, line: float, over_odds: float | None, similar_mask_fn,
                 similar_label: str, est_book: float | None = None, situation_lift: float = 0.0,
                 market_pull: float = 0.0) -> dict:
    """similar_mask_fn(df) -> bool Series on df.index. Returns the edge dict (see module doc).
    over_odds=None: a line DK doesn't offer. Our chance then leans on his all-games record instead of
    the price, edge_pts is None, and `fair_odds` says what price would be break-even.
    est_book: for an unpriced line, our estimate of the chance DK would price it at (see estimate_book);
    used as the market prior so moving the line up or down changes our chance smoothly.
    situation_lift: log-odds added to our chance because tonight's situation itself moves his numbers
    (NFL signals; measured in scripts/nfl_backtest.py). 0 for every NBA signal.
    market_pull: share of the way our chance moves to the market's (NFL: a key teammate is out and he
    has too few games without him to know the new usage). 0 for the NBA."""
    from app import sport
    recent_n = sport.tuning().recent_n
    df = with_usual(logs, market)
    stat = STAT_NAME[market]
    if df.empty:
        return {"tier": "None", "edge": None, "edge_pct": None, "edge_pts": None, "n_similar": 0,
                "summary": ["Not enough games to judge this one."], "verdict": "No edge: not enough games."}
    # Plain arrays: this runs for every line x signal on the slate (thousands), and pandas indexing dominated.
    st = df["stat"].to_numpy(dtype=float)
    bt = df["beat"].to_numpy(dtype=float)
    recent = st[-(sport.tuning().baseline_games if sport.is_nfl() else BASELINE_GAMES):]
    usual_now = float(np.nanmean(recent))
    n_base = len(recent)
    gap = line - usual_now

    m = similar_mask_fn(df).reindex(df.index).fillna(False).to_numpy(dtype=bool)
    has = ~np.isnan(bt)
    sim_b = bt[m & has]
    all_b = bt[has]
    n, n_allg = len(sim_b), len(all_b)
    raw_lift = float(sim_b.mean()) if n else 0.0
    lift = raw_lift * n / (n + EDGE_SHRINK_GAMES) if n else 0.0
    projection = usual_now + lift
    edge = projection - line
    beats = int((sim_b > gap).sum())
    beats_all = int((all_b > gap).sum())
    direct = sport.is_nhl()
    if direct:
        # NHL: mostly 0-1-2 stats, where "cleared a line that far from his average" breaks down (a 0 can
        # count as clearing it). Count tonight's line itself, every game he played (the backtest's rule).
        n, n_allg = int(m.sum()), len(st)
        beats, beats_all = int((st[m] > line).sum()), int((st > line).sum())
    p_all = (beats_all + 1) / (n_allg + 2)
    priced = over_odds is not None
    book = implied_prob(over_odds) if priced else None
    prior = book if priced else (est_book if est_book is not None else p_all)

    # Matchup split on raw averages (what the drawer's table shows): these teams vs everyone else.
    sim_s, oth_s = st[m], st[~m]
    n_sa, n_oa = len(sim_s), len(oth_s)
    avg_sim = float(np.nanmean(sim_s)) if n_sa else None
    avg_oth = float(np.nanmean(oth_s)) if n_oa else None
    diff = (avg_sim - avg_oth) if (avg_sim is not None and avg_oth is not None) else None
    diff_pct = diff / max(line, 0.5) if diff is not None else None

    # Tonight's exact line in the similar games vs his other games (the whole season, not just the last 20).
    # Outlier guard (shown, and used by the NFL "Validated" rule): the gap without his single best similar game.
    gap_wo_best = None
    if n_sa >= 3 and avg_oth is not None:
        gap_wo_best = float(np.nanmean(np.sort(sim_s)[:-1])) - avg_oth
    sim_line_n, oth_line_n = n_sa, n_oa
    sim_line_hits = int((sim_s > line).sum())
    oth_line_hits = int((oth_s > line).sum())

    # His last 20 games at tonight's exact line (the sport's form window).
    last20 = st[-recent_n:]
    n20, hits20 = len(last20), int((last20 > line).sum())

    w = EDGE_L20_WEIGHT
    our = ((beats + EDGE_SHRINK_GAMES * p_all + EDGE_MARKET_GAMES * prior + w * hits20)
           / (n + EDGE_SHRINK_GAMES + EDGE_MARKET_GAMES + w * n20))
    if situation_lift:
        o = min(max(our, 1e-4), 1 - 1e-4)
        our = 1 / (1 + math.exp(-(math.log(o / (1 - o)) + situation_lift)))
    if market_pull:
        our = our + market_pull * (prior - our)
    edge_pts = (our - book) if priced else None
    tier = tier_for(edge_pts, n_sa, diff_pct)

    # ---------- plain English, three lines (the UI shows these as-is)
    above = "above" if gap > 0 else "below"
    fair = fair_american(our)
    s = [f"The line ({line:g} {stat}) is {abs(gap):.1f} {above} his {n_base}-game average ({usual_now:.1f}). "
         f"He's gone over it in {hits20} of his last {n20}."]
    if market in YES_NO:        # double-/triple-double: talk in "how often", not averages
        what = STAT_NAME[market][:-1]
        s = [f"He's had a {what} in {usual_now:.0%} of his last {n_base} games and {hits20} of his last {n20}."]
        if diff is not None and n_sa:
            s.append(f"In {similar_label} he got one {avg_sim:.0%} of the time ({beats} of {n}), vs {avg_oth:.0%} "
                     f"in his other games" + (" (small sample)." if n_sa < EDGE_MIN_SAMPLE else "."))
        else:
            s.append(f"He hasn't played any {similar_label} yet, so we go by his overall record: "
                     f"{beats_all} of {n_allg}.")
    elif diff is not None and n_sa:
        s.append(f"In {similar_label} he averages {avg_sim:.1f}, vs {avg_oth:.1f} in his other games "
                 f"({diff:+.1f}), and cleared " + (f"{line:g} in {beats} of {n}" if direct else
                                                    f"a line that far {above} his average {beats} of {n} times")
                 + (" (small sample)." if n_sa < EDGE_MIN_SAMPLE else "."))
    else:
        s.append(f"He hasn't played any {similar_label} yet, so we go by his overall record: "
                 f"{beats_all} of {n_allg}.")
    if priced:
        s.append(f"We give him a {our:.0%} chance; the {int(over_odds):+d} price implies {book:.0%}. "
                 f"Edge: {edge_pts * 100:+.0f} points.")
    else:
        s.append(f"We give him a {our:.0%} chance. DraftKings doesn't offer this line"
                 + (f" (we'd expect about {fair_american(est_book):+d})" if est_book is not None else "")
                 + f"; a fair price would be about {fair:+d}.")
    verdict = {
        "Strong": "Strong edge: he beats this price by a wide margin.",
        "Solid": "Solid edge: he beats this price by a fair margin.",
        "Lean": "Slight edge: a small one, or built on few games.",
        "None": "No edge: the price already covers this matchup.",
    }[tier]
    if not priced:
        verdict = "No DraftKings price at this line, so no edge to measure. Our chance still applies."
    elif tier == "None" and diff is not None and n_sa >= 2 and diff <= 0:
        verdict = (f"No edge: he's actually done worse in {similar_label} "
                   f"({avg_sim:.1f} vs {avg_oth:.1f} in other games).")

    return {
        "tier": tier,
        "market_pull": market_pull,
        "edge_pts": None if edge_pts is None else round(edge_pts, 4),   # our chance - book chance
        "our_chance": round(our, 4),
        "book_chance": None if book is None else round(book, 4),
        "priced": priced,
        "fair_odds": fair,
        "est_book_chance": None if priced or est_book is None else round(est_book, 4),
        "est_odds": None if priced or est_book is None else fair_american(est_book),
        "edge": round(edge, 2),                # projection - line, in stat units
        "edge_pct": None if edge_pts is None else round(edge_pts, 4),   # kept for sorting
        "usual": round(usual_now, 2),
        "usual_games": n_base,
        "gap": round(gap, 2),
        "raw_lift": round(raw_lift, 2),
        "lift": round(lift, 2),
        "projection": round(projection, 2),
        "n_similar": n,
        "beats": beats,
        "beat_rate": round(beats / n, 3) if n else None,
        "n_all": n_allg,
        "beats_all": beats_all,
        "beat_rate_all": round(beats_all / n_allg, 3) if n_allg else None,
        "similar_label": similar_label,
        "small_sample": n < EDGE_MIN_SAMPLE,
        "summary": s,
        "verdict": verdict,
        "how": ("Our chance blends three things: how he's done in these matchups, how often he's gone over "
                "this exact line lately, and the sportsbook's own price, so a few lucky games can't swing it much."),
        "avg_similar": None if avg_sim is None else round(avg_sim, 2),
        "avg_other": None if avg_oth is None else round(avg_oth, 2),
        "matchup_diff": None if diff is None else round(diff, 2),
        "gap_without_best": None if gap_wo_best is None else round(gap_wo_best, 2),
        "matchup_diff_pct": None if diff_pct is None else round(diff_pct, 4),
        "hits20": hits20,
        "n20": n20,
        "sim_line_hits": sim_line_hits, "sim_line_n": sim_line_n,
        "sim_line_rate": round(sim_line_hits / sim_line_n, 3) if sim_line_n else None,
        "oth_line_hits": oth_line_hits, "oth_line_n": oth_line_n,
        "oth_line_rate": round(oth_line_hits / oth_line_n, 3) if oth_line_n else None,
        "similar_game_ids": list(df["game_id"].to_numpy()[m]) if "game_id" in df else [],
        "situation_lift": round(situation_lift, 4) if situation_lift else None,
        # Role check (the NBA lesson: a similar-vs-other gap caused by a bigger role misleads):
        # how much more he played in the similar games than in the others (minutes, or NFL snap %).
        "role_gap": _role_gap(df, m),
    }


def _role_gap(df: pd.DataFrame, m) -> float | None:
    if "min" not in df:
        return None
    mins = df["min"].to_numpy(dtype=float)
    a, b = mins[m], mins[~m]
    if not len(a) or not len(b) or np.isnan(a).all() or np.isnan(b).all():
        return None
    return round(float(np.nanmean(a) - np.nanmean(b)), 1)


def emp_over(logs: pd.DataFrame, market: str, line: float, n: int = 40) -> float:
    """Smoothed share of his last n games over `line`."""
    vals = with_usual(logs, market)["stat"].tail(n)
    return (float((vals > line).sum()) + 1) / (len(vals) + 2)


def estimate_book(logs: pd.DataFrame, market: str, line: float, ladder: list[dict]) -> float | None:
    """Chance DK would likely price `line` at: take the nearest line DK does offer and shift its implied
    chance by how much his record changes between the two lines. None if DK offers nothing here."""
    priced = [r for r in ladder if r.get("over_odds") is not None]
    if not priced:
        return None
    near = min(priced, key=lambda r: abs(r["line"] - line))
    p = implied_prob(near["over_odds"]) + emp_over(logs, market, line) - emp_over(logs, market, near["line"])
    return min(max(p, 0.02), 0.98)


def edge_for(ctx, scorer, player_id: int, market: str, line: float, over_odds: float | None,
             est_book: float | None = None) -> dict:
    """Edge for one prop under one mismatch, using the scorer's similar_games hook if it has one."""
    cache = ctx.__dict__.setdefault("_edge_masks", {})
    lift = (getattr(scorer, "situation_lift", None) or {}).get(market, 0.0)
    lineup, pull = None, 0.0
    if hasattr(ctx, "model_logs"):           # NFL: only games that match this week's lineup
        from app.nfl.lineup import UNCERTAIN_PULL, describe
        exempt = frozenset(getattr(scorer, "lineup_exempt", ()) or ())
        from app.nfl.cautions import for_player, game_facts, total
        logs, info = ctx.model_logs(player_id, exempt, STAT_COL.get(market, market))
        lineup = describe(info, ctx.raw_player_logs(player_id), STAT_COL.get(market, market))
        # lineup unclear (too few games with this week's room): lean on the market. A QB change alone has its
        # own measured caution instead.
        if info.get("mode") == "unclear" and any(m["matters"] and m["role"] != "qb" for m in info.get("room", [])):
            pull = UNCERTAIN_PULL
        cautions = for_player(ctx, int(player_id), market, info)
        lift += total(cautions)
    else:
        logs = ctx.player_logs(player_id)
    nhl_cautions = None
    if sport.is_nhl():                        # NHL: measured cautions lower our chance (app/nhl/cautions.py)
        from app.nhl import cautions as nhl_c
        nhl_cautions = nhl_c.for_player(ctx, int(player_id), market)
        lift += nhl_c.total(nhl_cautions)
    key = (scorer.key, int(player_id), market if hasattr(ctx, "model_logs") else None)
    if key not in cache:
        if scorer.similar_games is not None:
            mask, label = scorer.similar_games(ctx, int(player_id), logs)
        else:
            dcache = ctx.__dict__.setdefault("_dpcts", {})
            if scorer.key not in dcache:
                dcache[scorer.key] = scorer.defense_pcts(ctx)
            mask, label = default_similar(dcache[scorer.key], logs,
                                          SIMILAR_LABEL.get(scorer.key, "games against the 10 teams weakest at defending this"))
        cache[key] = (set(logs.loc[mask.reindex(logs.index).fillna(False).astype(bool), "game_id"]), label)
    ids, label = cache[key]
    e = compute_edge(logs, market, line, over_odds, lambda df: df["game_id"].isin(ids), label, est_book, lift, pull)
    if lineup:
        e["lineup"] = lineup
    if nhl_cautions is not None:
        e["cautions"] = nhl_cautions
    if hasattr(ctx, "model_logs"):
        e["cautions"] = cautions
        gk = ("_game_facts", int(player_id))
        if gk not in ctx.__dict__:
            ctx.__dict__[gk] = game_facts(ctx, int(player_id))
        e["game"] = ctx.__dict__[gk]
    lkey = ("_last_season", scorer.key, int(player_id), market)
    if lkey not in ctx.__dict__:
        ctx.__dict__[lkey] = last_season_for(ctx, scorer, int(player_id), market)
    e["last_season"] = ctx.__dict__[lkey]
    fkey = ("_fit", scorer.key, int(player_id), market)
    if fkey not in ctx.__dict__:
        ctx.__dict__[fkey] = signal_fit(logs, market, ids, ctx.__dict__.get("_dpcts", {}).get(scorer.key)
                                        if scorer.similar_games is None else None)
    e.update(ctx.__dict__[fkey])
    return e


FIT_MIN_GAMES = 8


def signal_fit(logs: pd.DataFrame, market: str, similar_ids: set, dpcts: dict | None) -> dict:
    """How tightly his games follow the signal: Pearson r between his stat and the signal's x across every game
    this season. x = the opponent's defense percentile at this (right = softer) for team-tendency signals, or
    1/0 for "a game like tonight" (teammate out, their defender out), which makes r the point-biserial
    correlation, so both kinds land on the same -1..1 scale. Same fit line as the drawer's "See the fit" plot."""
    if logs is None or len(logs) < FIT_MIN_GAMES:
        return {"fit_r": None, "fit_n": int(0 if logs is None else len(logs))}
    col = STAT_COL[market]
    y = ((logs["pts"] + logs["reb"] + logs["ast"]) if col not in logs.columns else logs[col]).astype(float)
    if dpcts:
        x = logs["opp_abbr"].map(dpcts)
    else:
        x = logs["game_id"].isin(similar_ids).astype(float)
        n_like = int(x.sum())
        if n_like < FIT_MIN_GAMES:  # a handful of games like tonight makes r look stronger than it is
            return {"fit_r": None, "fit_n": int(len(x)), "fit_few": n_like}
    ok = x.notna()
    x, y = x[ok].astype(float), y[ok]
    if len(x) < FIT_MIN_GAMES or x.nunique() < 2 or y.nunique() < 2:
        return {"fit_r": None, "fit_n": int(len(x))}
    return {"fit_r": round(float(np.corrcoef(x, y)[0, 1]), 3), "fit_n": int(len(x))}


def season_split(logs: pd.DataFrame, market: str, similar_ids: set) -> dict | None:
    """Raw averages in the similar games vs his other games (no line math)."""
    if logs is None or logs.empty:
        return None
    col = STAT_COL[market]
    stat = (logs["pts"] + logs["reb"] + logs["ast"]) if col not in logs.columns else logs[col]
    stat = stat.astype(float)
    sim = logs["game_id"].isin(similar_ids)
    if not sim.any() or sim.all():
        return None
    a, b = float(stat[sim].mean()), float(stat[~sim].mean())
    return {"avg_similar": round(a, 2), "avg_other": round(b, 2), "matchup_diff": round(a - b, 2),
            "n_similar": int(sim.sum()), "n_other": int((~sim).sum())}


def last_season_for(ctx, scorer, player_id: int, market: str) -> dict | None:
    """Same mismatch split on last season's games, with the teams re-ranked on LAST season's numbers
    (last year's 10 fastest teams, not this year's). None for personnel mismatches (who was out
    last year says nothing about tonight) or when last season isn't cached."""
    if scorer.similar_games is not None:
        return None
    from app.config import PREV_SEASON
    from app.mismatches.base import PrevSeasonContext
    prev = ctx.__dict__.get("_prev_ctx")
    if prev is None:
        prev = ctx.__dict__["_prev_ctx"] = PrevSeasonContext(ctx.date_et)
    pcache = ctx.__dict__.setdefault("_prev_dpcts", {})
    if scorer.key not in pcache:
        try:
            pcache[scorer.key] = scorer.defense_pcts(prev)
        except Exception:  # noqa: BLE001  (last season not cached, or a table missing)
            pcache[scorer.key] = None
    dp = pcache[scorer.key]
    if not dp:
        return None
    logs = prev.player_logs(player_id)
    if logs.empty:
        return None
    mask = logs["opp_abbr"].map(dp).fillna(0) >= FRIENDLY_THIRD
    out = season_split(logs, market, set(logs.loc[mask, "game_id"]))
    if out:
        out["season"] = PREV_SEASON
    return out


def meets(tier: str, minimum: str) -> bool:
    """minimum: 'any' | 'lean' | 'solid' | 'strong'."""
    if minimum in (None, "", "any"):
        return True
    return TIER_RANK.get(tier, 0) >= TIER_RANK[minimum.capitalize()]
