"""Trading on your own Kalshi account from the Positions tab (NBA and NFL).

NFL: the app's seven bet types are all listed on Kalshi as "Name: N+" ladders (see kalshi.NFL_SERIES);
anytime TD is the "1+" rung of KXNFLTD. A slate is a week, so markets are matched over every kickoff date.

Reading the order book uses Kalshi's public market data and needs nothing. Your balance, positions and
orders need an API key you create on kalshi.com (Account -> API keys) and put in `.env` yourself:

    KALSHI_API_KEY_ID=<the key id Kalshi shows>
    KALSHI_PRIVATE_KEY_PATH=C:/path/to/kalshi-key.pem   # the private key file Kalshi gave you
    KALSHI_ENV=demo                                     # "demo" (play money) or "prod" (real money)

KALSHI_ENV defaults to demo, so nothing touches real money until you set it to prod. The app never
shows, logs or sends the key anywhere but Kalshi's API, where it signs each request.

Requests are signed as Kalshi documents: timestamp(ms) + METHOD + path (with /trade-api/v2, no query),
with RSA-PSS/SHA-256 (salt = digest length) or Ed25519, base64, in the KALSHI-ACCESS-* headers.
Orders go to the V2 endpoint POST /portfolio/events/orders: side "bid" buys YES (= the Over),
side "ask" sells YES; price is always the YES price as a dollar string. Kalshi nets YES and NO in a market, so
buying NO (the Under) at p is selling YES at 1 - p, and selling NO you hold is buying YES back at 1 - p.
"""
from __future__ import annotations

import base64
import re
import time
import unicodedata
import uuid
from pathlib import Path

import httpx

from app.data import kalshi

BASES = {"prod": "https://api.elections.kalshi.com/trade-api/v2",
         "demo": "https://demo-api.kalshi.co/trade-api/v2"}
PUBLIC = kalshi.BASE
MAX_COUNT = 500          # contracts per order: a fat-finger guard, not a strategy
_markets_cache: dict[str, tuple[float, list]] = {}


class NotConfigured(Exception):
    pass


class KalshiError(Exception):
    def __init__(self, status: int, msg: str):
        super().__init__(msg)
        self.status = status


def setting(name: str, default: str | None = None) -> str | None:
    from app import settings
    return settings.get(name, default)


def env() -> str:
    e = (setting("KALSHI_ENV", "demo") or "demo").lower()
    return "prod" if e in ("prod", "production", "live") else "demo"


def status() -> dict:
    key_id, path = setting("KALSHI_API_KEY_ID"), setting("KALSHI_PRIVATE_KEY_PATH")
    problem = None
    if not key_id or not path:
        problem = "Connect your Kalshi account in Settings."
    elif not Path(path).expanduser().exists():
        problem = "Your Kalshi private key file is missing. Add it again in Settings."
    return {"configured": problem is None, "env": env(), "problem": problem}


# ------------------------------------------------------------------ signing
_key_cache: dict[str, object] = {}


def _private_key():
    from cryptography.hazmat.primitives import serialization
    path = setting("KALSHI_PRIVATE_KEY_PATH")
    if not setting("KALSHI_API_KEY_ID") or not path:
        raise NotConfigured(status()["problem"])
    p = Path(path).expanduser()
    if not p.exists():
        raise NotConfigured("KALSHI_PRIVATE_KEY_PATH points to a file that doesn't exist.")
    ck = f"{p}:{p.stat().st_mtime}"
    if ck not in _key_cache:
        _key_cache.clear()
        _key_cache[ck] = serialization.load_pem_private_key(p.read_bytes(), password=None)
    return _key_cache[ck]


def sign(key, message: str) -> str:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa
    data = message.encode()
    if isinstance(key, ed25519.Ed25519PrivateKey):
        sig = key.sign(data)
    elif isinstance(key, rsa.RSAPrivateKey):
        sig = key.sign(data, padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH),
                       hashes.SHA256())
    else:
        raise NotConfigured("The Kalshi key must be an RSA or Ed25519 private key (PEM).")
    return base64.b64encode(sig).decode()


