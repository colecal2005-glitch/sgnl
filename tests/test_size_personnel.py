import math

import pandas as pd
import pytest

from app.mismatches.size_personnel import (
    DEFOUT, NO_CENTER_BONUS, REB, USAGE, identify_key_defenders, increase_to_pct, no_center_bonus,
    reb_defense_table, split_is_reliable, with_without_split,
)


def test_scorer_objects():
    assert (REB.key, REB.group, REB.markets) == ("reb", "Size", {"reb", "pra", "dd2"})
    assert (DEFOUT.key, DEFOUT.group, DEFOUT.markets) == ("defout", "Personnel", {"pts", "reb"})
    assert (USAGE.key, USAGE.group, USAGE.markets) == ("usage", "Personnel", {"pts", "pra", "ast"})


def test_no_center_bonus():
    assert no_center_bonus(0.7, ["PG", "SG", "SF", "PF", "C"]) == (0.7, False)
    p, b = no_center_bonus(0.7, ["PG", "SG", "SF", "PF", "PF"])
    assert b and p == pytest.approx(0.7 + NO_CENTER_BONUS)
    assert no_center_bonus(0.97, ["PG", "SG", "SF", "PF", "PF"]) == (1.0, True)   # capped
    assert no_center_bonus(0.7, []) == (0.7, False)                               # unknown lineup


def test_reb_defense_low_reb_pct_is_good():
    adv = pd.DataFrame({"TEAM_ABBREVIATION": ["A", "B", "C"], "REB_PCT": [0.45, 0.50, 0.55]})
    ff = pd.DataFrame({"TEAM_ABBREVIATION": ["A", "B", "C"], "OPP_OREB_PCT": [0.35, 0.30, 0.25]})
    d = reb_defense_table(adv, ff)
    assert d.loc["A", "DEF_PCT"] == 1.0 and d.loc["C", "DEF_PCT"] == pytest.approx(1 / 3)
    assert d.loc["A", "REB_RANK_LOW"] == 1


def test_identify_key_defenders():
    df = pd.DataFrame({
        "PLAYER_ID": [1, 2, 3, 4, 5, 6],
        "TEAM":      ["X", "X", "X", "Y", "Y", "Y"],
        "MPG":       [30, 28, 15, 32, 25, 22],
        "BLK36":     [3.0, 0.5, 5.0, 1.0, 0.3, 2.0],   # #3 blocks a lot but < 20 mpg
        "CS2_36":    [12.0, 4.0, 15.0, 6.0, 3.0, 9.0],
        "DEFL36":    [1.0, 4.0, 0.5, 2.0, 5.0, 1.0],
        "CS3_36":    [1.0, 5.0, 0.5, 3.0, 4.0, 1.0],
        "IS_PERIM":  [False, True, False, True, True, False],
    })
    kd = identify_key_defenders(df)
    assert kd["X"]["rim"]["PLAYER_ID"] == 1          # 3 excluded by minutes
    assert kd["Y"]["rim"]["PLAYER_ID"] == 6
    assert kd["X"]["perim"]["PLAYER_ID"] == 2
    assert kd["Y"]["perim"]["PLAYER_ID"] == 5          # 9.0 vs player 4's 5.0
    assert kd["X"]["rim"]["STRENGTH"] == 1.0
    assert 0 < kd["Y"]["perim"]["STRENGTH"] <= 1


def _logs(rows):
    return pd.DataFrame(rows, columns=["player_id", "game_id", "game_date", "team_abbr", "min", "pts", "reb", "ast"])


def test_with_without_split_per36():
    rows = []
    for i, star_plays in enumerate([True, True, True, False, False, False]):
        gid, date = f"g{i}", f"2026-11-{10 + i}"
        rows.append([7, gid, date, "AAA", 36.0, 20.0 if star_plays else 30.0, 5.0, 5.0])
        if star_plays:
            rows.append([99, gid, date, "AAA", 34.0, 28.0, 6.0, 6.0])
    sp = with_without_split(_logs(rows), player_id=7, star_id=99, team="AAA")
    assert (sp["n_with"], sp["n_without"]) == (3, 3)
    assert sp["with"]["pts"] == pytest.approx(20.0) and sp["without"]["pts"] == pytest.approx(30.0)
    assert sp["without"]["pra"] - sp["with"]["pra"] == pytest.approx(10.0)
    assert split_is_reliable(sp)


def test_with_without_ignores_games_before_star_joined():
    rows = [[7, "g0", "2026-10-25", "AAA", 30.0, 10, 2, 2],     # before star's first game: ignored
            [7, "g1", "2026-11-01", "AAA", 30.0, 20, 2, 2],
            [99, "g1", "2026-11-01", "AAA", 30.0, 25, 5, 5],
            [7, "g2", "2026-11-03", "AAA", 18.0, 15, 1, 1]]
    sp = with_without_split(_logs(rows), 7, 99, "AAA")
    assert (sp["n_with"], sp["n_without"]) == (1, 1)
    assert sp["without"]["pts"] == pytest.approx(30.0)
    assert not split_is_reliable(sp)                              # small sample


def test_increase_to_pct():
    few = increase_to_pct(pd.Series([0.0, 4.0, float("nan")]))
    assert few[0] == pytest.approx(0.5) and 0.7 < few[1] < 0.75 and math.isnan(few[2])
    many = increase_to_pct(pd.Series([-3.0, -1.0, 1.0, 2.0, 5.0]))
    assert many[4] == 1.0 and many[1] <= 0.5 and many[0] <= 0.5
