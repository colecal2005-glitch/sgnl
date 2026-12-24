"""NFL as a second sport: sport switching, the feature builder, the four signals, lines and live parsing."""
import numpy as np
import pandas as pd
import pytest

from app import sport, store
from app.config import DB_PATH, NFL_DB_PATH


# ---------------------------------------------------------------- sport switching
def test_sport_picks_database_and_tuning():
    assert sport.get() == "nba" and store.db_path() == store.DB_PATH
    with sport.use("nfl"):
        assert sport.is_nfl() and store.db_path() == NFL_DB_PATH
        assert sport.tuning().baseline_games == 8 and sport.tuning().min_role == 35
    assert sport.get() == "nba" and sport.tuning().baseline_games == 10
    assert DB_PATH != NFL_DB_PATH
    with pytest.raises(ValueError):
        sport.set_("mlb")


def test_registry_and_markets_follow_sport():
    from app import mismatches
    nba = mismatches.order()
    with sport.use("nfl"):
        assert mismatches.order() == ["pass_d", "run_d", "mate_out", "qb_out", "big_fav", "script_high"]
        assert "rec_yds" in mismatches.markets() and "pts" not in mismatches.markets()
        assert set(mismatches.registry()) == set(mismatches.order())
    assert mismatches.order() == nba and "pnr" in nba


def test_api_sport_param():
    from fastapi.testclient import TestClient
    from app.api import app
    c = TestClient(app)
    assert c.get("/api/sport").json()["sport"] == "nba"
    j = c.get("/api/sport?sport=nfl").json()
    assert j["sport"] == "nfl" and j["role_unit"] == "snap %" and "td" in j["markets"]
    assert c.get("/api/sport?sport=cricket").status_code == 400
    assert c.get("/api/leg?sport=nfl&player_id=1&market=pts&line=1&mismatch=pass_d").status_code == 400


# ---------------------------------------------------------------- edge: situation lift
def _logs(vals, sim):
    n = len(vals)
    return pd.DataFrame({"game_id": [f"g{i}" for i in range(n)], "game_date": [f"2026-10-{i + 1:02d}" for i in range(n)],
                         "opp_abbr": ["S" if s else "X" for s in sim], "rec_yds": vals, "min": [70.0] * n})


def test_situation_lift_moves_chance_in_logit_space():
    from app.edge import compute_edge
    logs = _logs([40, 60, 45, 55, 50, 70, 35, 65, 50, 52] * 2, [i % 2 == 0 for i in range(20)])
    with sport.use("nfl"):
        base = compute_edge(logs, "rec_yds", 49.5, -110, lambda d: d["opp_abbr"] == "S", "sim")
        up = compute_edge(logs, "rec_yds", 49.5, -110, lambda d: d["opp_abbr"] == "S", "sim", situation_lift=0.2)
    p0, p1 = base["our_chance"], up["our_chance"]
    assert p1 > p0
    lo = np.log(p0 / (1 - p0)) + 0.2
    assert p1 == pytest.approx(1 / (1 + np.exp(-lo)), abs=0.002)
    assert up["situation_lift"] == 0.2 and "role_gap" in up


# ---------------------------------------------------------------- feature builder
def _stats(rows):
    base = {"season_type": "REG", "position": "WR", "player_display_name": "A", "season": 2025, "team": "KC",
            "opponent_team": "LV", "attempts": 0, "passing_yards": 0, "passing_tds": 0, "sacks_suffered": 0, "carries": 0,
            "rushing_yards": 0, "rushing_tds": 0, "receptions": 0, "targets": 0, "receiving_yards": 0, "receiving_tds": 0,
            "special_teams_tds": 0, "receiving_air_yards": 0}
    return pd.DataFrame([{**base, **r} for r in rows])


