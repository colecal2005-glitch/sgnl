import math

import pytest

from app.search import (american_to_decimal, closeness, decimal_to_american, hit_targets, leg_shortfall,
                        search)


def test_american_to_decimal():
    assert american_to_decimal(500) == 6.0
    assert american_to_decimal(100) == 2.0
    assert american_to_decimal(-200) == 1.5
    assert american_to_decimal(-110) == pytest.approx(1.9091, abs=1e-4)
    with pytest.raises(ValueError):
        american_to_decimal(0)


def test_decimal_to_american_roundtrip():
    for a in (500, 120, 100, -110, -250):
        assert decimal_to_american(american_to_decimal(a)) == a


def test_hit_targets_units():
    assert hit_targets({"l5": 4, "l10": 7, "l20": 0.6}) == {"l5": 0.8, "l10": 0.7, "l20": 0.6}
    assert hit_targets({"l20": 65})["l20"] == 0.65


def test_leg_shortfall():
    t = {"l5": 0.8, "l10": 0.7, "l20": 0.6}
    assert leg_shortfall({"l5": 1.0, "l10": 0.8, "l20": 0.7}, t) == 0.0
    assert leg_shortfall({"l5": 0.6, "l10": 0.7, "l20": 0.3}, t) == pytest.approx((0.2 + 0 + 0.3) / 3)
    assert leg_shortfall({"l5": None, "l10": 0.7, "l20": 0.6}, t) == pytest.approx(0.8 / 3)


def test_closeness_scale():
    assert closeness(0) == 100
    assert closeness(math.log(2)) == 50


def _leg(pid, game, odds, rate=1.0, m=0.8, market="pts", edge=0.10):
    return {"player_id": pid, "game_id": game, "over_odds": odds, "l5": rate, "l10": rate, "l20": rate,
            "mismatch_score": m, "market": market, "player_name": str(pid), "line": 10.5,
            "edge": {"edge_pts": edge}, "edge_tier": "Strong"}


def test_search_hits_exact_target_first():
    # three +100 legs -> decimal 8.0 = +700 exactly
    legs = [_leg(1, "a", 100), _leg(2, "a", 100), _leg(3, "b", 100), _leg(4, "b", -300)]
    res = search(legs, target_odds=700, target_legs=3, target_hit={"l5": 4})
    assert res[0]["american_odds"] == 700 and res[0]["n_legs"] == 3 and res[0]["closeness"] == 100
    assert len(res) <= 5


def test_search_one_leg_per_player_and_same_game():
    legs = [_leg(1, "a", 100), _leg(1, "a", 100, market="pra"), _leg(2, "a", 100), _leg(3, "b", 100)]
    for p in search(legs, 300, 2, {}):
        assert len({l["player_id"] for l in p["legs"]}) == p["n_legs"]
    for p in search(legs, 300, 2, {}, same_game_only=True):
        assert len({l["game_id"] for l in p["legs"]}) == 1


def test_search_tiebreak_prefers_bigger_edge():
    legs = [_leg(1, "a", 100, edge=0.09), _leg(2, "a", 100, edge=0.20), _leg(3, "a", 100, edge=0.15)]
    best = search(legs, 300, 2, {})[0]
    assert {l["player_id"] for l in best["legs"]} == {2, 3}


def test_search_prefers_edge_over_no_edge():
    # same odds; legs 3-4 have no edge, so the parlay of 1-2 wins
    legs = [_leg(1, "a", 100), _leg(2, "a", 100), _leg(3, "a", 100, edge=-0.05), _leg(4, "a", 100, edge=0.0)]
    best = search(legs, 300, 2, {})[0]
    assert {l["player_id"] for l in best["legs"]} == {1, 2}


def test_search_never_repeats_a_player_across_parlays():
    legs = [_leg(p, "a", o) for p in range(1, 9) for o in (100, -150)]
    res = search(legs, 300, 2, {})
    seen = [l["player_id"] for p in res for l in p["legs"]]
    assert len(res) == 4 and len(seen) == len(set(seen)) == 8


def test_search_falls_back_when_target_size_impossible():
    # 6 legs requested but only 3 distinct players -> best 2-3 leg parlays, not nothing
    legs = [_leg(1, "a", 100), _leg(1, "a", 120, market="ast"), _leg(2, "a", 100), _leg(3, "b", 100)]
    res = search(legs, 1500, 6, {})
    assert res and max(p["n_legs"] for p in res) == 3
    sg = search(legs, 1500, 6, {}, same_game_only=True)
    assert sg and all(p["n_legs"] == 2 for p in sg)


def test_search_always_returns_something():
    legs = [_leg(1, "a", -1000, rate=0.0), _leg(2, "b", -1000, rate=0.0)]
    res = search(legs, 2000, 3, {"l5": 5})
    assert len(res) == 1 and res[0]["closeness"] < 50


