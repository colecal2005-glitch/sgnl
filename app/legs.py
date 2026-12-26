"""Candidate legs: tonight's DK overs that qualify for the chosen mismatch, with hit rates.

CLI:  python -m app.legs                 # top 10 legs for every mismatch
      python -m app.legs --mismatch pnr  # one mismatch
"""
from __future__ import annotations

import argparse
import sys
import threading
import time

from app import sport, store
from app.config import MIN_AVG_MINUTES_L10, TOP_K
from app.edge import TIER_RANK, edge_for, meets
from app.hitrates import hit_rates, use_last_played
from app.mismatches import ORDER, Context, get, markets as sport_markets
from app.unders import flip_rates, has_mirror, price_ok, tough_ok, under_edge

ALL_MARKETS = ["pts", "reb", "ast", "3pm", "pra", "stl", "blk", "dd2", "td3"]
MARKET_LABEL = {"pts": "Points", "reb": "Rebounds", "ast": "Assists", "3pm": "3PT made", "pra": "Pts+Reb+Ast",
                "stl": "Steals", "blk": "Blocks", "dd2": "Double-double", "td3": "Triple-double",
                "pass_yds": "Passing yards", "pass_td": "Passing TDs", "rush_yds": "Rushing yards",
                "rec_yds": "Receiving yards", "rec": "Receptions", "rr_yds": "Rush+Rec yards", "td": "Anytime TD",
                "goals": "Goals", "sog": "Shots on goal", "ppp": "Power-play points", "saves": "Saves"}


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


def leg_rank(l: dict) -> tuple:
    """Best first: edge tier, then edge size, then mismatch score."""
    return (-TIER_RANK.get(l["edge_tier"], 0), -l["edge_pct"], -l["mismatch_score"],
            l["player_id"], l["market"], l["line"])


def _scores(ctx: Context, key: str):
    cache = ctx.__dict__.setdefault("_score_cache", {})
    if key not in cache:
        cache[key] = get(key).score(ctx)
    return cache[key]


def top_groups(legs: list[dict], k: int) -> list[dict]:
    """Keep the legs of the first k (player, market) groups, in the order given.
    With alt lines a group holds several lines; without them this is just legs[:k]."""
    keep, out = set(), []
    for l in legs:
        g = (l["player_id"], l["market"])
        if g not in keep:
            if len(keep) >= k:
                continue
            keep.add(g)
        out.append(l)
    return out


def build_legs(ctx: Context, mismatch: str, game_ids: list[str] | None = None,
               markets: list[str] | None = None, k: int = TOP_K,
               include_alt: bool = True, min_edge: str = "any", include_under: bool = True) -> tuple[list[dict], dict]:
    """Return (legs sorted by edge, then mismatch score; diagnostics).

    min_edge filters on the line-relative edge tier (app/edge.py): any | lean | solid | strong.
    """
    scorer = get(mismatch)
    allowed = set(markets or sport_markets()) & scorer.markets
    market_ok = getattr(scorer, "market_ok", None)
    props = store.query("SELECT * FROM props WHERE player_id IS NOT NULL"
                        + ("" if include_alt else " AND COALESCE(is_alt, 0) = 0"))
    slate = {g["game_id"] for g in ctx.games}            # only this slate date's games
    props = [p for p in props if p["game_id"] in slate and (not game_ids or p["game_id"] in set(game_ids))]
    diag = {"props_in_games": len(props), "allowed_markets": sorted(allowed),
            "dropped_market": 0, "dropped_no_mismatch": 0, "dropped_minutes_or_out": 0, "dropped_edge": 0}
    scores = _scores(ctx, mismatch)
    legs = []
    for p in props:
        if p["market"] not in allowed:
            diag["dropped_market"] += 1
            continue
        res = scores.get(int(p["player_id"]))
        if not res or not res.qualifies or not market_supported(res, p["market"]) \
                or (market_ok and not market_ok(res, p["market"])):
            diag["dropped_no_mismatch"] += 1
            continue
        logs = ctx.player_logs_for(p["player_id"], p["market"]) if hasattr(ctx, "player_logs_for") \
            else ctx.player_logs(p["player_id"])
        hr = hit_rates(logs, p["market"], p["line"], today=ctx.date_et)
        use_last_played(hr, ctx, p["player_id"], ctx.date_et)
        if hasattr(ctx, "raw_player_logs"):      # NFL: the bars show every game, with QB / position / weather marks
            from app.edge import STAT_COL
            from app.nfl.gameflags import last20
            hr.update(last20(ctx, p["player_id"], STAT_COL.get(p["market"], p["market"])))
        if ctx.is_out(p["player_id"]) or hr["avg_min_l10"] < (MIN_AVG_MINUTES_L10 if not sport.is_nfl() else sport.tuning().min_role):
            diag["dropped_minutes_or_out"] += 1
            continue
        edge = edge_for(ctx, scorer, p["player_id"], p["market"], p["line"], p["over_odds"])
        if not meets(edge["tier"], min_edge):
            diag["dropped_edge"] += 1
            continue
        legs.append({
            **p,
            "side": "over",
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
            "edge": edge,
            "edge_tier": edge["tier"],
            "edge_pct": edge["edge_pct"] if edge["edge_pct"] is not None else -1.0,
            **hr,
        })
    if include_under and not sport.is_nfl() and has_mirror(scorer):
        legs += _under_legs(ctx, scorer, props, allowed, scores, min_edge, diag)
    legs.sort(key=leg_rank)
    diag["qualifying_legs"] = len(legs)
    diag["qualifying_alt_legs"] = sum(1 for l in legs if l.get("is_alt"))
    return top_groups(legs, k), diag


