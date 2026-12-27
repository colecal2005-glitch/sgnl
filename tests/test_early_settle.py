"""A leg settles the moment it's decided mid-game; its final stat line is filled in once the game ends."""
from app import board, live, store


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "t.db")
    board.init()
    with store.db() as con:
        con.execute("INSERT INTO board_entry (id, slate_date, kind, n_legs, american_odds, our_chance, book_fair) "
                    "VALUES (1, '2026-12-27', 'parlay', 2, 300, .3, .25), (2, '2026-12-27', 'single', 1, 120, .5, .45)")
        for eid, idx, line, side in ((1, 0, 9.5, "over"), (1, 1, 4.5, "under"), (2, 0, 9.5, "over")):
            con.execute("INSERT INTO board_leg (entry_id, idx, player_id, game_id, market, line, side, over_odds, our_chance, book_fair) "
                        "VALUES (?,?,?,?,?,?,?, -110, .55, .5)",
                        (eid, idx, 7, "g1", "pts", line, side))


def _legs():
    return [dict(r) for r in store.query("SELECT * FROM board_leg ORDER BY entry_id, idx")]


def test_cleared_over_settles_now_and_under_going_over_kills_parlay(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    legs = _legs()
    live._grade_finals([(legs[0], 11.0), (legs[2], 11.0)])        # Over 9.5 passed mid-game
    ent = {r["id"]: r for r in store.query("SELECT * FROM board_entry")}
    assert ent[2]["result"] == "hit" and ent[1]["result"] is None   # single cashed; parlay still waiting on its Under
    live._grade_finals([(_legs()[1], 6.0)])                         # Under 4.5 went over: parlay dead right away
    assert store.query("SELECT result FROM board_entry WHERE id=1")[0]["result"] == "miss"
    live._grade_finals([(l, 23.0) for l in _legs()])                # final: stat lines update, results don't
    l = _legs()
    assert [x["actual"] for x in l] == [23.0, 23.0, 23.0] and [x["result"] for x in l] == ["hit", "miss", "hit"]
