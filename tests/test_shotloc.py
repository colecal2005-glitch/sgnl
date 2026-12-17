import pandas as pd
import pytest

from app.mismatches.shotloc import (
    CS_WEIGHT, RA_FGA, RA_OPP_FGA, rim_defense_table, rim_player_table, three_defense_table,
    three_player_table,
)


def _base():
    # player 4 is outside the rotation pool (10 min/g)
    return pd.DataFrame({
        "PLAYER_ID": [1, 2, 3, 4],
        "MIN": [30.0, 25.0, 20.0, 10.0],
        "GP": [20, 20, 20, 20],
        "FTA": [6.0, 2.0, 1.0, 9.0],
        "FG3A": [8.0, 4.0, 2.0, 1.0],
    })


def test_rim_player_metric_and_pool_percentile():
    shot = pd.DataFrame({"PLAYER_ID": [1, 2, 3, 4], RA_FGA: [7.0, 3.0, 2.0, 5.0]})
    t = rim_player_table(shot, _base()).set_index("PLAYER_ID")
    assert list(t["rim_vol"]) == [13.0, 5.0, 3.0, 14.0]
    assert list(t["rotation"]) == [True, True, True, False]
    assert t.loc[1, "pct"] == 1.0 and t.loc[3, "pct"] == pytest.approx(1 / 3)
    assert t.loc[1, "rank"] == 1 and t.loc[1, "of"] == 3
    # non-rotation player is placed against the pool (beats all 3) but has no pool rank
    assert t.loc[4, "pct"] == 1.0 and pd.isna(t.loc[4, "rank"])


def test_rotation_requires_games_played():
    base = _base().assign(GP=[20, 4, 20, 20])
    shot = pd.DataFrame({"PLAYER_ID": [1, 2, 3, 4], RA_FGA: [1.0, 1.0, 1.0, 1.0]})
    t = rim_player_table(shot, base).set_index("PLAYER_ID")
    assert not t.loc[2, "rotation"]


def test_three_player_catch_and_shoot_weighting():
    cs = pd.DataFrame({"PLAYER_ID": [1, 2], "CATCH_SHOOT_FG3A": [2.0, 4.0]})
    t = three_player_table(_base(), cs).set_index("PLAYER_ID")
    assert t.loc[1, "weighted"] == pytest.approx(6.0 + CS_WEIGHT * 2.0)
    assert t.loc[2, "weighted"] == pytest.approx(0.0 + CS_WEIGHT * 4.0)
    assert t.loc[3, "cs_fg3a"] == 0.0 and t.loc[3, "weighted"] == 2.0   # missing C&S row -> 0
    assert t.loc[1, "pct"] == 1.0


def test_rim_defense_blend():
    shot = pd.DataFrame({"TEAM_ID": [1, 2, 3], "TEAM_ABBREVIATION": ["AAA", "BBB", "CCC"],
                         RA_OPP_FGA: [30.0, 25.0, 20.0]})
    adv = pd.DataFrame({"TEAM_ID": [1, 2, 3], "POSS": [1000, 1000, 1000], "GP": [10, 10, 10]})
    ff = pd.DataFrame({"TEAM_ID": [1, 2, 3], "OPP_FTA_RATE": [0.20, 0.30, 0.25]})
    d = rim_defense_table(shot, adv, ff)
    assert d.loc["AAA", "ra_per100"] == pytest.approx(30.0)    # 30 / 100 poss/g * 100
    assert d.loc["AAA", "rank_ra"] == 1 and d.loc["BBB", "rank_ft"] == 1
    assert d.loc["AAA", "pct"] == pytest.approx((1.0 + 1 / 3) / 2)
    assert d.loc["BBB", "pct"] == pytest.approx((2 / 3 + 1.0) / 2)


def test_three_defense_uses_attempt_rate_not_pct():
    opp = pd.DataFrame({"TEAM_ABBREVIATION": ["AAA", "BBB"], "OPP_FG3A": [40.0, 30.0],
                        "OPP_FGA": [100.0, 90.0], "OPP_FG3_PCT": [0.30, 0.45]})
    d = three_defense_table(opp)
    assert d.loc["AAA", "opp_3pa_rate"] == pytest.approx(0.40)
    assert d.loc["AAA", "pct"] == 1.0 and d.loc["AAA", "rank"] == 1
