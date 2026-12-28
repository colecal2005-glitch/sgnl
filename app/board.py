"""My Board: picks and parlays you chose yourself, graded and scored the same way as the auto log.

Every entry is frozen when you add it: the line, DK's price, our chance and the book's de-vigged
chance at that moment. Adding is refused once a leg's game has tipped, so every entry is a true
before-the-game call. Grading reads the same box scores as the tracker.

A parlay hits when every leg goes over. A leg whose player didn't play is void and dropped (as DK
does): the parlay is then graded on the legs left, at their combined price and chances.
"""
from __future__ import annotations

from app import store
from app.tracker import STAT_SQL, TYPICAL_VIG, book_fair, implied, main_line_vig, score, verdict

SCHEMA = """
CREATE TABLE IF NOT EXISTS board_entry (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slate_date TEXT, kind TEXT, name TEXT, created_at TEXT,
    n_legs INTEGER, american_odds INTEGER, our_chance REAL, book_fair REAL, estimated INTEGER,
    result TEXT, hit INTEGER                          -- hit | miss | void | NULL (waiting)
);
CREATE TABLE IF NOT EXISTS board_leg (
    entry_id INTEGER, idx INTEGER, player_id INTEGER, player_name TEXT, game_id TEXT,
    team_abbr TEXT, opp_abbr TEXT, market TEXT, line REAL, over_odds INTEGER, estimated INTEGER,
    is_alt INTEGER, our_chance REAL, book_fair REAL, edge_tier TEXT, mismatch TEXT,
    actual REAL, hit INTEGER, result TEXT, side TEXT DEFAULT 'over',   -- over | under (Kalshi NO)
    PRIMARY KEY (entry_id, idx)
);
"""

MAX_LEGS = 12


def init() -> None:
    store.init_db()
    with store.db() as con:
        con.executescript(SCHEMA)
        cols = {r[1] for r in con.execute("PRAGMA table_info(board_entry)")}
        if "cashout" not in cols:                   # what came back per 1u staked when you sold early
            con.execute("ALTER TABLE board_entry ADD COLUMN cashout REAL")
            con.execute("ALTER TABLE board_entry ADD COLUMN cashout_at TEXT")
    store.init_db()                                 # adds `side` to a board made before Unders existed


def to_dec(american: float) -> float:
    return 1 + american / 100 if american > 0 else 1 + 100 / abs(american)


def to_american(d: float) -> int:
    return round((d - 1) * 100) if d >= 2 else round(-100 / (d - 1))


def _tips(game_ids: list[str]) -> dict[str, str | None]:
    if not game_ids:
        return {}
    rows = store.query(f"SELECT game_id, tip_utc FROM games WHERE game_id IN ({','.join('?' * len(game_ids))})",
                       tuple(game_ids))
    return {r["game_id"]: r["tip_utc"] for r in rows}


def _combine(legs: list[dict]) -> dict:
    """Price + chances of a set of legs, treated as independent."""
    d, our, book = 1.0, 1.0, 1.0
    for l in legs:
        d *= to_dec(l["over_odds"])
        our *= l["our_chance"]
        book *= l["book_fair"]
    return {"american_odds": to_american(d), "our_chance": round(our, 4), "book_fair": round(book, 4)}


