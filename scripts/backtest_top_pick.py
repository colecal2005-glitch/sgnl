"""Backtest: the pick that would have been #1 on the signal sheet, on past slates.

Sheet settings replayed (the user's screenshot, 2026-12-20):
    all games, all signal types, all markets, Main + alt lines, minimum edge "Has an edge" (lean),
    Singles tab, "Last 20 65%+" chip on, sorted by Largest edge.

Lines: Kalshi's public market history (no account, no key). For every settled NBA player-prop rung we take
the YES ask / bid at the last hourly candle before tip, then run them through the same Kalshi -> props
normalizer the live app uses. The app's own pick logic (build_legs_multi -> singles / best_mismatches ->
UI filter + sort) then runs on each past date with only the games played BEFORE that date.

What can't be replayed exactly (no history kept):
  * team defense tables (play types, shot locations, team stats) are today's season-to-date snapshot,
    so team rankings for an October date know about November games.
  * injury reports: a rotation player (15+ min over his last 10) with no box score that night is treated
    as Out; anyone who played is treated as available.
  * confirmed starters: the 5 players who played that night with the most minutes over their prior 10.

CLI:  .venv/Scripts/python.exe scripts/backtest_top_pick.py [--start 2026-10-24] [--end 2026-12-19]
Kalshi pulls are cached in data/raw/backtest/ so re-runs are offline.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from functools import cached_property
from pathlib import Path

import httpx
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import store  # noqa: E402
from app.data import kalshi  # noqa: E402
from app.mismatches import ORDER  # noqa: E402
from app.mismatches.base import Context  # noqa: E402
from app.names import match_player, norm_name  # noqa: E402

CACHE = ROOT / "data" / "raw" / "backtest"
B = kalshi.BASE
L20_MIN = 0.65
HIST_CUTOFF = "2026-10-24"      # Kalshi moves markets settled before this into its archive
STAT = {"pts": "pts", "reb": "reb", "ast": "ast", "3pm": "fg3m"}


# ---------------------------------------------------------------- Kalshi history
def _get(c: httpx.Client, path: str, params: dict) -> dict:
    for attempt in range(12):
        try:
            r = c.get(f"{B}{path}", params=params)
        except httpx.TransportError:
            time.sleep(2 * (attempt + 1))
            continue
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(min(30, 2 * (attempt + 1)))
            continue
        r.raise_for_status()
        time.sleep(0.12)
        return r.json()
    r.raise_for_status()
    return {}


def schedule(season: str) -> dict[str, dict[frozenset, int]]:
    """date_et -> {frozenset({away, home}): tip unix ts}, from the NBA's season schedule (one request, cached)."""
    f = CACHE / f"schedule_{season}.json"
    if not f.exists():
        from nba_api.stats.endpoints import scheduleleaguev2
        d = scheduleleaguev2.ScheduleLeagueV2(season=season, timeout=60).get_dict()
        rows = [{"date": g["gameDateEst"][:10], "home": g["homeTeam"]["teamTricode"], "away": g["awayTeam"]["teamTricode"],
                 "tip": g["gameDateTimeUTC"]} for day in d["leagueSchedule"]["gameDates"] for g in day["games"]]
        CACHE.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(rows))
    out: dict[str, dict] = {}
    for r in json.loads(f.read_text()):
        ts = int(datetime.fromisoformat(r["tip"].replace("Z", "+00:00")).timestamp())
        out.setdefault(r["date"], {})[frozenset((r["home"], r["away"]))] = ts
    return out


KCODES: dict[str, list[str]] = {}
for _k, _v in kalshi.TEAM_ALIASES.items():
    KCODES.setdefault(_v, [_v]).append(_k)


def _row(mk: str, m: dict) -> dict:
    return {"mk": mk, "ticker": m["ticker"], "event_ticker": m["event_ticker"], "title": m.get("title"),
            "yes_sub_title": m.get("yes_sub_title"), "created": m.get("created_time"), "result": m.get("result")}


