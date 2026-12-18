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

import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
from nba_api.stats.static import teams as nba_teams

from app import store
from app.config import ALT_ODDS_MAX, ALT_ODDS_MIN, DK_REFRESH_MINUTES, INCLUDE_ALT_LINES, ROOT

BASE = "https://api.the-odds-api.com/v4/sports/basketball_nba"
MARKETS = {
    "player_points": "pts",
    "player_rebounds": "reb",
    "player_assists": "ast",
    "player_threes": "3pm",
    "player_points_rebounds_assists": "pra",
}
# Alternate-line ladders: Over-only, many lines per player. Same normalized market, is_alt=1.
ALT_MARKETS = {f"{k}_alternate": v for k, v in MARKETS.items()}
ET = ZoneInfo("America/New_York")

# Odds API team names that differ from nba_api's full_name.
TEAM_ALIASES = {"Los Angeles Clippers": "LAC", "LA Clippers": "LAC"}


class OddsError(RuntimeError):
    pass


def api_key() -> str | None:
    """ODDS_API_KEY from the environment, else from a gitignored .env in the project root."""
    if os.environ.get("ODDS_API_KEY"):
        return os.environ["ODDS_API_KEY"].strip()
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == "ODDS_API_KEY" and v.strip():
                return v.strip().strip('"').strip("'")
    return None


def team_abbr(full_name: str) -> str | None:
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
    for bk in ev.get("bookmakers", []):
        if bk.get("key") != "draftkings":
            continue
        for m in bk.get("markets", []):
            key = m.get("key")
            is_alt = key in ALT_MARKETS
            mk = ALT_MARKETS.get(key) if is_alt else MARKETS.get(key)
            if not mk:
                continue
            for o in m.get("outcomes", []):
                name, point = o.get("description"), o.get("point")
                if not name or point is None or o.get("name") not in ("Over", "Under"):
                    continue
                row = out.setdefault((name, mk, float(point), is_alt), {
                    "event_id": ev["id"], "player_name_raw": name, "market": mk,
                    "line": float(point), "over_odds": None, "under_odds": None, "is_alt": int(is_alt),
                    "home_abbr": team_abbr(ev["home_team"]), "away_abbr": team_abbr(ev["away_team"]),
                    "fetched_at": fetched_at,
                })
                row["over_odds" if o["name"] == "Over" else "under_odds"] = int(o["price"])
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


def fetch_today(key: str, date_et: str, client: httpx.Client | None = None) -> tuple[list[dict], dict]:
    """Return (raw normalized props for games on date_et, credit info)."""
    own = client is None
    client = client or httpx.Client(timeout=30)
    try:
        r = client.get(f"{BASE}/events", params={"apiKey": key})
        if r.status_code == 401:
            raise OddsError("Odds API rejected the key (401)")
        if r.status_code == 429:
            raise OddsError("Odds API quota or rate limit hit (429)")
        r.raise_for_status()
        events = [e for e in r.json() if et_date(e["commence_time"]) == date_et]
        fetched_at = store.now_iso()
        props, credits = [], {"remaining": r.headers.get("x-requests-remaining")}
        for e in events:
            rr = client.get(f"{BASE}/events/{e['id']}/odds", params={
                "apiKey": key, "bookmakers": "draftkings", "oddsFormat": "american",
                "markets": ",".join([*MARKETS, *(ALT_MARKETS if INCLUDE_ALT_LINES else [])])})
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

    try:
        raw, credits = fetch_today(key, date_et)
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