# ------------------------------------------------------------------ add / remove
def add(entry: dict, started_ok: bool = False, paid: float | None = None) -> dict:
    """entry = {kind: single|parlay, name?, slate_date, legs: [{player_id, market, line, over_odds | est_odds,
    our_chance, game_id, ...}]}. Prices and chances are frozen as sent (they came from this app's own API).

    started_ok / paid: only for a bet already bought on Kalshi (kalshi_import). Its game may have started, and
    the entry is priced at what you actually paid a contract (0-1) instead of the legs multiplied together."""
    init()
    legs_in = entry.get("legs") or []
    if not legs_in:
        return {"ok": False, "message": "Nothing to add."}
    if len(legs_in) > MAX_LEGS:
        return {"ok": False, "message": f"A parlay can have at most {MAX_LEGS} legs."}
    kind = "single" if len(legs_in) == 1 and entry.get("kind") != "parlay" else "parlay"
    date = entry["slate_date"]
    tips = _tips([str(l.get("game_id")) for l in legs_in])
    now = store.now_iso()
    vig = main_line_vig(date)
    legs = []
    for i, l in enumerate(legs_in):
        gid = str(l.get("game_id"))
        if gid not in tips:
            return {"ok": False, "message": f"{l.get('player_name')}: that game isn't on the {date} slate."}
        if tips[gid] and tips[gid] <= now and not started_ok:
            return {"ok": False, "message": f"{l.get('player_name')}'s game has already started; only before-tip picks count."}
        odds, est = l.get("over_odds"), 0
        if odds is None:
            odds, est = l.get("est_odds"), 1
        if odds is None or l.get("our_chance") is None:
            return {"ok": False, "message": f"{l.get('player_name')}: no price or chance for that line."}
        pid, mkt = int(l["player_id"]), l["market"]
        if mkt not in STAT_SQL:
            return {"ok": False, "message": f"Unknown bet type {mkt}."}
        legs.append({
            "idx": i, "player_id": pid, "player_name": l.get("player_name"), "game_id": gid,
            "team_abbr": l.get("team_abbr"), "opp_abbr": l.get("opp_abbr"), "market": mkt,
            "line": float(l["line"]), "over_odds": int(odds), "estimated": est, "is_alt": int(bool(l.get("is_alt"))),
            "our_chance": round(float(l["our_chance"]), 4),
            "book_fair": round(book_fair(odds, vig.get((pid, mkt)) if not est else TYPICAL_VIG), 4),
            "edge_tier": l.get("edge_tier"), "mismatch": l.get("mismatch"),
            "actual": None, "hit": None, "result": None, "side": "under" if l.get("side") == "under" else "over",
        })
    if len({(l["player_id"], l["market"]) for l in legs}) < len(legs):    # (over AND under of one prop = no bet)
        return {"ok": False, "message": "Same player and bet type twice in one parlay."}
    if kind == "single":
        l = legs[0]
        dupe = store.query(
            "SELECT e.id FROM board_entry e JOIN board_leg g ON g.entry_id=e.id WHERE e.kind='single' AND "
            "e.slate_date=? AND g.player_id=? AND g.market=? AND g.line=? AND COALESCE(g.side,'over')=?",
            (date, l["player_id"], l["market"], l["line"], l["side"]))
        if dupe:
            return {"ok": False, "message": f"{l['player_name']} {_ou(l)} {l['line']} is already on your board.", "id": dupe[0]["id"]}
    c = _combine(legs)
    if paid and 0 < paid < 1:
        c.update(american_odds=to_american(1 / paid), book_fair=round(paid, 4))
    name = (entry.get("name") or "").strip()[:60] or (
        f"{legs[0]['player_name']} {_ou(legs[0])} {legs[0]['line']}" if kind == "single" else f"{len(legs)}-leg parlay")
    with store.db() as con:
        cur = con.execute(
            "INSERT INTO board_entry (slate_date, kind, name, created_at, n_legs, american_odds, our_chance, book_fair, "
            "estimated) VALUES (?,?,?,?,?,?,?,?,?)",
            (date, kind, name, now, len(legs), c["american_odds"], c["our_chance"], c["book_fair"],
             int(any(l["estimated"] for l in legs))))
        eid = cur.lastrowid
        cols = ["entry_id"] + list(legs[0].keys())
        con.executemany(f"INSERT INTO board_leg ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                        [(eid, *l.values()) for l in legs])
    return {"ok": True, "id": eid, "message": f"Added {name} to your board."}


def _ou(l: dict) -> str:
    return "U" if l.get("side") == "under" else "O"


def hit_of(actual: float, line: float, side: str | None) -> int:
    """Over: beat the line. Under (Kalshi NO): stayed below it. Lines end in .5, so no pushes."""
    return int(actual < line) if side == "under" else int(actual > line)


def remove(entry_id: int) -> dict:
    init()
    legs = store.query("SELECT game_id FROM board_leg WHERE entry_id=?", (entry_id,))
    if not legs:
        return {"ok": False, "message": "Not on your board."}
    now = store.now_iso()
    if any(t and t <= now for t in _tips([l["game_id"] for l in legs]).values()):
        return {"ok": False, "message": "A game in this entry has started, so it stays on the record."}
    with store.db() as con:
        con.execute("DELETE FROM board_leg WHERE entry_id=?", (entry_id,))
        con.execute("DELETE FROM board_entry WHERE id=?", (entry_id,))
    return {"ok": True, "message": "Removed."}


def cash_out(entry_id: int, staked: float, returned: float) -> dict:
    """You sold the position before it settled: staked = what it cost you, returned = what the sale brought back
    (both in dollars, after fees). Scored at that, returned / staked per 1u; its legs keep grading as usual."""
    init()
    e = store.query("SELECT id, name FROM board_entry WHERE id=?", (entry_id,))
    if not e:
        return {"ok": False, "message": "Not on your board."}
    if not (staked and staked > 0) or returned is None or returned < 0:
        return {"ok": False, "message": "Need what it cost and what you got back."}
    mult = round(returned / staked, 4)
    with store.db() as con:
        con.execute("UPDATE board_entry SET result='cashout', hit=NULL, cashout=?, cashout_at=? WHERE id=?",
                    (mult, store.now_iso(), entry_id))
    return {"ok": True, "cashout": mult, "units": round(mult - 1, 2),
            "message": f"{e[0]['name']}: cashed out at {mult - 1:+.2f}u."}


def undo_cash_out(entry_id: int) -> dict:
    init()
    with store.db() as con:
        con.execute("UPDATE board_entry SET result=NULL, hit=NULL, cashout=NULL, cashout_at=NULL WHERE id=?", (entry_id,))
        _settle(con, entry_id)
    return {"ok": True, "message": "Cash out removed."}


def entry_units(e: dict) -> float | None:
    """Profit at 1u: a hit pays its odds, a miss loses 1u, a cash out is what came back minus the 1u."""
    if e.get("result") == "cashout" and e.get("cashout") is not None:
        return e["cashout"] - 1
    if e.get("result") == "hit":
        return to_dec(e.get("american_odds", e.get("over_odds"))) - 1
    if e.get("result") == "miss":
        return -1.0
    return None


# ------------------------------------------------------------------ grade
def _settle(con, entry_id: int) -> None:
    row = con.execute("SELECT result FROM board_entry WHERE id=?", (entry_id,)).fetchone()
    if row is not None and row["result"] == "cashout":
        return                                      # sold early: the legs still grade, the entry stays at its sale
    legs = [dict(r) for r in con.execute("SELECT * FROM board_leg WHERE entry_id=? ORDER BY idx", (entry_id,))]
    live = [l for l in legs if l["result"] != "void"]
    c = _combine(live) if live else {"american_odds": None, "our_chance": None, "book_fair": None}
    if not live:
        result, hit = "void", None
    elif any(l["result"] == "miss" for l in live):
        result, hit = "miss", 0
    elif all(l["result"] == "hit" for l in live):
        result, hit = "hit", 1
    else:
        result, hit = None, None
    # Once a leg voids, the entry is scored on what's left (its price and chances shrink with it).
    if result is not None and len(live) < len(legs):
        con.execute("UPDATE board_entry SET result=?, hit=?, american_odds=?, our_chance=?, book_fair=? WHERE id=?",
                    (result, hit, c["american_odds"], c["our_chance"], c["book_fair"], entry_id))
    else:
        con.execute("UPDATE board_entry SET result=?, hit=? WHERE id=?", (result, hit, entry_id))


def _sync_early(today: str) -> None:
    """Legs settle mid-game the moment they're decided (an Over past the line, an Under that went over), with the
    stat as it stood then. Once the game logs are in, put the final stat line on them; the result can't change."""
    from datetime import date, timedelta
    since = (date.fromisoformat(today) - timedelta(days=3)).isoformat()
    legs = store.query("SELECT l.entry_id, l.idx, l.player_id, l.game_id, l.market, l.actual FROM board_leg l JOIN board_entry e "
                       "ON e.id=l.entry_id WHERE l.result IN ('hit','miss') AND e.slate_date BETWEEN ? AND ?", (since, today))
    if not legs:
        return
    with store.db() as con:
        for l in legs:
            r = con.execute(f"SELECT {STAT_SQL[l['market']]} AS v FROM game_logs WHERE player_id=? AND game_id=?",
                            (l["player_id"], l["game_id"])).fetchone()
            if r is not None and r["v"] is not None and float(r["v"]) != l["actual"]:
                con.execute("UPDATE board_leg SET actual=? WHERE entry_id=? AND idx=?", (float(r["v"]), l["entry_id"], l["idx"]))


def grade(today: str) -> dict:
    """Mark every waiting leg from finished games, then settle the entries. Box scores must already be pulled."""
    init()
    _sync_early(today)
    legs = store.query("SELECT entry_id, idx, player_id, game_id, market, line, side FROM board_leg l JOIN board_entry e "
                       "ON e.id=l.entry_id WHERE l.result IS NULL AND e.slate_date<=?", (today,))
    if not legs:
        return {"ok": True, "message": "Board: nothing waiting.", "graded": 0}
    gids = list({l["game_id"] for l in legs})
    done = {r["game_id"] for r in store.query(
        f"SELECT DISTINCT game_id FROM game_logs WHERE game_id IN ({','.join('?' * len(gids))})", tuple(gids))}
    n, touched = 0, set()
    with store.db() as con:
        for l in legs:
            if l["game_id"] not in done:
                continue
            r = con.execute(f"SELECT {STAT_SQL[l['market']]} AS v FROM game_logs WHERE player_id=? AND game_id=?",
                            (l["player_id"], l["game_id"])).fetchone()
            if r is None or r["v"] is None:
                actual, hit, res = None, None, "void"
            else:
                actual = float(r["v"])
                hit = hit_of(actual, l["line"], l.get("side"))
                res = "hit" if hit else "miss"
            con.execute("UPDATE board_leg SET actual=?, hit=?, result=? WHERE entry_id=? AND idx=?",
                        (actual, hit, res, l["entry_id"], l["idx"]))
            n += 1
            touched.add(l["entry_id"])
        for eid in touched:
            _settle(con, eid)
    waiting = len(legs) - n
    return {"ok": True, "graded": n,
            "message": f"Board: graded {n} leg{'s' if n != 1 else ''}" + (f", {waiting} still waiting" if waiting else "")}


# ------------------------------------------------------------------ results
def _summary(rows: list[dict]) -> dict:
    s = score([{**r, "over_odds": r["american_odds"]} if "american_odds" in r else r for r in rows])
    s["verdict"] = verdict(s)
    graded = [r for r in rows if r["result"] in ("hit", "miss")]
    s.update(logged=len(rows), voids=sum(1 for r in rows if r["result"] == "void"),
             ungraded=sum(1 for r in rows if r["result"] is None),
             our_expected=sum(r["our_chance"] for r in graded), book_expected=sum(r["book_fair"] for r in graded))
    cashed = [r for r in rows if r.get("result") == "cashout" and r.get("cashout") is not None]
    s["cashouts"] = len(cashed)
    if graded or cashed:      # actual profit on $1 per entry at the logged price; cash outs at what they sold for
        s["units"] = round(sum(entry_units(r) for r in graded + cashed), 2)
    return s


def unique_days(limit: int = 30) -> list[dict]:
    """Each slate's unique picks (same player / game / stat / line / side on several tickets counts once),
    how many hit, and how many the model and the no-vig market expected. Newest slate first."""
    rows = store.query("SELECT e.slate_date, l.* FROM board_leg l JOIN board_entry e ON e.id=l.entry_id "
                       "ORDER BY e.slate_date DESC, l.entry_id, l.idx")
    days: dict[str, dict] = {}
    for r in rows:
        d = days.setdefault(r["slate_date"], {"date": r["slate_date"], "picks": {}})
        side = r.get("side") or "over"
        k = (r["player_id"], r["game_id"], r["market"], r["line"], side)
        if k in d["picks"]:
            d["picks"][k]["copies"] += 1
            continue
        d["picks"][k] = {"player_name": r["player_name"], "team_abbr": r["team_abbr"], "opp_abbr": r["opp_abbr"],
                         "market": r["market"], "line": r["line"], "side": side, "odds": r["over_odds"],
                         "our_chance": r["our_chance"], "book_fair": r["book_fair"], "actual": r["actual"],
                         "result": r["result"], "copies": 1}
    out = []
    for d in list(days.values())[:limit]:
        picks = list(d["picks"].values())
        g = [p for p in picks if p["result"] in ("hit", "miss")]
        out.append({"date": d["date"], "n": len(picks), "graded": len(g), "hits": sum(p["result"] == "hit" for p in g),
                    "voids": sum(p["result"] == "void" for p in picks),
                    "model": round(sum(p["our_chance"] or 0 for p in g), 2), "market": round(sum(p["book_fair"] or 0 for p in g), 2),
                    "units": round(sum((to_dec(p["odds"]) - 1) if p["result"] == "hit" else -1.0 for p in g), 2),
                    "picks": sorted(picks, key=lambda p: (p["result"] is None, p["result"] != "hit", -(p["our_chance"] or 0)))})
    return out


def results(period: str = "all", date: str | None = None, days: int = 7) -> dict:
    from app.data import nba
    from app.tracker import period_range
    init()
    today = nba.today_et().isoformat()
    if period == "today":
        from app import sport
        if sport.is_nfl():
            from app.nfl.data import slate_key
            today = slate_key()
        start = end = label = today
    elif period == "last":   # the last N days, today included
        import datetime as dt
        s0 = dt.date.fromisoformat(today) - dt.timedelta(days=max(1, days) - 1)
        start, end = s0.isoformat(), today
        label = "Today" if days <= 1 else f"Last {days} days ({s0:%b} {s0.day} - today)"
    else:
        start, end, label = period_range(period, date, today)
    entries = store.query("SELECT * FROM board_entry WHERE slate_date BETWEEN ? AND ? ORDER BY slate_date DESC, id DESC",
                          (start, end))
    ids = [e["id"] for e in entries]
    legs = store.query(f"SELECT * FROM board_leg WHERE entry_id IN ({','.join('?' * len(ids))}) ORDER BY entry_id, idx",
                       tuple(ids)) if ids else []
    by = {}
    for l in legs:
        by.setdefault(l["entry_id"], []).append(l)
    now = store.now_iso()
    tips = _tips(list({l["game_id"] for l in legs}))
    for e in entries:
        e["legs"] = by.get(e["id"], [])
        e["locked"] = any(tips.get(l["game_id"]) and tips[l["game_id"]] <= now for l in e["legs"])
    singles = [e for e in entries if e["kind"] == "single"]
    parlays = [e for e in entries if e["kind"] == "parlay"]
    slate = {e["id"]: e["slate_date"] for e in entries}
    seen: dict[tuple, dict] = {}
    for l in legs:   # unique picks: the same player / game / stat / line / side on several tickets counts once
        k = (slate.get(l["entry_id"]), l["player_id"], l["game_id"], l["market"], l["line"], l.get("side") or "over")
        if k in seen:
            seen[k]["_copies"] += 1
        else:
            seen[k] = {**l, "_copies": 1}
    uniq = _summary(list(seen.values()))
    uniq["copies"] = sum(v["_copies"] for v in seen.values())
    dates = [r["slate_date"] for r in store.query("SELECT DISTINCT slate_date FROM board_entry ORDER BY slate_date DESC")]
    return {"period": period, "label": label, "start": start, "end": end, "today": today, "days": days if period == "last" else None,
            "all": _summary(entries), "singles": _summary(singles), "parlays": _summary(parlays),
            "legs": _summary(legs),          # every leg on the board, singles and parlay legs alike
            "unique": uniq, "dates": dates,
            "entries": entries, "unique_days": unique_days()}