def auth_headers(method: str, path: str, key=None, now_ms: int | None = None) -> dict:
    """path is the full API path, e.g. /trade-api/v2/portfolio/balance (no query string)."""
    ts = str(now_ms if now_ms is not None else int(time.time() * 1000))
    return {"KALSHI-ACCESS-KEY": setting("KALSHI_API_KEY_ID") or "",
            "KALSHI-ACCESS-TIMESTAMP": ts,
            "KALSHI-ACCESS-SIGNATURE": sign(key or _private_key(), ts + method.upper() + path.split("?", 1)[0])}


def _call(method: str, path: str, params: dict | None = None, body: dict | None = None) -> dict:
    base = BASES[env()]
    full_path = "/trade-api/v2" + path
    tries = 3 if method == "GET" else 1               # reads retry briefly when Kalshi rate-limits; orders never do
    for i in range(tries):
        headers = auth_headers(method, full_path)
        with httpx.Client(timeout=15) as c:
            r = c.request(method, base + path, params=params, json=body, headers=headers)
        if r.status_code != 429 or i == tries - 1:
            break
        time.sleep(0.8 * (i + 1))
    if r.status_code >= 400:
        try:
            j = r.json()
            err = j.get("error") or j
            msg = err.get("message") or err.get("code") or r.text
        except ValueError:
            msg = r.text
        raise KalshiError(r.status_code, f"Kalshi said: {msg}"[:300])
    return r.json() if r.content else {}


# ------------------------------------------------------------------ finding a position's market
def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z ]", "", s)
    return " ".join(w for w in s.split() if w not in ("jr", "sr", "ii", "iii", "iv"))


def _slate_codes(date_et: str) -> set[str]:
    """Kalshi date codes for a slate. NBA: the one date. NFL: a slate is a week keyed by one date, and Kalshi
    dates each game by its own kickoff day, so every kickoff date of that week's games."""
    from app import sport, store
    if not sport.is_nfl():
        return {kalshi.date_code(date_et)}
    try:
        games = store.query("SELECT kick_date FROM games WHERE game_date=?", (date_et,))
    except Exception:
        games = []
    return kalshi.slate_codes(date_et, [dict(g) for g in games])


def _date_markets(date_et: str) -> tuple[list, set[str]]:
    from app import sport
    key = f"{sport.get()}:{date_et}"
    hit = _markets_cache.get(key)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    codes = _slate_codes(date_et)
    with httpx.Client(timeout=20) as c:
        ms = kalshi.fetch_markets(date_et, c, codes)
    _markets_cache[key] = (time.time(), (ms, codes))
    return ms, codes


def find_market(date_et: str, market: str, line: float, player_name: str, team: str | None, opp: str | None) -> dict | None:
    """The Kalshi market that is the same bet as Over `line` for this player and stat on that date."""
    want_n, who = int(round(line + 0.5)), _norm(player_name)
    teams = {t for t in (team, opp) if t}
    ms, codes = _date_markets(date_et)
    for mk, m in ms:
        if mk != market:
            continue
        name, _, n = (m.get("yes_sub_title") or "").rpartition(": ")
        if market in ("dd2", "td3"):              # Yes/No: the sub-title is just the name
            name, n = m.get("yes_sub_title") or "", f"{want_n}+"
        if not n.endswith("+") or _norm(name) != who:
            continue
        try:
            if int(n[:-1]) != want_n:
                continue
        except ValueError:
            continue
        if teams:
            ev = kalshi.EVENT_RE.search(m.get("event_ticker") or "")
            pair = kalshi._teams(ev[2], teams | {"__"}) if ev and ev[1] in codes else None
            if pair is None and len(teams) == 2:
                continue
        return m
    return None


def _levels(rows) -> list[tuple[float, float]]:
    out = []
    for p, q in rows or []:
        try:
            out.append((float(p), float(q)))
        except (TypeError, ValueError):
            pass
    return out


def flip_book(book: dict) -> dict:
    """A YES book seen from the NO side: NO asks = 1 - YES bids, NO bids = 1 - YES asks."""
    return {"bids": [{"price": round(1 - a["price"], 4), "size": a["size"]} for a in book.get("asks", [])],
            "asks": [{"price": round(1 - b["price"], 4), "size": b["size"]} for b in book.get("bids", [])]}


