"""Probe DraftKings NBA player-prop lines.

Two routes:
  1. Direct DK JSON endpoints (the brief's plan). As of 2026-12-17 these return
     403 "Access Denied" (Akamai bot protection) to any scripted client. We do NOT
     try to evade that; this route just records the status.
  2. The Odds API (free tier, needs a free key in env var ODDS_API_KEY), filtered
     to bookmaker=draftkings. Prices are DK's own lines, relayed.

Run:  .venv\\Scripts\\python scripts\\probe_dk.py
"""
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.config import BROWSER_UA, DK_REGION  # noqa: E402

RAW = Path(__file__).resolve().parent.parent / "data" / "raw" / "dk"
RAW.mkdir(parents=True, exist_ok=True)

ODDS_BASE = "https://api.the-odds-api.com/v4/sports/basketball_nba"
MARKETS = {
    "player_points": "pts",
    "player_rebounds": "reb",
    "player_assists": "ast",
    "player_threes": "3pm",
    "player_points_rebounds_assists": "pra",
}


def probe_direct() -> dict:
    url = f"https://sportsbook-nash.draftkings.com/api/sportscontent/{DK_REGION}/v1/leagues/42648"
    try:
        r = httpx.get(url, headers={"User-Agent": BROWSER_UA, "Accept": "application/json"}, timeout=30)
        ok = r.status_code == 200
        return {"source": "dk-direct", "ok": ok, "status": r.status_code,
                "why": "" if ok else f"HTTP {r.status_code} ({r.text[:40].strip()!r}) - blocked by bot protection"}
    except Exception as e:  # noqa: BLE001
        return {"source": "dk-direct", "ok": False, "why": repr(e)}


def probe_odds_api() -> dict:
    key = os.environ.get("ODDS_API_KEY")
    if not key:
        return {"source": "odds-api", "ok": False, "why": "ODDS_API_KEY not set"}
    with httpx.Client(timeout=30) as c:
        ev = c.get(f"{ODDS_BASE}/events", params={"apiKey": key})
        ev.raise_for_status()
        events = ev.json()
        print(f"events: {len(events)}  credits remaining: {ev.headers.get('x-requests-remaining')}")
        if not events:
            return {"source": "odds-api", "ok": True, "why": "no events listed"}
        e = events[0]
        r = c.get(f"{ODDS_BASE}/events/{e['id']}/odds", params={
            "apiKey": key, "bookmakers": "draftkings", "oddsFormat": "american",
            "markets": ",".join(MARKETS)})
        r.raise_for_status()
        (RAW / "odds_api_event.json").write_text(r.text)
        print(f"credits used: {r.headers.get('x-requests-last')}  remaining: {r.headers.get('x-requests-remaining')}")
        props = normalize_event(r.json())
        for p in props[:15]:
            print(p)
        return {"source": "odds-api", "ok": bool(props), "why": f"{len(props)} props for {e['away_team']} @ {e['home_team']}"}


def normalize_event(ev: dict) -> list[dict]:
    """Pair Over/Under outcomes into the brief's normalized prop schema."""
    now = datetime.now(timezone.utc).isoformat()
    out: dict[tuple, dict] = {}
    for bk in ev.get("bookmakers", []):
        for m in bk.get("markets", []):
            mk = MARKETS.get(m["key"])
            if not mk:
                continue
            for o in m["outcomes"]:
                k = (o.get("description"), mk, o.get("point"))
                row = out.setdefault(k, {"player_name": o.get("description"), "game_id": ev["id"],
                                         "home": ev["home_team"], "away": ev["away_team"],
                                         "market": mk, "line": o.get("point"),
                                         "over_odds": None, "under_odds": None, "fetched_at": now})
                row["over_odds" if o["name"] == "Over" else "under_odds"] = o["price"]
    return list(out.values())


if __name__ == "__main__":
    results = [probe_direct(), probe_odds_api()]
    print("\nSUMMARY")
    for r in results:
        print(f"  {r['source']:<10} {'ok' if r['ok'] else 'FAILED'}  {r.get('why', '')}")
    json.dump(results, open(RAW / "probe_summary.json", "w"), indent=2)
