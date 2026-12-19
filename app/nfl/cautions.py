"""Cautions: what this week's game will force on him, measured on 2023-2025 (scripts/nfl_cautions.py).

The signals say why an over might hit. Cautions only push our chance DOWN, by the full amount measured
(a signal's boost gets half its measured effect; a caution gets all of it, on purpose):

  game script   his team is a big underdog: trailing teams abandon the run, their passing game gets
                little done before garbage time, and they score less
  weather       wind 15+ mph or 25F or colder, or rain / snow at kickoff, in an open-air stadium
  QB change     the team's usual starting QB is out this week

Only bet types where the effect pointed the same way in every season (or z <= -1.9) are listed.
Values are log-odds: 4 x the measured drop in hit rate (in points / 100) against his own record.

Weather comes from Open-Meteo's free forecast (no key) at the home stadium's coordinates, kickoff hour.
"""
from __future__ import annotations

import pandas as pd

import datetime as dt
import logging
import time

from app import store

log = logging.getLogger("nfl")

CAUTIONS = {
    #             measured drop in hit rate, points (scripts/nfl_cautions.py)  -> log-odds below
    "dog7": {"label": "Big underdog (7+)", "lift": {"pass_yds": -0.41, "rec_yds": -0.25, "rr_yds": -0.56, "td": -0.18},
             "why": "Teams down big stop running, and the passing game does less than usual before garbage time."},
    "dog3_run": {"label": "Underdog (3+): fewer carries", "lift": {"rush_yds": -0.28},
                 "why": "Teams expected to trail run less."},
    "wind_cold": {"label": "Wind or cold", "lift": {"pass_yds": -0.61, "rec_yds": -0.34, "rec": -0.18, "td": -0.17,
                                                    "pass_td": -0.27},
                  "why": "Wind 15+ mph or 25F or colder cuts the passing game."},
    "wet": {"label": "Rain or snow", "lift": {"rec_yds": -0.37, "rec": -0.25, "td": -0.21, "pass_td": -0.4},
            "why": "Wet balls mean fewer catches and fewer touchdowns."},
    "qb_change": {"label": "Backup QB", "lift": {"td": -0.23, "rec_yds": -0.12},
                  "why": "With the usual starter out, the offense scores less."},
}
MAX_TOTAL = -0.8          # cautions stack, but not past this

# Open-air home stadiums (retractable roofs count as closed: they shut in bad weather).
STADIUMS = {
    "BAL": (39.278, -76.623), "BUF": (42.774, -78.787), "CAR": (35.226, -80.853), "CHI": (41.862, -87.617),
    "CIN": (39.095, -84.516), "CLE": (41.506, -81.700), "DEN": (39.744, -105.020), "GB": (44.501, -88.062),
    "JAX": (30.324, -81.637), "KC": (39.049, -94.484), "MIA": (25.958, -80.239), "NE": (42.091, -71.264),
    "NYG": (40.814, -74.074), "NYJ": (40.814, -74.074), "PHI": (39.901, -75.168), "PIT": (40.447, -80.016),
    "SF": (37.403, -121.970), "SEA": (47.595, -122.332), "TB": (27.976, -82.503), "TEN": (36.166, -86.771),
    "WAS": (38.908, -76.864),
}
WIND_MPH, COLD_F, WET_PROB, WET_MM = 15, 25, 50, 0.3
OPEN_METEO = "https://api.open-meteo.com/v1/forecast"
SCHEMA = """CREATE TABLE IF NOT EXISTS nfl_weather (game_id TEXT PRIMARY KEY, home TEXT, wind REAL, temp REAL,
            precip_prob REAL, precip REAL, fetched_at TEXT)"""


