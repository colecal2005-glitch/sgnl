"""Parlay search: combine candidate legs and rank by closeness to the user's targets.

CLI:  python -m app.search --mismatch pnr --odds 500 --legs 3 [--l5 4 --l10 7 --l20 0.6] [--same-game]
"""
from __future__ import annotations

import argparse
import math
import sys
from itertools import combinations
from math import comb

import numpy as np

from app.config import (REC_MAX_ODDS, REC_MIN_CHANCE, REC_MIN_DIFF_PCT, REC_MIN_HIT20, REC_MIN_ODDS, REC_MIN_TIER,
                        REC_TOP_PICKS, SINGLES_MAX, BM_MIN_GAMES, BM_MIN_DIFF_PCT, BM_MIN_BEAT_RATE,
                        BM_MAX, EDGE_SHRINK_GAMES)
from app.config import DEFAULT_MIN_EDGE, EDGE_TARGET_PTS, N_RESULTS, TOP_K, W_EDGE, W_HIT, W_LEGS, W_ODDS
from app.legs import ALL_MARKETS, build_legs_multi
from app.mismatches import ORDER, Context, context as sport_context, markets as sport_markets

MAX_COMBOS_PER_SIZE = 300_000   # above this, shrink the leg pool for that size (prune)
MIN_LEGS, MAX_LEGS = 2, 7


# ---------------------------------------------------------------- odds math
def american_to_decimal(a: float) -> float:
    if a == 0:
        raise ValueError("American odds cannot be 0")
    return 1 + a / 100 if a > 0 else 1 + 100 / abs(a)


def decimal_to_american(d: float) -> int:
    if d <= 1:
        raise ValueError("decimal odds must be > 1")
    return round((d - 1) * 100) if d >= 2 else round(-100 / (d - 1))


def hit_targets(target_hit: dict) -> dict[str, float]:
    """{'l5': 4, 'l10': 7, 'l20': 0.60} -> fractions {'l5': .8, 'l10': .7, 'l20': .6}.
    l5/l10 are counts (x/5, x/10); l20 is a fraction, or a percent if > 1."""
    out = {}
    for key, n in (("l5", 5), ("l10", 10), ("l20", 20)):
        v = target_hit.get(key)
        if v is None:
            continue
        v = float(v)
        out[key] = v / 100 if key == "l20" and v > 1 else (v / n if key != "l20" else v)
    return out


def leg_shortfall(leg: dict, targets: dict[str, float]) -> float:
    """Mean over L5/L10/L20 of max(0, target - leg rate). Missing rate counts as 0."""
    if not targets:
        return 0.0
    return sum(max(0.0, t - (leg.get(k) or 0.0)) for k, t in targets.items()) / len(targets)


def closeness(distance: float) -> int:
    """0-100, 100 = perfect match on every target."""
    return round(100 * math.exp(-distance))


def distance(ln_d: float, n: int, mean_shortfall: float, ln_target: float, target_legs: int) -> float:
    return W_ODDS * abs(ln_d - ln_target) + W_LEGS * abs(n - target_legs) + W_HIT * mean_shortfall


# ---------------------------------------------------------------- search
def _valid_mask(idx: np.ndarray, player: np.ndarray, game: np.ndarray, same_game: bool) -> np.ndarray:
    """idx: (m, n) leg indices. One leg per player; optionally all legs from one game."""
    p = np.sort(player[idx], axis=1)
    ok = (p[:, 1:] != p[:, :-1]).all(axis=1)
    if same_game:
        g = game[idx]
        ok &= (g == g[:, :1]).all(axis=1)
    return ok


def pool_order(legs: list[dict], ln_d: np.ndarray, short: np.ndarray, mscore: np.ndarray,
               ln_target: float, target_legs: int) -> np.ndarray:
    """Order legs for pruning so the pool stays diverse across players.

    Each player's options (markets, main + alt lines) are ranked by how well that single leg fits:
    odds near the per-leg share of the target (ln target / legs) and small hit-rate shortfall.
    Then players are interleaved round-robin (players with the best mismatch score first), so when
    the pool must be cut, every player keeps their best-fitting line before anyone gets a second.
    """
    ideal = ln_target / max(target_legs, 1)
    fit = W_ODDS * np.abs(ln_d - ideal) + W_HIT * short
    by_player: dict = {}
    for i, l in enumerate(legs):
        by_player.setdefault(l["player_id"], []).append(i)
    for opts in by_player.values():
        opts.sort(key=lambda i: (fit[i], -mscore[i]))
    players = sorted(by_player, key=lambda p: -max(mscore[i] for i in by_player[p]))
    order, r = [], 0
    while len(order) < len(legs):
        for p in players:
            if r < len(by_player[p]):
                order.append(by_player[p][r])
        r += 1
    return np.array(order)


