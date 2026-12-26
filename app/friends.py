"""Friends: see each other's positions with one share code. No accounts, no keys.

One person presses "Create share code" and texts the code to the other, who pastes it in. Both apps then post
their last few days of positions (every sport, results as they're graded) to ntfy.sh, a free no-signup message
relay, on a topic named by the code, and read each other's back. Anyone who had the code could read the picks,
so the code is long and random (22 characters).

ntfy keeps a message 12 hours and a file 3 hours, so each app re-shares when its positions change and every
hour while it's open. Settings (settings.json in the data folder): SHARE_CODE, SHARE_NAME, SHARE_ME (a random
id for this app, so it can tell its own posts apart).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import re
import secrets
import sqlite3
import threading
import time

import httpx

from app import settings as st
from app import sport, store

log = logging.getLogger(__name__)

RELAY = "https://ntfy.sh"
DAYS = 4                         # how many days of positions each app shares (today plus the 3 before)
PULL_TTL = 30                    # seconds a read is reused
HEARTBEAT = 3600                 # re-share at least this often (ntfy keeps files 3 hours)
UA = {"User-Agent": "SGNL"}
_lock = threading.Lock()
_state: dict = {"pulled": None, "pulled_at": 0.0, "pushed_at": None, "pushed_ts": 0.0, "pushed_hash": None,
                "error": None, "timer": None}


def code() -> str | None:
    return parse_code(st.get("SHARE_CODE") or "")


def my_name() -> str:
    return (st.get("SHARE_NAME") or "Me").strip()[:30] or "Me"


def me_id() -> str:
    v = st.get("SHARE_ME")
    if not v:
        v = secrets.token_hex(6)
        st.save({"SHARE_ME": v})
    return v


def configured() -> bool:
    return bool(code())


def parse_code(v: str) -> str | None:
    """A share code (sgnl-...), tolerating spaces or a pasted sentence around it."""
    m = re.search(r"sgnl-[A-Za-z0-9_-]{16,64}", v or "")
    return m.group(0) if m else None


def new_code() -> str:
    return "sgnl-" + secrets.token_urlsafe(16)


def file_name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "me"
    return f"picks-{slug}.json"


# ------------------------------------------------------------------ what I share
def _sports_with_data() -> list[str]:
    out = []
    for s in sport.SPORTS:
        with sport.use(s):
            if store.db_path().exists():
                out.append(s)
    return out


def my_entries(today: str | None = None) -> list[dict]:
    """My positions from the last DAYS days, every sport, with their legs and results."""
    from app.data import nba
    today = today or nba.today_et().isoformat()
    since = (dt.date.fromisoformat(today) - dt.timedelta(days=DAYS - 1)).isoformat()
    out = []
    for s in _sports_with_data():
        with sport.use(s):
            try:
                with store.db() as con:
                    con.row_factory = sqlite3.Row
                    es = [dict(r) for r in con.execute(
                        "SELECT * FROM board_entry WHERE slate_date>=? ORDER BY slate_date DESC, id", (since,))]
                    if not es:
                        continue
                    ids = [e["id"] for e in es]
                    legs: dict[int, list] = {}
                    for r in con.execute(f"SELECT * FROM board_leg WHERE entry_id IN ({','.join('?' * len(ids))}) "
                                         "ORDER BY entry_id, idx", ids):
                        legs.setdefault(r["entry_id"], []).append(dict(r))
            except sqlite3.OperationalError:          # no positions table yet in this sport
                continue
        for e in es:
            out.append({"sport": s, "id": e["id"], "slate_date": e["slate_date"], "kind": e["kind"], "name": e["name"],
                        "created_at": e["created_at"], "american_odds": e["american_odds"],
                        "our_chance": e["our_chance"], "book_fair": e["book_fair"], "estimated": e["estimated"],
                        "result": e["result"], "hit": e["hit"],
                        "legs": [{k: l.get(k) for k in ("player_id", "player_name", "game_id", "team_abbr", "opp_abbr",
                                                         "market", "line", "over_odds", "estimated", "is_alt",
                                                         "our_chance", "book_fair", "edge_tier", "mismatch", "actual",
                                                         "hit", "result", "side")}
                                 for l in legs.get(e["id"], [])]})
    return out


# ------------------------------------------------------------------ the relay
def setup(name: str | None, join: str | None = None) -> dict:
    """Create a new share code (join=None) or join a friend's. Shares right away."""
    if name and name.strip():
        st.save({"SHARE_NAME": name.strip()[:30]})
    if join is not None:
        c = parse_code(join)
        if not c:
            return {"ok": False, "message": "That isn't a share code. It starts with sgnl- (copy the whole thing)."}
    else:
        c = new_code()
    st.save({"SHARE_CODE": c})
    me_id()
    _state.update(pulled=None, pulled_at=0.0, pushed_hash=None, error=None)
    r = push(force=True)
    msg = ("Joined. Your positions are shared and his show up on the Friends tab." if join is not None
           else "Share code created. Text it to your friend; he pastes it into his Settings.")
    return {"ok": True, "code": c, "message": msg if r["ok"] else msg + " (First share failed: " + r["message"] + ")"}