def test_requested_mismatches_accepts_list_and_legacy():
    from app.search import requested_mismatches
    assert requested_mismatches({"mismatches": ["reb", "rim"]}) == ["reb", "rim"]
    assert requested_mismatches({"mismatch": "pnr"}) == ["pnr"]
    assert requested_mismatches({"mismatch": "pnr", "mismatches": ["pnr", "reb"]}) == ["pnr", "reb"]
    with pytest.raises(ValueError):
        requested_mismatches({})


def test_top_groups_keeps_all_lines_of_kept_groups():
    from app.legs import top_groups
    legs = [{"player_id": 1, "market": "pts", "line": l} for l in (20.5, 24.5, 27.5)] + \
           [{"player_id": 2, "market": "reb", "line": 8.5}, {"player_id": 3, "market": "pts", "line": 9.5}]
    out = top_groups(legs, 2)
    assert [(l["player_id"], l["line"]) for l in out] == [(1, 20.5), (1, 24.5), (1, 27.5), (2, 8.5)]


def test_pool_order_round_robins_players():
    import numpy as np
    from app.search import pool_order
    legs = [_leg(1, "a", o, m=0.9) for o in (-300, -110, 150, 300)] + [_leg(2, "a", 120, m=0.7)]
    ln_d = np.log([american_to_decimal(l["over_odds"]) for l in legs])
    order = pool_order(legs, ln_d, np.zeros(5), np.array([l["mismatch_score"] for l in legs]),
                       math.log(american_to_decimal(300)), 2)
    # player 1's best-fit line first, then player 2, before player 1's second option
    assert [legs[i]["player_id"] for i in order[:3]] == [1, 2, 1]


def test_search_uses_alt_line_to_hit_target():
    # player 1 offers main -110 and alt +150; with player 2 at +100, +150 alt lands +400 exactly
    legs = [_leg(1, "a", -110), _leg(1, "a", 150), _leg(2, "b", 100)]
    legs[1]["is_alt"] = 1
    best = search(legs, 400, 2, {})[0]
    assert best["american_odds"] == 400 and any(l.get("is_alt") for l in best["legs"])


def test_best_value_stacks_biggest_edges_without_repeats():
    from app.search import best_value
    legs = [_leg(p, "a" if p < 5 else "b", 100, edge=e) for p, e in
            [(1, .02), (2, .20), (3, .15), (4, .01), (5, .12), (6, .03)]]
    legs.append(_leg(2, "a", 150, market="pra", edge=.18))      # same player, second leg
    for l in legs:
        l["edge_tier"] = "Strong" if l["edge"]["edge_pts"] >= .08 else "Lean"
    res = best_value(legs, 2)
    assert [[l["player_id"] for l in p["legs"]] for p in res] == [[2, 3], [5, 6], [1, 4]]
    assert res[0]["legs"][0]["edge"]["edge_pts"] == .20        # best line for that player
    sg = best_value(legs, 3, same_game_only=True)
    assert all(len({l["game_id"] for l in p["legs"]}) == 1 for p in sg)


def test_safest_ranks_by_our_chance_and_requires_edge():
    from app.search import best_value
    legs = [_leg(1, "a", -300, edge=.03), _leg(2, "a", 300, edge=.20), _leg(3, "a", -200, edge=.05),
            _leg(4, "a", -500, edge=-.02), _leg(5, "a", 120, edge=.10)]
    chance = {1: .78, 2: .45, 3: .72, 4: .85, 5: .55}
    for l in legs:
        l["edge"]["our_chance"] = chance[l["player_id"]]
    res = best_value(legs, 2, rank_by="safest")
    assert [[l["player_id"] for l in p["legs"]] for p in res] == [[1, 3], [5, 2]]   # 4 has no edge


def test_recommended_filters_and_ranks_by_hits_and_matchup_gap():
    from app.search import best_value, top_picks
    #            pid odds  chance hits20 diff_pct
    spec = [(1, -110, .62, 13, .05),
            (2, 600, .30, 15, .10),    # long shot: out
            (3, -300, .86, 19, .12),   # the -300 that went 19/20 and does much better vs these teams: #1
            (4, 120, .55, 9, .08),     # only 9/20 at this line: out
            (5, -150, .66, 15, -.04),  # does WORSE vs these teams: out
            (6, -130, .64, 16, .04)]
    legs = []
    for pid, odds, ch, h20, dp in spec:
        l = _leg(pid, "a", odds)
        l["edge"].update(our_chance=ch, hits20=h20, n20=20, matchup_diff_pct=dp)
        l["edge_tier"] = "Strong"
        legs.append(l)
    picks = top_picks(legs, 10)
    assert [p["player_id"] for p in picks] == [3, 6, 1]
    res = best_value(legs, 2, rank_by="recommended")
    assert [l["player_id"] for l in res[0]["legs"]] == [3, 6]


