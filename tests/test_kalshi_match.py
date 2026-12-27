"""Parlays on Kalshi match board parlays by each leg's player, stat, rung and side, even after a leg settles."""
from app.data import kalshi_trade as kt
from app.kalshi_import import _slate


def test_leg_id_reads_ticker_rung_and_side():
    assert kt.leg_id("KXNBAPRA-26DEC26PORWAS-PORTCAMARA33-25", "Toumani Camara: 25+", "yes") == ("pra", "toumani camara", 25, "over")
    assert kt.leg_id("KXNBAPTS-26DEC26TORORL-TORRBARRETT9-20", "RJ Barrett: 20+", "no") == ("pts", "rj barrett", 20, "under")
    assert kt.leg_id("KXNBA2D-26DEC26NOPBKN-BKNDWOLF2", "Danny Wolf", "yes") == ("dd2", "danny wolf", None, "over")
    assert kt.leg_id("KXSOMETHING-ELSE-1", "x", "yes") is None


def test_board_parlay_matches_kalshi_combo_with_a_settled_leg():
    board = [{"player_name": "Toumani Camara", "market": "pra", "line": 24.5, "side": "over"},
             {"player_name": "RJ Barrett", "market": "pts", "line": 19.5, "side": "under"}]
    combo = [kt.leg_id("KXNBAPRA-26DEC26PORWAS-PORTCAMARA33-25", "Toumani Camara: 25+", "yes"),
             kt.leg_id("KXNBAPTS-26DEC26TORORL-TORRBARRETT9-20", "RJ Barrett: 20+", "no")]
    assert frozenset(kt.board_leg_id(l) for l in board) == frozenset(combo)
    board[1]["side"] = "over"          # an Over isn't the same bet as Kalshi's NO
    assert frozenset(kt.board_leg_id(l) for l in board) != frozenset(combo)


def test_slate_date_from_ticker():
    assert _slate("KXNBAPRA-26DEC26PORWAS-PORTCAMARA33-25") == "2026-12-26"
    assert _slate("KXNBAPRA") is None