def orderbook(ticker: str, depth: int = 10) -> dict:
    """Bids to buy YES and asks to sell YES (= 1 - NO bids), best first, in dollars and contracts."""
    with httpx.Client(timeout=15) as c:
        r = c.get(f"{PUBLIC}/markets/{ticker}/orderbook", params={"depth": depth})
    r.raise_for_status()
    ob = r.json().get("orderbook_fp") or {}
    bids = sorted(_levels(ob.get("yes_dollars")), key=lambda x: -x[0])
    asks = sorted(((round(1 - p, 4), q) for p, q in _levels(ob.get("no_dollars"))), key=lambda x: x[0])
    return {"bids": [{"price": p, "size": q} for p, q in bids[:depth]],
            "asks": [{"price": p, "size": q} for p, q in asks[:depth]]}


# ------------------------------------------------------------------ account
TRANSFER_URL = "https://kalshi.com/account/exchange-indexes"


_acct_cache: dict[tuple, tuple[float, dict]] = {}
ACCOUNT_TTL = 15   # seconds: Kalshi allows ~1 balance call a second, and the panel polls the book every 5s


def forget_account() -> None:
    _acct_cache.clear()


def account(ticker: str | None = None, shard: int | None = None) -> dict:
    key = (ticker, shard)
    hit = _acct_cache.get(key)
    if hit and time.time() - hit[0] < ACCOUNT_TTL:
        return hit[1]
    try:
        out = _account(ticker, shard)
    except KalshiError as e:
        if e.status == 429 and hit:          # rate-limited: show the last good numbers rather than an error
            return hit[1]
        raise
    _acct_cache[key] = (time.time(), out)
    return out


def _account(ticker: str | None = None, shard: int | None = None) -> dict:
    """Kalshi keeps cash per exchange shard ("index"); an order can only spend the cash on its market's shard.
    NBA props trade on shard 3 (Sports); NFL props list their own shard (exchange_index on the market, 0 when
    checked in Dec 2026). The useful number is that shard's cash, not the account total."""
    bal = _call("GET", "/portfolio/balance")
    total = float(bal.get("balance_dollars") or (bal.get("balance", 0) / 100))
    per = {}
    for b in bal.get("balance_breakdown") or []:
        try:
            per[int(b.get("exchange_index"))] = float(b.get("balance") or 0)
        except (TypeError, ValueError):
            pass
    out = {"env": env(), "balance": total, "shard": shard, "transfer_url": TRANSFER_URL,
           "available": per.get(shard, total if not per else 0.0) if shard is not None else total,
           "pots": {str(k): round(v, 4) for k, v in sorted(per.items())},
           "portfolio_value": _fnum(bal.get("portfolio_value_dollars")) if bal.get("portfolio_value_dollars") is not None
           else (bal.get("portfolio_value") or 0) / 100}
    params = {"ticker": ticker} if ticker else {"count_filter": "position"}
    pos = _call("GET", "/portfolio/positions", params=params)
    out["positions"] = [p for p in pos.get("market_positions", []) if float(p.get("position_fp") or 0) != 0]
    if ticker:
        o = _call("GET", "/portfolio/orders", params={"ticker": ticker, "status": "resting"})
        out["orders"] = o.get("orders", [])
    return out


