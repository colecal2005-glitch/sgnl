from app.data import kalshi

GAMES = [{"game_id": "g1", "home_abbr": "DAL", "away_abbr": "CHI"}]


def mk(ticker_player, n, ya, yb, na, sub=None):
    return {"event_ticker": "KXNBAPTS-26DEC19CHIDAL", "title": f"{ticker_player}: {n}+ points",
            "yes_sub_title": sub or f"{ticker_player}: {n}+", "yes_ask_dollars": ya, "yes_bid_dollars": yb,
            "no_ask_dollars": na}


def test_date_code_and_american():
    assert kalshi.date_code("2026-12-19") == "26DEC19"
    assert kalshi.american(0.59) == -144
    assert kalshi.american(0.25) == 300


def test_teams_with_aliases():
    assert kalshi._teams("CHIDAL", {"CHI", "DAL"}) == ("CHI", "DAL")
    assert kalshi._teams("GSLAL", {"GSW", "LAL"}) == ("GSW", "LAL")
    assert kalshi._teams("XXXYYY", {"CHI", "DAL"}) is None


def test_normalize_ladder():
    rows = kalshi.normalize([
        ("pts", mk("DeMar DeRozan", 10, "0.59", "0.54", "0.46")),     # closest to 50%: main line
        ("pts", mk("DeMar DeRozan", 15, "0.25", "0.23", "0.77")),     # alt rung, Over only
        ("pts", mk("DeMar DeRozan", 20, "0.09", "0.05", "0.95")),     # alt at +1011: outside the alt odds range
        ("pts", mk("DeMar DeRozan", 25, "0.40", "0.10", "0.65")),     # spread 30c: too thin
        ("pts", mk("Nobody", 5, "0.50", "0", "0.50")),                # no bid: skipped
    ], "2026-12-19", GAMES, "t")
    by = {r["line"]: r for r in rows}
    assert set(by) == {9.5, 14.5}
    assert by[9.5]["is_alt"] == 0 and by[9.5]["over_odds"] == -144 and by[9.5]["under_odds"] == 117
    assert by[14.5]["is_alt"] == 1 and by[14.5]["under_odds"] is not None   # Kalshi sells NO on every rung
    assert by[9.5]["home_abbr"] == "DAL" and by[9.5]["away_abbr"] == "CHI"