def test_player_games_adds_zero_stat_snap_games():
    from app.nfl.features import player_games
    stats = _stats([{"player_id": "00-0000001", "week": 1, "game_id": "G1", "receptions": 5, "targets": 7,
                     "receiving_yards": 60, "receiving_tds": 1}])
    snaps = pd.DataFrame([
        {"pfr_player_id": "P1", "game_id": "G1", "offense_snaps": 50, "offense_pct": 0.8, "position": "WR",
         "player": "A", "team": "KC", "opponent": "LV", "season": 2025, "week": 1, "game_type": "REG"},
        {"pfr_player_id": "P1", "game_id": "G2", "offense_snaps": 30, "offense_pct": 0.5, "position": "WR",
         "player": "A", "team": "KC", "opponent": "DEN", "season": 2025, "week": 2, "game_type": "REG"}])
    players = pd.DataFrame([{"pfr_id": "P1", "gsis_id": "00-0000001"}])
    pg = player_games(stats, snaps, players).sort_values("week")
    assert list(pg["game_id"]) == ["G1", "G2"]
    g2 = pg.iloc[1]
    assert g2["rec_yds"] == 0 and g2["td"] == 0 and g2["min"] == 50.0      # played, caught nothing: a real 0
    assert pg.iloc[0]["td"] == 1 and pg.iloc[0]["rr_yds"] == 60 and pg.iloc[0]["player_id"] == 1


def test_defense_ranks_use_only_earlier_weeks():
    from app.nfl.features import FACETS, defense_ranks
    rows = []
    for season in (2024, 2025):
        for week in (1, 2, 3):
            for team, v in (("AAA", 100.0), ("BBB", 50.0)):
                val = 500.0 if (season, week, team) == (2025, 3, "BBB") else v   # BBB blows up in week 3
                rows.append({"season": season, "week": week, "defense": team, **{f: val for f in FACETS},
                             "plays": 60.0, "rz_allowed": 3.0})
    d = defense_ranks(pd.DataFrame(rows), k=4).set_index(["season", "week", "team"])
    f = "WR_rec_yds"
    # week 3's pre-game number doesn't know about week 3; week 4's does
    assert d.loc[(2025, 3, "BBB"), f] == pytest.approx(50.0)
    assert d.loc[(2025, 4, "BBB"), f] > 50.0
    assert d.loc[(2025, 3, "AAA"), f + "_pct"] == 1.0


# ---------------------------------------------------------------- signals
class _Ctx:
    def __init__(self, status=None, shares=None, players=None):
        self.status = status or {}
        self.__dict__["_nfl_shares"] = shares
        self.players = players
        self.gsis_of = {}
        self.mates_out_hist = pd.DataFrame(columns=["game_id", "team", "gsis_out", "role"])


def test_similar_games_masks():
    from app.nfl import signals
    logs = pd.DataFrame({"game_id": ["a", "b", "c"], "position": "WR", "team_abbr": "KC",
                         "implied": [27.0, 20.0, 24.5], "opp_WR_rec_yds_pct": [0.9, 0.5, 0.7]})
    m, label = signals.SCRIPT_HIGH.similar_games(None, 1, logs)
    assert list(m) == [True, False, True] and "24.5" in label

    class C:
        players = pd.DataFrame({"player_id": [1], "position": ["WR"]})
    m, label = signals.PASS_D.similar_games(C(), 1, logs)
    assert list(m) == [True, False, True] and "WRs" in label
    assert signals.SITUATION_LIFT["pass_d"]["pass_yds"] == pytest.approx(0.21)
    assert signals.PASS_D.situation_lift is signals.SITUATION_LIFT["pass_d"]


