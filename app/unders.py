"""The No side: Under picks (Kalshi "NO" contracts), NBA.

Every signal is a matchup: his skill against how much tonight's opponent gives up of it. An Over pick is a
strong player against one of the SOFTEST teams for that. The mirror is an Under: the same strong player
against one of the TOUGHEST teams for it (bottom third of the signal's defense percentiles), so the line,
which is set off his usual, should be too high.

We score it the same way as an Over, then turn it around:
    similar games = his games against the toughest third of teams for this signal
    our chance    = 1 - (our chance he goes over), where the market part of the blend is the No price
    book chance   = chance implied by the No / Under price
    edge          = our chance - book chance
    tier          = as for Overs, but he has to do WORSE against these teams than in his other games.

Leg dicts keep the app's one-price convention: `over_odds` is the price of THIS bet (the Under) and
`under_odds` the other side's, with side="under". Only signals that rank teams (no custom "games like
tonight" rule, e.g. teammate out) have a mirror; the NFL has no Unders yet.
"""
from __future__ import annotations

from app.config import ALT_ODDS_MAX, ALT_ODDS_MIN, QUALIFY_PCT
from app.edge import (STAT_NAME, compute_edge, fair_american, implied_prob, last_season_for, signal_fit,  # noqa: F401
                      tier_for)
from app.hitrates import YES_NO

TOUGH_THIRD = 1 / 3
TOUGH_LABEL = {
    "pnr": "games against the 10 teams that see the fewest pick-and-rolls",
    "roll": "games against the 10 teams that give up the fewest rolls to the rim",
    "rim": "games against the 10 teams that allow the fewest shots at the rim and free throws",
    "three": "games against the 10 teams that let opponents shoot the fewest threes",
    "reb": "games against the 10 best rebounding teams",
    "pace": "games against the 10 slowest teams",
    "playmaker": "games against the 10 teams that allow the fewest assists",
    "iso": "games against the 10 teams that face the fewest one-on-one plays",
    "transition": "games against the 10 teams that allow the fewest fast breaks",
    "post": "games against the 10 teams that face the fewest post-ups",
    "steal": "games against the 10 teams that give up the fewest steals",
    "block": "games against the 10 teams that get the fewest shots blocked",
    "stuff": "games against the 10 teams that give up the fewest rebounds and assists in slow games",
}


def has_mirror(scorer) -> bool:
    return scorer.similar_games is None


def tough_ok(res) -> bool:
    """A strong player (same bar as an Over) in one of tonight's toughest matchups for this signal."""
    if res is None or res.player_pct is None or res.defense_pct is None:
        return False
    if any(("outside rotation" in n) or ("ineligible" in n) for n in (res.notes or [])):
        return False
    return res.player_pct >= QUALIFY_PCT and res.defense_pct <= 1 - QUALIFY_PCT


def price_ok(p: dict) -> bool:
    u = p.get("under_odds")
    if u is None:
        return False
    return not p.get("is_alt") or ALT_ODDS_MIN <= u <= ALT_ODDS_MAX


def under_edge(ctx, scorer, player_id: int, market: str, line: float, under_odds: float) -> dict:
    cache = ctx.__dict__.setdefault("_dpcts", {})
    if scorer.key not in cache:
        cache[scorer.key] = scorer.defense_pcts(ctx)
    dpct = cache[scorer.key]
    logs = ctx.player_logs(player_id)
    tough = set(logs.loc[logs["opp_abbr"].map(dpct).fillna(1.0) <= TOUGH_THIRD, "game_id"])
    label = TOUGH_LABEL.get(scorer.key, "games against the 10 teams toughest on this")
    book_u = implied_prob(under_odds)
    over_equiv = fair_american(1 - book_u)          # so the market's part of the blend is the No price
    e = compute_edge(logs, market, line, over_equiv, lambda df: df["game_id"].isin(tough), label)
    if e.get("our_chance") is None:
        return {**e, "side": "under"}
    fk = ("_fit", scorer.key, int(player_id), market)
    if fk not in ctx.__dict__:
        ctx.__dict__[fk] = signal_fit(logs, market, tough, dpct)
    fit = dict(ctx.__dict__[fk])
    if fit.get("fit_r") is not None:
        fit["fit_r"] = -fit["fit_r"]               # Under: his numbers should FALL as the matchup gets tougher
    return flip(e, under_odds, market, line, fit)