def holdings(legs: list[dict], parlays: list[dict] | None = None) -> dict:
    """Your Kalshi holding behind each board leg: contracts, average price paid, what it trades at now, P&L.

    legs: [{key, slate_date, player_name, market, line, team_abbr, opp_abbr}]. The average price is Kalshi's
    cost basis (market_exposure, fees excluded) over contracts held; "now" is the best bid, i.e. what you'd
    get selling this second, with the last trade alongside."""
    acct = account()                                   # cached ~15s; positions across all markets
    by_ticker = {p["ticker"]: p for p in acct.get("positions", [])}
    out, matched = {}, set()
    for l in legs:
        try:
            m = find_market(l["slate_date"], l["market"], float(l["line"]), l["player_name"], l.get("team_abbr"), l.get("opp_abbr"))
        except Exception:
            m = None
        if not m:
            continue
        p = by_ticker.get(m["ticker"])
        if not p:
            continue
        qty = float(p.get("position_fp") or 0)
        cost = float(p.get("market_exposure_dollars") or 0)
        avg = cost / abs(qty) if qty else None
        bid, last = _fnum(m.get("yes_bid_dollars")), _fnum(m.get("last_price_dollars"))
        now = bid if qty > 0 else (1 - _fnum(m.get("yes_ask_dollars")) if m.get("yes_ask_dollars") else None)
        value = abs(qty) * now if now is not None else None
        out[l["key"]] = {"ticker": m["ticker"], "side": "YES" if qty > 0 else "NO", "contracts": abs(qty), "avg_price": avg,
                         "cost": cost, "bid": bid, "ask": _fnum(m.get("yes_ask_dollars")), "last": last, "now": now, "value": value,
                         "pnl": (value - cost) if value is not None else None,
                         "fees": float(p.get("fees_paid_dollars") or 0), "realized": float(p.get("realized_pnl_dollars") or 0)}
        matched.add(m["ticker"])
    # parlays: a combo market lists its legs' market tickers, so match on the set of leg tickers
    for pl in parlays or []:
        want = frozenset(board_leg_id(x) for x in pl["legs"])
        for t, p in by_ticker.items():
            if t in matched or not t.startswith("KXMVE"):
                continue
            cm = _combo_market(t)
            if cm and len(cm["leg_ids"]) == len(want) and frozenset(cm["leg_ids"]) == want:
                out[pl["key"]] = _combo_holding(p, cm)
                matched.add(t)
                break
    other = []
    for t, p in by_ticker.items():
        if t in matched:
            continue
        cm = _combo_market(t) if t.startswith("KXMVE") else None
        h = _combo_holding(p, cm) if cm else {"ticker": t, "title": t, "side": "YES" if float(p.get("position_fp") or 0) > 0 else "NO",
                                               "contracts": abs(float(p.get("position_fp") or 0)), "cost": float(p.get("market_exposure_dollars") or 0)}
        other.append(h)
    return {"env": acct.get("env"), "holdings": out, "other": other, "other_tickers": [o["ticker"] for o in other]}


_pnl_cache: dict = {}


