"""Marks on his past games: the three things that change an NFL player's numbers the most.

  qb    his team's starting QB was out (someone else started)
  pos   a regular starter at HIS position on his team was out (a WR out, when he's a WR)
  wx    extreme weather: an open-air game with 15+ mph wind, 25F or colder, or rain / snow

They're shown as ticks on the last-20 bars and in the game log, so you can judge those games yourself.
They don't change the model's numbers (app/nfl/lineup.py and app/nfl/cautions.py do that, for THIS week).

Data:
  starting QBs   nflverse games.csv (home_qb_id / away_qb_id), saved in nfl_game_qb at each NFL refresh
  weather        Open-Meteo's historical forecast (free, no key) at the home stadium for the 3 hours from
                 kickoff, saved in nfl_game_weather (each game is fetched once, after it's played)
  starters       from game_logs: a team's regular starters at a position in a season are its players there
                 who averaged 50%+ of the snaps over 3+ games, the top 3 by snaps for WR, the top 1 for RB / TE
"""
from __future__ import annotations

import datetime as dt
import logging
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from app import store
from app.nfl.cautions import STADIUMS

log = logging.getLogger("nfl")

WIND, COLD, WET_MM = 15.0, 25.0, 2.0        # wind mph (max over the game), temp F (min), rain/snow mm (sum)
STARTERS = {"WR": 3, "RB": 1, "TE": 1}
MIN_SNAP, MIN_GAMES = 50.0, 3
HIST_API = "https://historical-forecast-api.open-meteo.com/v1/forecast"
ET = ZoneInfo("America/New_York")
SCHEMA = [
    """CREATE TABLE IF NOT EXISTS nfl_game_qb (game_id TEXT, team TEXT, qb_gsis TEXT, qb_name TEXT,
       PRIMARY KEY (game_id, team))""",
    """CREATE TABLE IF NOT EXISTS nfl_game_weather (game_id TEXT PRIMARY KEY, home TEXT, wind REAL, temp REAL,
       precip REAL, snow REAL, fetched_at TEXT)""",
]


def _init() -> None:
    with store.db() as con:
        for s in SCHEMA:
            con.execute(s)


def _kick_utc(gameday: str, gametime) -> dt.datetime:
    hh, mm = (str(gametime).split(":") + ["0"])[:2] if isinstance(gametime, str) and ":" in gametime else ("13", "0")
    t = dt.datetime.fromisoformat(gameday).replace(hour=int(hh), minute=int(mm), tzinfo=ET)
    return t.astimezone(dt.timezone.utc)


# ---------------------------------------------------------------- refresh (inside sport.use("nfl"))
def refresh(raw_dir: Path, seasons: list[int]) -> dict:
    """Save each played game's starting QBs, and fetch weather for open-air games not fetched yet."""
    _init()
    g = pd.read_csv(raw_dir / "games.csv", low_memory=False)
    g = g[g["season"].isin(seasons) & g["result"].notna()]
    qb = []
    for side in ("home", "away"):
        for r in g.itertuples():
            gid = getattr(r, f"{side}_qb_id")
            if isinstance(gid, str) and gid:
                qb.append({"game_id": r.game_id, "team": getattr(r, f"{side}_team"), "qb_gsis": gid,
                           "qb_name": getattr(r, f"{side}_qb_name")})
    if qb:
        store.replace_rows("nfl_game_qb", qb)
    have = {r["game_id"] for r in store.query("SELECT game_id FROM nfl_game_weather")}
    todo = g[(g["roof"].isin(["outdoors", "open"])) & (g["location"] == "Home") & g["home_team"].isin(STADIUMS)
             & ~g["game_id"].isin(have)]
    rows = []
    for home, tg in todo.groupby("home_team"):
        kicks = {r.game_id: _kick_utc(r.gameday, r.gametime) for r in tg.itertuples()}
        lat, lon = STADIUMS[home]
        params = {"latitude": lat, "longitude": lon, "hourly": "temperature_2m,wind_speed_10m,precipitation,snowfall",
                  "wind_speed_unit": "mph", "temperature_unit": "fahrenheit", "timezone": "UTC",
                  "start_date": min(kicks.values()).date().isoformat(),
                  "end_date": (max(kicks.values()) + dt.timedelta(hours=4)).date().isoformat()}
        hr = None
        for attempt in range(3):
            try:
                import requests
                r = requests.get(HIST_API, params=params, timeout=30)
                r.raise_for_status()
                hr = pd.DataFrame(r.json()["hourly"])
                break
            except Exception as exc:  # noqa: BLE001
                log.warning("game weather %s (try %d): %s", home, attempt + 1, exc)
                time.sleep(1 + attempt)
        if hr is None:
            continue
        hr["time"] = pd.to_datetime(hr["time"], utc=True)
        hr = hr.set_index("time")
        for gid, k in kicks.items():
            k0 = pd.Timestamp(k).floor("h")
            w = hr.loc[k0: k0 + pd.Timedelta(hours=2)]
            if not len(w) or w["wind_speed_10m"].isna().all():
                continue
            rows.append({"game_id": gid, "home": home, "wind": float(w["wind_speed_10m"].max()),
                         "temp": float(w["temperature_2m"].min()), "precip": float(w["precipitation"].sum()),
                         "snow": float(w["snowfall"].sum()), "fetched_at": store.now_iso()})
    if rows:
        store.replace_rows("nfl_game_weather", rows, f"game_id IN ({','.join('?' * len(rows))})",
                           tuple(r["game_id"] for r in rows))
    return {"qb_games": len(qb), "weather_new": len(rows)}


