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
side "ask" sells YES; price is always the YES price as a dollar string.
"""
from __future__ import annotations

import base64
import os
import re
import time
import unicodedata
import uuid
from pathlib import Path

import httpx

from app.config import ROOT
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
    v = os.environ.get(name)
    if v:
        return v.strip()
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            k, _, val = line.partition("=")
            if k.strip() == name and val.strip():
                return val.split("#", 1)[0].strip().strip('"').strip("'")
    return default


def env() -> str:
    e = (setting("KALSHI_ENV", "demo") or "demo").lower()
    return "prod" if e in ("prod", "production", "live") else "demo"


def status() -> dict:
    key_id, path = setting("KALSHI_API_KEY_ID"), setting("KALSHI_PRIVATE_KEY_PATH")
    problem = None
    if not key_id or not path:
        problem = "Add KALSHI_API_KEY_ID and KALSHI_PRIVATE_KEY_PATH to .env to connect your account."
    elif not Path(path).expanduser().exists():
        problem = "KALSHI_PRIVATE_KEY_PATH points to a file that doesn't exist."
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
    headers = auth_headers(method, full_path)
    with httpx.Client(timeout=15) as c:
        r = c.request(method, base + path, params=params, json=body, headers=headers)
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
           "pots": {str(k): round(v, 4) for k, v in sorted(per.items())}}
    params = {"ticker": ticker} if ticker else {"count_filter": "position"}
    pos = _call("GET", "/portfolio/positions", params=params)
    out["positions"] = [p for p in pos.get("market_positions", []) if float(p.get("position_fp") or 0) != 0]
    if ticker:
        o = _call("GET", "/portfolio/orders", params={"ticker": ticker, "status": "resting"})
        out["orders"] = o.get("orders", [])
    return out


def holdings(legs: list[dict]) -> dict:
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
    other = [p["ticker"] for t, p in by_ticker.items() if t not in matched]
    return {"env": acct.get("env"), "holdings": out, "other_tickers": other}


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


def build_order(ticker: str, action: str, count: float, price: float, tif: str) -> dict:
    """Validated V2 order body. action: buy (YES / the Over) or sell (YES you hold)."""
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
    body = {"ticker": ticker, "side": "bid" if action == "buy" else "ask",
            "count": f"{round(count, 2):.2f}", "price": f"{round(price, 2):.4f}",
            "time_in_force": tif, "self_trade_prevention_type": "taker_at_cross",
            "client_order_id": "sig-" + uuid.uuid4().hex[:20]}
    if action == "sell" and tif == "immediate_or_cancel":
        body["reduce_only"] = True
    return body


def place_order(ticker: str, action: str, count: float, price: float, tif: str) -> dict:
    res = _call("POST", "/portfolio/events/orders", body=build_order(ticker, action, count, price, tif))
    forget_account()
    return res


def cancel_order(order_id: str, ticker: str) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9\-]+", order_id or ""):
        raise ValueError("bad order id")
    res = _call("DELETE", f"/portfolio/events/orders/{order_id}", params={"market_ticker": ticker})
    forget_account()
    return res