def _under_legs(ctx: Context, scorer, props: list[dict], allowed: set, scores: dict, min_edge: str,
                diag: dict) -> list[dict]:
    """The No side (app/unders.py): strong player, one of tonight's toughest matchups for the signal."""
    out = []
    for p in props:
        if p["market"] not in allowed or not price_ok(p):
            continue
        res = scores.get(int(p["player_id"]))
        if not tough_ok(res) or ctx.is_out(p["player_id"]):
            continue
        logs = ctx.player_logs(p["player_id"])
        hr = hit_rates(logs, p["market"], p["line"], today=ctx.date_et)
        use_last_played(hr, ctx, p["player_id"], ctx.date_et)
        if hr["avg_min_l10"] < MIN_AVG_MINUTES_L10:
            continue
        edge = under_edge(ctx, scorer, p["player_id"], p["market"], p["line"], p["under_odds"])
        if not meets(edge["tier"], min_edge):
            diag["dropped_edge"] += 1
            continue
        out.append({
            **p, "prop_id": f"{p['prop_id']}:u", "side": "under",
            "over_odds": p["under_odds"], "under_odds": p["over_odds"],   # over_odds = the price of THIS bet
            "player_name": p["player_name_raw"], "mismatch": scorer.key,
            "mismatch_score": round(res.score, 4), "player_pct": res.player_pct, "defense_pct": res.defense_pct,
            "reason": res.reason, "player_metrics": res.player_metrics, "defense_metrics": res.defense_metrics,
            "notes": res.notes, "injury_status": ctx.status.get(int(p["player_id"])),
            "edge": edge, "edge_tier": edge["tier"],
            "edge_pct": edge["edge_pct"] if edge.get("edge_pct") is not None else -1.0,
            **flip_rates(hr),
        })
    diag["qualifying_under_legs"] = len(out)
    return out


# The whole slate's legs per signal, reused until the data changes: a busy slate (2,000+ Kalshi lines, Overs and
# Unders) takes ~30s to score, and the sheet asks again on every load and filter change.
_LEG_CACHE: dict[tuple, tuple] = {}
_LEG_LOCKS: dict[tuple, threading.Lock] = {}
LEG_CACHE_TTL = 600


def _data_version() -> str:
    try:
        r = store.query("SELECT MAX(COALESCE(last_attempt, '')) || '|' || MAX(COALESCE(last_ok, '')) AS v FROM refresh_log")
        return (r[0]["v"] if r else "") or ""
    except Exception:  # noqa: BLE001
        return ""


