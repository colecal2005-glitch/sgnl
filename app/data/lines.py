"""Where tonight's prop lines come from.

LINES_SOURCE (env var or .env): "auto" (default), "draftkings" or "kalshi".
auto: DraftKings via The Odds API when the account has enough credits for the slate (checked with a free
call), otherwise Kalshi's free public markets. If the DraftKings pull fails, Kalshi fills in.
"""
from __future__ import annotations

import httpx

from app import store
from app.data import draftkings, kalshi

CREDITS_PER_GAME = 16          # NBA: 9 markets + 7 alt ladders, one bookmaker (NFL: draftkings.credits_per_game())


def source_setting() -> str:
    from app import settings
    return (settings.get("LINES_SOURCE") or "auto").lower()


def odds_credits_left() -> int | None:
    """Credits left on The Odds API account. /v4/sports costs 0 credits. None if unknown."""
    key = draftkings.api_key()
    if not key:
        return 0
    try:
        r = httpx.get("https://api.the-odds-api.com/v4/sports", params={"apiKey": key}, timeout=15)
        if r.status_code in (401, 429):
            return 0
        return int(r.headers.get("x-requests-remaining"))
    except (httpx.HTTPError, TypeError, ValueError):
        return None


def refresh_lines(force: bool = False, date_et: str | None = None) -> dict:
    from app import sport
    from app.data import nba
    if not date_et:
        if sport.is_nfl():
            from app.nfl.data import slate_key
            date_et = slate_key()
        else:
            date_et = nba.today_et().isoformat()
    mode = source_setting()
    if mode == "kalshi":
        return kalshi.refresh_props(date_et)
    if mode == "draftkings":
        return draftkings.refresh_props(force=force, date_et=date_et)
    n_games = store.query("SELECT COUNT(*) AS n FROM games WHERE game_date=?", (date_et,))[0]["n"]
    left = odds_credits_left()
    need = max(1, n_games) * (draftkings.credits_per_game() if sport.is_nfl() or sport.is_nhl() else CREDITS_PER_GAME)
    if left is not None and left < need:
        r = kalshi.refresh_props(date_et)
        if draftkings.api_key():   # no key at all: Kalshi is simply the source, nothing to explain
            r["message"] += f" (DraftKings skipped: {left} Odds API credits left, slate needs ~{need})"
        return r
    r = draftkings.refresh_props(force=force, date_et=date_et)
    if not r.get("ok"):
        k = kalshi.refresh_props(date_et)
        k["message"] += f" (DraftKings failed: {r.get('message')})"
        return k
    return r
