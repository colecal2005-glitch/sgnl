import pytest

from app.tracker import book_fair, brier, implied, score, verdict


def test_brier_rewards_the_closer_forecast():
    assert brier(0.6, 1) == pytest.approx(0.16) and brier(0.6, 0) == pytest.approx(0.36)
    assert brier(0.5, 1) == brier(0.5, 0) == 0.25


def test_book_chance_is_devigged():
    # -110 / -110: raw 52.4% each side, 104.8% total -> fair 50%
    v = implied(-110) * 2
    assert book_fair(-110, v) == pytest.approx(0.5)


def _p(our, book, hit, odds=-110):
    return {"our_chance": our, "book_fair": book, "hit": hit, "result": "hit" if hit else "miss", "over_odds": odds}


def test_score_picks_the_closer_side_and_ignores_voids():
    # reality: 7 of 10 hit. we said 70%, book said 55% -> we should be closer
    picks = [_p(.7, .55, 1)] * 7 + [_p(.7, .55, 0)] * 3 + [{"result": "void"}]
    s = score(picks)
    assert s["n"] == 10 and s["hit_rate"] == .7
    assert s["our_brier"] < s["book_brier"] and s["diff"] > 0
    assert s["our_brier"] == pytest.approx(.7 * .09 + .3 * .49)
    assert s["buckets"][0]["range"] == "70-80%" and s["buckets"][0]["hit_rate"] == .7
    assert "We were closer" in verdict(s)


def test_score_book_wins_when_we_are_overconfident():
    picks = [_p(.8, .55, 1)] * 5 + [_p(.8, .55, 0)] * 5
    s = score(picks)
    assert s["diff"] < 0 and "book was closer" in verdict(s)


def test_grade_and_results_end_to_end(tmp_path, monkeypatch):
    from app import store, tracker
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "t.db")
    tracker.init()
    base = dict(slate_date="2026-12-10", game_id="G1", team_abbr="AAA", opp_abbr="BBB", over_odds=-110, is_alt=0,
                book_raw=.52, vig=1.05, edge_tier="Solid", mismatch="pace", matchup_diff_pct=.1, last_season_diff=1.0,
                snapshot_at="x", actual=None, hit=None, result=None)
    store.replace_rows("pick_log", [
        {**base, "player_id": 1, "player_name": "A", "market": "pts", "line": 20.5, "our_chance": .7, "book_fair": .5},
        {**base, "player_id": 2, "player_name": "B", "market": "pra", "line": 30.5, "our_chance": .6, "book_fair": .5},
        {**base, "player_id": 3, "player_name": "C", "market": "reb", "line": 5.5, "our_chance": .6, "book_fair": .5}])
    store.replace_rows("game_logs", [   # player 3 didn't play -> void
        {"player_id": 1, "game_id": "G1", "game_date": "2026-12-10", "pts": 25, "reb": 1, "ast": 1, "fg3m": 0},
        {"player_id": 2, "game_id": "G1", "game_date": "2026-12-10", "pts": 10, "reb": 5, "ast": 5, "fg3m": 0}])
    g = tracker.grade("2026-12-10", refresh=False)
    assert (g["hit"], g["miss"], g["void"]) == (1, 1, 1)
    r = tracker.results("day", "2026-12-10")
    assert r["n"] == 2 and r["hits"] == 1 and r["voids"] == 1
    assert r["our_brier"] == pytest.approx((.3 ** 2 + .6 ** 2) / 2) and r["book_brier"] == .25
    assert r["our_expected"] == pytest.approx(1.3) and r["picks"][0]["our_pen"] == pytest.approx(.09)
    assert tracker.results("all")["days"][0]["date"] == "2026-12-10"


def test_board_add_grade_and_score(tmp_path, monkeypatch):
    from app import board, store
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "b.db")
    board.init()
    store.replace_rows("games", [{"game_id": "G1", "game_date": "2026-12-10", "tip_utc": "2999-01-01T00:00:00+00:00"},
                                 {"game_id": "G2", "game_date": "2026-12-10", "tip_utc": "2000-01-01T00:00:00+00:00"}])
    leg = dict(game_id="G1", team_abbr="AAA", opp_abbr="BBB", over_odds=100, our_chance=.6)
    a = {**leg, "player_id": 1, "player_name": "A", "market": "pts", "line": 20.5}
    b = {**leg, "player_id": 2, "player_name": "B", "market": "reb", "line": 5.5}
    c = {**leg, "player_id": 3, "player_name": "C", "market": "ast", "line": 4.5}
    assert board.add({"kind": "single", "slate_date": "2026-12-10", "legs": [a]})["ok"]
    assert not board.add({"kind": "single", "slate_date": "2026-12-10", "legs": [a]})["ok"]          # duplicate
    assert not board.add({"kind": "single", "slate_date": "2026-12-10", "legs": [{**a, "game_id": "G2"}]})["ok"]  # tipped
    assert board.add({"kind": "parlay", "slate_date": "2026-12-10", "legs": [a, b, c]})["ok"]
    store.replace_rows("game_logs", [   # C didn't play -> void, parlay graded on A + B
        {"player_id": 1, "game_id": "G1", "game_date": "2026-12-10", "pts": 25, "reb": 1, "ast": 1, "fg3m": 0},
        {"player_id": 2, "game_id": "G1", "game_date": "2026-12-10", "pts": 1, "reb": 9, "ast": 1, "fg3m": 0}])
    assert board.grade("2026-12-10")["graded"] == 4
    r = board.results("all")
    par = next(e for e in r["entries"] if e["kind"] == "parlay")
    assert par["result"] == "hit" and par["american_odds"] == 300 and par["our_chance"] == pytest.approx(.36)
    assert r["singles"]["hits"] == 1 and r["parlays"]["n"] == 1 and r["parlays"]["units"] == 3.0
    assert r["legs"]["n"] == 3 and r["legs"]["voids"] == 1


def test_live_clock_math():
    from app.live import _elapsed, _minutes
    assert _minutes("PT05M42.00S") == pytest.approx(5.7)
    assert _elapsed(3, "PT06M00.00S") == 30 and _elapsed(5, "PT02M00.00S") == 51 and _elapsed(0, "") == 0
