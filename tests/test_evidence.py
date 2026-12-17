import pandas as pd

from app.evidence import _split, game_log_rows


def _logs():
    return pd.DataFrame({
        "game_date": ["2026-12-15", "2026-12-13", "2026-12-11"], "opp_abbr": ["MIA", "BOS", "NYK"],
        "home": [1, 0, 1], "min": [34.0, 30.0, 36.0],
        "pts": [25, 18, 22], "reb": [5, 4, 6], "ast": [6, 3, 7], "fg3m": [2, 1, 3]})


def test_split_hit_rate_strict_and_small_sample():
    s = _split(_logs(), "pts", 22.0, "all")
    assert s["n"] == 3 and s["hit_rate"] == round(1 / 3, 3) and s["avg"] == 21.7 and s["small_sample"]


def test_split_empty():
    s = _split(_logs().iloc[0:0], "pts", 22.0, "none")
    assert s["n"] == 0 and s["avg"] is None and s["hit_rate"] is None


def test_game_log_rows_marks_overs():
    rows = game_log_rows(_logs(), "pts", 21.5)
    assert [r["over"] for r in rows] == [True, False, True]
    assert rows[0]["opp"] == "MIA" and rows[0]["home"] is True
