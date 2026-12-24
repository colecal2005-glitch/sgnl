import math

import pandas as pd
import pytest

from app.mismatches import ORDER, registry
from app.mismatches.extra import (
    pace_defense_table, pace_matchup_pct, pace_player_table, placement, playmaker_defense_table,
    playmaker_player_table,
)
from app.mismatches.playtype import defense_table
from app.mismatches.size_personnel import defender_absent_mask, games_without_mask


# ---------------------------------------------------------------- registry / contract
def test_registry_has_all_twelve_with_plain_text():
    reg = registry()
    assert list(reg) == ORDER
    assert ORDER[-8:] == ["pace", "playmaker", "iso", "transition", "post", "steal", "block", "stuff"]
    for k, s in reg.items():
        assert s.plain and len(s.plain.split()) >= 8, k
        assert s.plain.endswith("."), k
    assert reg["usage"].similar_games is not None
    assert reg["defout"].similar_games is not None
    assert reg["pace"].group == "Game script"
    assert reg["transition"].markets == {"pts", "pra"}
    assert reg["post"].markets == {"pts", "reb", "pra"}


# ---------------------------------------------------------------- pace
def test_placement_ties_half():
    pool = pd.Series([1.0, 2.0, 3.0, 4.0])
    assert placement(2.5, pool) == pytest.approx(0.5)
    assert placement(3.0, pool) == pytest.approx(2.5 / 4)
    assert math.isnan(placement(1.0, pd.Series([], dtype=float)))


def _adv():
    return pd.DataFrame({
        "PLAYER_ID": [1, 2, 3, 4, 5],
        "USG_PCT": [0.30, 0.20, 0.25, 0.15, 0.35],
        "MIN": [34.0, 30.0, 20.0, 18.0, 10.0],
        "GP": [20, 20, 20, 20, 2],
    })


def test_pace_player_table_load_and_heavy():
    t = pace_player_table(_adv(), {1: 36.0, 2: 30.0, 3: 20.0, 4: 18.0, 5: 12.0}, min_mpg_l10=28)
    assert t.loc[1, "LOAD"] == pytest.approx(0.30 * 36 / 48)
    assert t.loc[1, "pct"] == 1.0                       # highest load among the rotation pool
    assert bool(t.loc[1, "HEAVY"]) and not bool(t.loc[3, "HEAVY"])
    assert not bool(t.loc[5, "rotation"])               # 2 GP -> outside pool, still placed
    assert t.loc[5, "pct"] == pytest.approx(0.25)       # 0.0875 beats only #4 (0.056) of 4
    assert (t["of"] == 4).all()


def test_pace_player_table_missing_minutes_is_nan():
    t = pace_player_table(_adv(), {1: 36.0})
    assert math.isnan(t.loc[2, "pct"])


def _team_adv():
    return pd.DataFrame({"TEAM_ABBREVIATION": ["AAA", "BBB", "CCC", "DDD"], "PACE": [104.0, 100.0, 98.0, 96.0]})


def test_pace_defense_and_matchup_blend():
    d = pace_defense_table(_team_adv())
    assert d.loc["AAA", "rank"] == 1 and d.loc["AAA", "pct"] == 1.0
    dp, gp, gpct = pace_matchup_pct(d, "DDD", "AAA", w_game=0.5)
    assert gp == pytest.approx(100.0)
    assert gpct == pytest.approx((2 + 0.5) / 4)        # 100 beats 98, 96; ties 100
    assert dp == pytest.approx(0.5 * 1.0 + 0.5 * gpct)
    # unknown own team -> opponent pct only
    dp2, _, g2 = pace_matchup_pct(d, "ZZZ", "AAA")
    assert dp2 == 1.0 and math.isnan(g2)


# ---------------------------------------------------------------- playmaker
def test_playmaker_tables():
    adv = pd.DataFrame({"PLAYER_ID": [1, 2, 3], "AST_PCT": [0.40, 0.10, 0.25]})
    base = pd.DataFrame({"PLAYER_ID": [1, 2, 3], "AST": [9.0, 2.0, 5.0], "MIN": [34, 25, 12], "GP": [20, 20, 20]})
    t = playmaker_player_table(adv, base)
    assert t.loc[1, "pct"] == 1.0 and t.loc[1, "rank_ast"] == 1
    assert t.loc[2, "pct"] == pytest.approx(0.5)
    assert not bool(t.loc[3, "rotation"])               # 12 mpg
    assert t.loc[3, "pct"] == pytest.approx(0.5)        # beats #2 of the 2-player pool on both
    opp = pd.DataFrame({"TEAM_ABBREVIATION": ["AAA", "BBB", "CCC"], "OPP_AST": [29.0, 24.0, 26.0]})
    d = playmaker_defense_table(opp)
    assert d.loc["AAA", "rank"] == 1 and d.loc["AAA", "pct"] == 1.0
    assert d.loc["BBB", "pct"] == pytest.approx(1 / 3)


# ---------------------------------------------------------------- transition: volume only
def test_defense_table_volume_only_ignores_ppp():
    df = pd.DataFrame({"TEAM_ABBREVIATION": ["A", "B", "C"], "POSS": [20.0, 15.0, 10.0],
                       "PPP": [0.8, 1.5, 1.2], "GP": [20, 20, 20]})
    v = defense_table(df, ppp_weight=0.0)
    assert list(v["DEF_PCT"]) == list(v["VOL_PCT"])
    blended = defense_table(df)
    assert blended.loc["B", "DEF_PCT"] != v.loc["B", "DEF_PCT"]


# ---------------------------------------------------------------- similar_games helpers
def _logs(rows):
    return pd.DataFrame(rows, columns=["player_id", "game_id", "game_date", "team_abbr", "opp_abbr"])