def leg_edge(l: dict) -> float:
    e = l.get("edge")
    v = e.get("edge_pts") if isinstance(e, dict) else None
    return float(v) if v is not None else 0.0


def parlay_chances(chosen: list[dict]) -> dict:
    """Our estimated chance that every leg hits, the price's chance, and expected profit per $1.
    Legs are treated as independent (rough; same-game legs are correlated)."""
    our = math.prod((l.get("edge") or {}).get("our_chance") or 0 for l in chosen)
    book = math.prod((l.get("edge") or {}).get("book_chance") or 0 for l in chosen)
    dec = math.prod(american_to_decimal(l["over_odds"]) for l in chosen)
    return {"parlay_our_chance": round(our, 4), "parlay_book_chance": round(book, 4),
            "parlay_expected_roi": round(our * dec - 1, 4)}


def _best_parlay(legs: list[dict], target_odds: float, target_legs: int, targets: dict,
                 same_game_only: bool) -> tuple | None:
    """Single best (lowest-distance) parlay from `legs`, or None. Returns (D, -avg_edge, idx)."""
    if len(legs) < MIN_LEGS:
        return None
    ln_target = math.log(american_to_decimal(target_odds))
    ln_d = np.array([math.log(american_to_decimal(l["over_odds"])) for l in legs])
    short = np.array([leg_shortfall(l, targets) for l in legs])
    edge = np.array([leg_edge(l) for l in legs])
    eshort = np.maximum(0.0, EDGE_TARGET_PTS - edge)
    mscore = np.array([l["mismatch_score"] for l in legs])
    pids = {pid: i for i, pid in enumerate(sorted({l["player_id"] for l in legs}))}
    player = np.array([pids[l["player_id"]] for l in legs])
    gids = {g: i for i, g in enumerate(sorted({l["game_id"] for l in legs}))}
    game = np.array([gids[l["game_id"]] for l in legs])

    order = pool_order(legs, ln_d, short + eshort, mscore + edge, ln_target, target_legs)

    # Largest parlay that can exist: distinct players overall, or within the best single game.
    if same_game_only:
        feasible = max(len(set(player[game == g])) for g in set(game.tolist()))
    else:
        feasible = len(set(player.tolist()))
    sizes = sorted({max(MIN_LEGS, min(MAX_LEGS, s)) for s in (target_legs - 1, target_legs, target_legs + 1)})
    sizes = [n for n in sizes if n <= feasible]
    if not sizes and feasible >= MIN_LEGS:
        sizes = list(range(max(MIN_LEGS, feasible - 1), feasible + 1))
    best = None
    for n in sizes:
        k = len(legs)
        while k > n and comb(k, n) > MAX_COMBOS_PER_SIZE:
            k -= 1
        if k < n:
            continue
        pool = order[:k]
        idx = np.fromiter((i for c in combinations(pool, n) for i in c), dtype=np.int32).reshape(-1, n)
        idx = idx[_valid_mask(idx, player, game, same_game_only)]
        if not len(idx):
            continue
        D = (W_ODDS * np.abs(ln_d[idx].sum(1) - ln_target)
             + W_LEGS * abs(n - target_legs)
             + W_HIT * short[idx].mean(1)
             + W_EDGE * eshort[idx].mean(1))
        avg_e = edge[idx].mean(1)
        t = np.lexsort((-avg_e, D))[0]
        cand = (float(D[t]), -float(avg_e[t]), tuple(int(i) for i in idx[t]))
        if best is None or cand < best:
            best = cand
    return best


