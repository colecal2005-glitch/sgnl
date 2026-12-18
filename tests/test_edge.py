import pandas as pd
import pytest

from app.edge import compute_edge, fair_american, implied_prob, meets, tier_for, with_usual


def _logs(points, opps=None):
    n = len(points)
    return pd.DataFrame({
        "game_id": [f"g{i}" for i in range(n)],
        "game_date": [f"2026-11-{i + 1:02d}" for i in range(n)],
        "opp_abbr": opps or ["AAA"] * n,
        "pts": points, "reb": [0] * n, "ast": [0] * n, "fg3m": [0] * n, "min": [30.0] * n,
    })


def test_implied_prob():
    assert implied_prob(100) == pytest.approx(0.5)
    assert implied_prob(-300) == pytest.approx(0.75)
    assert implied_prob(300) == pytest.approx(0.25)


def test_with_usual_uses_only_prior_games():
    df = with_usual(_logs([10, 20, 30, 40]), "pts")
    assert pd.isna(df["usual"].iloc[2])                  # needs 3 prior games
    assert df["usual"].iloc[3] == pytest.approx(20.0)    # mean of the 3 games before it
    assert df["beat"].iloc[3] == pytest.approx(20.0)


def test_line_move_cancels_matchup_boost():
    # He's a 20-pt scorer who scores 30 vs "similar" opponents; but the line is already 30.
    # Usual is a steady 20; vs SIM teams he scores ~10 more. Tonight's line is 30.5 (10.5 above usual).
    pts = [20, 20, 20, 30, 20, 30, 20, 30] + [20] * 10
    opps = ["X", "X", "X", "SIM", "X", "SIM", "X", "SIM"] + ["X"] * 10
    logs = _logs(pts, opps)
    e = compute_edge(logs, "pts", 30.5, 100, lambda df: df["opp_abbr"] == "SIM", "sim")
    assert e["gap"] > 7                                   # line ~10 above his usual
    assert e["beats"] == 0                                # his 30s vs these teams never clear 30.5
    assert e["projection"] < 30.5 and e["tier"] == "None"


def test_real_boost_vs_normal_line_is_an_edge():
    pts = [20] * 6 + [28, 20, 28, 20, 28, 20, 28, 20]
    opps = ["X"] * 6 + ["SIM", "X"] * 4
    e = compute_edge(_logs(pts, opps), "pts", 21.5, 110, lambda df: df["opp_abbr"] == "SIM", "sim")
    assert e["n_similar"] == 4 and e["beats"] == 4
    assert e["our_chance"] > e["book_chance"] and e["tier"] in ("Solid", "Strong")
    assert any("price" in line for line in e["summary"])


def test_steep_alt_price_needs_even_better_record():
    pts = [25, 25, 18, 25, 25, 25, 18, 25, 25, 25, 25, 25]
    e = compute_edge(_logs(pts), "pts", 19.5, -2000, lambda df: df["opp_abbr"] == "AAA", "all")
    # clears ~89% of the time, but -2000 implies 95%: no edge even though the line is far below his usual
    assert e["book_chance"] > 0.95 and e["tier"] == "None"


def test_tiers_and_filter():
    assert tier_for(-0.01, 10) == "None"
    assert tier_for(0.02, 10) == "Lean"
    assert tier_for(0.05, 10) == "Solid"
    assert tier_for(0.12, 10) == "Strong"
    assert tier_for(0.12, 2) == "Lean"                  # too few similar games
    assert meets("Solid", "lean") and not meets("Lean", "solid") and meets("None", "any")


def test_no_edge_when_he_does_worse_against_these_teams():
    # vs SIM teams he scores LESS than in other games; even a juicy price can't make it an edge
    pts = [22, 22, 22, 18, 22, 18, 22, 18, 22, 22, 22, 22, 18, 22]
    opps = ["X", "X", "X", "SIM", "X", "SIM", "X", "SIM", "X", "X", "X", "X", "SIM", "X"]
    e = compute_edge(_logs(pts, opps), "pts", 17.5, 300, lambda df: df["opp_abbr"] == "SIM", "sim games")
    assert e["matchup_diff"] < 0 and e["tier"] == "None" and "worse" in e["verdict"]


def test_last20_hits_at_the_line_raise_our_chance():
    base = dict(market="pts", line=19.5, over_odds=-300, similar_mask_fn=lambda df: df["opp_abbr"] == "SIM",
                similar_label="sim games")
    hot = [25] * 20            # always over 19.5
    cold = [25, 18] * 10       # half the time
    opps = ["SIM", "X"] * 10
    assert compute_edge(_logs(hot, opps), **base)["our_chance"] > compute_edge(_logs(cold, opps), **base)["our_chance"]


def test_unpriced_line_still_gets_our_chance_and_fair_odds():
    pts = [25, 18] * 10
    opps = ["SIM", "X"] * 10
    e = compute_edge(_logs(pts, opps), "pts", 20.5, None, lambda df: df["opp_abbr"] == "SIM", "sim games")
    assert e["priced"] is False and e["edge_pts"] is None and e["tier"] == "None"
    assert 0 < e["our_chance"] < 1 and e["fair_odds"] == fair_american(e["our_chance"])
    assert "doesn't offer" in e["summary"][-1]


def test_fair_american():
    assert fair_american(0.5) == -100 and fair_american(0.75) == -300 and fair_american(0.25) == 300


def test_season_split_averages_with_and_without_the_matchup():
    from app.edge import season_split
    logs = _logs([30, 20, 30, 20, 26], ["F", "S", "F", "S", "F"])
    out = season_split(logs, "pts", {"g0", "g2", "g4"})
    assert out["avg_similar"] == pytest.approx(28.67, abs=.01) and out["avg_other"] == 20
    assert out["n_similar"] == 3 and out["n_other"] == 2 and out["matchup_diff"] > 0
    assert season_split(logs, "pts", set()) is None              # no matchup games last season
    assert season_split(logs, "pra", {"g0"})["avg_similar"] == 30  # pra built from pts+reb+ast


def test_last_season_skips_personnel_mismatches():
    from types import SimpleNamespace
    from app.edge import last_season_for
    scorer = SimpleNamespace(key="usage", similar_games=lambda *a: None)
    assert last_season_for(SimpleNamespace(), scorer, 1, "pts") is None