def _list_live(date_et: str, c: httpx.Client) -> list[dict]:
    code, d = kalshi.date_code(date_et), date.fromisoformat(date_et)
    lo = int(datetime(d.year, d.month, d.day, 14, tzinfo=timezone.utc).timestamp())
    rows = []
    for series, mk in kalshi.SERIES.items():
        cursor = None
        while True:
            p = {"series_ticker": series, "status": "settled", "limit": 1000, "min_close_ts": lo, "max_close_ts": lo + 40 * 3600}
            if cursor:
                p["cursor"] = cursor
            j = _get(c, "/markets", p)
            rows += [_row(mk, m) for m in j.get("markets", []) if f"-{code}" in (m.get("event_ticker") or "")]
            cursor = j.get("cursor")
            if not cursor or not j.get("markets"):
                break
    return rows


def _list_hist(date_et: str, games: list[dict], c: httpx.Client) -> list[dict]:
    """Archived (pre-cutoff) markets can't be filtered by date, so look each game's events up by ticker."""
    code, rows = kalshi.date_code(date_et), []
    for g in games:
        found = None
        for a in KCODES.get(g["away_abbr"], [g["away_abbr"]]):
            for h in KCODES.get(g["home_abbr"], [g["home_abbr"]]):
                for pair in (a + h, h + a):
                    ms = _get(c, "/historical/markets", {"event_ticker": f"KXNBAPTS-{code}{pair}", "limit": 1000}).get("markets", [])
                    if ms:
                        found = pair
                        rows += [_row("pts", m) for m in ms]
                        break
                if found:
                    break
            if found:
                break
        if not found:
            continue
        for series, mk in kalshi.SERIES.items():
            if mk != "pts":
                ms = _get(c, "/historical/markets", {"event_ticker": f"{series}-{code}{found}", "limit": 1000}).get("markets", [])
                rows += [_row(mk, m) for m in ms]
    return rows


def kalshi_day(date_et: str, games: list[dict], tips: dict[frozenset, int], c: httpx.Client) -> list[dict]:
    """Settled prop rungs for one slate date, each with its last quote before tip. Cached on disk."""
    f = CACHE / f"kalshi_{date_et}.json"
    if f.exists():
        return json.loads(f.read_text())
    hist = date_et < HIST_CUTOFF
    rows = _list_hist(date_et, games, c) if hist else _list_live(date_et, c)
    code = kalshi.date_code(date_et)
    abbrs = {g["home_abbr"] for g in games} | {g["away_abbr"] for g in games}
    keep = []
    for r in rows:
        teams = kalshi._teams(r["event_ticker"].split(f"-{code}", 1)[-1], abbrs)
        tip = tips.get(frozenset(teams)) if teams else None
        if tip is None:
            continue
        created = datetime.fromisoformat(r["created"].replace("Z", "+00:00")).timestamp() if r.get("created") else 0
        if created >= tip:
            continue                      # rung added in-game: there was no pre-game price
        r["tip_ts"] = tip
        keep.append(r)

    def last_quote(candles: list[dict], tip: int):
        ok = [k for k in candles if k["end_period_ts"] <= tip]
        for k in reversed(ok):
            ya, yb = k.get("yes_ask") or {}, k.get("yes_bid") or {}
            a, b = ya.get("close_dollars", ya.get("close")), yb.get("close_dollars", yb.get("close"))
            if a is not None and b is not None:
                return a, b
        return None, None

    if hist:
        def one(r):
            j = _get(c, f"/historical/markets/{r['ticker']}/candlesticks",
                     {"start_ts": r["tip_ts"] - 30 * 3600, "end_ts": r["tip_ts"], "period_interval": 60})
            r["yes_ask"], r["yes_bid"] = last_quote(j.get("candlesticks") or [], r["tip_ts"])
        with ThreadPoolExecutor(8) as ex:
            list(ex.map(one, keep))
    else:
        by_tip: dict[int, list[dict]] = {}
        for r in keep:
            by_tip.setdefault(r["tip_ts"], []).append(r)
        for tip, group in by_tip.items():
            for i in range(0, len(group), 100):
                chunk = group[i:i + 100]
                j = _get(c, "/markets/candlesticks", {"market_tickers": ",".join(r["ticker"] for r in chunk),
                                                      "start_ts": tip - 30 * 3600, "end_ts": tip, "period_interval": 60})
                got = {m["market_ticker"]: m.get("candlesticks") or [] for m in j.get("markets", [])}
                for r in chunk:
                    r["yes_ask"], r["yes_bid"] = last_quote(got.get(r["ticker"], []), tip)
    CACHE.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(keep))
    return keep