def flip(e: dict, under_odds: float, market: str, line: float, fit: dict | None = None) -> dict:
    """An Over edge dict (computed on the tough games, priced at the No) -> the same dict for the Under."""
    our = 1 - e["our_chance"]
    book = implied_prob(under_odds)
    edge_pts = our - book
    n_sim = e.get("sim_line_n") or 0
    dpct = e.get("matchup_diff_pct")
    tier = tier_for(edge_pts, n_sim, -dpct if dpct is not None else None)

    def other(h, n):
        return None if h is None or n is None else n - h

    out = dict(e)
    out.update({
        "side": "under", "tier": tier, "our_chance": round(our, 4), "book_chance": round(book, 4),
        "edge_pts": round(edge_pts, 4), "edge_pct": round(edge_pts, 4), "fair_odds": fair_american(our),
        "edge": None if e.get("edge") is None else -e["edge"],
        "beats": other(e.get("beats"), e.get("n_similar")),
        "beats_all": other(e.get("beats_all"), e.get("n_all")),
        "hits20": other(e.get("hits20"), e.get("n20")),
        "sim_line_hits": other(e.get("sim_line_hits"), e.get("sim_line_n")),
        "oth_line_hits": other(e.get("oth_line_hits"), e.get("oth_line_n")),
        "last_season": None,
    })
    for k, hk, nk in (("beat_rate", "beats", "n_similar"), ("beat_rate_all", "beats_all", "n_all"),
                      ("sim_line_rate", "sim_line_hits", "sim_line_n"), ("oth_line_rate", "oth_line_hits", "oth_line_n")):
        out[k] = round(out[hk] / out[nk], 3) if out.get(nk) else None
    if fit:
        out.update(fit)
    out["summary"] = summary(out, market, line, under_odds)
    out["verdict"] = {
        "Strong": "Strong edge on the No: the price undersells how often he stays under.",
        "Solid": "Solid edge on the No: he stays under more often than the price says.",
        "Lean": "Slight edge on the No: a small one, or built on few games.",
        "None": "No edge on the No: the price already covers this matchup.",
    }[tier]
    if tier == "None" and e.get("matchup_diff") is not None and n_sim >= 2 and e["matchup_diff"] >= 0:
        out["verdict"] = (f"No edge: he's actually done better in {e['similar_label']} "
                          f"({e['avg_similar']:.1f} vs {e['avg_other']:.1f} in other games).")
    out["how"] = ("Our chance he stays under blends how he's done against these tough matchups, how often he's stayed "
                  "under this exact line lately, and the No price itself, so a few games can't swing it much.")
    return out


def summary(e: dict, market: str, line: float, under_odds: float) -> list[str]:
    stat, lab = STAT_NAME[market], e.get("similar_label")
    n20, u20 = e.get("n20") or 0, e.get("hits20") or 0
    if market in YES_NO:
        what = stat[:-1]
        s = [f"He's had a {what} in {e['usual']:.0%} of his last {e['usual_games']} games; "
             f"no {what} in {u20} of his last {n20}."]
        if e.get("avg_similar") is not None:
            s.append(f"In {lab} he got one {e['avg_similar']:.0%} of the time, vs {e['avg_other']:.0%} in his other games.")
    else:
        above = "above" if e["gap"] > 0 else "below"
        s = [f"The line ({line:g} {stat}) is {abs(e['gap']):.1f} {above} his {e['usual_games']}-game average "
             f"({e['usual']:.1f}). He's stayed under it in {u20} of his last {n20}."]
        if e.get("avg_similar") is not None and e.get("avg_other") is not None:
            s.append(f"In {lab} he averages {e['avg_similar']:.1f}, vs {e['avg_other']:.1f} in his other games "
                     f"({e['matchup_diff']:+.1f}), and stayed under this line {e['sim_line_hits']} of {e['sim_line_n']} times"
                     + (" (small sample)." if e.get("small_sample") else "."))
    s.append(f"We give the No a {e['our_chance']:.0%} chance; the {int(under_odds):+d} price implies {e['book_chance']:.0%}. "
             f"Edge: {e['edge_pts'] * 100:+.0f} points.")
    return s


def flip_rates(hr: dict) -> dict:
    """Hit rates vs the line (share OVER) -> share UNDER (lines end in .5, so no pushes)."""
    out = dict(hr)
    for n in (5, 10, 20):
        v = hr.get(f"l{n}")
        out[f"l{n}"] = None if v is None else round(1 - v, 4)
    return out
