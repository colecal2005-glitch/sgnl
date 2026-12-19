"""FastAPI routes. Every handler degrades to a JSON error instead of crashing the UI."""
from __future__ import annotations

import logging
import time
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import store
from app.config import ROOT
from app.mismatches import ORDER, Context, registry

log = logging.getLogger("parlay")
app = FastAPI(title="NBA Parlay Builder")
WEB = ROOT / "web"
SOURCES = ("nba", "injuries", "lineups", "odds")


@app.on_event("startup")
def _startup() -> None:
    store.init_db()
    import threading
    threading.Thread(target=_snapshot_loop, daemon=True, name="pick-snapshot").start()
    threading.Thread(target=_grade_loop, daemon=True, name="pick-grade").start()


_SNAP_LOCK = __import__("threading").Lock()


def _auto_snapshot() -> None:
    """Log tonight's singles for the results test, once, before the first tip."""
    if not _SNAP_LOCK.acquire(blocking=False):
        return
    try:
        from app import tracker
        r = tracker.ensure_snapshot()
        if r:
            log.info("results snapshot: %s", r.get("message"))
    except Exception:  # noqa: BLE001
        log.exception("results snapshot failed")
    finally:
        _SNAP_LOCK.release()


def _grade_loop() -> None:
    """Grade the daily auto picks from live final box scores every minute (shares the live cache)."""
    from app import live
    from app.data import nba
    while True:
        try:
            n = live.grade_picks(nba.today_et().isoformat())
            if n:
                log.info("auto picks: graded %d from final box scores", n)
        except Exception:  # noqa: BLE001
            log.exception("auto pick grading failed")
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
           for s in SOURCES}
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
    """Today and tomorrow (US/Eastern) plus how many games / DK props are cached for each."""
    import datetime as dt

    today = Context().date_et
    days = [today, (dt.date.fromisoformat(today) + dt.timedelta(days=1)).isoformat()]
    out = []
    for i, d in enumerate(days):
        games = store.query("SELECT game_id FROM games WHERE game_date=?", (d,))
        ids = [g["game_id"] for g in games]
        n_props = store.query(f"SELECT COUNT(*) n FROM props WHERE game_id IN ({','.join('?' * len(ids))})",
                              tuple(ids))[0]["n"] if ids else 0
        out.append({"date": d, "label": "Today" if i == 0 else "Tomorrow", "games": len(ids), "props": n_props})
    return {"dates": out}


# ---------------------------------------------------------------- routes
@app.get("/api/health")
def health() -> dict:
    return {"sources": _freshness()}


@app.get("/api/slate")
def slate(date: str | None = None) -> dict:
    ctx = Context(_check_date(date))
    counts = {r["game_id"]: r["n"] for r in store.query(
        "SELECT game_id, COUNT(*) n FROM props WHERE player_id IS NOT NULL AND COALESCE(is_alt,0)=0 GROUP BY game_id")}
    alts = {r["game_id"]: r["n"] for r in store.query(
        "SELECT game_id, COUNT(*) n FROM props WHERE player_id IS NOT NULL AND is_alt=1 GROUP BY game_id")}
    games = [{
        "game_id": g["game_id"], "away": g["away_abbr"], "home": g["home_abbr"],
        "tip_utc": g["tip_utc"], "status_text": g["status_text"],
        "n_props": counts.get(g["game_id"], 0), "n_alt": alts.get(g["game_id"], 0),
        "has_props": counts.get(g["game_id"], 0) > 0,
    } for g in ctx.games]
    return {"date": ctx.date_et, "games": games, "freshness": _freshness(ctx.date_et)}


@app.get("/api/mismatches")
def mismatches() -> list[dict]:
    reg = registry()
    return [{"key": k, "label": reg[k].label, "group": reg[k].group, "markets": sorted(reg[k].markets),
             "player_side": reg[k].player_side, "defense_side": reg[k].defense_side,
             "data_source": reg[k].data_source, "plain": reg[k].plain} for k in ORDER]


