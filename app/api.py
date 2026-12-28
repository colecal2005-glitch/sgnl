"""FastAPI routes. Every handler degrades to a JSON error instead of crashing the UI."""
from __future__ import annotations

import logging
import re
import time
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import sport, store
from app.config import NFL_DB_PATH, NHL_DB_PATH, ROOT
from app.mismatches import Context, context, markets, order, registry

log = logging.getLogger("parlay")
app = FastAPI(title="NBA Parlay Builder")
WEB = ROOT / "web"
SOURCES = ("nba", "injuries", "lineups", "odds")
NFL_SOURCES = ("nfl", "injuries", "weather", "odds")
NHL_SOURCES = ("nhl", "injuries", "odds")


class SportMiddleware:
    """Pure ASGI: read ?sport=nba|nfl (default nba) and set it for the whole request, so every module
    (store.connect picks the sport's database) sees it. Unknown values are a 400."""

    def __init__(self, app_):
        self.app = app_

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        from urllib.parse import parse_qs
        q = parse_qs(scope.get("query_string", b"").decode())
        name = (q.get("sport") or ["nba"])[0].lower()
        if name not in sport.SPORTS:
            resp = JSONResponse(status_code=400, content={"detail": f"sport must be one of {', '.join(sport.SPORTS)}"})
            return await resp(scope, receive, send)
        tok = sport.set_(name)
        try:
            await self.app(scope, receive, send)
        finally:
            sport._current.reset(tok)


app.add_middleware(SportMiddleware)


def _sports_on() -> list[str]:
    """Background jobs run for the NBA always, and for the NFL / NHL once their data has been built."""
    return ["nba"] + (["nfl"] if NFL_DB_PATH.exists() else []) + (["nhl"] if NHL_DB_PATH.exists() else [])


@app.on_event("startup")
def _startup() -> None:
    store.init_db()
    import threading
    threading.Thread(target=_snapshot_loop, daemon=True, name="pick-snapshot").start()
    threading.Thread(target=_grade_loop, daemon=True, name="pick-grade").start()
    threading.Thread(target=_warm_loop, daemon=True, name="sheet-warm").start()
    from app import friends
    threading.Thread(target=friends.loop, daemon=True, name="friends-share").start()


def _warm_loop() -> None:
    """Keep today's sheet scored in the background (app/legs.py caches it per data version), so opening the
    app or changing a filter doesn't wait ~30s on a big slate. Rebuilds after a refresh or every 10 minutes."""
    from app.legs import build_legs_multi
    from app.mismatches import context, order
    time.sleep(5)
    while True:
        for sp in _sports_on():
            with sport.use(sp):
                try:
                    ctx = context(None)
                    build_legs_multi(ctx, list(order()), k=1)
                except Exception:  # noqa: BLE001
                    log.exception("sheet warm-up failed (%s)", sp)
        time.sleep(30)


_SNAP_LOCK = __import__("threading").Lock()


def _auto_snapshot() -> None:
    """Log tonight's singles for the results test, once, before the first tip (NFL: once per game day)."""
    if not _SNAP_LOCK.acquire(blocking=False):
        return
    try:
        from app import tracker
        for sp in _sports_on():
            with sport.use(sp):
                try:
                    r = tracker.ensure_snapshot()
                    if r:
                        log.info("results snapshot (%s): %s", sp, r.get("message"))
                except Exception:  # noqa: BLE001
                    log.exception("results snapshot failed (%s)", sp)
    finally:
        _SNAP_LOCK.release()


def _grade_loop() -> None:
    """Grade the daily auto picks from live final box scores every minute (shares the live cache)."""
    from app import live
    from app.data import nba
    while True:
        for sp in _sports_on():
            with sport.use(sp):
                try:
                    n = live.grade_picks(nba.today_et().isoformat())
                    if n:
                        log.info("auto picks (%s): graded %d from final box scores", sp, n)
                except Exception:  # noqa: BLE001
                    log.exception("auto pick grading failed (%s)", sp)
        time.sleep(60)


def _snapshot_loop() -> None:
    while True:
        _auto_snapshot()
        time.sleep(20 * 60)


@app.exception_handler(Exception)
async def _any_error(_req, exc: Exception):
    log.exception("unhandled")
    return JSONResponse(status_code=500, content={"error": f"{type(exc).__name__}: {exc}"})


def _freshness(date: str | None = None) -> dict:
    st = store.refresh_status()
    out = {s: st.get(s, {"source": s, "last_ok": None, "status": "never", "message": "not pulled yet"})
           for s in (NFL_SOURCES if sport.is_nfl() else NHL_SOURCES if sport.is_nhl() else SOURCES)}
    if date and f"odds@{date}" in st:           # DK lines are per date: show the chosen slate's pull
        out["odds"] = {**st[f"odds@{date}"], "source": "odds"}
    return out