# ---------------------------------------------------------------- per game, per player
def _tables(ctx) -> dict:
    c = ctx.__dict__.setdefault("_gameflags", {})
    if c:
        return c
    try:
        qb = pd.DataFrame(store.query("SELECT * FROM nfl_game_qb"))
        wx = {r["game_id"]: r for r in store.query("SELECT * FROM nfl_game_weather")}
    except Exception:  # noqa: BLE001  (not built yet)
        qb, wx = pd.DataFrame(), {}
    L = ctx.logs
    # the starter each team-game, and each team-season's usual starter (most starts)
    starter, usual = {}, {}
    if len(qb):
        qb = qb.merge(L[["game_id", "season"]].drop_duplicates(), on="game_id", how="inner")
        starter = {(r.game_id, r.team): (r.qb_gsis, r.qb_name) for r in qb.itertuples()}
        for (season, team), g in qb.groupby(["season", "team"]):
            top = g["qb_gsis"].value_counts().index[0]
            usual[(season, team)] = (top, g[g["qb_gsis"] == top]["qb_name"].iloc[0])
    # regular starters per team-season-position, and the games each was with the team for
    starters: dict[tuple, list] = {}
    P = L[L["position"].isin(list(STARTERS))]
    agg = P.groupby(["season", "team_abbr", "position", "player_id"]).agg(
        n=("min", "size"), avg=("min", "mean"), tot=("min", "sum"), name=("name", "last"),
        first=("game_date", "min"), last=("game_date", "max")).reset_index()
    agg = agg[(agg["n"] >= MIN_GAMES) & (agg["avg"] >= MIN_SNAP)].sort_values("tot", ascending=False)
    played = set(zip(L["player_id"], L["game_id"]))
    # "with the team" runs from his first game for it through the season's end, unless he later played for
    # another team that season (traded) or, this season, is no longer on it (released): then his last game.
    later_elsewhere = {}
    for (pid, season), g in L.groupby(["player_id", "season"]):
        if g["team_abbr"].nunique() > 1:
            for team, gt in g.groupby("team_abbr"):
                later_elsewhere[(pid, season, team)] = bool((g["game_date"] > gt["game_date"].max()).any())
    cur_team = ctx.players.set_index("player_id")["team_abbr"]
    cur_season = int(L["season"].max()) if len(L) else 0
    agg["until"] = [r.last if later_elsewhere.get((r.player_id, r.season, r.team_abbr))
                    or (r.season == cur_season and cur_team.get(r.player_id) != r.team_abbr) else "9999"
                    for r in agg.itertuples()]
    for (season, team, pos), g in agg.groupby(["season", "team_abbr", "position"]):
        starters[(season, team, pos)] = list(g.head(STARTERS[pos]).itertuples())
    c.update(starter=starter, usual=usual, starters=starters, wx=wx, played=played)
    return c


def for_game(ctx, row) -> list[dict]:
    """[{key, label}] for one of his games (a game_logs row: player_id, game_id, game_date, season, team_abbr,
    position)."""
    t = _tables(ctx)
    out = []
    team, season, gid = row["team_abbr"], row["season"], row["game_id"]
    s, u = t["starter"].get((gid, team)), t["usual"].get((season, team))
    if s and u and s[0] != u[0]:
        out.append({"key": "qb", "label": f"QB out: {u[1]} ({s[1]} started)"})
    gone = [m.name for m in t["starters"].get((season, team, row["position"]), [])
            if m.player_id != row["player_id"] and m.first <= row["game_date"] <= m.until
            and (m.player_id, gid) not in t["played"]]
    if gone:
        out.append({"key": "pos", "label": f"{row['position']} out: " + ", ".join(gone)})
    w = t["wx"].get(gid)
    if w:
        bits = []
        if w["wind"] >= WIND:
            bits.append(f"{w['wind']:.0f} mph wind")
        if w["temp"] <= COLD:
            bits.append(f"{w['temp']:.0f}F")
        if (w["snow"] or 0) > 0.2:
            bits.append("snow")
        elif (w["precip"] or 0) >= WET_MM:
            bits.append("rain")
        if bits:
            out.append({"key": "wx", "label": "Weather: " + ", ".join(bits)})
    return out


def last20(ctx, player_id: int, col: str) -> dict:
    """His last 20 games as they happened (nothing left out), newest first, each with its marks."""
    cache = ctx.__dict__.setdefault("_last20", {})
    key = (int(player_id), col)
    if key in cache:
        return cache[key]
    raw = ctx.raw_player_logs(player_id).head(20)
    flags = cache.get(("flags", int(player_id)))
    if flags is None:
        rows = raw[["player_id", "game_id", "game_date", "season", "team_abbr", "position"]].to_dict("records")
        flags = cache[("flags", int(player_id))] = [for_game(ctx, r) for r in rows]
    cache[key] = {"last20": [round(float(v), 1) for v in raw[col].fillna(0)],
            "last20_ids": [str(g) for g in raw["game_id"]],
            "last20_flags": flags}
    return cache[key]
