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


ALT_EVENT = {
    "id": "ev2", "home_team": "Philadelphia 76ers", "away_team": "Dallas Mavericks",
    "bookmakers": [{"key": "draftkings", "markets": [
        {"key": "player_points", "outcomes": [
            {"name": "Over", "description": "Cooper Flagg", "price": -103, "point": 27.5},
            {"name": "Under", "description": "Cooper Flagg", "price": -125, "point": 27.5}]},
        {"key": "player_points_alternate", "outcomes": [
            {"name": "Over", "description": "Cooper Flagg", "price": -1080, "point": 17.5},  # too short
            {"name": "Over", "description": "Cooper Flagg", "price": -194, "point": 24.5},
            {"name": "Over", "description": "Cooper Flagg", "price": -108, "point": 27.5},   # dup of main
            {"name": "Over", "description": "Cooper Flagg", "price": 331, "point": 34.5},
            {"name": "Over", "description": "Cooper Flagg", "price": 800, "point": 39.5}]},  # too long
    ]}],
}


def test_normalize_alt_ladder():
    rows = normalize_event(ALT_EVENT, "t")
    by_line = {(r["line"], r["is_alt"]): r for r in rows}
    assert set(by_line) == {(27.5, 0), (24.5, 1), (34.5, 1)}
    assert by_line[(27.5, 0)]["over_odds"] == -103 and by_line[(27.5, 0)]["under_odds"] == -125
    assert by_line[(24.5, 1)]["under_odds"] is None and by_line[(24.5, 1)]["market"] == "pts"


def test_alt_prop_ids_distinct():
    rows = normalize_event(ALT_EVENT, "t")
    games = [{"game_id": "g", "home_abbr": "PHI", "away_abbr": "DAL"}]
    matched, _ = attach_players(rows, games, lambda a: {"cooper flagg": 7} if a == "DAL" else {})
    ids = [m["prop_id"] for m in matched]
    assert len(ids) == len(set(ids)) == 3 and sum(i.endswith(":alt") for i in ids) == 2