# ---------------------------------------------------------------- weather forecasts
def refresh_weather(slate: str | None = None) -> dict:
    """Kickoff-hour forecast for this week's open-air games (Open-Meteo, free). Up to 16 days ahead."""
    import requests
    from app.nfl.data import slate_key
    slate = slate or slate_key()
    with store.db() as con:
        con.execute(SCHEMA)
    games = store.query("SELECT game_id, home_abbr, tip_utc FROM games WHERE game_date=?", (slate,))
    sit = {r["team"]: r for r in store.query(
        "SELECT team, roof, indoor FROM nfl_situation s JOIN games g ON g.game_id=s.game_id WHERE g.game_date=?", (slate,))}
    rows, now = [], dt.datetime.now(dt.timezone.utc)
    for g in games:
        home, tip = g["home_abbr"], g.get("tip_utc")
        s = sit.get(home) or {}
        if home not in STADIUMS or s.get("indoor") == 1 or not tip:
            continue
        t = dt.datetime.fromisoformat(tip.replace("Z", "+00:00"))
        if t < now - dt.timedelta(hours=4) or t > now + dt.timedelta(days=15):
            continue
        lat, lon = STADIUMS[home]
        params = {"latitude": lat, "longitude": lon,
                  "hourly": "wind_speed_10m,temperature_2m,precipitation_probability,precipitation",
                  "wind_speed_unit": "mph", "temperature_unit": "fahrenheit", "timezone": "UTC",
                  "start_date": t.date().isoformat(), "end_date": (t + dt.timedelta(hours=4)).date().isoformat()}
        hr = None
        for attempt in range(3):
            try:
                r = requests.get(OPEN_METEO, timeout=15, params=params)
                r.raise_for_status()
                hr = r.json()["hourly"]
                break
            except Exception as exc:  # noqa: BLE001
                log.warning("weather %s (try %d): %s", g["game_id"], attempt + 1, exc)
                time.sleep(1 + attempt)
        if hr is None:
            continue
        # the 3 game hours from kickoff
        want = {(t + dt.timedelta(hours=i)).strftime("%Y-%m-%dT%H:00") for i in range(3)}
        idx = [i for i, x in enumerate(hr["time"]) if x in want]
        if not idx:
            continue
        pick = lambda k, f: f(hr[k][i] for i in idx if hr[k][i] is not None)  # noqa: E731
        rows.append({"game_id": g["game_id"], "home": home, "wind": pick("wind_speed_10m", max),
                     "temp": pick("temperature_2m", min), "precip_prob": pick("precipitation_probability", max),
                     "precip": pick("precipitation", max), "fetched_at": store.now_iso()})
    if rows:
        store.replace_rows("nfl_weather", rows, f"game_id IN ({','.join('?' * len(rows))})",
                           tuple(r["game_id"] for r in rows))
    msg = f"forecasts for {len(rows)} open-air games"
    store.mark_refresh("weather", True, msg)
    return {"ok": True, "message": msg}


def _weather(ctx) -> dict[str, dict]:
    c = ctx.__dict__.setdefault("_cautions", {})
    if "wx" not in c:
        try:
            c["wx"] = {r["game_id"]: r for r in store.query("SELECT * FROM nfl_weather")}
        except Exception:  # noqa: BLE001  (never fetched)
            c["wx"] = {}
    return c["wx"]


# ---------------------------------------------------------------- per player
def for_player(ctx, player_id: int, market: str, lineup_info: dict | None = None) -> list[dict]:
    """[{key, label, why, lift, detail}] that apply to this player's game this week, for this bet type."""
    from app.nfl.lineup import pidx
    team = pidx(ctx)["team_abbr"].get(int(player_id))
    if not team:
        return []
    out = []

    def add(key, detail):
        v = CAUTIONS[key]["lift"].get(market)
        if v:
            out.append({"key": key, "label": CAUTIONS[key]["label"], "why": CAUTIONS[key]["why"], "lift": v,
                        "detail": detail})
    sit = ctx.situation
    if sit is not None and len(sit) and team in sit.index:
        spread = float(sit.at[team, "spread"])
        if spread <= -7:
            add("dog7", f"{team} is a {-spread:g}-point underdog")
        if spread <= -3:
            add("dog3_run", f"{team} is a {-spread:g}-point underdog")
    w = _weather(ctx).get(ctx.game_of_team.get(team))
    if w:
        if (w["wind"] or 0) >= WIND_MPH or (w["temp"] if w["temp"] is not None else 99) <= COLD_F:
            add("wind_cold", f"forecast {w['wind']:.0f} mph wind, {w['temp']:.0f}F at kickoff")
        if (w["precip_prob"] or 0) >= WET_PROB and (w["precip"] or 0) >= WET_MM:
            add("wet", f"{w['precip_prob']:.0f}% chance of rain or snow at kickoff")
    from app.nfl.lineup import my_room
    for m in my_room(ctx, int(player_id)):
        if m["role"] == "qb" and m["status"] != "in":
            add("qb_change", f"{m['name']} is out")
    return out


def game_facts(ctx, player_id: int) -> dict | None:
    """The game in a few numbers for the card: his team's spread and expected points, and the forecast if
    it's extreme (open-air only)."""
    from app.nfl.lineup import pidx
    team = pidx(ctx)["team_abbr"].get(int(player_id))
    sit = ctx.situation
    if not team or sit is None or not len(sit) or team not in sit.index:
        return None
    r = sit.loc[team]
    out = {"team": team, "spread": None if pd.isna(r.get("spread")) else float(r["spread"]),
           "implied": None if pd.isna(r.get("implied")) else round(float(r["implied"]), 1),
           "total": None if pd.isna(r.get("total")) else float(r["total"]), "weather": None}
    w = _weather(ctx).get(ctx.game_of_team.get(team))
    if w:
        bits = []
        if (w["wind"] or 0) >= WIND_MPH:
            bits.append(f"{w['wind']:.0f} mph wind")
        if w["temp"] is not None and w["temp"] <= COLD_F:
            bits.append(f"{w['temp']:.0f}F")
        if (w["precip_prob"] or 0) >= WET_PROB and (w["precip"] or 0) >= WET_MM:
            bits.append("rain or snow")
        out["weather"] = ", ".join(bits) or None
    return out


def total(cautions: list[dict]) -> float:
    return max(MAX_TOTAL, sum(c["lift"] for c in cautions))
