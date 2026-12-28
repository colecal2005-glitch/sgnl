"""The days slider: period=last&days=N covers today and the N-1 days before it."""
import datetime as dt

from fastapi.testclient import TestClient

from app import board, store
from app.data import nba


def test_last_n_days_window(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(nba, "today_et", lambda: dt.date(2026, 12, 28))
    board.init()
    with store.db() as con:
        for i, day in enumerate(("2026-12-28", "2026-12-25", "2026-12-20", "2026-11-01"), 1):
            con.execute("INSERT INTO board_entry (id, slate_date, kind, n_legs, american_odds, our_chance, book_fair) "
                        "VALUES (?, ?, 'single', 1, 120, .5, .45)", (i, day))
    assert [e["id"] for e in board.results("last", None, 1)["entries"]] == [1]
    r = board.results("last", None, 4)                      # Dec 25 - Dec 28
    assert [e["id"] for e in r["entries"]] == [1, 2] and r["start"] == "2026-12-25" and r["days"] == 4
    assert len(board.results("last", None, 9)["entries"]) == 3
    from app.api import app
    c = TestClient(app)
    assert len(c.get("/api/board?period=last&days=60").json()["entries"]) == 4
    assert c.get("/api/board?period=last&days=0").status_code == 422
