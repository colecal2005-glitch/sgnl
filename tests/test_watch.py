from fastapi.testclient import TestClient

from app import watch
from app.api import app


def test_allowed_only_nba_game_and_watch_pages():
    assert watch.allowed("https://www.nba.com/game/uta-vs-sac-0022600451")
    assert watch.allowed("https://www.nba.com/watch/league-pass-stream")
    for bad in ("http://www.nba.com/game/uta-vs-sac-0022600451", "https://evil.com/game/uta-vs-sac-0022600451",
                "https://www.nba.com.evil.com/watch", "https://www.nba.com/game/uta-vs-sac-0022600451 --foo",
                "https://www.nba.com/watch/x\" --disable-web-security", "file:///c:/x", ""):
        assert not watch.allowed(bad), bad


def _client():
    return TestClient(app, client=("127.0.0.1", 5555))


def test_route_launches_chrome_app_window(monkeypatch):
    seen = {}
    monkeypatch.setattr(watch, "find_chrome", lambda: "C:/chrome.exe")
    monkeypatch.setattr(watch.subprocess, "Popen", lambda args, **k: seen.setdefault("args", args))
    r = _client().post("/api/watch", headers={"X-Signals-Trade": "1"},
                       json={"url": "https://www.nba.com/game/uta-vs-sac-0022600451", "w": 960, "h": 680, "x": 960, "y": 0})
    assert r.json()["ok"]
    assert seen["args"] == ["C:/chrome.exe", "--app=https://www.nba.com/game/uta-vs-sac-0022600451",
                            "--window-size=960,680", "--window-position=960,0"]


def test_route_refuses_other_sites_share_link_and_missing_header(monkeypatch):
    monkeypatch.setattr(watch, "find_chrome", lambda: "C:/chrome.exe")
    monkeypatch.setattr(watch.subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(AssertionError("launched")))
    c = _client()
    assert not c.post("/api/watch", headers={"X-Signals-Trade": "1"}, json={"url": "https://example.com"}).json()["ok"]
    assert c.post("/api/watch", json={"url": "https://www.nba.com/watch"}).status_code == 403
    assert c.post("/api/watch", headers={"X-Signals-Trade": "1", "cf-ray": "x"},
                  json={"url": "https://www.nba.com/watch"}).status_code == 403


def test_no_chrome(monkeypatch):
    monkeypatch.setattr(watch, "find_chrome", lambda: None)
    r = watch.open_in_chrome("https://www.nba.com/watch")
    assert not r["ok"] and r["chrome"] is False


def test_extension_route_opens_its_folder(monkeypatch):
    opened = []
    monkeypatch.setattr(watch.os, "startfile", lambda p: opened.append(p), raising=False)
    monkeypatch.setattr(watch.subprocess, "Popen", lambda args, **k: opened.append(args[-1]))
    r = _client().post("/api/watch/extension", headers={"X-Signals-Trade": "1"}).json()
    assert r["ok"] and opened == [str(watch.EXTENSION)]
    assert (watch.EXTENSION / "manifest.json").is_file() and (watch.EXTENSION / "windowed.js").is_file()
    assert _client().post("/api/watch/extension", headers={"X-Signals-Trade": "1", "cf-ray": "x"}).status_code == 403


def test_extension_manifest_only_runs_on_nba_com():
    import json
    m = json.loads((watch.EXTENSION / "manifest.json").read_text())
    assert m["manifest_version"] == 3 and not m.get("permissions") and not m.get("host_permissions")
    assert all(u.startswith(("https://www.nba.com/", "https://*.nba.com/")) for cs in m["content_scripts"] for u in cs["matches"])
