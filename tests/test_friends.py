"""Friends tab: sharing positions with a share code through the ntfy.sh relay. The relay is faked."""
import json

import httpx
import pytest

from app import friends
from app import settings as st


@pytest.fixture
def relay(tmp_path, monkeypatch):
    monkeypatch.setattr(st, "SETTINGS_PATH", tmp_path / "settings.json")
    for k in ("SHARE_CODE", "SHARE_NAME", "SHARE_ME"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(st, "_dotenv", lambda name: None)
    box = {"msgs": [], "files": {}, "n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if req.method == "PUT":
            box["n"] += 1
            fid = f"f{box['n']}"
            box["files"][fid] = req.content
            box["msgs"].append({"event": "message", "time": box["n"], "title": req.headers["title"],
                                "attachment": {"url": f"https://ntfy.sh/file/{fid}.json"}, "topic": path[1:]})
            return httpx.Response(200, json={"id": fid})
        if path.endswith("/json"):
            topic = path[1:-5]
            return httpx.Response(200, text="\n".join(json.dumps(m) for m in box["msgs"] if m["topic"] == topic))
        if path.startswith("/file/"):
            fid = path[6:-5]
            return httpx.Response(200, content=box["files"][fid]) if fid in box["files"] else httpx.Response(404)
        return httpx.Response(404)

    real = httpx.Client
    monkeypatch.setattr(friends.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(friends, "my_entries", lambda today=None: [{"sport": "nba", "id": 1, "slate_date": "2026-12-26",
                                                                     "kind": "single", "name": "Mine", "legs": []}])
    friends._state.update(pulled=None, pulled_at=0.0, pushed_at=None, pushed_ts=0.0, pushed_hash=None, error=None)
    return box


def test_codes():
    c = friends.new_code()
    assert c.startswith("sgnl-") and len(c) >= 25 and friends.parse_code("here you go: " + c + " !") == c
    assert friends.parse_code("hello") is None


def test_create_join_and_see_each_other(relay):
    assert not friends.configured() and friends.pull()["friends"] == []
    r = friends.setup("Cole")
    assert r["ok"] and friends.configured() and len(relay["msgs"]) == 1
    code = r["code"]
    # his app joins with the code (a second app: different id and name)
    his = {"v": 1, "me": "his-id", "name": "Jake", "updated": "t",
           "entries": [{"sport": "nba", "id": 7, "slate_date": "2026-12-26", "kind": "single", "name": "His pick", "legs": []}]}
    relay["files"]["h1"] = json.dumps(his).encode()
    relay["msgs"].append({"event": "message", "time": 99, "title": "SGNL his-id", "topic": code,
                          "attachment": {"url": "https://ntfy.sh/file/h1.json"}})
    got = friends.pull(force=True)
    assert [f["name"] for f in got["friends"]] == ["Jake"]            # my own posts never show back
    assert got["friends"][0]["entries"][0]["name"] == "His pick"
    assert friends.push()["message"] == "Up to date."                 # nothing changed: no extra post
    assert friends.status()["code"] == code
    friends.stop()
    assert not friends.configured()


def test_join_rejects_bad_code(relay):
    assert friends.setup("Cole", join="nope")["ok"] is False
    assert friends.setup("Jake", join="sgnl-" + "a" * 22)["ok"] is True


def test_copy_keeps_his_price_and_estimated_lines(monkeypatch):
    from app import board
    seen = {}
    monkeypatch.setattr(board, "add", lambda e: seen.update(e) or {"ok": True, "message": "Added"})
    monkeypatch.setattr(friends, "push_soon", lambda *a: None)
    leg = {"player_id": 1, "market": "pts", "line": 20.5, "over_odds": 150, "estimated": 1, "our_chance": 0.45,
           "game_id": "g1", "side": "under"}
    r = friends.copy_entry({"sport": "nhl", "kind": "single", "name": "x", "slate_date": "2026-12-26", "legs": [leg]})
    assert r["ok"] and seen["legs"][0]["est_odds"] == 150 and seen["legs"][0]["over_odds"] is None
    assert seen["legs"][0]["side"] == "under" and seen["slate_date"] == "2026-12-26"
    assert friends.copy_entry({"sport": "mlb", "legs": []})["ok"] is False