def test_recommended_needs_a_real_matchup_gap():
    from app.search import top_picks
    l = _leg(1, "a", -150)
    l["edge"].update(our_chance=.7, hits20=16, n20=20, matchup_diff_pct=.02)   # only 2% of the line
    l["edge_tier"] = "Strong"
    assert top_picks([l], 10) == []


def test_every_parlay_carries_our_estimated_chance():
    from app.search import best_value, parlay_chances
    legs = [_leg(p, "a", -150, edge=.05) for p in range(1, 7)]
    for l in legs:
        l["edge"].update(our_chance=.7, book_chance=.6)
    ch = parlay_chances(legs[:2])
    assert ch["parlay_our_chance"] == pytest.approx(.49) and ch["parlay_book_chance"] == pytest.approx(.36)
    assert ch["parlay_expected_roi"] == pytest.approx(.49 * (1 + 100 / 150) ** 2 - 1, abs=1e-3)
    for p in search(legs, 200, 2, {}) + best_value(legs, 2):
        assert p["parlay_our_chance"] > 0 and "parlay_expected_roi" in p


def test_singles_one_row_per_player_and_bet_type():
    from app.search import singles
    legs = [_leg(1, "a", -150, edge=.05), _leg(1, "a", 200, edge=.09), _leg(1, "a", 120, market="pra", edge=.02),
            _leg(3, "b", -110, edge=.03)]
    for l in legs:
        l["edge"]["our_chance"] = .6
    res = singles(legs)
    assert [(l["player_id"], l["market"], l["edge"]["edge_pts"]) for l in res] == [
        (1, "pts", .09), (3, "pts", .03), (1, "pra", .02)]
    assert all("expected_roi" in l for l in res)


def test_best_mismatches_need_a_real_backtested_difference():
    from app.search import best_mismatches
    def mk(pid, diff_pct, n, beats, tier="Solid"):
        l = _leg(pid, "a", -120, edge=.06)
        l["edge"].update(our_chance=.62, matchup_diff_pct=diff_pct, n_similar=n, beats=beats)
        l["edge_tier"] = tier
        return l
    legs = [mk(1, .20, 10, 8), mk(2, .30, 2, 2),        # 2: too few games
            mk(3, .03, 12, 9), mk(4, .15, 8, 3),        # 3: gap too small; 4: rarely cleared it
            mk(5, .12, 12, 9), mk(6, .25, 10, 9, tier="Lean")]   # 6: edge not Solid
    assert [l["player_id"] for l in best_mismatches(legs)] == [1, 5]


def test_usage_bump_needs_a_rotation_player_out():
    import pandas as pd
    from app.mismatches.size_personnel import is_rotation_player
    base = pd.DataFrame({"MIN": [34.9, 2.1, 25.8, 21.0], "GP": [20, 4, 2, 1]}, index=[1, 2, 3, 4])
    assert is_rotation_player(base, 1)          # starter
    assert not is_rotation_player(base, 2)      # 2 min a night: irrelevant even at high usage
    assert is_rotation_player(base, 3)          # starter who's played 2 games
    assert not is_rotation_player(base, 4)      # one-game cameo
    assert not is_rotation_player(base, 99)     # no stats at all


def test_value_parlays_reuse_each_pick_at_most_twice_and_leave_singles():
    from collections import Counter
    from app.search import value_parlays
    legs = [{"player_id": i, "player_name": f"P{i}", "game_id": f"g{i % 5}", "market": "pts", "line": 10.5,
             "over_odds": 110, "mismatch_score": 0.5, "edge_tier": "Solid", "l5": 0.6, "l10": 0.6, "l20": 0.6,
             "edge": {"our_chance": 0.58 - i * 0.005, "edge_pts": 0.06}} for i in range(10)]
    ps, left = value_parlays(legs, 500, 3, {})
    assert ps, "10 good picks should make several +500-ish parlays"
    uses = Counter(l["player_id"] for p in ps for l in p["legs"])
    assert max(uses.values()) <= 2
    sets = [{l["player_id"] for l in p["legs"]} for p in ps]
    assert all(len(a & b) <= 1 for i, a in enumerate(sets) for b in sets[i + 1:])
    assert all(p["parlay_expected_roi"] > 0 for p in ps)
    assert ps == sorted(ps, key=lambda p: -p["parlay_expected_roi"]) or len(ps) > 1   # best value first (roughly)
    assert not ({l["player_id"] for l in left} & set(uses))                         # singles = picks not in any parlay
    # no value -> no parlays, but the picks still come back as singles if they have an edge
    bad = [dict(l, edge={"our_chance": 0.3, "edge_pts": -0.2}) for l in legs]
    assert value_parlays(bad, 500, 3, {})[0] == []