def pnl(tz: str = "America/New_York") -> dict:
    """Profit and loss from Kalshi: settled markets (payout minus what you paid minus fees), grouped by day,
    plus open positions marked at Kalshi's own portfolio value. Cached 30s."""
    hit = _pnl_cache.get("v")
    if hit and time.time() - hit[0] < 30:
        return hit[1]
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    zone = ZoneInfo(tz)
    rows, cursor = [], None
    for _ in range(20):                                  # up to 4000 settlements
        params = {"limit": 200}
        if cursor:
            params["cursor"] = cursor
        j = _call("GET", "/portfolio/settlements", params=params)
        rows += j.get("settlements") or []
        cursor = j.get("cursor")
        if not cursor:
            break
    days: dict[str, dict] = {}
    items = []
    for r in rows:
        cost = (_fnum(r.get("yes_total_cost_dollars")) or 0) + (_fnum(r.get("no_total_cost_dollars")) or 0)
        fee = _fnum(r.get("fee_cost")) or 0
        pay = _fnum(r.get("revenue_dollars"))
        if pay is None:
            pay = (r.get("revenue") or 0) / 100
        net = pay - cost - fee
        try:
            when = datetime.fromisoformat(str(r.get("settled_time")).replace("Z", "+00:00")).astimezone(zone)
        except ValueError:
            continue
        d = when.date().isoformat()
        b = days.setdefault(d, {"date": d, "pnl": 0.0, "cost": 0.0, "payout": 0.0, "fees": 0.0, "wins": 0, "losses": 0})
        b["pnl"] += net; b["cost"] += cost; b["payout"] += pay; b["fees"] += fee
        b["wins" if net > 0 else "losses"] += 1
        items.append({"ticker": r.get("ticker"), "date": d, "time": when.isoformat(), "cost": round(cost, 2), "payout": round(pay, 2),
                      "fees": round(fee, 2), "pnl": round(net, 2), "result": r.get("market_result"),
                      "combo": str(r.get("ticker", "")).startswith("KXMVE"), "_net": net})
    today = datetime.now(zone).date()

    acct = account()                                   # cached ~15s: cash, Kalshi's value of open positions, positions
    cash, pv = acct.get("balance") or 0.0, acct.get("portfolio_value") or 0.0
    open_cost = sum(float(p.get("market_exposure_dollars") or 0) for p in acct.get("positions", []))
    value_now = cash + pv                              # what the account is worth right now

    def window(n: int | None) -> dict:
        keep = [b for b in days.values() if n is None or (today - datetime.fromisoformat(b["date"]).date()).days < n]
        out = {k: round(sum(b[k] for b in keep), 2) for k in ("pnl", "cost", "payout", "fees")}
        out.update(wins=sum(b["wins"] for b in keep), losses=sum(b["losses"] for b in keep))
        out["roi"] = round(out["pnl"] / out["cost"], 4) if out["cost"] else None      # profit on money wagered
        # Portfolio growth: where the account stood at the start of the window vs now. Kalshi's API has no deposit
        # history, so the start is backed out: now - profit settled since - what open positions are up or down.
        # (All time: that's what you put in. A deposit or withdrawal inside a window shifts that window's %.)
        change = out["pnl"] + (pv - open_cost)
        start = value_now - change
        out.update(value_start=round(start, 2), value_now=round(value_now, 2), value_change=round(change, 2),
                   growth=round(change / start, 4) if start > 0.5 else None)
        return out
    series = []
    for i in range(29, -1, -1):
        d = (today - timedelta(days=i)).isoformat()
        series.append({"date": d, "pnl": round(days.get(d, {}).get("pnl", 0.0), 2)})
    items.sort(key=lambda x: x["time"], reverse=True)
    run, curve = 0.0, []                               # the portfolio line: running settled profit, one step per settlement
    for x in reversed(items):
        run += x.pop("_net")
        curve.append({"time": x["time"], "date": x["date"], "pnl": x["pnl"], "cum": round(run, 2), "combo": x["combo"],
                      "cost": round(x["cost"] + x["fees"], 2), "payout": x["payout"]})
    out = {"env": env(), "cash": round(cash, 2), "value_now": round(value_now, 2), "open_value": round(pv, 2), "open_cost": round(open_cost, 2),
           "open_pnl": round(pv - open_cost, 2), "open_count": len(acct.get("positions", [])),
           "today": window(1), "week": window(7), "month": window(30), "all": window(None),
           "series": series, "curve": curve, "recent": items[:12], "best": max(items, key=lambda x: x["pnl"]) if items else None}
    _pnl_cache["v"] = (time.time(), out)
    return out


_cm_cache: dict[str, tuple[float, dict]] = {}
YES_NO = ("dd2", "td3")


def series_market(ticker: str) -> tuple[str | None, str | None]:
    """KXNBAPRA-26DEC26PORWAS-PORTCAMARA33-25 -> ("nba", "pra")."""
    head = ticker.split("-")[0]
    for sp, table in (("nba", kalshi.SERIES), ("nfl", kalshi.NFL_SERIES), ("nhl", kalshi.NHL_SERIES)):
        if head in table:
            return sp, table[head]
    return None, None


def leg_id(ticker: str, name: str, side: str | None) -> tuple | None:
    """One bet, however it's written: (market, player, N, over/under). The ladder rung N is the ticker's last part.
    Name-and-rung keeps working after a leg's own market settles mid-game, when it drops out of the open list."""
    sp, mk = series_market(ticker)
    if not mk:
        return None
    n = None
    if mk not in YES_NO:
        try:
            n = int(ticker.rsplit("-", 1)[1])
        except (IndexError, ValueError):
            return None
    name = name.rpartition(": ")[0] if ": " in name else name
    return (mk, _norm(name), n, "under" if side == "no" else "over")


def board_leg_id(l: dict) -> tuple:
    mk = l["market"]
    return (mk, _norm(l["player_name"]), None if mk in YES_NO else int(round(float(l["line"]) + 0.5)),
            "under" if l.get("side") == "under" else "over")


