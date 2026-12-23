import base64

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa
from fastapi import HTTPException

from app.data import kalshi_trade as kt


def test_rsa_signature_verifies_and_signs_path_without_query(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    monkeypatch.setenv("KALSHI_API_KEY_ID", "test-key-id")
    h = kt.auth_headers("get", "/trade-api/v2/portfolio/balance?x=1", key=key, now_ms=1700000000000)
    assert h["KALSHI-ACCESS-KEY"] == "test-key-id" and h["KALSHI-ACCESS-TIMESTAMP"] == "1700000000000"
    key.public_key().verify(base64.b64decode(h["KALSHI-ACCESS-SIGNATURE"]), b"1700000000000GET/trade-api/v2/portfolio/balance",
                            padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH), hashes.SHA256())


def test_ed25519_signature_verifies():
    key = ed25519.Ed25519PrivateKey.generate()
    sig = kt.sign(key, "1POST/trade-api/v2/portfolio/events/orders")
    key.public_key().verify(base64.b64decode(sig), b"1POST/trade-api/v2/portfolio/events/orders")


def test_build_order_v2_body_and_guards():
    b = kt.build_order("KXNBAPTS-26DEC19LALDEN-DENDJONES5-15", "buy", 10, 0.56, "good_till_canceled")
    assert b["side"] == "bid" and b["count"] == "10.00" and b["price"] == "0.5600" and "reduce_only" not in b
    assert b["client_order_id"].startswith("sig-")
    s = kt.build_order("KXNBAPTS-X", "sell", 3, 0.4, "immediate_or_cancel")
    assert s["side"] == "ask" and s["reduce_only"] is True
    for args in [("T", "buy", 0, .5, "good_till_canceled"), ("T", "buy", 501, .5, "good_till_canceled"),
                 ("T", "buy", 1, 1.0, "good_till_canceled"), ("T", "hold", 1, .5, "good_till_canceled"),
                 ("bad ticker!", "buy", 1, .5, "good_till_canceled"), ("T", "buy", 1, .5, "fill_or_kill")]:
        with pytest.raises(ValueError):
            kt.build_order(*args)


def test_env_defaults_to_demo(monkeypatch):
    monkeypatch.setenv("KALSHI_ENV", "something")
    assert kt.env() == "demo"
    monkeypatch.setenv("KALSHI_ENV", "prod")
    assert kt.env() == "prod"


class _Req:
    def __init__(self, host, headers):
        self.client = type("C", (), {"host": host})()
        self.headers = headers


def test_account_and_orders_are_local_only():
    from app.api import _local_only
    _local_only(_Req("127.0.0.1", {"host": "localhost:8000"}))
    _local_only(_Req("127.0.0.1", {"host": "localhost:8000", "x-signals-trade": "1", "origin": "http://localhost:8000"}), write=True)
    with pytest.raises(HTTPException):     # through the Cloudflare share link
        _local_only(_Req("127.0.0.1", {"host": "x.trycloudflare.com", "cf-connecting-ip": "1.2.3.4"}))
    with pytest.raises(HTTPException):     # another machine
        _local_only(_Req("192.168.1.9", {"host": "localhost:8000"}))
    with pytest.raises(HTTPException):     # order without the app's header
        _local_only(_Req("127.0.0.1", {"host": "localhost:8000"}), write=True)
    with pytest.raises(HTTPException):     # order posted from another website
        _local_only(_Req("127.0.0.1", {"host": "localhost:8000", "x-signals-trade": "1", "origin": "https://evil.example"}), write=True)


def test_build_transfer_centicents_and_guards():
    b = kt.build_transfer(25, 0, 3, {0: 100.85, 3: 0.02})
    assert b["amount"] == 250000 and b["source"] == b["destination"] == "event_contract"
    assert b["source_exchange_shard"] == 0 and b["destination_exchange_shard"] == 3 and len(b["client_transfer_id"]) == 36
    for args in [(25, 3, 3, {3: 50}), (200, 0, 3, {0: 100.85}), (0, 0, 3, {0: 100}), (5, 0, 101, {0: 100})]:
        with pytest.raises(ValueError):
            kt.build_transfer(*args)