def _check_date(date: str | None) -> str | None:
    if date is None:
        return None
    try:
        import datetime as dt
        dt.date.fromisoformat(date)
    except ValueError:
        raise HTTPException(400, "date must be YYYY-MM-DD")
    return date


@app.get("/api/dates")
def dates() -> dict:
    """Today and tomorrow (US/Eastern) plus how many games / DK props are cached for each.
    NFL: this week and next week (a slate is keyed by its first game day)."""
    import datetime as dt

    today = context().date_et
    if sport.is_nfl():
        later = [r["game_date"] for r in store.query(
            "SELECT DISTINCT game_date FROM games WHERE game_date>? ORDER BY game_date LIMIT 1", (today,))]
        days, labels = [today, *later], ["This week", "Next week"]
    elif sport.is_nhl():
        # hockey has off nights (the holiday break, the All-Star week): the second slate is the next night with games
        nxt = [r["game_date"] for r in store.query(
            "SELECT DISTINCT game_date FROM games WHERE game_date>? ORDER BY game_date LIMIT 1", (today,))]
        tomorrow = (dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat()
        d2 = nxt[0] if nxt else tomorrow
        days = [today, d2]
        labels = ["Today", "Tomorrow" if d2 == tomorrow else dt.date.fromisoformat(d2).strftime("%a %b ") +
                  str(dt.date.fromisoformat(d2).day)]
    else:
        days, labels = [today, (dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat()], ["Today", "Tomorrow"]
    out = []
    for i, d in enumerate(days):
        games = store.query("SELECT * FROM games WHERE game_date=?", (d,))
        ids = [g["game_id"] for g in games]
        n_props = store.query(f"SELECT COUNT(*) n FROM props WHERE game_id IN ({','.join('?' * len(ids))})",
                              tuple(ids))[0]["n"] if ids else 0
        row = {"date": d, "label": labels[i], "games": len(ids), "props": n_props}
        if sport.is_nfl() and games:
            row.update(week=games[0].get("week"), last=max(g.get("kick_date") or d for g in games))
        out.append(row)
    return {"dates": out}


@app.get("/api/sport")
def sport_info() -> dict:
    """What the UI needs to label things for the chosen sport."""
    t = sport.tuning()
    nfl = sport.is_nfl()
    out = {"sport": sport.get(), "markets": markets(), "recent_n": t.recent_n, "recent_label": t.recent_label,
           "baseline_games": t.baseline_games, "min_role": t.min_role,
           "role_unit": "snap %" if nfl else "min", "slate_word": "week" if nfl else "night",
           "sources": list(NFL_SOURCES if nfl else NHL_SOURCES if sport.is_nhl() else SOURCES)}
    if nfl:
        from app.data import lines
        out["lines_setting"] = lines.source_setting()
    return out


# ---------------------------------------------------------------- routes
@app.get("/api/health")
def health() -> dict:
    return {"sources": _freshness()}


@app.get("/api/slate")
def slate(date: str | None = None) -> dict:
    ctx = context(_check_date(date))
    counts = {r["game_id"]: r["n"] for r in store.query(
        "SELECT game_id, COUNT(*) n FROM props WHERE player_id IS NOT NULL AND COALESCE(is_alt,0)=0 GROUP BY game_id")}
    alts = {r["game_id"]: r["n"] for r in store.query(
        "SELECT game_id, COUNT(*) n FROM props WHERE player_id IS NOT NULL AND is_alt=1 GROUP BY game_id")}
    games = [{
        "game_id": g["game_id"], "away": g["away_abbr"], "home": g["home_abbr"],
        "tip_utc": g["tip_utc"], "status_text": g["status_text"], "kick_date": g.get("kick_date"),
        "n_props": counts.get(g["game_id"], 0), "n_alt": alts.get(g["game_id"], 0),
        "has_props": counts.get(g["game_id"], 0) > 0,
    } for g in ctx.games]
    return {"date": ctx.date_et, "games": games, "freshness": _freshness(ctx.date_et)}


@app.get("/api/mismatches")
def mismatches() -> list[dict]:
    reg = registry()
    return [{"key": k, "label": reg[k].label, "group": reg[k].group, "markets": sorted(reg[k].markets),
             "player_side": reg[k].player_side, "defense_side": reg[k].defense_side,
             "data_source": reg[k].data_source, "plain": reg[k].plain,
             "situation_lift": getattr(reg[k], "situation_lift", None)} for k in order()]


MismatchKey = str        # checked against the chosen sport's registry (_check_keys)


def _check_keys(keys: list[str]) -> None:
    bad = [k for k in keys if k not in registry()]
    if bad:
        raise HTTPException(400, f"unknown signal {', '.join(bad)} for {sport.get().upper()}")


def _check_market(m: str) -> str:
    if m not in markets():
        raise HTTPException(400, f"unknown bet type {m} for {sport.get().upper()}; choose from {', '.join(markets())}")
    return m


class TargetHit(BaseModel):
    l5: float | None = 4
    l10: float | None = 7
    l20: float | None = 0.60


class BuildReq(BaseModel):
    game_ids: list[str] = Field(default_factory=list)
    same_game_only: bool = False
    include_alt: bool = True          # allow DK alternate lines as legs
    min_edge: Literal["any", "lean", "solid", "strong"] = "lean"   # edge filter vs tonight's price
    # "targets" = closest to odds/legs/hit targets; "best_value" = stack the biggest edges;
    # "safest" = likeliest legs that still beat their price (odds/hit targets ignored in both)
    target_mode: Literal["recommended", "targets", "best_value", "safest", "singles"] = "targets"
    date: str | None = None           # slate date YYYY-MM-DD (US/Eastern); default today
    markets: list[str] = Field(default_factory=list)      # empty = every bet type of the sport
    target_odds: float = 500
    target_legs: int = Field(3, ge=2, le=6)
    target_hit: TargetHit = Field(default_factory=TargetHit)
    # Pick one or more. `mismatch` (single) is still accepted for the brief's original contract.
    mismatch: MismatchKey | None = None
    mismatches: list[MismatchKey] = Field(default_factory=list)
    positions_only: bool = False      # build only from legs already on My Board for this slate
    ignore_targets: bool = False      # Hit my targets: skip the odds/hit targets, just the best-value parlays


@app.post("/api/build")
def build(req: BuildReq) -> dict:
    from app.search import build as run_build

    if req.target_odds == 0 or -100 < req.target_odds < 100:
        raise HTTPException(400, "target_odds must be American odds (e.g. +500 or -150)")
    if not req.mismatch and not req.mismatches and not req.positions_only:
        raise HTTPException(400, "pick at least one mismatch")
    _check_keys([*([req.mismatch] if req.mismatch else []), *req.mismatches])
    for m in req.markets:
        _check_market(m)
    t0 = time.perf_counter()
    payload = req.model_dump()
    payload["markets"] = payload["markets"] or markets()
    res = run_build(payload, context(_check_date(req.date)))
    res["elapsed_s"] = round(time.perf_counter() - t0, 2)
    res["request"] = payload
    res["freshness"] = _freshness(req.date)
    return res


@app.get("/api/leg")
def leg(player_id: int, market: str, line: float,
        mismatch: MismatchKey, odds: float | None = None, date: str | None = None,
        side: Literal["over", "under"] = "over") -> dict:
    from app.evidence import leg_evidence

    _check_market(market)
    _check_keys([mismatch])
    return leg_evidence(context(_check_date(date)), player_id, market, line, mismatch, odds, side)


_CTX: dict = {}


def _ctx(date: str | None) -> Context:
    """Reuse one Context per slate date for 2 minutes, so stepping a line up/down stays fast."""
    key = (sport.get(), date or "today")
    hit = _CTX.get(key)
    if hit and time.monotonic() - hit[0] < 120:
        return hit[1]
    ctx = context(date)
    _CTX[key] = (time.monotonic(), ctx)
    return ctx


@app.get("/api/line")
def line(player_id: int, market: str, line: float,
         mismatch: MismatchKey, date: str | None = None) -> dict:
    """Reprice one prop at any line: DK's price if it offers that line (main or alt), else no price,
    plus our chance, the edge, hit rates and the matchup split at that line. `ladder` lists every
    line DK offers for this player + bet type."""
    from app.edge import edge_for, estimate_book
    from app.hitrates import hit_rates
    from app.mismatches import get
    from app.search import expected_roi

    _check_market(market)
    _check_keys([mismatch])
    ctx = _ctx(_check_date(date))
    ids = [g["game_id"] for g in ctx.games]
    rows = store.query(
        f"SELECT line, over_odds, is_alt, prop_id, game_id FROM props WHERE player_id=? AND market=? "
        f"AND game_id IN ({','.join('?' * len(ids)) or "''"}) ORDER BY line", (player_id, market, *ids))
    ladder = [{"line": r["line"], "over_odds": r["over_odds"], "is_alt": bool(r["is_alt"])} for r in rows]
    dk = next((r for r in rows if abs(r["line"] - line) < 1e-9), None)
    odds = dk["over_odds"] if dk else None
    est = None if dk else estimate_book(ctx.player_logs(player_id), market, line, ladder)
    edge = edge_for(ctx, get(mismatch), player_id, market, line, odds, est)
    plogs = ctx.player_logs_for(player_id, market) if hasattr(ctx, "player_logs_for") else ctx.player_logs(player_id)
    hr = hit_rates(plogs, market, line, today=ctx.date_et)
    from app.hitrates import use_last_played
    use_last_played(hr, ctx, player_id, ctx.date_et)
    if hasattr(ctx, "raw_player_logs"):
        from app.edge import STAT_COL
        from app.nfl.gameflags import last20
        hr.update(last20(ctx, player_id, STAT_COL.get(market, market)))
    out = {"player_id": player_id, "market": market, "line": line, "over_odds": odds,
           "is_alt": bool(dk["is_alt"]) if dk else False, "prop_id": dk["prop_id"] if dk else None,
           "priced": dk is not None, "edge": edge, "edge_tier": edge["tier"], "ladder": ladder, **hr}
    out["expected_roi"] = round(expected_roi(out), 4) if dk else None
    return out


@app.get("/api/props")
def props_search(q: str = "", date: str | None = None, limit: int = 40) -> dict:
    """Search tonight's props by player or team (main lines only), for the search bar."""
    q = q.strip()
    if len(q) < 2:
        return {"props": []}
    ctx = _ctx(_check_date(date))
    ids = [g["game_id"] for g in ctx.games]
    if not ids:
        return {"props": []}
    like = f"%{q.lower()}%"
    rows = store.query(
        f"SELECT player_id, player_name_raw, team_abbr, opp_abbr, market, line, over_odds, game_id FROM props "
        f"WHERE player_id IS NOT NULL AND COALESCE(is_alt,0)=0 AND game_id IN ({','.join('?' * len(ids))}) "
        f"AND (LOWER(player_name_raw) LIKE ? OR LOWER(team_abbr)=? OR LOWER(opp_abbr)=?) "
        f"ORDER BY player_name_raw, market, line LIMIT ?", (*ids, like, q.lower(), q.lower(), max(1, min(limit, 100))))
    return {"props": [dict(r) for r in rows]}


@app.post("/api/refresh")
def refresh(force: bool = False, date: str | None = None) -> dict:
    from app.refresh import refresh_all

    date = _check_date(date)
    return {"results": refresh_all(force=force, date=date), "freshness": _freshness(date)}


# ---------------------------------------------------------------- static UI
@app.get("/api/results")
def results(period: Literal["day", "week", "month", "all"] = "day", date: str | None = None) -> dict:
    from app import tracker
    return tracker.results(period, _check_date(date))


@app.post("/api/results/refresh")
def results_refresh() -> dict:
    """Pull box scores and grade every logged pick that's still waiting."""
    from app import tracker
    return tracker.grade_all()


@app.post("/api/results/snapshot")
def results_snapshot(date: str | None = None) -> dict:
    """Log a slate's singles now (replaces that slate's log if it isn't graded yet)."""
    from app import tracker
    return tracker.snapshot(_check_date(date))


class BoardIn(BaseModel):
    kind: Literal["single", "parlay"] = "single"
    name: str | None = None
    date: str | None = None
    legs: list[dict] = Field(default_factory=list)


@app.get("/api/board")
def board_results(period: Literal["today", "day", "week", "month", "all", "last"] = "all", date: str | None = None,
                  days: int = Query(7, ge=1, le=3650)) -> dict:
    from app import board
    return board.results(period, _check_date(date), days)


@app.post("/api/board")
def board_add(body: BoardIn) -> dict:
    """Freeze a pick or parlay onto My Board (refused once any of its games has tipped)."""
    from app import board
    from app import friends
    ctx = _ctx(_check_date(body.date))
    r = board.add({"kind": body.kind, "name": body.name, "slate_date": ctx.date_et, "legs": body.legs})
    if r.get("ok"):
        friends.push_soon()
    return r


@app.get("/api/board/live")
def board_live() -> dict:
    """In-game numbers for every board leg still waiting; legs in final games are graded on the spot."""
    from app import live
    from app.data import nba
    return live.board_live(nba.today_et().isoformat())   # (sport comes from ?sport=)


class CashOutIn(BaseModel):
    staked: float = Field(gt=0)
    returned: float = Field(ge=0)


@app.post("/api/board/{entry_id}/cashout")
def board_cash_out(request: Request, entry_id: int, body: CashOutIn) -> dict:
    from app import board, friends
    _local_only(request, write=True)
    r = board.cash_out(entry_id, body.staked, body.returned)
    friends.push_soon()
    return r


@app.delete("/api/board/{entry_id}/cashout")
def board_undo_cash_out(request: Request, entry_id: int) -> dict:
    from app import board, friends
    _local_only(request, write=True)
    r = board.undo_cash_out(entry_id)
    friends.push_soon()
    return r


@app.delete("/api/board/{entry_id}")
def board_remove(entry_id: int) -> dict:
    from app import board, friends
    r = board.remove(entry_id)
    friends.push_soon()
    return r


# ------------------------------------------------------------------ Kalshi account (your own key, this computer only)
def _local_only(request: Request, write: bool = False) -> None:
    """Account data and orders only for a browser on this computer: never through the share link (the
    Cloudflare tunnel adds cf-* / forwarding headers), and orders need a same-origin header that a
    random website can't send without a CORS preflight this app never approves."""
    h = request.headers
    host = request.client.host if request.client else ""
    tunneled = any(k in h for k in ("cf-connecting-ip", "cf-ray", "x-forwarded-for", "forwarded"))
    if tunneled or host not in ("127.0.0.1", "::1", "localhost"):
        raise HTTPException(403, "Your Kalshi account is only available on the computer running the app, not through a shared link.")
    if write:
        origin = h.get("origin")
        if h.get("x-signals-trade") != "1" or (origin and origin.split("://", 1)[-1] != h.get("host")):
            raise HTTPException(403, "Order refused: it didn't come from this app's page.")


class WatchIn(BaseModel):
    url: str
    w: int | None = None
    h: int | None = None
    x: int | None = None
    y: int | None = None


@app.post("/api/watch")
def watch_open(request: Request, body: WatchIn) -> dict:
    """Opens an NBA.com game in Chrome on this computer (never for the share link, which falls back to a
    browser window on the friend's own computer)."""
    from app import watch
    _local_only(request, write=True)
    return watch.open_in_chrome(body.url, body.w, body.h, body.x, body.y)


@app.post("/api/watch/extension")
def watch_extension(request: Request) -> dict:
    """Shows the SGNL Chrome extension's folder (for Chrome's "Load unpacked")."""
    from app import watch
    _local_only(request, write=True)
    return watch.show_extension()


# ------------------------------------------------------------------ settings (this computer only)
class SettingsIn(BaseModel):
    kalshi_key_id: str | None = None
    kalshi_private_key: str | None = None          # the PEM text of the key file Kalshi gave you
    kalshi_env: Literal["prod", "demo"] | None = None
    odds_api_key: str | None = None
    lines_source: Literal["auto", "draftkings", "kalshi"] | None = None
    disconnect_kalshi: bool = False
    clear_odds_key: bool = False
    share_name: str | None = None                  # what your friend sees on his Friends tab


def _hint(v: str | None) -> str | None:
    return ("…" + v[-4:]) if v and len(v) > 6 else ("set" if v else None)


def _settings_view() -> dict:
    from app import settings as st
    from app.config import APP_VERSION, DATA_DIR
    from app.data import kalshi_trade as kt
    s = kt.status()
    return {"version": APP_VERSION, "data_dir": str(DATA_DIR),
            "kalshi": {"configured": s["configured"], "problem": s["problem"], "env": s["env"],
                       "key_id": _hint(st.get("KALSHI_API_KEY_ID")), "source": st.source("KALSHI_API_KEY_ID")},
            "odds": {"set": bool(st.get("ODDS_API_KEY")), "hint": _hint(st.get("ODDS_API_KEY")), "source": st.source("ODDS_API_KEY")},
            "lines_source": (st.get("LINES_SOURCE") or "auto").lower(),
            "share": __import__("app.friends", fromlist=["status"]).status()}


@app.get("/api/settings")
def settings_get(request: Request) -> dict:
    _local_only(request)
    return _settings_view()


@app.post("/api/settings")
def settings_save(request: Request, body: SettingsIn) -> dict:
    from app import settings as st
    from app.data import kalshi_trade as kt
    _local_only(request, write=True)
    up: dict = {}
    if body.disconnect_kalshi:
        up.update({"KALSHI_API_KEY_ID": None, "KALSHI_PRIVATE_KEY_PATH": None})
        try:
            st.KEY_PATH.unlink()
        except OSError:
            pass
    if body.kalshi_private_key and body.kalshi_private_key.strip():
        from cryptography.hazmat.primitives import serialization
        pem = body.kalshi_private_key.strip().encode()
        try:
            serialization.load_pem_private_key(pem, password=None)
        except Exception:
            raise HTTPException(400, "That isn't a valid private key. Paste the whole file, including the BEGIN and END lines.")
        st.KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
        st.KEY_PATH.write_bytes(pem + b"\n")
        up["KALSHI_PRIVATE_KEY_PATH"] = str(st.KEY_PATH)
    if body.kalshi_key_id is not None and body.kalshi_key_id.strip():
        kid = body.kalshi_key_id.strip()
        if not re.fullmatch(r"[A-Za-z0-9-]{8,64}", kid):
            raise HTTPException(400, "That key ID doesn't look right. Copy the ID Kalshi shows next to your API key.")
        up["KALSHI_API_KEY_ID"] = kid
    if body.kalshi_env:
        up["KALSHI_ENV"] = body.kalshi_env
    if body.clear_odds_key:
        up["ODDS_API_KEY"] = None
    elif body.odds_api_key and body.odds_api_key.strip():
        up["ODDS_API_KEY"] = body.odds_api_key.strip()
    if body.lines_source:
        up["LINES_SOURCE"] = body.lines_source
    if body.share_name is not None and body.share_name.strip():
        up["SHARE_NAME"] = body.share_name.strip()[:30]
    if up:
        st.save(up)
        kt.forget_account()
    return _settings_view()


@app.post("/api/settings/test")
def settings_test(request: Request) -> dict:
    from app.data import kalshi_trade as kt
    _local_only(request, write=True)
    kt.forget_account()
    a = _kalshi_call(kt.account)
    return {"ok": True, "env": a.get("env"), "balance": a.get("balance"), "positions": len(a.get("positions") or [])}


def _kalshi_call(fn, *a):
    from app.data import kalshi_trade as kt
    try:
        return fn(*a)
    except kt.NotConfigured as e:
        raise HTTPException(409, str(e))
    except kt.KalshiError as e:
        raise HTTPException(502 if e.status >= 500 else 400, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.get("/api/kalshi/market")
def kalshi_market(request: Request, date: str, market: str, line: float, player_name: str,
                  team: str | None = None, opp: str | None = None, side: Literal["yes", "no"] = "yes") -> dict:
    """The Kalshi market for a position, its order book, and (on this computer, if connected) your position there."""
    from app.data import kalshi_trade as kt
    st = kt.status()
    try:
        _local_only(request)
        local = True
    except HTTPException:
        local = False
    out = {"connected": st["configured"] and local, "env": st["env"], "local": local,
           "problem": None if local else "Trading and your account are only available on the computer running the app."}
    if local and not st["configured"]:
        out["problem"] = st["problem"]
    m = kt.find_market(_check_date(date) or date, market, line, player_name, team, opp)
    if not m:
        out["market"] = None
        return out
    out["market"] = {"ticker": m["ticker"], "title": m.get("title"), "status": m.get("status"),
                     "close_time": m.get("close_time"), "yes_bid": m.get("yes_bid_dollars"), "yes_ask": m.get("yes_ask_dollars"),
                     "last_price": m.get("last_price_dollars"), "volume": m.get("volume_fp") or m.get("volume"),
                     "exchange_index": m.get("exchange_index")}
    out["side"] = side
    if side == "no":            # the panel trades NO: show its prices (1 - the YES side's)
        yb, ya = m.get("yes_bid_dollars"), m.get("yes_ask_dollars")
        out["market"]["yes_bid"] = None if not ya else f"{1 - float(ya):.4f}"
        out["market"]["yes_ask"] = None if not yb else f"{1 - float(yb):.4f}"
    book = kt.orderbook(m["ticker"])
    out["book"] = kt.flip_book(book) if side == "no" else book
    if out["connected"]:
        try:
            out["account"] = _kalshi_call(kt.account, m["ticker"], m.get("exchange_index"))
        except HTTPException as e:
            out["account_error"] = e.detail
    return out


class KalshiOrderIn(BaseModel):
    ticker: str
    action: Literal["buy", "sell"]
    count: float = Field(gt=0)
    price: float = Field(gt=0, lt=1)
    tif: Literal["good_till_canceled", "immediate_or_cancel"] = "good_till_canceled"
    side: Literal["yes", "no"] = "yes"          # no = the Under; price is the NO price


@app.post("/api/kalshi/order")
def kalshi_order(request: Request, body: KalshiOrderIn) -> dict:
    from app.data import kalshi_trade as kt
    _local_only(request, write=True)
    res = _kalshi_call(kt.place_order, body.ticker, body.action, body.count, body.price, body.tif, body.side)
    log.info("Kalshi %s order %s %s %s x%s @ %s -> %s", kt.env(), body.action, body.side, body.ticker, body.count, body.price,
             res.get("order_id"))
    return {"env": kt.env(), **res}


@app.get("/api/kalshi/holdings")
def kalshi_holdings(request: Request, period: Literal["today", "day", "week", "month", "all", "last"] = "today", date: str | None = None,
                    days: int = Query(7, ge=1, le=3650)) -> dict:
    """What you hold on Kalshi behind each position on the board (this computer only; empty through a share link)."""
    from app import board
    from app.data import kalshi_trade as kt
    try:
        _local_only(request)
    except HTTPException:
        return {"connected": False, "holdings": {}}
    if not kt.status()["configured"]:
        return {"connected": False, "holdings": {}}
    d = board.results(period, _check_date(date), days)
    legs = [{"key": f"{e['id']}:{l.get('idx', i)}", "slate_date": e["slate_date"], **{k: l.get(k) for k in
             ("player_name", "market", "line", "team_abbr", "opp_abbr")}}
            for e in d.get("entries", []) if e.get("result") is None for i, l in enumerate(e.get("legs", []))]
    keep = ("player_name", "market", "line", "team_abbr", "opp_abbr", "side")
    parlays = [{"key": f"{e['id']}:parlay", "slate_date": e["slate_date"], "legs": [{k: l.get(k) for k in keep} for l in e.get("legs", [])]}
               for e in d.get("entries", []) if e.get("result") is None and len(e.get("legs", [])) > 1]
    res = _kalshi_call(kt.holdings, legs, parlays)
    return {"connected": True, **res}


class KalshiImportIn(BaseModel):
    ticker: str = Field(min_length=3, max_length=120, pattern=r"^[A-Z0-9._-]+$")


@app.post("/api/kalshi/import")
def kalshi_import(request: Request, body: KalshiImportIn) -> dict:
    """Add a bet you already hold on Kalshi to Positions, at what you paid. Reads Kalshi only; no order."""
    from app import kalshi_import as ki
    from app.data import kalshi_trade as kt
    _local_only(request, write=True)
    if not kt.status()["configured"]:
        raise HTTPException(409, kt.status()["problem"])
    r = _kalshi_call(ki.import_holding, body.ticker)
    if r.get("ok"):
        kt.forget_account()
        from app import friends
        friends.push_soon()
    return r


@app.get("/api/kalshi/pnl")
def kalshi_pnl(request: Request) -> dict:
    """Your Kalshi profit and loss (this computer only; empty through a share link)."""
    from app.data import kalshi_trade as kt
    try:
        _local_only(request)
    except HTTPException:
        return {"connected": False}
    if not kt.status()["configured"]:
        return {"connected": False}
    return {"connected": True, **_kalshi_call(kt.pnl)}


class KalshiMoveIn(BaseModel):
    amount: float = Field(gt=0)
    from_shard: int = Field(ge=0, le=100)
    to_shard: int = Field(ge=0, le=100)


@app.post("/api/kalshi/move")
def kalshi_move(request: Request, body: KalshiMoveIn) -> dict:
    """Move your own cash between Kalshi pots (exchange shards), e.g. into the pot a market trades in (NBA props: 3, NFL props: 0)."""
    from app.data import kalshi_trade as kt
    _local_only(request, write=True)
    res = _kalshi_call(kt.move_cash, body.amount, body.from_shard, body.to_shard)
    log.info("Kalshi %s move $%.2f pot %s -> %s -> %s", kt.env(), body.amount, body.from_shard, body.to_shard, res.get("transfer_id"))
    return {"env": kt.env(), **res}


@app.delete("/api/kalshi/order/{order_id}")
def kalshi_cancel(request: Request, order_id: str, ticker: str) -> dict:
    from app.data import kalshi_trade as kt
    _local_only(request, write=True)
    return _kalshi_call(kt.cancel_order, order_id, ticker)


# ------------------------------------------------------------------ Kalshi parlays (combos, priced by request-for-quote)
class ParlayLegIn(BaseModel):
    market: Literal["pts", "reb", "ast", "3pm", "pra", "stl", "blk", "dd2", "td3"]
    line: float
    side: Literal["yes", "no"] = "yes"
    player_name: str
    team: str | None = None
    opp: str | None = None
    date: str | None = None


class ParlayIn(BaseModel):
    date: str
    legs: list[ParlayLegIn] = Field(min_length=2, max_length=12)


@app.post("/api/kalshi/parlay")
def kalshi_parlay(request: Request, body: ParlayIn) -> dict:
    """Find (or create on Kalshi: idempotent, no money) the combo market for these legs, plus your cash in its pot."""
    from app.data import kalshi_trade as kt
    _local_only(request, write=True)
    if not kt.status()["configured"]:
        raise HTTPException(409, kt.status()["problem"])
    legs = [l.model_dump() for l in body.legs]
    for l in legs:
        l["date"] = _check_date(l.get("date")) or _check_date(body.date) or body.date
    res = _kalshi_call(kt.combo, _check_date(body.date) or body.date, legs)
    out = {"env": kt.env(), **res}
    if res.get("ok"):
        try:
            out["account"] = _kalshi_call(kt.account, res["ticker"], res.get("exchange_index"))
        except HTTPException as e:
            out["account_error"] = e.detail
    return out


class RfqIn(BaseModel):
    ticker: str
    contracts: int = Field(ge=1, le=500)


@app.post("/api/kalshi/parlay/rfq")
def kalshi_rfq(request: Request, body: RfqIn) -> dict:
    """Ask Kalshi's market makers to quote this parlay. Not an order: nothing trades until you accept a quote."""
    from app.data import kalshi_trade as kt
    _local_only(request, write=True)
    res = _kalshi_call(kt.request_quotes, body.ticker, body.contracts)
    log.info("Kalshi %s RFQ %s x%s -> %s", kt.env(), body.ticker, body.contracts, res.get("rfq_id"))
    return res


@app.get("/api/kalshi/parlay/quotes")
def kalshi_quotes(request: Request, ticker: str, rfq_id: str | None = None, shard: int | None = None, full: bool = False) -> dict:
    from app.data import kalshi_trade as kt
    _local_only(request)
    out = {"quotes": _kalshi_call(kt.quotes, rfq_id) if rfq_id else []}
    if not full:  # fills + balance only when asked: three calls every poll trips Kalshi's rate limit
        return out
    try:
        out["fills"] = _kalshi_call(kt.combo_fills, ticker)
        out["account"] = _kalshi_call(kt.account, ticker, shard)
    except HTTPException as e:
        out["account_error"] = e.detail
    return out


class AcceptIn(BaseModel):
    rfq_id: str
    quote_id: str


@app.post("/api/kalshi/parlay/accept")
def kalshi_accept(request: Request, body: AcceptIn) -> dict:
    from app.data import kalshi_trade as kt
    _local_only(request, write=True)
    res = _kalshi_call(kt.accept_quote, body.rfq_id, body.quote_id)
    log.info("Kalshi %s accepted quote %s on RFQ %s (side %s)", kt.env(), body.quote_id, body.rfq_id, kt.BUY_YES_SIDE)
    return {"env": kt.env(), **res}


@app.delete("/api/kalshi/parlay/rfq/{rfq_id}")
def kalshi_rfq_cancel(request: Request, rfq_id: str) -> dict:
    from app.data import kalshi_trade as kt
    _local_only(request, write=True)
    return _kalshi_call(kt.cancel_rfq, rfq_id)


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


if WEB.exists():
    app.mount("/web", StaticFiles(directory=WEB), name="web")


# ------------------------------------------------------------------ Friends (positions shared through a private gist)
class FriendCopyIn(BaseModel):
    entry: dict


class FriendSetupIn(BaseModel):
    name: str | None = None
    code: str | None = None                        # set = join a friend's code; empty = make a new one


@app.get("/api/friends")
def friends_get(request: Request, force: bool = False) -> dict:
    from app import friends
    _local_only(request)
    return friends.pull(force)


@app.post("/api/friends/setup")
def friends_setup(request: Request, body: FriendSetupIn) -> dict:
    """Create a share code, or join a friend's."""
    from app import friends
    _local_only(request, write=True)
    r = friends.setup(body.name, body.code if body.code and body.code.strip() else None)
    if not r["ok"]:
        raise HTTPException(400, r["message"])
    return {**r, "settings": _settings_view()}


@app.post("/api/friends/stop")
def friends_stop(request: Request) -> dict:
    from app import friends
    _local_only(request, write=True)
    friends.stop()
    return {"ok": True, "settings": _settings_view()}


@app.post("/api/friends/sync")
def friends_sync(request: Request) -> dict:
    from app import friends
    _local_only(request, write=True)
    r = friends.push()
    return {"push": r, **friends.pull(force=True)}


@app.post("/api/friends/copy")
def friends_copy(request: Request, body: FriendCopyIn) -> dict:
    from app import friends
    _local_only(request, write=True)
    return friends.copy_entry(body.entry)