def _cached_legs(ctx: Context, key: str, game_ids, markets, include_alt: bool, min_edge: str,
                 include_under: bool) -> tuple[list[dict], dict]:
    ck = (sport.get(), ctx.date_et, key, include_alt, include_under)
    ver = _data_version()

    def fresh(h):
        return h and h[0] == ver and time.monotonic() - h[1] <= LEG_CACHE_TTL

    hit = _LEG_CACHE.get(ck)
    if not fresh(hit):
        with _LEG_LOCKS.setdefault(ck, threading.Lock()):     # a second request waits for the build in progress
            hit = _LEG_CACHE.get(ck)
            if not fresh(hit):
                legs, diag = build_legs(ctx, key, None, None, k=10_000, include_alt=include_alt, min_edge="any",
                                        include_under=include_under)
                hit = _LEG_CACHE[ck] = (ver, time.monotonic(), legs, diag)
    _, _, legs, diag = hit
    allowed = set(markets or sport_markets()) & get(key).markets
    games = set(game_ids) if game_ids else None
    shown = [l for l in legs if l["market"] in allowed and (games is None or l["game_id"] in games)]
    kept = [dict(l) for l in shown if meets(l["edge_tier"], min_edge)]
    return kept, {**diag, "allowed_markets": sorted(allowed), "qualifying_legs": len(kept),
                  "dropped_edge": diag.get("dropped_edge", 0) + len(shown) - len(kept)}


def build_legs_multi(ctx: Context, mismatches: list[str], game_ids: list[str] | None = None,
                     markets: list[str] | None = None, k: int = TOP_K,
                     include_alt: bool = True, min_edge: str = "any", include_under: bool = True) -> tuple[list[dict], dict]:
    """Union of legs across several mismatches. A prop qualifies if ANY selected mismatch justifies it.

    A prop justified by more than one keeps the mismatch with the best edge as the primary
    (mismatch / mismatch_score / reason) and lists every qualifying one in `mismatches`.
    """
    mismatches = list(dict.fromkeys(mismatches))  # dedupe, keep order
    merged: dict[str, dict] = {}
    per: dict[str, dict] = {}
    for key in mismatches:
        legs, diag = _cached_legs(ctx, key, game_ids, markets, include_alt, min_edge, include_under)
        per[key] = {"qualifying_legs": diag["qualifying_legs"], "allowed_markets": diag["allowed_markets"],
                    "dropped_edge": diag["dropped_edge"]}
        s = get(key)
        for leg in legs:
            just = {"key": key, "label": s.label, "group": s.group, "score": leg["mismatch_score"],
                    "player_pct": leg["player_pct"], "defense_pct": leg["defense_pct"], "reason": leg["reason"],
                    "plain": s.plain, "edge_tier": leg["edge_tier"], "edge_pct": leg["edge_pct"],
                    "edge": leg["edge"]["edge"], "similar_label": leg["edge"].get("similar_label")}
            cur = merged.get(leg["prop_id"])
            if cur is None:
                merged[leg["prop_id"]] = {**leg, "mismatches": [just]}
            else:
                cur["mismatches"].append(just)
                if leg_rank(leg) < leg_rank(cur):
                    merged[leg["prop_id"]] = {**leg, "mismatches": cur["mismatches"]}
    out = list(merged.values())
    for leg in out:
        leg["mismatches"].sort(key=lambda j: (j["key"] != leg["mismatch"], -j["edge_pct"]))
    out.sort(key=leg_rank)
    diag = {
        "mismatches": mismatches,
        "per_mismatch": per,
        "props_in_games": len([p for p in store.query("SELECT game_id FROM props WHERE player_id IS NOT NULL")
                               if p["game_id"] in {g["game_id"] for g in ctx.games}
                               and (not game_ids or p["game_id"] in set(game_ids))]),
        "qualifying_legs": len(out),
        "dropped_edge": sum(v["dropped_edge"] for v in per.values()),
        "min_edge": min_edge,
        "qualifying_alt_legs": sum(1 for l in out if l.get("is_alt")),
        "include_alt": include_alt,
    }
    return top_groups(out, k), diag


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
        legs, diag = build_legs(ctx, key, include_alt=False)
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
