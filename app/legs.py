"""Candidate legs: tonight's DK overs that qualify for the chosen mismatch, with hit rates.

CLI:  python -m app.legs                 # top 10 legs for every mismatch
      python -m app.legs --mismatch pnr  # one mismatch
"""
from __future__ import annotations

import argparse
import sys

from app import store
from app.config import MIN_AVG_MINUTES_L10, TOP_K
from app.hitrates import hit_rates
from app.mismatches import ORDER, Context, get

ALL_MARKETS = ["pts", "reb", "ast", "3pm", "pra"]
MARKET_LABEL = {"pts": "Points", "reb": "Rebounds", "ast": "Assists", "3pm": "3PT made", "pra": "Pts+Reb+Ast"}


def market_supported(res, market: str) -> bool:
    """For with/without splits (#7), the leg's own stat must have gone UP without the star.
    Looks for a metric labelled e.g. 'PTS/36 without vs with' / 'PRA/36 increase'; if none, allow."""
    prefix = {"pts": "PTS/36", "reb": "REB/36", "ast": "AST/36", "pra": "PRA/36"}.get(market)
    if not prefix:
        return True
    for m in res.player_metrics:
        if m.get("label", "").startswith(prefix) and m.get("value") is not None:
            return m["value"] > 0
    return True


def _scores(ctx: Context, key: str):
    cache = ctx.__dict__.setdefault("_score_cache", {})
    if key not in cache:
        cache[key] = get(key).score(ctx)
    return cache[key]


def build_legs(ctx: Context, mismatch: str, game_ids: list[str] | None = None,
               markets: list[str] | None = None, k: int = TOP_K) -> tuple[list[dict], dict]:
    """Return (legs sorted by mismatch score desc, diagnostics)."""
    scorer = get(mismatch)
    allowed = set(markets or ALL_MARKETS) & scorer.markets
    props = store.query("SELECT * FROM props WHERE player_id IS NOT NULL")
    if game_ids:
        props = [p for p in props if p["game_id"] in set(game_ids)]
    diag = {"props_in_games": len(props), "allowed_markets": sorted(allowed),
            "dropped_market": 0, "dropped_no_mismatch": 0, "dropped_minutes_or_out": 0}
    scores = _scores(ctx, mismatch)
    legs = []
    for p in props:
        if p["market"] not in allowed:
            diag["dropped_market"] += 1
            continue
        res = scores.get(int(p["player_id"]))
        if not res or not res.qualifies or not market_supported(res, p["market"]):
            diag["dropped_no_mismatch"] += 1
            continue
        logs = ctx.player_logs(p["player_id"])
        hr = hit_rates(logs, p["market"], p["line"], today=ctx.date_et)
        if ctx.is_out(p["player_id"]) or hr["avg_min_l10"] < MIN_AVG_MINUTES_L10:
            diag["dropped_minutes_or_out"] += 1
            continue
        legs.append({
            **p,
            "player_name": p["player_name_raw"],
            "mismatch": mismatch,
            "mismatch_score": round(res.score, 4),
            "player_pct": res.player_pct,
            "defense_pct": res.defense_pct,
            "reason": res.reason,
            "player_metrics": res.player_metrics,
            "defense_metrics": res.defense_metrics,
            "notes": res.notes,
            "injury_status": ctx.status.get(int(p["player_id"])),
            **hr,
        })
    legs.sort(key=lambda l: (-l["mismatch_score"], -(l["l10"] or 0)))
    diag["qualifying_legs"] = len(legs)
    return legs[:k], diag


def _fmt_rate(r, n):
    return "  -  " if r is None else f"{round(r * n)}/{n}" if n in (5, 10) else f"{r:.0%}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mismatch", choices=ORDER)
    ap.add_argument("--top", type=int, default=10)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    ctx = Context()
    print(f"Slate {ctx.date_et}: " + ", ".join(f"{g['away_abbr']}@{g['home_abbr']}" for g in ctx.games))
    for key in [args.mismatch] if args.mismatch else ORDER:
        s = get(key)
        legs, diag = build_legs(ctx, key)
        print(f"\n=== {s.label}  [{key}]  markets: {', '.join(sorted(s.markets))}")
        print(f"    {diag['qualifying_legs']} qualifying legs "
              f"(dropped: {diag['dropped_no_mismatch']} no mismatch, {diag['dropped_minutes_or_out']} minutes/out)")
        if not legs:
            print("    No props found for this mismatch tonight.")
        for l in legs[: args.top]:
            l5, l10, l20 = (_fmt_rate(l["l5"], l["l5_n"]), _fmt_rate(l["l10"], l["l10_n"]), _fmt_rate(l["l20"], 20))
            print(f"  {l['mismatch_score']:.2f}  {l['player_name']:<24} {l['team_abbr']} v {l['opp_abbr']}  "
                  f"{l['market']:>3} o{l['line']:<5} {l['over_odds']:+5d}  L5 {l5} L10 {l10} L20 {l20}")
            print(f"        {l['reason']}")


if __name__ == "__main__":
    main()
