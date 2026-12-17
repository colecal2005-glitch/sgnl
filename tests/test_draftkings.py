from app.data.draftkings import attach_players, normalize_event, team_abbr

EVENT = {
    "id": "ev1",
    "commence_time": "2026-12-18T00:10:00Z",
    "home_team": "Indiana Pacers",
    "away_team": "Portland Trail Blazers",
    "bookmakers": [
        {"key": "fanduel", "markets": [{"key": "player_points", "outcomes": [
            {"name": "Over", "description": "Pascal Siakam", "price": -105, "point": 22.5}]}]},
        {"key": "draftkings", "markets": [
            {"key": "player_points", "outcomes": [
                {"name": "Over", "description": "Pascal Siakam", "price": -115, "point": 21.5},
                {"name": "Under", "description": "Pascal Siakam", "price": -105, "point": 21.5},
                {"name": "Under", "description": "Only Under", "price": -110, "point": 9.5},
            ]},
            {"key": "player_threes", "outcomes": [
                {"name": "Over", "description": "Shaedon Sharpe", "price": 120, "point": 2.5},
            ]},
            {"key": "player_blocks", "outcomes": [
                {"name": "Over", "description": "Pascal Siakam", "price": 150, "point": 0.5},
            ]},
        ]},
    ],
}


def test_team_abbr():
    assert team_abbr("Indiana Pacers") == "IND"
    assert team_abbr("Los Angeles Clippers") == "LAC"
    assert team_abbr("Nope") is None


def test_normalize_pairs_over_under_and_filters():
    props = normalize_event(EVENT, "t")
    by = {(p["player_name_raw"], p["market"]): p for p in props}
    assert set(by) == {("Pascal Siakam", "pts"), ("Shaedon Sharpe", "3pm")}  # DK only, known markets, overs only
    s = by[("Pascal Siakam", "pts")]
    assert (s["line"], s["over_odds"], s["under_odds"]) == (21.5, -115, -105)
    assert by[("Shaedon Sharpe", "3pm")]["under_odds"] is None


def test_attach_players_resolves_team_and_opponent():
    props = normalize_event(EVENT, "t")
    games = [{"game_id": "g1", "home_abbr": "IND", "away_abbr": "POR"}]
    idx = {"IND": {"pascal siakam": 1}, "POR": {"shaedon sharpe": 2}}
    matched, unmatched = attach_players(props, games, lambda a: idx.get(a, {}))
    assert not unmatched
    m = {p["player_id"]: p for p in matched}
    assert (m[1]["team_abbr"], m[1]["opp_abbr"], m[1]["game_id"]) == ("IND", "POR", "g1")
    assert (m[2]["team_abbr"], m[2]["opp_abbr"]) == ("POR", "IND")