# ---------------------------------------------------------------- point-in-time context
class PastContext(Context):
    """The live Context, frozen at the morning of date_et (see module doc for what's approximated)."""

    def __init__(self, date_et: str, all_logs: pd.DataFrame, prefix: str = ""):
        super().__init__(date_et)
        self._all = all_logs
        self.prefix = prefix              # "prev_" replays last season on its own stat tables
        self.night = all_logs[all_logs["game_date"] == date_et]

    def table(self, name: str) -> pd.DataFrame:
        if not hasattr(self, "_tables"):
            self._tables = {}
        if name not in self._tables:
            df = store.read_df(self.prefix + name)
            if name.startswith("team_"):
                df = self.with_abbr(df)
            self._tables[name] = df
        return self._tables[name]

    @cached_property
    def games(self) -> list[dict]:
        out = []
        for gid, g in self.night.groupby("game_id"):
            home = g[g["home"] == 1]["team_abbr"].unique()
            away = g[g["home"] == 0]["team_abbr"].unique()
            if len(home) and len(away):
                out.append({"game_id": gid, "game_date": self.date_et, "home_abbr": home[0], "away_abbr": away[0]})
        return out

    @cached_property
    def logs(self) -> pd.DataFrame:
        return self._all[self._all["game_date"] < self.date_et].sort_values("game_date", ascending=False)

    @cached_property
    def players(self) -> pd.DataFrame:
        p = store.read_df("players").copy()
        if self.prefix:                   # players who've since left the league: names from last season's table
            b = store.read_df(self.prefix + "player_base")[["PLAYER_ID", "PLAYER_NAME"]].drop_duplicates("PLAYER_ID")
            b = b[~b["PLAYER_ID"].astype(int).isin(set(p["player_id"].astype(int)))]
            p = pd.concat([p, pd.DataFrame({"player_id": b["PLAYER_ID"].astype(int), "name": b["PLAYER_NAME"],
                                            "team_id": None, "team_abbr": None, "position": None})], ignore_index=True)
        team = dict(zip(self.night["player_id"].astype(int), self.night["team_abbr"]))
        last = self.logs.drop_duplicates("player_id")          # newest first: his team as of last game
        for pid, t in zip(last["player_id"].astype(int), last["team_abbr"]):
            team.setdefault(pid, t)
        p["team_abbr"] = [team.get(int(i), t) for i, t in zip(p["player_id"], p["team_abbr"])]
        return p

    @cached_property
    def status(self) -> dict[int, str]:
        played = set(self.night["player_id"].astype(int))
        teams = set(self.opponent)
        last = self.logs.drop_duplicates("player_id")
        out = {}
        for r in last.itertuples():
            pid = int(r.player_id)
            if r.team_abbr in teams and pid not in played and (self.min_l10.get(pid) or 0) >= 15 \
                    and (date.fromisoformat(self.date_et) - date.fromisoformat(r.game_date)).days <= 14:
                out[pid] = "Out"
        return out

    @cached_property
    def injuries(self) -> pd.DataFrame:
        return pd.DataFrame([{"player_id": k, "status": v} for k, v in self.status.items()],
                            columns=["player_id", "status"])

    @cached_property
    def lineups(self) -> pd.DataFrame:
        names = dict(zip(self.players["player_id"].astype(int), self.players["name"]))
        pos = dict(zip(self.players["player_id"].astype(int), self.players["position"]))
        rows = []
        for (gid, team), g in self.night.groupby(["game_id", "team_abbr"]):
            ids = sorted(g["player_id"].astype(int), key=lambda i: -(self.min_l10.get(i) or 0))
            for k, pid in enumerate(ids):
                rows.append({"game_id": gid, "team_id": None, "team_abbr": team, "player_id": pid,
                             "player_name": names.get(pid), "position": pos.get(pid), "lineup_status": "Confirmed",
                             "is_starter": int(k < 5), "roster_status": "Active"})
        return pd.DataFrame(rows, columns=["game_id", "team_id", "team_abbr", "player_id", "player_name", "position",
                                           "lineup_status", "is_starter", "roster_status"])