def search(legs: list[dict], target_odds: float, target_legs: int, target_hit: dict,
           same_game_only: bool = False, n_results: int = N_RESULTS) -> list[dict]:
    """Up to n_results parlays, each the closest to the targets among players not already used.

    No repeats: once a player is in a parlay, none of his legs (any market, any line) can appear in
    a later one, so every pick fills exactly one parlay.
    """
    targets = hit_targets(target_hit)
    ln_target = math.log(american_to_decimal(target_odds))
    remaining = list(legs)
    out = []
    while len(out) < n_results:
        found = _best_parlay(remaining, target_odds, target_legs, targets, same_game_only)
        if found is None:
            break
        D, neg_e, idx = found
        chosen = [remaining[i] for i in idx]
        used = {l["player_id"] for l in chosen}
        remaining = [l for l in remaining if l["player_id"] not in used]
        dec = math.prod(american_to_decimal(l["over_odds"]) for l in chosen)
        avg_hit = {k: float(np.mean([l.get(k) or 0.0 for l in chosen])) for k in ("l5", "l10", "l20")}
        tiers = [l.get("edge_tier", "None") for l in chosen]
        out.append({
            "legs": chosen,
            "n_legs": len(chosen),
            "decimal_odds": round(dec, 3),
            "american_odds": decimal_to_american(dec),
            "odds_note": "approx.: product of single-leg prices; DK's same-game price can differ",
            "distance": round(D, 4),
            "closeness": closeness(D),
            "avg_mismatch": round(float(np.mean([l["mismatch_score"] for l in chosen])), 4),
            "avg_edge_pts": round(-neg_e, 4),
            "edge_tiers": {t: tiers.count(t) for t in ("Strong", "Solid", "Lean", "None") if t in tiers},
            **parlay_chances(chosen),
            "misses": {
                "odds": {"actual": decimal_to_american(dec), "target": int(target_odds),
                         "log_gap": round(math.log(dec) - ln_target, 3)},
                "legs": {"actual": len(chosen), "target": target_legs},
                "hit": {k: {"actual": round(avg_hit[k], 3), "target": round(targets[k], 3)}
                        for k in targets},
            },
        })
    return out


def expected_roi(l: dict) -> float:
    """Expected profit per $1 on this leg alone, using our chance: p * decimal - 1."""
    p = (l.get("edge") or {}).get("our_chance") or 0.0
    return p * american_to_decimal(l["over_odds"]) - 1


def rec_score(l: dict) -> float:
    """Ranking for Today's best picks: hit history at tonight's line, how much better he does against
    these teams than in his other games, and the edge over the price."""
    e = l.get("edge") or {}
    n20, h20 = e.get("n20") or 0, e.get("hits20") or 0
    hit = (h20 + 1) / (n20 + 2)                                  # smoothed last-20 hit rate
    diff = max(0.0, min(0.5, _diff_pct(l)))  # matchup gap as share of the line
    return hit + 0.5 * diff + leg_edge(l)


def recommended_pool(legs: list[dict]) -> list[dict]:
    from app.edge import meets

    def hit20(l):
        e = l.get("edge") or {}
        return (e.get("hits20") or 0) / max(e.get("n20") or 0, 1)

    return [l for l in legs
            if REC_MIN_ODDS <= l["over_odds"] <= REC_MAX_ODDS
            and hit20(l) >= REC_MIN_HIT20
            and _diff_pct(l) > REC_MIN_DIFF_PCT
            and ((l.get("edge") or {}).get("our_chance") or 0) >= REC_MIN_CHANCE
            and meets(l.get("edge_tier", "None"), REC_MIN_TIER)
            and expected_roi(l) > 0
            and not l.get("stale")                                         # hasn't played lately
            and l.get("injury_status") not in ("Questionable", "Doubtful")]


def top_picks(legs: list[dict], n: int) -> list[dict]:
    """Best single picks for 'Today's best picks': one per player, ranked by expected profit."""
    out, seen = [], set()
    for l in sorted(recommended_pool(legs), key=lambda l: (-rec_score(l), -leg_edge(l))):
        if l["player_id"] in seen:
            continue
        seen.add(l["player_id"])
        out.append({**l, "expected_roi": round(expected_roi(l), 4), "rec_score": round(rec_score(l), 4)})
        if len(out) == n:
            break
    return out


def _with_scores(l: dict) -> dict:
    return {**l, "expected_roi": round(expected_roi(l), 4), "rec_score": round(rec_score(l), 4)}


def singles(legs: list[dict], n: int = SINGLES_MAX) -> list[dict]:
    """Singles browse: one row per player + bet type (his best-edge line; the UI can move the line).
    Every leg that passed the minimum-edge filter is eligible; injured/stale players stay, with badges."""
    out, seen = [], set()
    for l in sorted(legs, key=lambda l: (-leg_edge(l), -((l.get("edge") or {}).get("our_chance") or 0))):
        g = (l["player_id"], l["market"])
        if g in seen:
            continue
        seen.add(g)
        out.append(_with_scores(l))
        if len(out) == n:
            break
    return out