def push(force: bool = False) -> dict:
    """Post my positions to the relay (skipped when nothing changed in the last hour)."""
    if not configured():
        return {"ok": False, "message": "Sharing isn't set up."}
    entries = my_entries()
    h = hashlib.sha1(json.dumps(entries, sort_keys=True, default=str).encode()).hexdigest()
    if not force and h == _state["pushed_hash"] and time.time() - _state["pushed_ts"] < HEARTBEAT:
        return {"ok": True, "message": "Up to date."}
    body = json.dumps({"v": 1, "me": me_id(), "name": my_name(), "updated": store.now_iso(), "entries": entries})
    try:
        with httpx.Client(timeout=20, headers=UA) as c:
            r = c.put(f"{RELAY}/{code()}", content=body.encode(),
                      headers={"Filename": file_name(my_name()), "Title": f"SGNL {me_id()}", "Cache": "yes"})
    except httpx.HTTPError as e:
        _state["error"] = f"Couldn't reach the share relay ({type(e).__name__})."
        return {"ok": False, "message": _state["error"]}
    if r.status_code != 200:
        _state["error"] = ("The share relay is limiting requests; trying again later." if r.status_code == 429
                           else f"The share relay answered {r.status_code}.")
        return {"ok": False, "message": _state["error"]}
    _state.update(pushed_at=store.now_iso(), pushed_ts=time.time(), pushed_hash=h, error=None, pulled_at=0.0)
    return {"ok": True, "message": "Shared."}


def push_soon(delay: float = 3.0) -> None:
    """Share after a change (several quick adds become one post)."""
    if not configured():
        return
    with _lock:
        if _state["timer"]:
            _state["timer"].cancel()
        t = threading.Timer(delay, lambda: _safe(push))
        t.daemon = True
        _state["timer"] = t
        t.start()


def _safe(fn):
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        log.warning("friends sync failed: %s", e)
        _state["error"] = f"Sync failed: {type(e).__name__}"


def pull(force: bool = False) -> dict:
    """Everyone else's latest picks: {configured, me, friends: [{name, updated, entries}], error}."""
    base = {"configured": configured(), "me": my_name(), "pushed_at": _state["pushed_at"]}
    if not configured():
        return {**base, "friends": [], "error": None}
    if not force and _state["pulled"] is not None and time.time() - _state["pulled_at"] < PULL_TTL:
        return {**base, **_state["pulled"]}
    mine = me_id()
    try:
        with httpx.Client(timeout=20, headers=UA) as c:
            r = c.get(f"{RELAY}/{code()}/json", params={"poll": "1", "since": "12h"})
            if r.status_code != 200:
                return {**base, "friends": [], "error": f"The share relay answered {r.status_code}."}
            latest: dict[str, dict] = {}                 # sender id -> newest message with a file
            for line in r.text.splitlines():
                try:
                    m = json.loads(line)
                except ValueError:
                    continue
                who = (m.get("title") or "").removeprefix("SGNL ").strip()
                url = (m.get("attachment") or {}).get("url") or ""
                if m.get("event") != "message" or not who or who == mine or not url.startswith(RELAY + "/file/"):
                    continue
                if who not in latest or m.get("time", 0) > latest[who].get("time", 0):
                    latest[who] = m
            friends = []
            for who, m in latest.items():
                a = c.get(m["attachment"]["url"])
                if a.status_code != 200:                 # file expired (his app closed 3+ hours)
                    continue
                try:
                    d = a.json()
                except ValueError:
                    continue
                friends.append({"name": str(d.get("name") or "Friend")[:30], "updated": d.get("updated"),
                                "entries": d.get("entries") or []})
    except httpx.HTTPError as e:
        return {**base, "friends": [], "error": f"Couldn't reach the share relay ({type(e).__name__})."}
    got = {"friends": sorted(friends, key=lambda x: x["name"].lower()), "error": None}
    _state.update(pulled=got, pulled_at=time.time())
    return {**base, **got}


def status() -> dict:
    return {"code": code(), "name": my_name(), "named": bool(st.get("SHARE_NAME")), "configured": configured(),
            "pushed_at": _state["pushed_at"], "error": _state["error"]}


def stop() -> None:
    st.save({"SHARE_CODE": None})
    _state.update(pulled=None, pulled_at=0.0, pushed_hash=None)


# ------------------------------------------------------------------ take his pick
def copy_entry(entry: dict) -> dict:
    """Add one of a friend's positions to mine, at the price and chance he locked in."""
    from app import board
    s = entry.get("sport") or "nba"
    if s not in sport.SPORTS:
        return {"ok": False, "message": "Unknown sport."}
    legs = []
    for l in entry.get("legs") or []:
        est = bool(l.get("estimated"))
        legs.append({**l, "over_odds": None if est else l.get("over_odds"), "est_odds": l.get("over_odds") if est else None})
    with sport.use(s):
        r = board.add({"kind": entry.get("kind") or ("parlay" if len(legs) > 1 else "single"),
                       "name": entry.get("name"), "slate_date": entry.get("slate_date"), "legs": legs})
    if r.get("ok"):
        push_soon()
    return r


def loop() -> None:
    """Every 10 minutes, share if anything changed (graded results), and at least hourly so his view stays live."""
    time.sleep(20)
    while True:
        if configured():
            _safe(push)
        time.sleep(600)
