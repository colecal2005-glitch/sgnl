import math
from collections import Counter

from app.search import value_parlays


def _leg(pid, odds, chance):
    return {"player_id": pid, "game_id": pid % 3, "market": "pts", "line": 10.5, "over_odds": odds,
            "edge": {"our_chance": chance}, "edge_tier": "Solid", "mismatch_score": 0.1,
            "l5": 0.6, "l10": 0.6, "l20": 0.6}


def _legs():
    # A spread of prices so 2-, 3- and 4-leg combos can all land near +500.
    prices = [150, 140, 130, 120, 110, 100, -105, -110, -115, -120, 160, 170]
    return [_leg(i, o, 0.5 + 0.08 * (100 / (abs(o) + 100))) for i, o in enumerate(prices)]


def test_ignore_targets_gives_2_3_4_leg_sections_near_500():
    # Your own targets (+5000, 10/10) are ignored: the sections aim at +500 instead.
    ps, _ = value_parlays(_legs(), 5000, 3, {"l5": 5, "l10": 10, "l20": 1.0}, ignore_targets=True)
    sizes = Counter(p["n_legs"] for p in ps)
    assert set(sizes) == {2, 3, 4}
    assert all(p["parlay_our_chance"] * p["decimal_odds"] > 1 for p in ps)     # all expected to profit
    avg_dec = sum(p["decimal_odds"] for p in ps) / len(ps)
    assert abs(math.log(avg_dec / 6.0)) < math.log(1.6)                          # averages around +500
    uses = Counter(l["player_id"] for p in ps for l in p["legs"])
    assert max(uses.values()) <= 2
    assert len({frozenset(l["player_id"] for l in p["legs"]) for p in ps}) == len(ps)