def test_pick_collection_needs_every_leg_and_size():
    from app.data.kalshi_trade import pick_collection
    colls = [{"collection_ticker": "A", "associated_event_tickers": ["E1"], "size_min": 2, "size_max": 0},
             {"collection_ticker": "B", "associated_event_tickers": ["E1", "E2", "E3"], "size_min": 2, "size_max": 3}]
    assert pick_collection(["E1", "E2"], colls)["collection_ticker"] == "B"
    assert pick_collection(["E1", "E9"], colls) is None
    assert pick_collection(["E1", "E2", "E3", "E1"], colls) is None   # over size_max


def test_build_rfq_guards():
    import pytest
    from app.data.kalshi_trade import MAX_COUNT, build_rfq
    assert build_rfq("KXMVE-X", 3) == {"market_ticker": "KXMVE-X", "contracts_fp": "3.00", "rest_remainder": False,
                                       "replace_existing": True}
    for bad in (0, 1.5, MAX_COUNT + 1):
        with pytest.raises(ValueError):
            build_rfq("KXMVE-X", bad)


def test_quotes_price_yes_from_makers_no_bid(monkeypatch):
    from app.data import kalshi_trade as kt
    monkeypatch.setattr(kt, "_call", lambda *a, **k: {"quotes": [
        {"id": "q1", "status": "open", "yes_bid_dollars": "0.4260", "no_bid_dollars": "0.3760", "contracts_fp": "16.00"}]})
    q = kt.quotes("r")[0]
    assert q["yes"] == 0.624  # buying YES costs 1 - maker's NO bid, not the maker's YES bid
    assert kt.BUY_YES_SIDE == "no"
def test_nfl_find_market_matches_any_kickoff_date_of_the_week(monkeypatch):
    """An NFL slate is a week keyed by one date; Kalshi dates each game by its kickoff day."""
    from app import sport
    from app.data import kalshi
    kt._markets_cache.clear()
    monkeypatch.setattr(kt, "_slate_codes", lambda d: {"26DEC20", "26DEC21"})
    mk = lambda t, ev, sub: ("rush_yds", {"ticker": t, "event_ticker": ev, "yes_sub_title": sub})
    fake = [mk("A", "KXNFLRSHYDS-26DEC20MIAGB", "Jaylen Wright: 60+"),
            mk("B", "KXNFLRSHYDS-26DEC21SEALA", "Zach Charbonnet: 70+"),
            ("td", {"ticker": "C", "event_ticker": "KXNFLTD-26DEC21SEALA", "yes_sub_title": "Zach Charbonnet: 1+"})]
    seen = {}
    monkeypatch.setattr(kalshi, "fetch_markets", lambda d, c, codes=None: seen.setdefault("codes", codes) and fake or fake)
    with sport.use("nfl"):
        assert kt.find_market("2026-12-18", "rush_yds", 69.5, "Zach Charbonnet", "SEA", "LA")["ticker"] == "B"
        assert kt.find_market("2026-12-18", "rush_yds", 59.5, "Jaylen Wright", "MIA", "GB")["ticker"] == "A"
        assert kt.find_market("2026-12-18", "td", 0.5, "Zach Charbonnet", "SEA", "LA")["ticker"] == "C"     # anytime TD = 1+
        assert kt.find_market("2026-12-18", "rush_yds", 49.5, "Zach Charbonnet", "SEA", "LA") is None       # no 50+ rung
    assert seen["codes"] == {"26DEC20", "26DEC21"}
    kt._markets_cache.clear()


def test_no_side_orders_are_the_opposite_yes_order():
    b = kt.build_order("KXNBAPTS-X", "buy", 5, 0.30, "good_till_canceled", side="no")
    assert b["side"] == "ask" and b["price"] == "0.7000" and "reduce_only" not in b      # buy NO 30c = sell YES 70c
    s = kt.build_order("KXNBAPTS-X", "sell", 5, 0.45, "immediate_or_cancel", side="no")
    assert s["side"] == "bid" and s["price"] == "0.5500"                                    # sell NO 45c = buy YES 55c


def test_flip_book_shows_no_prices():
    yes = {"bids": [{"price": 0.40, "size": 3}], "asks": [{"price": 0.44, "size": 7}]}
    no = kt.flip_book(yes)
    assert no["asks"] == [{"price": 0.6, "size": 3}] and no["bids"] == [{"price": 0.56, "size": 7}]
