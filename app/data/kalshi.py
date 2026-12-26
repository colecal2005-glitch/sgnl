"""Kalshi player-prop markets as a free line source (public market data: no account, no key, no credits).

Kalshi lists ladders like "DeMar DeRozan: 15+ points". "N+" is the same bet as Over N-0.5, so each rung
becomes one prop row in the same `props` table the DraftKings source fills, and everything downstream
(edges, the sheet, the track record) works unchanged.

Prices: the YES ask is what an Over costs (e.g. 0.59 = 59c), turned into American odds; the NO ask is the
Under. Ask(YES) + Ask(NO) is a bit over 1.00, which the app treats like a book's vig. Per player and stat the
rung priced closest to 50% is the "main" line (is_alt=0, with an Under); the other rungs are alt lines.
Markets with no two-sided quote, or a spread wider than MAX_SPREAD, are skipped as too thin to trust.
"""
from __future__ import annotations

import re
from datetime import date

import httpx

from app import store
from app.config import ALT_ODDS_MAX, ALT_ODDS_MIN

BASE = "https://api.elections.kalshi.com/trade-api/v2"
SERIES = {"KXNBAPTS": "pts", "KXNBAREB": "reb", "KXNBAAST": "ast", "KXNBA3PT": "3pm", "KXNBAPRA": "pra",
          "KXNBASTL": "stl", "KXNBABLK": "blk", "KXNBA2D": "dd2", "KXNBA3D": "td3"}
NFL_SERIES = {"KXNFLPASSYDS": "pass_yds", "KXNFLPASSTDS": "pass_td", "KXNFLRSHYDS": "rush_yds",
              "KXNFLRECYDS": "rec_yds", "KXNFLREC": "rec", "KXNFLRRYDS": "rr_yds",
              "KXNFLTD": "td"}          # "1+ touchdowns" = anytime TD (Over 0.5)
# NHL: "N+ goals / assists / points / saves" ladders (shots, blocks and PP points are DraftKings-only)
NHL_SERIES = {"KXNHLGOAL": "goals", "KXNHLAST": "ast", "KXNHLPTS": "pts", "KXNHLSAVE": "saves"}
MAX_SPREAD = 0.15
# Kalshi team codes that differ from the NBA's.
TEAM_ALIASES = {"GS": "GSW", "NY": "NYK", "SA": "SAS", "NO": "NOP", "PHO": "PHX", "UTAH": "UTA", "WSH": "WAS", "BRK": "BKN"}
# ...and from nflverse's NFL codes.
NFL_TEAM_ALIASES = {"JAC": "JAX", "LAR": "LA", "WSH": "WAS", "LVR": "LV", "KAN": "KC", "GNB": "GB", "NWE": "NE",
                    "NOR": "NO", "SFO": "SF", "TAM": "TB"}
# ...and from the NHL's (LA = LAK, NJ = NJD, SJ = SJS, TB = TBL).
NHL_TEAM_ALIASES = {"LA": "LAK", "NJ": "NJD", "SJ": "SJS", "TB": "TBL", "WAS": "WSH", "MON": "MTL", "UTAH": "UTA",
                    "LV": "VGK", "VEG": "VGK", "CLB": "CBJ", "NAS": "NSH", "CAL": "CGY"}
EVENT_RE = re.compile(r"-(\d{2}[A-Z]{3}\d{2})([A-Z]+)$")


def _series() -> dict[str, str]:
    from app import sport
    return NFL_SERIES if sport.is_nfl() else NHL_SERIES if sport.is_nhl() else SERIES


def _aliases() -> dict[str, str]:
    from app import sport
    return NFL_TEAM_ALIASES if sport.is_nfl() else NHL_TEAM_ALIASES if sport.is_nhl() else TEAM_ALIASES
MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]


def date_code(date_et: str) -> str:
    d = date.fromisoformat(date_et)
    return f"{d.year % 100:02d}{MONTHS[d.month - 1]}{d.day:02d}"


def american(p: float) -> int:
    p = min(max(p, 0.01), 0.99)
    return round(-100 * p / (1 - p)) if p >= 0.5 else round(100 * (1 - p) / p)