def _combo_market(ticker: str) -> dict | None:
    """A parlay market's legs (as market tickers + readable names) and last trade, cached a minute."""
    hit = _cm_cache.get(ticker)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    try:
        m = _call("GET", f"/markets/{ticker}").get("market", {})
    except Exception:
        return None
    legs = m.get("mve_selected_legs") or []
    names = [x.strip().removeprefix("yes ").removeprefix("no ") for x in (m.get("title") or "").split(",") if x.strip()]
    out = {"leg_tickers": frozenset(x.get("market_ticker") for x in legs if x.get("market_ticker")),
           "legs": names, "last": _fnum(m.get("last_price_dollars")), "status": m.get("status"), "result": m.get("result"),
           "leg_ids": [leg_id(x.get("market_ticker") or "", nm, x.get("side")) for x, nm in zip(legs, names)]
           if len(names) == len(legs) else []}
    _cm_cache[ticker] = (time.time(), out)
    return out


def _combo_holding(p: dict, cm: dict) -> dict:
    qty = float(p.get("position_fp") or 0)
    cost = float(p.get("market_exposure_dollars") or 0)
    last = cm.get("last")
    # parlays have no order book, and the last trade is usually your own fill, so there's no honest "worth now"
    now = value = None
    return {"ticker": p["ticker"], "parlay": True, "title": " + ".join(cm.get("legs") or []) or p["ticker"],
            "side": "YES" if qty > 0 else "NO", "contracts": abs(qty), "avg_price": cost / abs(qty) if qty else None,
            "cost": cost, "bid": None, "ask": None, "last": last, "now": now, "value": value,
            "pnl": (value - cost) if value is not None else None, "now_is_last": True,
            "fees": float(p.get("fees_paid_dollars") or 0), "realized": float(p.get("realized_pnl_dollars") or 0)}


def _fnum(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def build_transfer(amount: float, from_shard: int, to_shard: int, pots: dict[int, float]) -> dict:
    """Body for moving cash between your own shards. amount in dollars; Kalshi wants centicents (10000 = $1)."""
    if from_shard == to_shard:
        raise ValueError("pick two different pots")
    if not (0 <= from_shard <= 100 and 0 <= to_shard <= 100):
        raise ValueError("bad pot")
    if not (0.01 <= amount <= 10_000):
        raise ValueError("amount must be between $0.01 and $10,000")
    have = pots.get(from_shard, 0.0)
    if amount > have + 1e-9:
        raise ValueError(f"pot {from_shard} only has ${have:.2f}")
    return {"source": "event_contract", "destination": "event_contract", "amount": int(round(amount * 10_000)),
            "source_exchange_shard": from_shard, "destination_exchange_shard": to_shard,
            "client_transfer_id": str(uuid.uuid4())}


def move_cash(amount: float, from_shard: int, to_shard: int) -> dict:
    bal = _call("GET", "/portfolio/balance")
    pots = {}
    for b in bal.get("balance_breakdown") or []:
        try:
            pots[int(b.get("exchange_index"))] = float(b.get("balance") or 0)
        except (TypeError, ValueError):
            pass
    res = _call("POST", "/portfolio/intra_exchange_instance_transfer", body=build_transfer(amount, from_shard, to_shard, pots))
    forget_account()
    return {"transfer_id": res.get("transfer_id"), "amount": round(amount, 2), "from": from_shard, "to": to_shard}


def build_order(ticker: str, action: str, count: float, price: float, tif: str, side: str = "yes") -> dict:
    """Validated V2 order body. action: buy or sell; side: yes (the Over) or no (the Under).
    price is the price of `side`; a NO order is sent as the opposite YES order at 1 - price."""
    if side not in ("yes", "no"):
        raise ValueError("side must be yes or no")
    if action not in ("buy", "sell"):
        raise ValueError("action must be buy or sell")
    if tif not in ("good_till_canceled", "immediate_or_cancel"):
        raise ValueError("time in force must be good_till_canceled or immediate_or_cancel")
    if not (0 < count <= MAX_COUNT):
        raise ValueError(f"count must be between 1 and {MAX_COUNT}")
    if not (0.01 <= price <= 0.99):
        raise ValueError("price must be between $0.01 and $0.99")
    if not re.fullmatch(r"[A-Z0-9.\-]+", ticker or ""):
        raise ValueError("bad ticker")
    buys_yes = (action == "buy") == (side == "yes")
    yes_price = price if side == "yes" else 1 - price
    body = {"ticker": ticker, "side": "bid" if buys_yes else "ask",
            "count": f"{round(count, 2):.2f}", "price": f"{round(yes_price, 2):.4f}",
            "time_in_force": tif, "self_trade_prevention_type": "taker_at_cross",
            "client_order_id": "sig-" + uuid.uuid4().hex[:20]}
    if action == "sell" and tif == "immediate_or_cancel":
        body["reduce_only"] = True
    return body


def place_order(ticker: str, action: str, count: float, price: float, tif: str, side: str = "yes") -> dict:
    res = _call("POST", "/portfolio/events/orders", body=build_order(ticker, action, count, price, tif, side))
    forget_account()
    return res


def cancel_order(order_id: str, ticker: str) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9\-]+", order_id or ""):
        raise ValueError("bad order id")
    res = _call("DELETE", f"/portfolio/events/orders/{order_id}", params={"market_ticker": ticker})
    forget_account()
    return res