def props_for(ctx: PastContext, raw: list[dict]) -> list[dict]:
    """Kalshi rungs -> props rows (same normalizer as live), matched to players who played that night."""
    markets = []
    for r in raw:
        if not r.get("yes_ask") or not r.get("yes_bid"):
            continue
        title = r["yes_sub_title"] if ":" in (r.get("yes_sub_title") or "") else r["title"]   # "Name: 40+"
        markets.append((r["mk"], {"title": title, "yes_sub_title": r["yes_sub_title"],
                                  "event_ticker": r["event_ticker"], "yes_ask_dollars": r["yes_ask"],
                                  "yes_bid_dollars": r["yes_bid"],
                                  "no_ask_dollars": str(round(1 - float(r["yes_bid"]), 4))}))
    rows = kalshi.normalize(markets, ctx.date_et, ctx.games, ctx.date_et)
    names = dict(zip(ctx.players["player_id"].astype(int), ctx.players["name"]))
    idx: dict[str, dict] = {}
    for (team), g in ctx.night.groupby("team_abbr"):
        idx[team] = {norm_name(names.get(int(p), "")): int(p) for p in g["player_id"] if names.get(int(p))}
    by_teams = {(g["home_abbr"], g["away_abbr"]): g["game_id"] for g in ctx.games}
    out = []
    for p in rows:
        home, away = p.pop("home_abbr"), p.pop("away_abbr")
        for side, other in ((home, away), (away, home)):
            pid = match_player(p["player_name_raw"], idx.get(side, {}))
            if pid:
                p.update(game_id=by_teams[(home, away)], player_id=pid, team_abbr=side, opp_abbr=other)
                p["prop_id"] = f"{p['game_id']}:{pid}:{p['market']}:{p['line']}" + (":alt" if p["is_alt"] else "")
                out.append(p)
                break
    return out


# ---------------------------------------------------------------- the sheet's #1
def sheet_list(ctx: PastContext, props: list[dict]) -> list[dict]:
    """What the Singles tab would list with these settings, in display order."""
    from app import legs as legs_mod
    from app.search import best_mismatches, leg_edge, singles

    real_query = store.query

    def fake_query(sql, params=()):
        s = sql.strip()
        if s.startswith("SELECT * FROM props"):
            return [dict(p) for p in props]
        if s.startswith("SELECT game_id FROM props"):
            return [{"game_id": p["game_id"]} for p in props]
        return real_query(sql, params)

    legs_mod.store.query = fake_query
    try:
        all_legs, _ = legs_mod.build_legs_multi(ctx, list(ORDER), None, legs_mod.ALL_MARKETS, k=10_000,
                                                include_alt=True, min_edge="lean")
    finally:
        legs_mod.store.query = real_query
    pool, seen = [], set()
    for l in singles(all_legs) + best_mismatches(all_legs):
        key = (l["player_id"], l["market"], l["line"])
        if key not in seen:
            seen.add(key)
            pool.append(l)

    def l20ok(l):
        e = l.get("edge") or {}
        return (e.get("n20") or 0) > 0 and e["hits20"] / e["n20"] >= L20_MIN

    pool = [l for l in pool if l20ok(l)]
    pool.sort(key=lambda l: -leg_edge(l))
    return pool


