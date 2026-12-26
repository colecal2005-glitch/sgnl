"""NHL per-game history from the league's public stats service (api.nhle.com/stats/rest, no key).

One row per player per game (skaters: summary, time on ice, real-time; goalies: summary) and one row
per team per game (summary, real-time, penalties). Pages are 100 rows; each (season, report, month) is
saved to data/raw/nhl/ as it finishes, so a stopped download picks up where it left off.

    python -m app.nhl.download [--seasons 20232024 20242025 20252026 20262027]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import time
from pathlib import Path

import httpx
import pandas as pd

from app.config import DATA_DIR

log = logging.getLogger("nhl")
BASE = "https://api.nhle.com/stats/rest/en"
RAW = DATA_DIR / "raw" / "nhl"
PAGE = 100
REPORTS = {   # (who, report) -> sort keys that make the paging stable
    ("skater", "summary"): ("playerId", "gameId"),
    ("skater", "timeonice"): ("playerId", "gameId"),
    ("skater", "realtime"): ("playerId", "gameId"),
    ("goalie", "summary"): ("playerId", "gameId"),
    ("team", "summary"): ("teamId", "gameId"),
    ("team", "realtime"): ("teamId", "gameId"),
    ("team", "penalties"): ("teamId", "gameId"),
}
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def season_months(season: str, until: dt.date | None = None) -> list[tuple[str, str]]:
    """[(first day, last day)] for each month of a regular season (October through April)."""
    y = int(season[:4])
    out = []
    for yy, mm in [(y, 10), (y, 11), (y, 12), (y + 1, 1), (y + 1, 2), (y + 1, 3), (y + 1, 4)]:
        a = dt.date(yy, mm, 1)
        b = (dt.date(yy + (mm == 12), mm % 12 + 1, 1) - dt.timedelta(days=1))
        if until and a > until:
            break
        out.append((a.isoformat(), min(b, until).isoformat() if until else b.isoformat()))
    return out


def _get(c: httpx.Client, url: str, params: dict) -> dict:
    last = None
    for attempt in range(5):
        try:
            r = c.get(url, params=params)
            r.raise_for_status()
            return r.json()
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise last  # type: ignore[misc]


def fetch(c: httpx.Client, who: str, report: str, d1: str, d2: str) -> list[dict]:
    keys = REPORTS[(who, report)]
    sort = json.dumps([{"property": k, "direction": "ASC"} for k in keys], separators=(",", ":"))
    rows, start = [], 0
    while True:
        j = _get(c, f"{BASE}/{who}/{report}", {
            "isAggregate": "false", "isGame": "true", "start": start, "limit": PAGE, "sort": sort,
            "factCayenneExp": "gamesPlayed>=1",
            "cayenneExp": f'gameDate<="{d2} 23:59:59" and gameDate>="{d1}" and gameTypeId=2'})
        data = j.get("data") or []
        rows += data
        start += PAGE
        if not data or start >= (j.get("total") or 0):
            return rows


def path_for(season: str, who: str, report: str, month: str) -> Path:
    return RAW / season / f"{who}_{report}_{month}.parquet"


def download(seasons: list[str], refresh_current: bool = False) -> dict:
    """Fetch every missing (season, report, month). The current month is always fetched again."""
    today = dt.date.today()
    n_new = 0
    with httpx.Client(timeout=60, headers=UA) as c:
        for season in seasons:
            for d1, d2 in season_months(season, until=today):
                month = d1[:7]
                current = d2 >= (today - dt.timedelta(days=2)).isoformat()     # this month: still filling in
                for who, report in REPORTS:
                    p = path_for(season, who, report, month)
                    if p.exists() and not (current and refresh_current):
                        continue
                    rows = fetch(c, who, report, d1, d2)
                    p.parent.mkdir(parents=True, exist_ok=True)
                    pd.DataFrame(rows).to_parquet(p, index=False)
                    n_new += 1
                    log.info("nhl %s %s %s %s: %d rows", season, who, report, month, len(rows))
                    print(f"{season} {who}/{report} {month}: {len(rows)} rows", flush=True)
    return {"files": n_new}


def load(who: str, report: str, seasons: list[str] | None = None) -> pd.DataFrame:
    files = sorted((RAW).glob(f"*/{who}_{report}_*.parquet"))
    if seasons:
        files = [f for f in files if f.parent.name in seasons]
    frames = [pd.read_parquet(f).assign(season=int(f.parent.name[:4])) for f in files]
    frames = [f for f in frames if len(f)]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def current_season(today: dt.date | None = None) -> str:
    t = today or dt.date.today()
    y = t.year if t.month >= 8 else t.year - 1
    return f"{y}{y + 1}"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    cur = current_season()
    y = int(cur[:4])
    ap.add_argument("--seasons", nargs="*", default=[f"{y - k}{y - k + 1}" for k in (3, 2, 1, 0)])
    ap.add_argument("--refresh-current", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    print(download(a.seasons, a.refresh_current))