def test_games_without_mask_respects_star_arrival_and_modes():
    all_logs = _logs([
        # star 9 joins TTT on 01-03 and plays g3, g5; star 8 plays g2, g3
        (9, "g3", "2026-01-03", "TTT", "X"), (9, "g5", "2026-01-05", "TTT", "X"),
        (8, "g2", "2026-01-02", "TTT", "X"), (8, "g3", "2026-01-03", "TTT", "X"),
    ] + [(1, f"g{i}", f"2026-01-0{i}", "TTT", "X") for i in range(1, 7)])
    me = all_logs[all_logs["player_id"] == 1]
    m, mode = games_without_mask(me, all_logs, [9], "TTT")
    assert mode == "and"
    assert list(me.loc[m, "game_id"]) == ["g4", "g6"]   # g1, g2 are before star 9 arrived
    m2, mode2 = games_without_mask(me, all_logs, [9, 8], "TTT", min_games=1)
    assert mode2 == "and" and list(me.loc[m2, "game_id"]) == ["g4", "g6"]
    m3, mode3 = games_without_mask(me, all_logs, [9, 8], "TTT", min_games=5)
    assert mode3 == "or" and set(me.loc[m3, "game_id"]) == {"g4", "g5", "g6"}
    m4, _ = games_without_mask(me, all_logs, [], "TTT")
    assert not m4.any()


def test_games_without_mask_star_never_played():
    all_logs = _logs([(1, "g1", "2026-01-01", "TTT", "X"), (1, "g2", "2026-01-02", "TTT", "X")])
    m, _ = games_without_mask(all_logs, all_logs, [99], "TTT")
    assert m.all()


def test_defender_absent_mask():
    all_logs = _logs([
        (50, "g1", "2026-01-01", "AAA", "ME"),     # AAA's defender 50 plays g1, sits g2
        (60, "g4", "2026-01-04", "BBB", "ME"),     # BBB's 60 arrives 01-04 (g3 is pre-trade)
        (1, "g1", "2026-01-01", "ME", "AAA"), (1, "g2", "2026-01-02", "ME", "AAA"),
        (1, "g3", "2026-01-03", "ME", "BBB"), (1, "g4", "2026-01-04", "ME", "BBB"),
        (1, "g5", "2026-01-05", "ME", "BBB"), (1, "g6", "2026-01-06", "ME", "CCC"),
    ])
    me = all_logs[all_logs["player_id"] == 1]
    m = defender_absent_mask(me, all_logs, {"AAA": [50], "BBB": [60]})
    assert list(me.loc[m, "game_id"]) == ["g2", "g5"]


def test_double_triple_double_from_box_score():
    import pandas as pd
    from app.hitrates import add_derived
    df = pd.DataFrame({"pts": [25, 12, 30, 8], "reb": [11, 10, 4, 10], "ast": [3, 10, 2, 9],
                       "stl": [1, 0, 0, 1], "blk": [0, 1, 10, 0]})
    out = add_derived(df)
    assert out["dd2"].tolist() == [1, 1, 1, 0]
    assert out["td3"].tolist() == [0, 1, 0, 0]


def test_kalshi_yes_no_markets_become_over_half():
    from app.data.kalshi import normalize
    games = [{"game_id": "g1", "home_abbr": "LAL", "away_abbr": "DEN"}]
    m = {"title": "Nikola Jokic: Double Double", "yes_sub_title": "Nikola Jokic", "event_ticker": "KXNBA2D-26DEC23DENLAL",
         "yes_ask_dollars": "0.79", "yes_bid_dollars": "0.76", "no_ask_dollars": "0.24"}
    rows = normalize([("dd2", m)], "2026-12-23", games, "t")
    assert [(r["market"], r["line"], r["is_alt"]) for r in rows] == [("dd2", 0.5, 0)]


def test_under_hit_and_flip():
    from app.board import hit_of
    from app.unders import flip_rates
    assert hit_of(18, 19.5, "under") == 1 and hit_of(21, 19.5, "under") == 0 and hit_of(21, 19.5, None) == 1
    assert flip_rates({"l5": 0.8, "l10": None, "l20": 0.25})["l5"] == 0.2


def test_espn_box_carries_steals_and_blocks():
    """The live feed falls back to ESPN; steals/blocks legs (and DD/TD) need those columns."""
    from app.live import _espn_box, stat_value
    raw = {"boxscore": {"players": [{"team": {"abbreviation": "BOS"}, "statistics": [{
        "keys": ["minutes", "points", "rebounds", "assists", "threePointFieldGoalsMade-threePointFieldGoalsAttempted", "steals", "blocks"],
        "athletes": [{"athlete": {"displayName": "Derrick White"}, "active": True,
                      "stats": ["5", "4", "1", "2", "1-3", "1", "2"]}]}]}]}}
    head = {"espnId": "1", "homeTeam": {"teamTricode": "BOS"}, "awayTeam": {"teamTricode": "POR"}}
    s = _espn_box(raw, head)["homeTeam"]["players"][0]["statistics"]
    assert stat_value(s, "stl") == 1 and stat_value(s, "blk") == 2


def test_refresh_errors_are_short_and_readable():
    from app.refresh import _short
    e = ImportError("Unable to find a usable engine; tried using: 'pyarrow', 'fastparquet'.\nlong text...")
    msg = _short(e)
    assert "pyarrow" in msg and "open it again" in msg and "\n" not in msg


def test_requirements_include_a_parquet_engine():
    from pathlib import Path
    reqs = (Path(__file__).resolve().parents[1] / "requirements.txt").read_text()
    assert "pyarrow" in reqs   # the NFL refresh reads nflverse .parquet files
