"""DraftKings player-prop lines, relayed by The Odds API (bookmakers=draftkings).

DK's own JSON endpoints return 403 (bot protection) to scripts, so we use The Odds API's
free tier. All source-specific parsing lives in this file.

Normalized prop schema (props table):
    prop_id, event_id, game_id, player_name_raw, player_id, team_abbr, opp_abbr,
    market (pts/reb/ast/3pm/pra), line, over_odds, under_odds (American), fetched_at

Credits: The Odds API charges (#markets x #regions) per event-odds call; one bookmaker
counts as one region, so each game costs len(MARKETS) = 5 credits. Refresh is therefore
on-demand (manual button / first build of the day), throttled to DK_REFRESH_MINUTES.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
from nba_api.stats.static import teams as nba_teams

from app import sport, store
from app.config import ALT_ODDS_MAX, ALT_ODDS_MIN, DK_REFRESH_MINUTES, INCLUDE_ALT_LINES

BASE = "https://api.the-odds-api.com/v4/sports/basketball_nba"
MARKETS = {
    "player_points": "pts",
    "player_rebounds": "reb",
    "player_assists": "ast",
    "player_threes": "3pm",
    "player_points_rebounds_assists": "pra",
    "player_steals": "stl",
    "player_blocks": "blk",
    "player_double_double": "dd2",
    "player_triple_double": "td3",
}
# Alternate-line ladders: Over-only, many lines per player. Same normalized market, is_alt=1.
ALT_MARKETS = {f"{k}_alternate": v for k, v in MARKETS.items() if v not in ("dd2", "td3")}  # Yes/No: no ladder
ET = ZoneInfo("America/New_York")

# Odds API team names that differ from nba_api's full_name.
TEAM_ALIASES = {"Los Angeles Clippers": "LAC", "LA Clippers": "LAC"}

# ---- NFL (americanfootball_nfl). Anytime TD is a Yes/No market with no line: stored as Over 0.5.
NFL_BASE = "https://api.the-odds-api.com/v4/sports/americanfootball_nfl"
NFL_MARKETS = {
    "player_pass_yds": "pass_yds", "player_pass_tds": "pass_td", "player_rush_yds": "rush_yds",
    "player_reception_yds": "rec_yds", "player_receptions": "rec", "player_rush_reception_yds": "rr_yds",
    "player_anytime_td": "td",
}
NFL_ALT_MARKETS = {f"{k}_alternate": v for k, v in NFL_MARKETS.items() if k != "player_anytime_td"}
NFL_TEAMS = {  # Odds API full names -> nflverse abbreviations
    "Arizona Cardinals": "ARI", "Atlanta Falcons": "ATL", "Baltimore Ravens": "BAL", "Buffalo Bills": "BUF",
    "Carolina Panthers": "CAR", "Chicago Bears": "CHI", "Cincinnati Bengals": "CIN", "Cleveland Browns": "CLE",
    "Dallas Cowboys": "DAL", "Denver Broncos": "DEN", "Detroit Lions": "DET", "Green Bay Packers": "GB",
    "Houston Texans": "HOU", "Indianapolis Colts": "IND", "Jacksonville Jaguars": "JAX", "Kansas City Chiefs": "KC",
    "Las Vegas Raiders": "LV", "Los Angeles Chargers": "LAC", "Los Angeles Rams": "LA", "Miami Dolphins": "MIA",
    "Minnesota Vikings": "MIN", "New England Patriots": "NE", "New Orleans Saints": "NO", "New York Giants": "NYG",
    "New York Jets": "NYJ", "Philadelphia Eagles": "PHI", "Pittsburgh Steelers": "PIT", "San Francisco 49ers": "SF",
    "Seattle Seahawks": "SEA", "Tampa Bay Buccaneers": "TB", "Tennessee Titans": "TEN", "Washington Commanders": "WAS",
}


# ---- NHL (icehockey_nhl). Shots, blocked shots and PP points exist only here (Kalshi has goals,
# assists, points and saves). Goals is a ladder from 0.5 (= anytime goal).
NHL_BASE = "https://api.the-odds-api.com/v4/sports/icehockey_nhl"
NHL_MARKETS = {
    "player_goals": "goals", "player_assists": "ast", "player_points": "pts", "player_shots_on_goal": "sog",
    "player_blocked_shots": "blk", "player_power_play_points": "ppp", "player_total_saves": "saves",
}
NHL_ALT_MARKETS = {f"{k}_alternate": v for k, v in NHL_MARKETS.items()}
NHL_TEAMS = {  # Odds API full names -> NHL abbreviations
    "Anaheim Ducks": "ANA", "Boston Bruins": "BOS", "Buffalo Sabres": "BUF", "Calgary Flames": "CGY",
    "Carolina Hurricanes": "CAR", "Chicago Blackhawks": "CHI", "Colorado Avalanche": "COL",
    "Columbus Blue Jackets": "CBJ", "Dallas Stars": "DAL", "Detroit Red Wings": "DET", "Edmonton Oilers": "EDM",
    "Florida Panthers": "FLA", "Los Angeles Kings": "LAK", "Minnesota Wild": "MIN", "Montreal Canadiens": "MTL",
    "Montréal Canadiens": "MTL", "Nashville Predators": "NSH", "New Jersey Devils": "NJD",
    "New York Islanders": "NYI", "New York Rangers": "NYR", "Ottawa Senators": "OTT", "Philadelphia Flyers": "PHI",
    "Pittsburgh Penguins": "PIT", "San Jose Sharks": "SJS", "Seattle Kraken": "SEA", "St Louis Blues": "STL",
    "St. Louis Blues": "STL", "Tampa Bay Lightning": "TBL", "Toronto Maple Leafs": "TOR", "Utah Hockey Club": "UTA",
    "Utah Mammoth": "UTA", "Vancouver Canucks": "VAN", "Vegas Golden Knights": "VGK", "Washington Capitals": "WSH",
    "Winnipeg Jets": "WPG",
}


def _base() -> str:
    return NFL_BASE if sport.is_nfl() else NHL_BASE if sport.is_nhl() else BASE


def _markets() -> dict[str, str]:
    return NFL_MARKETS if sport.is_nfl() else NHL_MARKETS if sport.is_nhl() else MARKETS


def _alt_markets() -> dict[str, str]:
    return NFL_ALT_MARKETS if sport.is_nfl() else NHL_ALT_MARKETS if sport.is_nhl() else ALT_MARKETS


def credits_per_game() -> int:
    """One bookmaker = one region: each market on an event-odds call costs 1 credit."""
    return len(_markets()) + (len(_alt_markets()) if INCLUDE_ALT_LINES else 0)


class OddsError(RuntimeError):
    pass


def api_key() -> str | None:
    """ODDS_API_KEY from the environment, else from a gitignored .env in the project root."""
    from app import settings
    return settings.get("ODDS_API_KEY")


def team_abbr(full_name: str) -> str | None:
    if sport.is_nfl():
        return NFL_TEAMS.get(full_name)
    if sport.is_nhl():
        return NHL_TEAMS.get(full_name)
    if full_name in TEAM_ALIASES:
        return TEAM_ALIASES[full_name]
    for t in nba_teams.get_teams():
        if t["full_name"].lower() == full_name.lower():
            return t["abbreviation"]
    return None


def et_date(iso_utc: str) -> str:
    return datetime.fromisoformat(iso_utc.replace("Z", "+00:00")).astimezone(ET).date().isoformat()


def normalize_event(ev: dict, fetched_at: str) -> list[dict]:
    """Pair Over/Under outcomes per (player, market, line). Pure function: no DB, no names.

    Alt-ladder rows get is_alt=1; an alt line equal to a main line is dropped (main wins: it has
    the Under too), and alt overs outside ALT_ODDS_MIN..ALT_ODDS_MAX are dropped as unusable.
    """
    out: dict[tuple, dict] = {}
    markets, alts = _markets(), _alt_markets()
    for bk in ev.get("bookmakers", []):
        if bk.get("key") != "draftkings":
            continue
        for m in bk.get("markets", []):
            key = m.get("key")
            is_alt = key in alts
            mk = alts.get(key) if is_alt else markets.get(key)
            if not mk:
                continue
            for o in m.get("outcomes", []):
                name, point = o.get("description"), o.get("point")
                side = {"Yes": "Over", "No": "Under"}.get(o.get("name"), o.get("name"))
                if mk in ("td", "dd2", "td3") and point is None:
                    point = 0.5                      # Yes/No (anytime TD, double/triple-double): Yes = Over 0.5
                if not name or point is None or side not in ("Over", "Under"):
                    continue
                row = out.setdefault((name, mk, float(point), is_alt), {
                    "event_id": ev["id"], "player_name_raw": name, "market": mk,
                    "line": float(point), "over_odds": None, "under_odds": None, "is_alt": int(is_alt),
                    "home_abbr": team_abbr(ev["home_team"]), "away_abbr": team_abbr(ev["away_team"]),
                    "fetched_at": fetched_at,
                })
                row["over_odds" if side == "Over" else "under_odds"] = int(o["price"])
    rows = [r for r in out.values() if r["over_odds"] is not None]  # v1 is overs only
    main = {(r["player_name_raw"], r["market"], r["line"]) for r in rows if not r["is_alt"]}
    return [r for r in rows if not r["is_alt"] or (
        (r["player_name_raw"], r["market"], r["line"]) not in main
        and ALT_ODDS_MIN <= r["over_odds"] <= ALT_ODDS_MAX)]


def attach_players(props: list[dict], games: list[dict], index_for_team) -> tuple[list[dict], list[dict]]:
    """Resolve game_id, player_id, team/opponent. Returns (matched, unmatched).

    index_for_team(abbr) -> {norm_name: player_id} for that team's players.
    """
    from app.names import match_player

    by_teams = {(g["home_abbr"], g["away_abbr"]): g["game_id"] for g in games}
    matched, unmatched = [], []
    for p in props:
        home, away = p.pop("home_abbr"), p.pop("away_abbr")
        p["game_id"] = by_teams.get((home, away))
        pid, team = None, None
        for side in (home, away):
            pid = match_player(p["player_name_raw"], index_for_team(side))
            if pid:
                team = side
                break
        p["player_id"] = pid
        p["team_abbr"] = team
        p["opp_abbr"] = (away if team == home else home) if team else None
        p["prop_id"] = (f"{p['game_id'] or p['event_id']}:{pid or p['player_name_raw']}:{p['market']}:{p['line']}"
                        + (":alt" if p.get("is_alt") else ""))
        (matched if pid and p["game_id"] else unmatched).append(p)
    return matched, unmatched


def fetch_today(key: str, date_et: str, client: httpx.Client | None = None,
                days: set[str] | None = None) -> tuple[list[dict], dict]:
    """Return (raw normalized props for games on date_et (or any of `days`: an NFL week), credit info)."""
    days = days or {date_et}
    own = client is None
    client = client or httpx.Client(timeout=30)
    try:
        r = client.get(f"{_base()}/events", params={"apiKey": key})
        if r.status_code == 401:
            raise OddsError("Odds API rejected the key (401)")
        if r.status_code == 429:
            raise OddsError("Odds API quota or rate limit hit (429)")
        r.raise_for_status()
        events = [e for e in r.json() if et_date(e["commence_time"]) in days]
        fetched_at = store.now_iso()
        props, credits = [], {"remaining": r.headers.get("x-requests-remaining")}
        for e in events:
            rr = client.get(f"{_base()}/events/{e['id']}/odds", params={
                "apiKey": key, "bookmakers": "draftkings", "oddsFormat": "american",
                "markets": ",".join([*_markets(), *(_alt_markets() if INCLUDE_ALT_LINES else [])])})
            if rr.status_code == 429:
                raise OddsError("Odds API quota or rate limit hit (429)")
            rr.raise_for_status()
            credits["remaining"] = rr.headers.get("x-requests-remaining")
            props.extend(normalize_event(rr.json(), fetched_at))
        credits["events"] = len(events)
        return props, credits
    finally:
        if own:
            client.close()


def refresh_props(force: bool = False, date_et: str | None = None) -> dict:
    """Pull DK props for one slate date (default today) into the props table.

    Throttled per date to DK_REFRESH_MINUTES. Only that date's props are replaced, so today's and
    tomorrow's slates can both be cached. Requests for games with no lines posted cost 0 credits.
    """
    date_et = date_et or datetime.now(ET).date().isoformat()
    src = f"odds@{date_et}"
    last = store.last_ok(src)
    if not force and last and datetime.now(timezone.utc) - last < timedelta(minutes=DK_REFRESH_MINUTES):
        return {"ok": True, "message": f"cached (pulled {last.isoformat()})", "skipped": True}
    key = api_key()
    if not key:
        msg = "No ODDS_API_KEY set (env var or .env file)"
        store.mark_refresh("odds", False, msg)
        return {"ok": False, "message": msg}
    from app.names import player_index

    days = None
    if sport.is_nfl():
        days = {r["kick_date"] for r in store.query("SELECT DISTINCT kick_date FROM games WHERE game_date=?", (date_et,))}
    try:
        raw, credits = fetch_today(key, date_et, days=days)
    except (OddsError, httpx.HTTPError) as e:
        store.mark_refresh("odds", False, str(e))
        store.mark_refresh(src, False, str(e))
        return {"ok": False, "message": str(e)}

    games = store.query("SELECT game_id, home_abbr, away_abbr FROM games WHERE game_date=?", (date_et,))
    cache: dict[str, dict] = {}

    def idx(abbr):
        if abbr not in cache:
            cache[abbr] = player_index([abbr]) if abbr else {}
        return cache[abbr]

    matched, unmatched = attach_players(raw, games, idx)
    gids = [g["game_id"] for g in games]
    if gids:
        store.replace_rows("props", matched, f"game_id IN ({','.join('?' * len(gids))})", tuple(gids))
    if unmatched:
        with store.db() as con:
            con.executemany("INSERT INTO unmatched_props VALUES (?,?,?,?)",
                            [(u["player_name_raw"], u["event_id"], u["market"], store.now_iso()) for u in unmatched])
    players_total = {p["player_name_raw"] for p in matched} | {u["player_name_raw"] for u in unmatched}
    players_ok = {p["player_name_raw"] for p in matched}
    posted = len({p["game_id"] for p in matched})
    msg = (f"{date_et[5:]}: {len(matched)} props, {posted} of {credits.get('events')} games have lines; "
           f"players matched {len(players_ok)}/{len(players_total)}; "
           f"credits left {credits.get('remaining')}")
    store.mark_refresh("odds", True, msg)
    store.mark_refresh(src, True, msg)
    return {"ok": True, "message": msg, "unmatched": sorted({u["player_name_raw"] for u in unmatched}),
            "match_rate": (len(players_ok) / len(players_total)) if players_total else None}