def _diff_pct(l: dict) -> float:
    """His matchup gap as a share of the line, pointed the way his pick needs it (an Under wants it negative)."""
    d = (l.get("edge") or {}).get("matchup_diff_pct") or 0.0
    return -d if l.get("side") == "under" else d


def mismatch_proof(l: dict) -> float:
    """How strongly the backtest shows a real matchup difference: the gap between his average vs these
    teams and in other games (as a share of the line), discounted for small samples."""
    e = l.get("edge") or {}
    n = e.get("n_similar") or 0
    return _diff_pct(l) * n / (n + EDGE_SHRINK_GAMES)


def is_true_mismatch(l: dict) -> bool:
    from app.edge import meets
    e = l.get("edge") or {}
    n = e.get("n_similar") or 0
    from app import sport
    if sport.is_nfl() and (e.get("gap_without_best") or 0) <= 0:
        return False            # NFL: a gap that one big game made isn't validated
    return (leg_edge(l) > 0 and meets(l.get("edge_tier", "None"), "solid")
            and not l.get("stale") and l.get("injury_status") not in ("Questionable", "Doubtful")
            and n >= BM_MIN_GAMES
            and _diff_pct(l) >= BM_MIN_DIFF_PCT
            and (e.get("beats") or 0) / max(n, 1) >= BM_MIN_BEAT_RATE)


def best_mismatches(legs: list[dict], n: int = BM_MAX) -> list[dict]:
    """Best mismatches browse: singles where the backtest proves the matchup matters (is_true_mismatch),
    one per player + bet type, strongest proof first."""
    out, seen = [], set()
    for l in sorted((l for l in legs if is_true_mismatch(l)), key=lambda l: (-mismatch_proof(l), -leg_edge(l))):
        g = (l["player_id"], l["market"])
        if g in seen:
            continue
        seen.add(g)
        out.append({**_with_scores(l), "mismatch_proof": round(mismatch_proof(l), 4)})
        if len(out) == n:
            break
    return out


def best_value(legs: list[dict], n_legs: int, same_game_only: bool = False,
               n_results: int = N_RESULTS, rank_by: str = "edge") -> list[dict]:
    """'Best value' mode: ignore odds/hit targets and stack the biggest edges.

    rank_by="edge"   (Best value): edge tier, then edge size (our chance - the price's chance), then our chance.
    rank_by="safest" (Safest):     only legs that still beat their price; ranked by our chance of hitting,
                                   then edge. Favors short-priced legs we think are even likelier than priced.
    rank_by="recommended" (Today's best picks): Solid-or-better edges at everyday prices
                                   (REC_MIN_ODDS..REC_MAX_ODDS, our chance >= REC_MIN_CHANCE), ranked by
                                   expected profit per $1 = our chance x decimal odds - 1.
    Parlay 1 takes the best n_legs players, parlay 2 the next best, and so on; a player is used once.
    With same_game_only, each parlay is anchored on the best remaining leg and filled from its game.
    """
    from app.edge import TIER_RANK

    def key(l):
        e = l.get("edge") or {}
        if rank_by == "safest":
            return (-(e.get("our_chance") or 0), -leg_edge(l))
        if rank_by == "recommended":
            return (-rec_score(l), -leg_edge(l))
        return (-TIER_RANK.get(l.get("edge_tier", "None"), 0), -leg_edge(l), -(e.get("our_chance") or 0))

    if rank_by == "safest":
        legs = [l for l in legs if leg_edge(l) > 0]
    if rank_by == "recommended":
        legs = recommended_pool(legs)
    ranked = sorted(legs, key=key)
    used: set = set()
    out = []
    n_legs = max(MIN_LEGS, min(MAX_LEGS, int(n_legs)))
    while len(out) < n_results:
        pool = [l for l in ranked if l["player_id"] not in used]
        if not pool:
            break
        if same_game_only:
            pool = [l for l in pool if l["game_id"] == pool[0]["game_id"]]
        chosen, seen = [], set()
        for l in pool:
            if l["player_id"] in seen:
                continue
            chosen.append(l)
            seen.add(l["player_id"])
            if len(chosen) == n_legs:
                break
        if len(chosen) < MIN_LEGS:
            if same_game_only:          # this game is exhausted; drop its players and try the next game
                used |= {l["player_id"] for l in pool}
                continue
            break
        used |= seen
        dec = math.prod(american_to_decimal(l["over_odds"]) for l in chosen)
        tiers = [l.get("edge_tier", "None") for l in chosen]
        avg_hit = {k: float(np.mean([l.get(k) or 0.0 for l in chosen])) for k in ("l5", "l10", "l20")}
        out.append({
            "legs": chosen,
            "n_legs": len(chosen),
            "decimal_odds": round(dec, 3),
            "american_odds": decimal_to_american(dec),
            "odds_note": "approx.: product of single-leg prices; DK's same-game price can differ",
            "closeness": None,
            "distance": None,
            "avg_mismatch": round(float(np.mean([l["mismatch_score"] for l in chosen])), 4),
            "avg_edge_pts": round(float(np.mean([leg_edge(l) for l in chosen])), 4),
            "edge_tiers": {t: tiers.count(t) for t in ("Strong", "Solid", "Lean", "None") if t in tiers},
            **parlay_chances(chosen),
            "misses": {"legs": {"actual": len(chosen), "target": n_legs},
                       "hit": {k: {"actual": round(v, 3)} for k, v in avg_hit.items()}},
        })
    return out