def grade(l: dict, night: pd.DataFrame) -> dict:
    row = night[night["player_id"].astype(int) == int(l["player_id"])].iloc[0]
    actual = float(row["pts"] + row["reb"] + row["ast"]) if l["market"] == "pra" else float(row[STAT[l["market"]]])
    hit = actual > l["line"]
    o = l["over_odds"]
    dec = 1 + (o / 100 if o > 0 else 100 / abs(o))
    e = l.get("edge") or {}
    return {"player": l["player_name"], "team": l["team_abbr"], "opp": l["opp_abbr"], "market": l["market"],
            "line": l["line"], "odds": o, "alt": bool(l.get("is_alt")), "signal": l.get("mismatch"),
            "our": e.get("our_chance"), "book": e.get("book_chance"), "edge_pts": e.get("edge_pts"),
            "l20": f"{e.get('hits20')}/{e.get('n20')}", "n20": e.get("n20"), "n_similar": e.get("n_similar"),
            "n_signals": len(l.get("mismatches") or []),
            "n_strong": sum(1 for j in l.get("mismatches") or [] if j.get("edge_tier") == "Strong"),
            "n_solid": sum(1 for j in l.get("mismatches") or [] if j.get("edge_tier") in ("Solid", "Strong")),
            "score": l.get("mismatch_score"),
            "max_score": max((j.get("score") or 0 for j in l.get("mismatches") or []), default=None),
            "tier": l.get("edge_tier"),
            "n_games": e.get("n_all"), "sim_line": f"{e.get('sim_line_hits')}/{e.get('sim_line_n')}",
            "actual": actual, "hit": hit,
            "profit": round(dec - 1, 4) if hit else -1.0}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--season", choices=["current", "prev"], default="current")
    ap.add_argument("--start", default="2000-01-01")
    ap.add_argument("--end", default="2026-12-19")
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--tag", default="", help="suffix for the results file")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    prefix = "prev_" if args.season == "prev" else ""
    tips = schedule("2025-26" if prefix else "2026-27")
    all_logs = store.read_df(prefix + "game_logs")
    all_logs["pra"] = all_logs["pts"] + all_logs["reb"] + all_logs["ast"]
    all_logs["3pm"] = all_logs["fg3m"]
    dates = sorted(d for d in all_logs["game_date"].unique() if args.start <= d <= args.end)
    out = []
    with httpx.Client(timeout=60) as c:
        for d in dates:
            t0 = time.time()
            ctx = PastContext(d, all_logs, prefix)
            try:
                raw = kalshi_day(d, ctx.games, tips.get(d, {}), c)
            except httpx.HTTPError as e:
                print(f"{d}  skipped: Kalshi error {e}", flush=True)
                continue
            props = props_for(ctx, raw)
            lst = sheet_list(ctx, props) if props else []
            graded = [grade(l, ctx.night) | {"rank": i + 1} for i, l in enumerate(lst[:args.top])]
            out.append({"date": d, "games": len(ctx.games), "rungs": len(raw), "props": len(props),
                        "listed": len(lst), "top": graded})
            g1 = graded[0] if graded else None
            print(f"{d}  games {len(ctx.games):2d}  props {len(props):4d}  listed {len(lst):3d}  "
                  + (f"#1 {g1['player']} o{g1['line']} {g1['market']} {g1['odds']:+d}  edge {g1['edge_pts']:+.3f}  "
                     f"actual {g1['actual']:g} {'HIT' if g1['hit'] else 'miss'}" if g1 else "no pick")
                  + f"  ({time.time() - t0:.0f}s)", flush=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / f"results_{args.season}{args.tag}.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