# ---------------------------------------------------------------- lines
def test_kalshi_nfl_event_tickers_and_aliases():
    from app.data import kalshi
    games = [{"game_id": "2026_15_NE_KC", "home_abbr": "KC", "away_abbr": "NE", "kick_date": "2026-12-21"},
             {"game_id": "2026_15_LA_JAX", "home_abbr": "JAX", "away_abbr": "LA", "kick_date": "2026-12-20"}]
    with sport.use("nfl"):
        codes = kalshi.slate_codes("2026-12-17", games)
        assert codes == {"26DEC21", "26DEC20"}
        assert kalshi._series()["KXNFLRECYDS"] == "rec_yds"
        mk = lambda t, n, ya, yb, na: {"event_ticker": t, "title": f"Rashee Rice: {n}+ receiving yards",  # noqa: E731
                                       "yes_sub_title": f"Rashee Rice: {n}+", "yes_ask_dollars": ya,
                                       "yes_bid_dollars": yb, "no_ask_dollars": na}
        rows = kalshi.normalize([("rec_yds", mk("KXNFLRECYDS-26DEC21NEKC", 60, "0.52", "0.48", "0.50")),
                                 ("rec_yds", mk("KXNFLRECYDS-26DEC20LARJAC", 40, "0.52", "0.48", "0.50")),
                                 ("rec_yds", mk("KXNFLRECYDS-26DEC14NEKC", 60, "0.52", "0.48", "0.50"))],
                                "2026-12-17", games, "t", codes)
    got = {(r["home_abbr"], r["away_abbr"], r["line"]) for r in rows}
    assert got == {("KC", "NE", 59.5), ("JAX", "LA", 39.5)}                 # LAR->LA, JAC->JAX; last week's dropped


def test_draftkings_nfl_anytime_td_and_teams():
    from app.data import draftkings
    ev = {"id": "e1", "home_team": "Kansas City Chiefs", "away_team": "Los Angeles Rams", "bookmakers": [{
        "key": "draftkings", "markets": [
            {"key": "player_anytime_td", "outcomes": [
                {"name": "Yes", "description": "Rashee Rice", "price": 140},
                {"name": "No", "description": "Rashee Rice", "price": -175}]},
            {"key": "player_reception_yds", "outcomes": [
                {"name": "Over", "description": "Rashee Rice", "point": 62.5, "price": -115},
                {"name": "Under", "description": "Rashee Rice", "point": 62.5, "price": -105}]}]}]}
    with sport.use("nfl"):
        rows = draftkings.normalize_event(ev, "t")
        assert draftkings.credits_per_game() >= 7
    by = {r["market"]: r for r in rows}
    assert by["td"]["line"] == 0.5 and by["td"]["over_odds"] == 140 and by["td"]["under_odds"] == -175
    assert by["rec_yds"]["home_abbr"] == "KC" and by["rec_yds"]["away_abbr"] == "LA"


# ---------------------------------------------------------------- live
def test_espn_nfl_box_parsing():
    from app.nfl import live
    head = {"espnId": "9", "gameStatus": 2, "gameStatusText": "Q3 4:12", "period": 3, "gameClock": "PT04M12.00S",
            "homeTeam": {"teamTricode": "KC", "score": 17}, "awayTeam": {"teamTricode": "NE", "score": 10}}
    raw = {"boxscore": {"players": [{"team": {"abbreviation": "KC"}, "statistics": [
        {"name": "receiving", "keys": ["receptions", "receivingYards", "yardsPerReception", "receivingTouchdowns",
                                       "longReception", "receivingTargets"],
         "athletes": [{"athlete": {"id": "4426515", "displayName": "Rashee Rice"}, "stats": ["6", "71", "11.8", "1", "22", "8"]}]},
        {"name": "rushing", "keys": ["rushingAttempts", "rushingYards", "yardsPerRushAttempt", "rushingTouchdowns", "longRushing"],
         "athletes": [{"athlete": {"id": "4426515", "displayName": "Rashee Rice"}, "stats": ["1", "-2", "-2.0", "0", "-2"]}]},
    ]}]}}
    b = live.box(raw, head, {"4426515": 77})
    p = b["homeTeam"]["players"][0]
    assert p["personId"] == 77
    st = p["statistics"]
    assert st["rec"] == 6 and st["recYds"] == 71 and st["rushYds"] == -2
    assert sum(st[k] for k in live.STAT["rr_yds"]) == 69 and sum(st[k] for k in live.STAT["td"]) == 1
    assert live.elapsed(3, 4.2) == pytest.approx(40.8)
    assert live.elapsed(5, 6.0) == pytest.approx(64.0)


