import math

import pandas as pd
import pytest

from app.hitrates import hit_rates
from app.mismatches.base import geo_score, inverse_percentile, pct_label, percentile, qualifies, shrink_ppp


def test_percentile_ranks_highest_as_one():
    p = percentile(pd.Series([1.0, 2.0, 3.0, 4.0]))
    assert list(p) == [0.25, 0.5, 0.75, 1.0]


def test_percentile_ties_and_nan():
    p = percentile(pd.Series([1.0, 1.0, 3.0, float("nan")]))
    assert p[0] == p[1] == 0.5 and p[2] == 1.0 and math.isnan(p[3])


def test_inverse_percentile():
    assert list(inverse_percentile(pd.Series([1.0, 2.0]))) == [1.0, 0.5]


def test_shrink_ppp():
    # n=100 possessions at 1.20 with league 1.00, k=100 -> halfway
    assert shrink_ppp(1.2, 100, 1.0) == pytest.approx(1.1)
    assert shrink_ppp(1.2, 0, 1.0) == 1.0
    assert shrink_ppp(1.2, 10_000, 1.0) == pytest.approx(1.198, abs=1e-3)


def test_geo_score_needs_both_high():
    assert geo_score(0.9, 0.9) == pytest.approx(0.9)
    assert geo_score(1.0, 0.25) == pytest.approx(0.5)
    assert geo_score(0.0, 1.0) == 0.0


def test_qualifies_threshold():
    assert qualifies(0.6, 0.6)
    assert not qualifies(0.59, 0.99)
    assert not qualifies(None, 0.9)


def test_pct_label():
    assert pct_label(0.883) == "88th pct"
    assert pct_label(0.11) == "11th pct"
    assert pct_label(0.02) == "2nd pct"


def test_hit_rates_strictly_greater_and_windows():
    logs = pd.DataFrame({"pts": [20, 25, 19, 30, 20, 10, 40], "reb": 0, "ast": 0, "fg3m": 0,
                         "min": 30.0})
    r = hit_rates(logs, "pts", 20.0)          # >20: 25,30,40
    assert r["l5"] == pytest.approx(2 / 5)    # 20,25,19,30,20 -> 25,30
    assert r["l10_n"] == 7 and r["l10"] == pytest.approx(3 / 7)
    assert r["small_sample"] is True
    assert r["last20"] == [20, 25, 19, 30, 20, 10, 40]   # newest first, for the row's bar strip


def test_hit_rates_stale_flag():
    logs = pd.DataFrame({"pts": [20], "reb": [0], "ast": [0], "fg3m": [0], "min": [30.0],
                         "game_date": ["2026-11-25"]})
    r = hit_rates(logs, "pts", 10, today="2026-12-17")
    assert r["days_since_last"] == 22 and r["stale"] is True
    assert hit_rates(logs, "pts", 10, today="2026-11-28")["stale"] is False


def test_hit_rates_pra():
    logs = pd.DataFrame({"pts": [10], "reb": [5], "ast": [5], "fg3m": [0], "min": [30.0]})
    assert hit_rates(logs, "pra", 19.5)["l5"] == 1.0