def _f(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _teams(code: str, abbrs: set[str]) -> tuple[str, str] | None:
    """'CHIDAL' -> ('CHI', 'DAL') using tonight's abbreviations (and Kalshi's spellings)."""
    al = _aliases()
    for i in range(2, min(5, len(code) - 1)):
        a, b = code[:i], code[i:]
        a, b = al.get(a, a), al.get(b, b)
        if a in abbrs and b in abbrs:
            return a, b
    return None


def slate_codes(date_et: str, games: list[dict] | None = None) -> set[str]:
    """Kalshi date codes for a slate: the one date (NBA), or every kickoff date of the week (NFL)."""
    days = {g.get("kick_date") for g in (games or []) if g.get("kick_date")}
    return {date_code(d) for d in days} if days else {date_code(date_et)}


def _get(client: httpx.Client, url: str, params: dict, tries: int = 4) -> dict:
    """GET with retries: a slow connection or Kalshi's rate limit (429) shouldn't lose the whole slate."""
    import time
    for i in range(tries):
        try:
            r = client.get(url, params=params)
            if r.status_code == 429 or r.status_code >= 500:
                raise httpx.HTTPStatusError(f"Kalshi answered {r.status_code}", request=r.request, response=r)
            r.raise_for_status()
            return r.json()
        except (httpx.TransportError, httpx.HTTPStatusError) as e:
            code = getattr(getattr(e, "response", None), "status_code", None)
            if i == tries - 1 or (code is not None and code < 500 and code != 429):
                raise
            time.sleep(1.5 * 2 ** i)
    return {}


def fetch_markets(date_et: str, client: httpx.Client, codes: set[str] | None = None) -> list[tuple[str, dict]]:
    """[(market, kalshi market)] for tonight's open player props."""
    codes, out = codes or {date_code(date_et)}, []
    for series, mk in _series().items():
        cursor = None
        while True:
            params = {"series_ticker": series, "status": "open", "limit": 1000}
            if cursor:
                params["cursor"] = cursor
            j = _get(client, f"{BASE}/markets", params)
            out += [(mk, m) for m in j.get("markets", [])
                    if any(f"-{c}" in (m.get("event_ticker") or "") for c in codes)]
            cursor = j.get("cursor")
            if not cursor or not j.get("markets"):
                break
    return out


def normalize(markets: list[tuple[str, dict]], date_et: str, games: list[dict], fetched_at: str,
              codes: set[str] | None = None) -> list[dict]:
    """Kalshi markets -> props rows (before player matching). Pure function."""
    codes = codes or {date_code(date_et)}
    abbrs = {g["home_abbr"] for g in games} | {g["away_abbr"] for g in games}
    rungs: dict[tuple, list[dict]] = {}
    for mk, m in markets:
        name, _, rest = (m.get("title") or "").partition(":")
        n = re.search(r"(\d+)\+", m.get("yes_sub_title") or rest)
        if not n and mk in ("dd2", "td3"):        # "Nikola Jokic: Double Double" = Yes/No, stored as Over 0.5
            n = re.match(r"(1)", "1")
        ev = EVENT_RE.search(m.get("event_ticker") or "")
        teams = _teams(ev[2], abbrs) if ev and ev[1] in codes else None
        if not name.strip() or not n or not teams:
            continue
        ya, yb, na = _f(m.get("yes_ask_dollars")), _f(m.get("yes_bid_dollars")), _f(m.get("no_ask_dollars"))
        if not ya or not yb or ya >= 1 or ya - yb > MAX_SPREAD:
            continue                      # no two-sided market, or too thin
        g = next((g for g in games if {g["home_abbr"], g["away_abbr"]} == set(teams)), None)
        if g is None:
            continue
        rungs.setdefault((name.strip(), mk), []).append({
            "event_id": m.get("event_ticker"), "player_name_raw": name.strip(), "market": mk,
            "line": int(n[1]) - 0.5, "over_odds": american(ya),
            "under_odds": american(na) if na and na < 1 else None, "mid": (ya + yb) / 2,
            "home_abbr": g["home_abbr"], "away_abbr": g["away_abbr"], "fetched_at": fetched_at})
    rows = []
    for rs in rungs.values():
        main = min(rs, key=lambda r: abs(r["mid"] - 0.5))
        for r in rs:
            r["is_alt"] = int(r is not main)
            if r["is_alt"]:
                if not ALT_ODDS_MIN <= r["over_odds"] <= ALT_ODDS_MAX:
                    continue
            r.pop("mid")
            rows.append(r)
    return rows


def refresh_props(date_et: str) -> dict:
    """Pull Kalshi's player props for one slate date into the props table (replaces that date's lines)."""
    from app.data.draftkings import attach_players
    from app.names import player_index

    from app import sport
    cols = "game_id, home_abbr, away_abbr" + (", kick_date" if sport.is_nfl() else "")
    games = store.query(f"SELECT {cols} FROM games WHERE game_date=?", (date_et,))
    if not games:
        return {"ok": False, "message": f"Kalshi: no games loaded for {date_et}"}
    codes = slate_codes(date_et, games)
    try:
        with httpx.Client(timeout=httpx.Timeout(45, connect=15)) as client:
            raw = normalize(fetch_markets(date_et, client, codes), date_et, games, store.now_iso(), codes)
    except httpx.HTTPError as e:
        msg = f"Kalshi: {e}"
        store.mark_refresh("odds", False, msg)
        store.mark_refresh(f"odds@{date_et}", False, msg)
        return {"ok": False, "message": msg}
    cache: dict[str, dict] = {}

    def idx(abbr):
        if abbr not in cache:
            cache[abbr] = player_index([abbr]) if abbr else {}
        return cache[abbr]

    matched, unmatched = attach_players(raw, games, idx)
    gids = [g["game_id"] for g in games]
    store.replace_rows("props", matched, f"game_id IN ({','.join('?' * len(gids))})", tuple(gids))
    players_ok = {p["player_name_raw"] for p in matched}
    players_all = players_ok | {u["player_name_raw"] for u in unmatched}
    msg = (f"Kalshi {date_et[5:]}: {len(matched)} props, {len({p['game_id'] for p in matched})} of {len(games)} games; "
           f"players matched {len(players_ok)}/{len(players_all)}")
    store.mark_refresh("odds", True, msg)
    store.mark_refresh(f"odds@{date_et}", True, msg)
    return {"ok": True, "message": msg, "source": "kalshi", "unmatched": sorted(players_all - players_ok)}
