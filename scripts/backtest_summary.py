"""Summarize data/raw/backtest/results_<season>.json from backtest_top_pick.py.

$1 flat on each pick at the Kalshi ask before tip. Kalshi's trading fee (about 0.07 * p * (1 - p) per $1
contract, rounded up to the cent) is shown separately.
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

CACHE = Path(__file__).resolve().parent.parent / "data" / "raw" / "backtest"


def implied(o: float) -> float:
    return 100 / (o + 100) if o > 0 else -o / (-o + 100)


def stats(picks: list[dict]) -> dict:
    n = len(picks)
    if not n:
        return {"n": 0}
    hits = sum(p["hit"] for p in picks)
    stake = sum(implied(p["odds"]) for p in picks)          # 1 contract each = cost p
    fee = sum(math.ceil(0.07 * implied(p["odds"]) * (1 - implied(p["odds"])) * 100) / 100 for p in picks)
    profit = sum(p["profit"] for p in picks)                 # $1 stake each
    return {"n": n, "hits": hits, "rate": hits / n, "book": sum(implied(p["odds"]) for p in picks) / n,
            "our": sum(p["our"] or 0 for p in picks) / n, "profit": profit, "roi": profit / n,
            "fee_roi": fee / stake if stake else 0}


def line(label: str, s: dict) -> str:
    if not s["n"]:
        return f"{label:<22} -"
    return (f"{label:<22} {s['hits']:>3}/{s['n']:<3} {s['rate']:6.1%}   price said {s['book']:5.1%}   "
            f"we said {s['our']:5.1%}   $1 each: {s['profit']:+7.2f}  ROI {s['roi']:+6.1%}  (fees ~{s['fee_roi']:.1%} of stake)")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    for season in sys.argv[1:] or ["current", "prev"]:
        f = CACHE / f"results_{season}.json"
        if not f.exists():
            continue
        days = json.loads(f.read_text())
        firsts = [d["top"][0] | {"date": d["date"]} for d in days if d["top"]]
        print(f"\n=== {season} season: {len(days)} slates, {len(firsts)} with a #1 pick "
              f"({firsts[0]['date'] if firsts else '-'} to {firsts[-1]['date'] if firsts else '-'})")
        print(line("#1 pick", stats(firsts)))
        for k in range(2, 6):
            print(line(f"#{k} pick", stats([d["top"][k - 1] for d in days if len(d["top"]) >= k])))
        print(line("#1-#3 together", stats([p for d in days for p in d["top"][:3]])))
        print("  #1 by bet type")
        for mk in ["pts", "reb", "ast", "3pm", "pra"]:
            print("   " + line(mk, stats([p for p in firsts if p["market"] == mk])))
        print("  #1 by price")
        for lab, lo, hi in [("favorite (-400..-150)", -400, -150), ("near even (-149..+150)", -149, 150),
                            ("plus money (+151..)", 151, 10_000)]:
            print("   " + line(lab, stats([p for p in firsts if lo <= p["odds"] <= hi])))
        print("   " + line("main line", stats([p for p in firsts if not p["alt"]])))
        print("   " + line("alt line", stats([p for p in firsts if p["alt"]])))
        print("  #1 by month")
        for m in sorted({p["date"][:7] for p in firsts}):
            print("   " + line(m, stats([p for p in firsts if p["date"].startswith(m)])))


if __name__ == "__main__":
    main()