# ------------------------------------------------------------------ parlays (Kalshi "combos")
# A Kalshi parlay is a combo market inside a multivariate collection (sports: KXMVESPORTSMULTIGAMEEXTENDED-R).
# Steps: create/look up the combo from its YES legs (idempotent) -> request quotes (RFQ) -> market makers
# answer with quotes -> you accept one. There is no ordinary order book on a combo.
# Kalshi's docs don't spell out which accepted_side buys YES; we send "yes" and then read your fills back,
# so the panel shows exactly what Kalshi filled.
# Accepting a quote takes the OTHER side of the maker's bid: accepted_side "yes" sells YES into the maker's
# yes_bid (you end up holding NO); "no" sells NO into the maker's no_bid, so you hold YES at 1 - no_bid.
# Confirmed on a live fill 2026-12-21: "yes" on yes_bid .426 filled as 16 NO @ .574.
BUY_YES_SIDE = "no"
_coll_cache: dict[str, tuple[float, list]] = {}
_combo_cache: dict[tuple, dict] = {}


def _collections() -> list[dict]:
    hit = _coll_cache.get("open")
    if hit and time.time() - hit[0] < 300:
        return hit[1]
    with httpx.Client(timeout=20) as c:
        r = c.get(f"{PUBLIC}/multivariate_event_collections", params={"status": "open", "limit": 200})
    r.raise_for_status()
    out = r.json().get("multivariate_contracts", [])
    _coll_cache["open"] = (time.time(), out)
    return out


def pick_collection(events: list[str], collections: list[dict]) -> dict | None:
    """The open collection that accepts every one of these leg events at this many legs. Pure function."""
    n = len(events)
    for c in collections:
        allowed = set(c.get("associated_event_tickers") or [e.get("ticker") for e in c.get("associated_events") or []])
        lo, hi = int(c.get("size_min") or 0), int(c.get("size_max") or 0)
        if set(events) <= allowed and n >= lo and (hi == 0 or n <= hi):
            return c
    return None


