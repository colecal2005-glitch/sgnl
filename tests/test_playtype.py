import math

import pandas as pd
import pytest

from app.mismatches.base import shrink_ppp
from app.mismatches.playtype import PNR, ROLL, aggregate_players, defense_table, player_percentiles


def _off(rows):
    return pd.DataFrame(rows, columns=["PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION", "GP", "POSS", "PPP"])


def test_aggregate_traded_player_gp_weighted():
    df = _off([
        (1, "A", "BOS", 10, 4.0, 1.0),
        (1, "A", "MIA", 30, 8.0, 0.5),
        (2, "B", "LAL", 20, 2.0, 0.9),
    ])
    agg = aggregate_players(df).set_index("PLAYER_ID")
    assert agg.loc[1, "GP"] == 40
    assert agg.loc[1, "POSS"] == pytest.approx((40 + 240) / 40)
    assert agg.loc[1, "TEAM_ABBREVIATION"] == "MIA"          # most GP
    assert agg.loc[1, "PPP"] == pytest.approx((40 * 1.0 + 240 * 0.5) / 280)
    assert agg.loc[2, "TOTAL_POSS"] == pytest.approx(40)


def test_player_percentiles_threshold():
    df = _off([(1, "A", "X", 10, 1.0, 1), (2, "B", "X", 10, 3.0, 1),
               (3, "C", "X", 10, 5.0, 1), (4, "D", "X", 10, 9.0, 1)])
    out = player_percentiles(aggregate_players(df), 3.0).set_index("PLAYER_ID")
    assert not out.loc[1, "QUALIFIED"] and math.isnan(out.loc[1, "PCT"])
    assert out.loc[2, "QUALIFIED"]                           # threshold is inclusive
    assert out.loc[4, "PCT"] == 1.0 and out.loc[4, "RANK"] == 1
    assert out.loc[2, "PCT"] == pytest.approx(1 / 3)
    assert (out["N_QUAL"] == 3).all()


def test_defense_blend_and_shrink():
    df = pd.DataFrame({
        "TEAM_ABBREVIATION": ["AAA", "BBB", "CCC", "DDD"],
        "GP": [20, 20, 20, 20],
        "POSS": [10.0, 12.0, 14.0, 16.0],
        "PPP": [1.10, 0.80, 0.90, 1.00],
    })
    d = defense_table(df)
    n = df["POSS"] * df["GP"]
    league = (df["PPP"] * n).sum() / n.sum()
    assert d.loc["AAA", "PPP_ADJ"] == pytest.approx(shrink_ppp(1.10, 200, league))
    # shrinkage pulls toward league but preserves order
    assert league < d.loc["AAA", "PPP_ADJ"] < 1.10
    # DDD: top volume (1.0), 2nd-highest PPP (0.75) -> 0.7 + 0.225
    assert d.loc["DDD", "DEF_PCT"] == pytest.approx(0.7 * 1.0 + 0.3 * 0.75)
    # AAA: lowest volume (0.25), highest PPP (1.0)
    assert d.loc["AAA", "DEF_PCT"] == pytest.approx(0.7 * 0.25 + 0.3 * 1.0)
    assert d.loc["DDD", "VOL_RANK"] == 1 and d.loc["AAA", "PPP_RANK"] == 1


def test_scorer_metadata():
    assert PNR.key == "pnr" and PNR.group == "Play type" and PNR.markets == {"pts", "ast", "pra"}
    assert ROLL.key == "roll" and ROLL.group == "Play type" and ROLL.markets == {"pts", "reb"}
    assert PNR.player_side and PNR.defense_side and PNR.data_source
