"""A position sold early is scored at what the sale brought back; its legs keep grading but can't change it."""
from fastapi.testclient import TestClient

from app import board, live, store


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "t.db")
    board.init()
    with store.db() as con:
        con.execute("INSERT INTO board_entry (id, slate_date, kind, n_legs, american_odds, our_chance, book_fair) "
                    "VALUES (1, '2026-12-27', 'parlay', 2, 300, .3, .25), (2, '2026-12-27', 'single', 1, 120, .5, .45)")
        for eid, idx, line, side in ((1, 0, 9.5, "over"), (1, 1, 4.5, "under"), (2, 0, 9.5, "over")):
            con.execute("INSERT INTO board_leg (entry_id, idx, player_id, game_id, market, line, side, over_odds, our_chance, book_fair) "
                        "VALUES (?,?,?,?,?,?,?, -110, .55, .5)", (eid, idx, 7, "g1", "pts", line, side))


def _legs():
    return [dict(r) for r in store.query("SELECT * FROM board_leg ORDER BY entry_id, idx")]


def test_cash_out_counts_its_sale_and_grading_leaves_it(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    r = board.cash_out(1, staked=20.37, returned=59.96)
    assert r["ok"] and r["units"] == 1.94
    live._grade_finals([(l, 6.0) for l in _legs()])          # legs finish: parlay would have missed
    e = store.query("SELECT * FROM board_entry WHERE id=1")[0]
    assert e["result"] == "cashout" and abs(e["cashout"] - 59.96 / 20.37) < 1e-3
    assert [l["result"] for l in _legs()][:2] == ["miss", "miss"]    # legs still graded for the record
    res = board.results("all")
    assert res["all"]["cashouts"] == 1
    assert res["all"]["units"] == round((59.96 / 20.37 - 1) - 1.0, 2)   # cash out + the single (Over 9.5 at 6 missed)
    assert res["all"]["ungraded"] == 0


def test_undo_cash_out_goes_back_to_the_legs(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    board.cash_out(1, 10, 25)
    live._grade_finals([(_legs()[1], 6.0)])                  # Under went over
    board.undo_cash_out(1)
    e = dict(store.query("SELECT result, cashout FROM board_entry WHERE id=1")[0])
    assert e == {"result": "miss", "cashout": None}


def test_cash_out_route_is_this_computer_only(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    from app.api import app
    c = TestClient(app, client=("127.0.0.1", 5555))
    assert c.post("/api/board/1/cashout", json={"staked": 10, "returned": 25}).status_code == 403
    assert c.post("/api/board/1/cashout", headers={"X-Signals-Trade": "1", "cf-ray": "x"},
                  json={"staked": 10, "returned": 25}).status_code == 403
    assert c.post("/api/board/1/cashout", headers={"X-Signals-Trade": "1"}, json={"staked": 0, "returned": 25}).status_code == 422
    assert c.post("/api/board/1/cashout", headers={"X-Signals-Trade": "1"}, json={"staked": 10, "returned": 25}).json()["units"] == 1.5