MismatchKey = Literal["pnr", "roll", "rim", "three", "reb", "defout", "usage",
                      "pace", "playmaker", "iso", "transition", "post"]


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
    markets: list[Literal["pts", "reb", "ast", "3pm", "pra"]] = Field(
        default_factory=lambda: ["pts", "reb", "ast", "3pm", "pra"])
    target_odds: float = 500
    target_legs: int = Field(3, ge=2, le=6)
    target_hit: TargetHit = Field(default_factory=TargetHit)
    # Pick one or more. `mismatch` (single) is still accepted for the brief's original contract.
    mismatch: MismatchKey | None = None
    mismatches: list[MismatchKey] = Field(default_factory=list)


@app.post("/api/build")
def build(req: BuildReq) -> dict:
    from app.search import build as run_build

    if req.target_odds == 0 or -100 < req.target_odds < 100:
        raise HTTPException(400, "target_odds must be American odds (e.g. +500 or -150)")
    if not req.mismatch and not req.mismatches:
        raise HTTPException(400, "pick at least one mismatch")
    t0 = time.perf_counter()
    payload = req.model_dump()
    res = run_build(payload, Context(_check_date(req.date)))
    res["elapsed_s"] = round(time.perf_counter() - t0, 2)
    res["request"] = payload
    res["freshness"] = _freshness(req.date)
    return res


@app.get("/api/leg")
def leg(player_id: int, market: Literal["pts", "reb", "ast", "3pm", "pra"], line: float,
        mismatch: MismatchKey, odds: float | None = None, date: str | None = None) -> dict:
    from app.evidence import leg_evidence

    return leg_evidence(Context(_check_date(date)), player_id, market, line, mismatch, odds)


_CTX: dict = {}


def _ctx(date: str | None) -> Context:
    """Reuse one Context per slate date for 2 minutes, so stepping a line up/down stays fast."""
    key = date or "today"
    hit = _CTX.get(key)
    if hit and time.monotonic() - hit[0] < 120:
        return hit[1]
    ctx = Context(date)
    _CTX[key] = (time.monotonic(), ctx)
    return ctx


@app.get("/api/line")
def line(player_id: int, market: Literal["pts", "reb", "ast", "3pm", "pra"], line: float,
         mismatch: MismatchKey, date: str | None = None) -> dict:
    """Reprice one prop at any line: DK's price if it offers that line (main or alt), else no price,
    plus our chance, the edge, hit rates and the matchup split at that line. `ladder` lists every
    line DK offers for this player + bet type."""
    from app.edge import edge_for, estimate_book
    from app.hitrates import hit_rates
    from app.mismatches import get
    from app.search import expected_roi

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
    hr = hit_rates(ctx.player_logs(player_id), market, line, today=ctx.date_et)
    out = {"player_id": player_id, "market": market, "line": line, "over_odds": odds,
           "is_alt": bool(dk["is_alt"]) if dk else False, "prop_id": dk["prop_id"] if dk else None,
           "priced": dk is not None, "edge": edge, "edge_tier": edge["tier"], "ladder": ladder, **hr}
    out["expected_roi"] = round(expected_roi(out), 4) if dk else None
    return out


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
def board_results(period: Literal["today", "day", "week", "month", "all"] = "all", date: str | None = None) -> dict:
    from app import board
    return board.results(period, _check_date(date))


@app.post("/api/board")
def board_add(body: BoardIn) -> dict:
    """Freeze a pick or parlay onto My Board (refused once any of its games has tipped)."""
    from app import board
    ctx = _ctx(_check_date(body.date))
    return board.add({"kind": body.kind, "name": body.name, "slate_date": ctx.date_et, "legs": body.legs})


@app.get("/api/board/live")
def board_live() -> dict:
    """In-game numbers for every board leg still waiting; legs in final games are graded on the spot."""
    from app import live
    from app.data import nba
    return live.board_live(nba.today_et().isoformat())


@app.delete("/api/board/{entry_id}")
def board_remove(entry_id: int) -> dict:
    from app import board
    return board.remove(entry_id)


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


if WEB.exists():
    app.mount("/web", StaticFiles(directory=WEB), name="web")