# ---------------------------------------------------------------- lineup (usage in and out) and cautions
class _LCtx:
    """KC this season: WR A (id 1) missed weeks 4-6, WR B (id 2), QB Q (id 3) starts all but week 3 (backup
    QB X, id 5), RB R (id 4)."""
    def __init__(self, b_rec, status=None, a_out_weeks=(4, 5, 6), spread=-8.0):
        rows = []
        for wk in range(1, 11):
            gid, date = f"G{wk}", f"2026-10-{wk:02d}"
            a_out = wk in a_out_weeks
            if not a_out:
                rows.append((1, "A A", gid, date, wk, "WR", 9, 0, 0, 6, 80))
            rows.append((2, "B B", gid, date, wk, "WR", 9 if a_out else 5, 0, 0, b_rec(wk, a_out), 75))
            rows.append((3, "Q Q", gid, date, wk, "QB", 0, 0, 2 if wk == 3 else 35, 0, 100))
            if wk == 3:
                rows.append((5, "X X", gid, date, wk, "QB", 0, 0, 33, 0, 95))
            rows.append((4, "R R", gid, date, wk, "RB", 2, 15, 0, 1, 70))
        self.logs = pd.DataFrame(rows, columns=["player_id", "name", "game_id", "game_date", "week", "position",
                                                "targets", "carries", "pass_att", "rec", "min"]).assign(
            season=2026, team_abbr="KC").sort_values("game_date", ascending=False)
        self.players = pd.DataFrame({"player_id": [1, 2, 3, 4, 5], "team_abbr": "KC",
                                     "name": ["A A", "B B", "Q Q", "R R", "X X"],
                                     "position": ["WR", "WR", "QB", "RB", "QB"]})
        self.status = status or {}
        self.games = []
        self.opponent = {"KC": "LV"}
        self.game_of_team = {"KC": "GX"}
        self.situation = pd.DataFrame({"spread": [spread]}, index=["KC"])
        self.tonight_players = self.players

    def raw(self, pid):
        return self.logs[self.logs["player_id"] == pid]

    player_logs = raw

    def is_out(self, pid):
        return self.status.get(pid) == "Out"


def test_room_matches_this_weeks_lineup():
    from app.nfl import lineup
    spiky = _LCtx(lambda wk, a_out: 9 if a_out else 4)      # B catches 9 when A is out, 4 with him
    room = {m["name"]: m for m in lineup.room(spiky, "KC")}
    assert room["A A"]["absent"] == {"G4", "G5", "G6"} and room["Q Q"]["absent"] == {"G3"}
    assert room["Q Q"]["role"] == "qb" and "X X" not in room
    logs, info = lineup.model_logs(spiky, 2, spiky.raw(2), market="rec")
    # A is back and his absence moved B's numbers a lot: those games go. The one backup-QB game (week 3)
    # stays: the QB is back and B's numbers didn't move in it
    assert set(logs["game_id"]) == {f"G{w}" for w in (1, 2, 3, 7, 8, 9, 10)}
    assert info["mode"] == "matched" and info["n_match"] == 7
    assert [m["name"] for m in info["room"]] == ["A A"]           # only what changed his numbers is shown
    a = info["room"][0]
    assert a["matters"] and a["avg_with"] == 4 and a["avg_without"] == 9
    assert lineup.describe(info)["other_ids"] == ["G4", "G5", "G6"]
    flat = _LCtx(lambda wk, a_out: 4)                          # B's numbers don't move with A: nothing to say
    logs, info = lineup.model_logs(flat, 2, flat.raw(2), market="rec")
    assert len(logs) == 10 and info == {}
    small = _LCtx(lambda wk, a_out: 5 if a_out else 4)         # 25% isn't crossed (4 -> 5 is 20%): not shown
    assert lineup.model_logs(small, 2, small.raw(2), market="rec")[1] == {}
    assert lineup.model_logs(spiky, 2, spiky.raw(2))[1] == {}    # no bet type: no matching


