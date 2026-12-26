"""NHL as a third sport: sport switching, which signals the backtest kept, cautions, Kalshi lines, live parsing
and the exact-line edge count. None of these need data/nhl.db (a fresh install has none)."""
import numpy as np
import pandas as pd
import pytest

from app import sport, store
from app.config import DB_PATH, NFL_DB_PATH, NHL_DB_PATH


def test_sport_picks_nhl_database_and_tuning():
    with sport.use("nhl"):
        assert sport.is_nhl() and not sport.is_nfl() and store.db_path() == NHL_DB_PATH
        assert sport.tuning().recent_n == 20
    assert len({DB_PATH, NFL_DB_PATH, NHL_DB_PATH}) == 3 and sport.get() == "nba"


def test_kept_signals_follow_the_backtest_rule():
    from app import mismatches
    from app.nhl import signals
    bt = signals._load_backtest()
    with sport.use("nhl"):
        order, reg = mismatches.order(), mismatches.registry()
        assert set(order) == set(reg) and set(mismatches.markets()) == {"goals", "ast", "pts", "sog", "blk", "ppp", "saves"}
    assert "home" not in reg and "pp1" not in reg            # half the league / priced in: not signals
    for key, s in reg.items():
        assert s.markets and s.similar_games is not None
        for m, lift in s.situation_lift.items():
            r = bt[(key, m)]
            assert r["same_way"] and r["resid_lift_pts"] > 0 and lift > 0
            assert r["resid_z"] >= (1.5 if key == "mate_out" else 2.0)
    # the saves signals only take goalies, skater signals only skaters
    ok = reg["opp_shoots"].market_ok
    g, sk = type("R", (), {})(), type("R", (), {})()
    g.__dict__["goalie"], sk.__dict__["goalie"] = True, False
    assert ok(g, "saves") and not ok(sk, "saves") and ok(sk, "blk") and not ok(g, "blk")


def test_cautions_are_negative_and_measured():
    from app.nhl import cautions
    assert cautions.LIFTS, "docs/nhl_backtest.json should give at least one caution"
    for key, by_m in cautions.LIFTS.items():
        assert set(by_m) <= cautions.MARKETS_FOR[key] and all(v < 0 for v in by_m.values())
    assert "pts" in cautions.LIFTS.get("own_b2b", {})
    assert cautions.total([{"lift": -0.5}, {"lift": -0.6}]) == cautions.MAX_TOTAL


def test_kalshi_nhl_series_and_aliases():
    from app.data import kalshi
    games = [{"game_id": "2026020600", "home_abbr": "LAK", "away_abbr": "VGK"}]
    with sport.use("nhl"):
        assert kalshi._series() == {"KXNHLGOAL": "goals", "KXNHLAST": "ast", "KXNHLPTS": "pts", "KXNHLSAVE": "saves"}
        codes = kalshi.slate_codes("2026-12-26", games)
        mk = lambda t, n: {"event_ticker": t, "title": f"Adrian Kempe: {n}+ goals",  # noqa: E731
                           "yes_sub_title": f"Adrian Kempe: {n}+", "yes_ask_dollars": "0.40",
                           "yes_bid_dollars": "0.36", "no_ask_dollars": "0.64"}
        rows = kalshi.normalize([("goals", mk("KXNHLGOAL-26DEC26LVLA", 1)),
                                 ("goals", mk("KXNHLGOAL-26DEC22LVLA", 1))], "2026-12-26", games, "t", codes)
    assert [(r["home_abbr"], r["away_abbr"], r["market"], r["line"]) for r in rows] == [("LAK", "VGK", "goals", 0.5)]


def test_live_box_and_power_play_points():
    from app.nhl import live
    landing = {"summary": {"scoring": [{"goals": [
        {"strength": "pp", "playerId": 1, "assists": [{"playerId": 2}]},
        {"strength": "ev", "playerId": 2, "assists": [{"playerId": 1}]}]}]}}
    ppp = live.pp_points(landing)
    assert ppp == {1: 1, 2: 1}
    raw = {"id": 5, "gameState": "LIVE", "period": 2, "clock": {"timeRemaining": "10:00"},
           "homeTeam": {"abbrev": "LAK", "score": 2}, "awayTeam": {"abbrev": "VGK", "score": 0},
           "playerByGameStats": {"homeTeam": {"forwards": [{"playerId": 1, "name": {"default": "A. Kempe"},
                                                             "toi": "15:30", "goals": 1, "assists": 1, "points": 2,
                                                             "sog": 4, "blockedShots": 1}],
                                              "goalies": [{"playerId": 3, "toi": "30:00", "saves": 18}]},
                                 "awayTeam": {}}}
    b = live.box(raw, ppp)
    p = {x["personId"]: x["statistics"] for x in b["homeTeam"]["players"]}
    assert p[1]["points"] == 2 and p[1]["sog"] == 4 and p[1]["ppp"] == 1 and p[3]["saves"] == 18
    assert live.elapsed(2, 10.0) == pytest.approx(30.0)


def test_nhl_edge_counts_tonights_line_not_distance_from_average():
    from app.edge import compute_edge
    # goals 0/1 games: "cleared a line that far below his average" would count 0-goal games as wins
    g = [0, 1, 0, 0, 1, 0, 2, 0, 0, 1, 0, 0]
    logs = pd.DataFrame({"game_id": range(len(g)), "game_date": pd.date_range("2026-11-01", periods=len(g)).astype(str),
                         "goals": g, "min": 18.0, "opp_abbr": "X"})
    with sport.use("nhl"):
        e = compute_edge(logs, "goals", 0.5, -110, lambda df: pd.Series(df["game_id"] % 2 == 0, index=df.index), "even games")
    assert e["beats"] == int((np.array(g[::2]) > 0.5).sum()) and e["n_similar"] == 6
    assert "cleared 0.5 in" in e["summary"][1]
