"""Put a bet you already hold on Kalshi onto Positions (for bets placed outside this app, or not recognized).

Reads your position and the market from Kalshi (read only), finds each leg in tonight's props, scores it with the
strongest signal that covers that bet type, and adds it at the price you actually paid."""
from __future__ import annotations

from datetime import date

from app import sport, store
from app.data import kalshi, kalshi_trade as kt


def _slate(ticker: str) -> str | None:
    """KXNBAPRA-26DEC26PORWAS-... -> 2026-12-26 (the date code in the event part)."""
    parts = ticker.split("-")
    if len(parts) < 2 or len(parts[1]) < 7:
        return None
    code = parts[1][:7]
    try:
        return date(2000 + int(code[:2]), kalshi.MONTHS.index(code[2:5]) + 1, int(code[5:7])).isoformat()
    except (ValueError, IndexError):
        return None


def _wanted(ticker: str, qty: float) -> tuple[list[dict], str | None]:
    """[{ticker, market, name, n, side}] for a single market or each leg of a parlay."""
    m = kt._call("GET", f"/markets/{ticker}").get("market", {})
    if ticker.startswith("KXMVE"):
        legs = m.get("mve_selected_legs") or []
        names = [x.strip().removeprefix("yes ").removeprefix("no ") for x in (m.get("title") or "").split(",") if x.strip()]
        if not legs or len(names) != len(legs):
            return [], "Couldn't read this parlay's legs from Kalshi."
        if qty < 0:
            return [], "This is a NO on a whole parlay (betting it misses); Positions can't track that."
        out = []
        for x, nm in zip(legs, names):
            t = x.get("market_ticker") or ""
            lid = kt.leg_id(t, nm, x.get("side"))
            if not lid:
                return [], f"{nm}: that kind of bet isn't one SGNL tracks."
            out.append({"ticker": t, "market": lid[0], "name": nm.rpartition(": ")[0] or nm, "n": lid[2], "side": lid[3]})
        return out, None
    sub = m.get("yes_sub_title") or ""
    lid = kt.leg_id(ticker, sub, "no" if qty < 0 else "yes")
    if not lid:
        return [], "That kind of bet isn't one SGNL tracks."
    return [{"ticker": ticker, "market": lid[0], "name": sub.rpartition(": ")[0] or sub, "n": lid[2], "side": lid[3]}], None


def _price(w: dict, row: dict | None) -> tuple[int | None, bool]:
    """The side's price from tonight's props, else Kalshi's last trade for that leg (marked estimated)."""
    if row:
        odds = row["under_odds"] if w["side"] == "under" else row["over_odds"]
        if odds is not None:
            return int(odds), False
    try:
        m = kt._call("GET", f"/markets/{w['ticker']}").get("market", {})
        p = kt._fnum(m.get("last_price_dollars")) or kt._fnum(m.get("yes_ask_dollars"))
    except Exception:
        p = None
    if p is None:
        return None, True
    return kalshi.american(1 - p if w["side"] == "under" else p), True


def _chance(ctx, pid: int, market: str, line: float, odds: int, side: str) -> tuple[float | None, str | None, str | None]:
    """Our chance under the strongest signal that covers this bet type (the one the sheet would lead with)."""
    from app.edge import edge_for
    from app.mismatches import order, registry
    from app.unders import under_edge
    reg, best = registry(), (None, None, None, -9.0)
    for k in order():
        sc = reg[k]
        if market not in sc.markets:
            continue
        try:
            e = under_edge(ctx, sc, pid, market, line, odds) if side == "under" else edge_for(ctx, sc, pid, market, line, odds)
        except Exception:
            continue
        if e.get("our_chance") is None:
            continue
        edge = e.get("edge_pts") if e.get("edge_pts") is not None else e["our_chance"]
        if edge > best[3]:
            best = (e["our_chance"], k, e.get("tier"), edge)
    return best[0], best[1], best[2]


def import_holding(ticker: str) -> dict:
    from app import board
    from app.api import _ctx
    pos = next((p for p in kt.account().get("positions", []) if p.get("ticker") == ticker), None)
    if not pos:
        return {"ok": False, "message": "You don't hold that on Kalshi anymore."}
    qty = float(pos.get("position_fp") or 0)
    cost = float(pos.get("market_exposure_dollars") or 0)
    paid = cost / abs(qty) if qty else None
    wanted, err = _wanted(ticker, qty)
    if err:
        return {"ok": False, "message": err}
    sports = {kt.series_market(w["ticker"])[0] for w in wanted}
    if len(sports) != 1 or None in sports:
        return {"ok": False, "message": "This parlay mixes sports; Positions keeps each sport separate."}
    day = _slate(wanted[0]["ticker"])
    if not day:
        return {"ok": False, "message": "Couldn't tell which day this bet is for."}
    with sport.use(sports.pop()):
        ctx = _ctx(day)
        ids = [g["game_id"] for g in ctx.games]
        if not ids:
            return {"ok": False, "message": f"No {sport.get().upper()} games are loaded for {day}. Refresh that day first."}
        rows = store.query(
            f"SELECT player_id, player_name_raw, team_abbr, opp_abbr, market, line, over_odds, under_odds, game_id FROM props "
            f"WHERE player_id IS NOT NULL AND game_id IN ({','.join('?' * len(ids))})", tuple(ids))
        legs = []
        for w in wanted:
            who = [r for r in rows if kt._norm(r["player_name_raw"]) == kt._norm(w["name"])]
            if not who:
                return {"ok": False, "message": f"Couldn't find {w['name']} in {day}'s props."}
            line = 0.5 if w["n"] is None else w["n"] - 0.5
            row = next((r for r in who if r["market"] == w["market"] and abs(r["line"] - line) < 1e-9), None)
            odds, est = _price(w, row)
            if odds is None:
                return {"ok": False, "message": f"No price for {w['name']} {w['market']} {line}."}
            pid = int(who[0]["player_id"])
            chance, mm, tier = _chance(ctx, pid, w["market"], line, odds, w["side"])
            if chance is None:
                return {"ok": False, "message": f"Not enough games to model {w['name']} {w['market']} {line}."}
            legs.append({"player_id": pid, "player_name": who[0]["player_name_raw"], "game_id": who[0]["game_id"],
                         "team_abbr": who[0]["team_abbr"], "opp_abbr": who[0]["opp_abbr"], "market": w["market"],
                         "line": line, "side": w["side"], "our_chance": chance, "mismatch": mm, "edge_tier": tier,
                         "over_odds": None if est else odds, "est_odds": odds if est else None})
        kind = "parlay" if len(legs) > 1 else "single"
        return board.add({"kind": kind, "slate_date": day, "legs": legs,
                          "name": f"Kalshi {len(legs)}-leg parlay" if kind == "parlay" else None},
                         started_ok=True, paid=paid)