def test_big_role_back_after_most_games_is_noted_even_if_numbers_are_flat():
    from app.nfl import lineup
    # WR A (a big share of the targets) missed weeks 1-6 and is back: B's numbers came mostly without him
    ctx = _LCtx(lambda wk, a_out: 4, a_out_weeks=(1, 2, 3, 4, 5, 6))
    logs, info = lineup.model_logs(ctx, 2, ctx.raw(2), market="rec")
    assert [m["name"] for m in info["room"]] == ["A A"] and info["mode"] == "matched" and info["n_match"] == 4


def test_big_favorite_signal_for_running_backs():
    from app.nfl import signals
    fav = _LCtx(lambda wk, a_out: 4, spread=7.0)
    res = signals.BIG_FAV_S.score(fav)
    assert set(res) == {4} and res[4].qualifies and "favored by 7" in res[4].reason      # RBs only
    assert not signals.BIG_FAV_S.score(_LCtx(lambda wk, a_out: 4, spread=3.5))[4].qualifies
    assert signals.SITUATION_LIFT["big_fav"] == {"rush_yds": 0.16}
    logs = pd.DataFrame({"spread": [7.5, -2.0, 6.0]})
    mask, label = signals.BIG_FAV_S.similar_games(fav, 4, logs)
    assert list(mask) == [True, False, True] and "favored by 6+" in label


def test_room_unclear_when_qb_out_and_position_mate_out_signal():
    from app.nfl import cautions, lineup, signals
    ctx = _LCtx(lambda wk, a_out: 4, status={3: "Out"})       # starting QB out: only 1 game (week 3) without him
    logs, info = lineup.model_logs(ctx, 2, ctx.raw(2), market="rec")
    assert info["mode"] == "unclear" and len(logs) == 10
    assert lineup.describe(info)["other_ids"] == [f"G{w}" for w in (1, 10, 2, 4, 5, 6, 7, 8, 9)]   # all but week 3
    cs = cautions.for_player(ctx, 2, "td", info)
    assert {c["key"] for c in cs} == {"dog7", "qb_change"}        # 8-point underdog + backup QB
    assert cautions.total(cs) == pytest.approx(-0.41)
    assert cautions.total([{"lift": -0.6}, {"lift": -0.5}]) == cautions.MAX_TOTAL
    assert [c["key"] for c in cautions.for_player(ctx, 4, "rush_yds", {})] == ["dog3_run"]
    # position-mate out signal: WR A ruled out -> WR B qualifies for catches, not rushing
    ctx2 = _LCtx(lambda wk, a_out: 4, status={1: "Out"})
    mates = signals._key_mates_out(ctx2)
    assert [m["name"] for m in mates["KC"]] == ["A A"] and mates["KC"][0]["role"] == "WR"
    res = signals.ScoreResult(player_id=2, team_abbr="KC", opp_abbr="LV", score=0, player_pct=None,
                              defense_pct=None, qualifies=True, reason="")
    res.__dict__["mates"] = mates["KC"]
    ok = signals.MATE_OUT.__dict__["market_ok"]
    assert ok(res, "rec") and ok(res, "rec_yds") and not ok(res, "rush_yds")
    m, label = signals._mate_similar(ctx2, 2, ctx2.raw(2))
    assert set(ctx2.raw(2)[m.values]["game_id"]) == {"G4", "G5", "G6"} and "A A" in label


