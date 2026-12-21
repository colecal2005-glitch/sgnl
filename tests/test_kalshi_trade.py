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