def requested_mismatches(req: dict) -> list[str]:
    """Accept `mismatches: [...]` (new) and/or legacy `mismatch: "pnr"`."""
    keys = list(req.get("mismatches") or [])
    if req.get("mismatch"):
        keys = [req["mismatch"], *keys]
    keys = list(dict.fromkeys(keys))
    if not keys:
        raise ValueError("pick at least one mismatch")
    return keys


def board_legs(date_et: str) -> set[tuple[int, str, float]]:
    """(player, market, line) for every leg on My Board for this slate: singles and parlay legs alike."""
    from app import board, store
    board.init()
    rows = store.query("SELECT DISTINCT g.player_id, g.market, g.line FROM board_leg g JOIN board_entry e ON e.id=g.entry_id "
                       "WHERE e.slate_date=?", (date_et,))
    return {(int(r["player_id"]), r["market"], float(r["line"])) for r in rows}


def build(req: dict, ctx: Context | None = None) -> dict:
    """Full pipeline for /api/build. req keys as in the brief section 7, plus `mismatches: [...]`."""
    ctx = ctx or sport_context()
    keys = requested_mismatches(req)
    positions_only = bool(req.get("positions_only"))
    if positions_only:
        # Build only from what's already on My Board for this slate: every signal, line and market, any edge,
        # so a position isn't dropped by today's sheet filters.
        from app.mismatches import order as sport_order
        keys = sport_order()
    all_legs, diag = build_legs_multi(ctx, keys, None if positions_only else (req.get("game_ids") or None),
                                  sport_markets() if positions_only else (req.get("markets") or sport_markets()), k=10_000,
                                  include_alt=True if positions_only else bool(req.get("include_alt", True)),
                                  min_edge="any" if positions_only else (req.get("min_edge") or DEFAULT_MIN_EDGE))
    n_positions = None
    if positions_only:
        held = board_legs(ctx.date_et)
        n_positions = len(held)
        all_legs = [l for l in all_legs if (l["player_id"], l["market"], float(l["line"])) in held]
    from app.legs import top_groups
    legs = top_groups(all_legs, TOP_K)          # parlay search works on the best groups only (speed)
    if req.get("same_game_only") and legs:
        # pre-filter: only games that can supply at least 2 distinct players
        from collections import defaultdict
        players = defaultdict(set)
        for l in legs:
            players[l["game_id"]].add(l["player_id"])
        legs = [l for l in legs if len(players[l["game_id"]]) >= 2]
    mode = req.get("target_mode") or "targets"
    picks = []
    if mode == "singles":
        mode = "recommended"                     # legacy: singles are now always returned below
    if mode in ("best_value", "safest", "recommended"):
        parlays = best_value(legs, int(req.get("target_legs", 3)), bool(req.get("same_game_only")),
                             rank_by={"safest": "safest", "recommended": "recommended"}.get(mode, "edge"))
        if mode == "recommended":
            picks = top_picks(legs, REC_TOP_PICKS)
    else:
        parlays = search(legs, req.get("target_odds", 500), int(req.get("target_legs", 3)),
                         req.get("target_hit", {}), bool(req.get("same_game_only")))
    if mode != "best_value":
        # Our estimated chance that the whole parlay hits is the headline number: likeliest first.
        parlays.sort(key=lambda p: -(p.get("parlay_our_chance") or 0))
    for l in legs:
        l["rec_score"] = round(rec_score(l), 4)
    message = ""
    min_edge = diag.get("min_edge", "any")
    if not diag.get("qualifying_legs") and diag.get("dropped_edge"):
        message = (f"{diag['dropped_edge']} props fit the mismatch, but none had a "
                   f"{'positive' if min_edge == 'lean' else min_edge} edge against tonight's price. "
                   "Lower the minimum edge, or add mismatches or games.")
    elif not diag.get("qualifying_legs"):
        message = ("No props found for this mismatch tonight. Try another mismatch or add games."
                   if len(keys) == 1 else
                   "No props found for any of these mismatches tonight. Add mismatches or games.")
    elif not parlays:
        message = ("Not enough qualifying legs to combine "
                   f"({diag['qualifying_legs']} found{', same-game only' if req.get('same_game_only') else ''}). "
                   "Try more games, more bet types, or turn off same-game only.")
    if positions_only and not parlays:
        message = ("You have no positions for this slate yet. Add some with + Pos first." if not n_positions else
                   f"Only {len({l['player_id'] for l in legs})} of your {n_positions} positions could be priced tonight; "
                   "a parlay needs at least 2 different players" + (" in the same game." if req.get("same_game_only") else "."))
    if mode == "recommended" and legs and not parlays and not picks:
        message = ("Nothing cleared the bar for today's best picks (a Solid edge at a price between "
                   f"{REC_MIN_ODDS} and +{REC_MAX_ODDS}). Try Best value, or add mismatches or games.")
    return {"parlays": parlays, "candidate_legs": len(legs), "diagnostics": diag, "message": message,
            "mode": mode, "top_picks": picks, "positions_only": positions_only, "n_positions": n_positions, "singles": singles(all_legs), "best_mismatches": best_mismatches(all_legs)}