def combo(date_et: str, legs: list[dict]) -> dict:
    """legs: [{market, line, player_name, team, opp}] -> the Kalshi combo market for 'every leg goes over'."""
    found, missing = [], []
    for l in legs:
        m = find_market(l.get("date") or date_et, l["market"], float(l["line"]), l["player_name"], l.get("team"), l.get("opp"))
        if m is None:
            missing.append(f"{l['player_name']} {'under' if l.get('side') == 'no' else 'over'} {l['line']} {l['market']}")
        else:
            no = l.get("side") == "no"
            yb, ya = _fnum(m.get("yes_bid_dollars")), _fnum(m.get("yes_ask_dollars"))
            found.append({"player_name": l["player_name"], "market": l["market"], "line": l["line"],
                          "ticker": m["ticker"], "event_ticker": m["event_ticker"], "side": "no" if no else "yes",
                          # yes_bid / yes_ask = the price of the side this leg takes
                          "yes_bid": (1 - ya if ya else None) if no else yb, "yes_ask": (1 - yb if yb else None) if no else ya})
    if missing:
        return {"ok": False, "legs": found, "missing": missing,
                "problem": "Kalshi has no open market for: " + "; ".join(missing) + "."}
    if len({f["ticker"] for f in found}) < len(found):
        return {"ok": False, "legs": found, "problem": "Two legs are the same Kalshi market."}
    coll = pick_collection([f["event_ticker"] for f in found], _collections())
    if coll is None:
        return {"ok": False, "legs": found, "problem": "Kalshi doesn't offer a parlay with these legs right now "
                "(its parlay collection doesn't include one of these games, or the leg count is out of range)."}
    key = tuple(sorted(f["ticker"] + ":" + f["side"] for f in found))
    if key not in _combo_cache:
        j = _call("POST", f"/multivariate_event_collections/{coll['collection_ticker']}",
                  body={"selected_markets": [{"market_ticker": f["ticker"], "event_ticker": f["event_ticker"], "side": f["side"]}
                                             for f in found]})
        _combo_cache[key] = {"ticker": j["market_ticker"], "event_ticker": j["event_ticker"]}
    c = _combo_cache[key]
    naive = 1.0
    for f in found:
        naive *= (f["yes_ask"] or 0) or 0
    return {"ok": True, "legs": found, "ticker": c["ticker"], "event_ticker": c["event_ticker"],
            "collection": coll["collection_ticker"], "exchange_index": coll.get("exchange_index"),
            "legs_ask_product": round(naive, 4) if naive else None}


def build_rfq(ticker: str, contracts: float) -> dict:
    n = int(contracts)
    if n != contracts or not 1 <= n <= MAX_COUNT:
        raise ValueError(f"Contracts must be a whole number from 1 to {MAX_COUNT}.")
    if not ticker:
        raise ValueError("No parlay market.")
    return {"market_ticker": ticker, "contracts_fp": f"{n}.00", "rest_remainder": False, "replace_existing": True}


def request_quotes(ticker: str, contracts: float) -> dict:
    j = _call("POST", "/communications/rfqs", body=build_rfq(ticker, contracts))
    return {"rfq_id": j.get("id")}


def quotes(rfq_id: str) -> list[dict]:
    j = _call("GET", "/communications/quotes", params={"rfq_id": rfq_id, "rfq_user_filter": "self"})
    out = []
    for q in j.get("quotes", []):
        if q.get("status") not in (None, "open"):
            continue
        no_bid = _fnum(q.get("no_bid_dollars"))
        # "yes" = what YES costs YOU on this quote (1 - the maker's NO bid); None if the maker isn't bidding NO
        out.append({"id": q.get("id"), "yes": round(1 - no_bid, 4) if no_bid and 0 < no_bid < 1 else None,
                    "maker_yes_bid": _fnum(q.get("yes_bid_dollars")), "maker_no_bid": no_bid,
                    "contracts": _fnum(q.get("contracts_fp")), "created": q.get("created_ts") or q.get("created_time")})
    out.sort(key=lambda q: (q["yes"] is None or q["yes"] <= 0, q["yes"] or 9))
    return out


def accept_quote(rfq_id: str, quote_id: str, side: str = BUY_YES_SIDE) -> dict:
    if side not in ("yes", "no"):
        raise ValueError("side must be yes or no")
    _call("PUT", f"/communications/rfqs/{rfq_id}/quotes/{quote_id}/accept", body={"accepted_side": side})
    forget_account()
    return {"ok": True}


def cancel_rfq(rfq_id: str) -> dict:
    _call("DELETE", f"/communications/rfqs/{rfq_id}")
    return {"ok": True}


def combo_fills(ticker: str) -> list[dict]:
    j = _call("GET", "/portfolio/fills", params={"ticker": ticker, "limit": 50})
    out = []
    for f in j.get("fills", []):
        out.append({"side": f.get("side"), "action": f.get("action"), "count": _fnum(f.get("count_fp")) or _fnum(f.get("count")),
                    "yes_price": _fnum(f.get("yes_price_dollars")), "no_price": _fnum(f.get("no_price_dollars")),
                    "time": f.get("created_time")})
    return out