def test_market_pull_and_one_big_game_guard():
    from app.edge import compute_edge
    logs = _logs([40, 60, 45, 55, 50, 200, 35, 65, 50, 52] * 2, [i % 2 == 1 for i in range(20)])
    with sport.use("nfl"):
        e0 = compute_edge(logs, "rec_yds", 49.5, -110, lambda d: d["opp_abbr"] == "S", "sim")
        e1 = compute_edge(logs, "rec_yds", 49.5, -110, lambda d: d["opp_abbr"] == "S", "sim", market_pull=0.5)
    book = e0["book_chance"]
    assert abs(e1["our_chance"] - book) == pytest.approx(abs(e0["our_chance"] - book) / 2, abs=0.002)
    # the similar games' gap comes from two 200-yard games; without the best one it shrinks
    assert e0["gap_without_best"] < e0["matchup_diff"]


def test_game_marks_qb_position_weather():
    import unittest.mock as um
    from app.nfl import gameflags
    ctx = _LCtx(lambda wk, a_out: 4)
    with um.patch.object(gameflags.store, "query", side_effect=lambda sql, *a: [
            {"game_id": "G7", "home": "KC", "wind": 22.0, "temp": 50.0, "precip": 0.0, "snow": 0.0},
            {"game_id": "G2", "home": "KC", "wind": 5.0, "temp": 60.0, "precip": 0.5, "snow": 0.0}]):
        got = {r["game_id"]: {f["key"] for f in gameflags.for_game(ctx, r)} for r in ctx.raw(2).to_dict("records")}
        labels = [f["label"] for f in gameflags.for_game(ctx, ctx.raw(2)[ctx.raw(2)["game_id"] == "G3"].iloc[0])]
    assert got["G3"] == {"qb"} and labels == ["QB out: Q Q (X X started)"]
    assert got["G4"] == {"pos"} and got["G6"] == {"pos"}
    assert got["G7"] == {"wx"}
    assert got["G1"] == set() and got["G2"] == set()     # light rain isn't extreme


def test_teammate_missing_lately_counts_as_out_and_rr_yds():
    from app.nfl import signals
    # WR A missed the last 2 games and isn't on an injury report yet (this week's not posted): still out
    ctx = _LCtx(lambda wk, a_out: 9 if a_out else 4, a_out_weeks=(9, 10))
    mates = signals._key_mates_out(ctx)
    assert [m["name"] for m in mates["KC"]] == ["A A"]
    assert "missed the last 2 games" in mates["KC"][0]["status"]
    res = signals._mate_score(ctx)[2]
    assert res.qualifies and "missed the last 2 games" in res.reason
    assert signals.ROLE_MARKETS["RB"] == {"rush_yds", "rr_yds"} and "rr_yds" in signals.MATE_OUT.markets


def test_starting_qb_out_signal_only_where_his_numbers_went_up():
    from app.nfl import signals
    # backup X X also starts week 2: B catches 9 in both backup games, 4 otherwise
    ctx = _LCtx(lambda wk, a_out: 9 if wk in (2, 3) else 4, status={3: "Out"}, a_out_weeks=())
    L = ctx.logs
    L.loc[(L["player_id"] == 3) & (L["week"] == 2), "pass_att"] = 2
    ctx.logs = pd.concat([L, pd.DataFrame([(5, "X X", "G2", "2026-10-02", 2, "QB", 0, 0, 33, 0, 95, 2026, "KC")],
                                          columns=L.columns)]).sort_values("game_date", ascending=False)
    res = signals._qb_score(ctx)
    ok = signals.QB_OUT.__dict__["market_ok"]
    assert res[2].qualifies and ok(res[2], "rec") and res[2].__dict__["up"]["rec"] == (9.0, 4.0)
    assert not res[4].qualifies and not ok(res[4], "rec")          # RB R's catches didn't move
    mask, label = signals.QB_OUT.similar_games(ctx, 2, ctx.raw(2))
    assert set(ctx.raw(2)[mask.values]["game_id"]) == {"G2", "G3"} and "Q Q" in label
    one = _LCtx(lambda wk, a_out: 9 if wk == 3 else 4, status={3: "Out"})   # one game without him: noise
    assert not signals._qb_score(one)[2].qualifies