# ---------------------------------------------------------------- CLI
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mismatch", required=True,
                    help=f"one or more, comma-separated: {','.join(ORDER)}")
    ap.add_argument("--odds", type=float, default=500)
    ap.add_argument("--legs", type=int, default=3)
    ap.add_argument("--l5", type=float, default=4)
    ap.add_argument("--l10", type=float, default=7)
    ap.add_argument("--l20", type=float, default=0.60)
    ap.add_argument("--same-game", action="store_true")
    ap.add_argument("--no-alt", action="store_true", help="main lines only")
    ap.add_argument("--markets", default=",".join(ALL_MARKETS))
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    keys = [k.strip() for k in args.mismatch.split(",") if k.strip()]
    bad = [k for k in keys if k not in ORDER]
    if bad:
        ap.error(f"unknown mismatch {', '.join(bad)}; choose from {', '.join(ORDER)}")
    res = build({"mismatches": keys, "target_odds": args.odds, "target_legs": args.legs,
                 "target_hit": {"l5": args.l5, "l10": args.l10, "l20": args.l20},
                 "same_game_only": args.same_game, "markets": args.markets.split(","),
                 "include_alt": not args.no_alt})
    print(f"{res['candidate_legs']} candidate legs")
    if res["message"]:
        print(res["message"])
    for i, p in enumerate(res["parlays"], 1):
        m = p["misses"]
        hit = "  ".join(f"{k.upper()} {v['actual']:.0%}/{v['target']:.0%}" for k, v in m["hit"].items())
        print(f"\n#{i}  closeness {p['closeness']}  odds {p['american_odds']:+d} approx. (target {m['odds']['target']:+d})  "
              f"legs {p['n_legs']}/{m['legs']['target']}  hit {hit}")
        for l in p["legs"]:
            print(f"   {l['player_name']:<22} {l['market']:>3} o{l['line']:<5} {l['over_odds']:+5d}{' ALT' if l.get('is_alt') else '    '} "
                  f"L5 {l['l5'] or 0:.0%} L10 {l['l10'] or 0:.0%} L20 {l['l20'] or 0:.0%}  S={l['mismatch_score']:.2f}")
            for j in l.get("mismatches") or [{"key": l["mismatch"], "reason": l["reason"]}]:
                print(f"      [{j['key']}] {j['reason']}")


if __name__ == "__main__":
    main()
