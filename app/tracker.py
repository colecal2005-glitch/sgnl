"""Live test: who's closer to the truth, our chance or DraftKings' chance?

    python -m app.tracker snapshot [--date YYYY-MM-DD]   # before tip: log tonight's singles
    python -m app.tracker grade    [--date YYYY-MM-DD]   # next morning: fill in hit / miss from box scores
    python -m app.tracker report   [--date YYYY-MM-DD]   # score both forecasts (all dates if no --date)

Scoring. Every pick ends up 1 (went over) or 0 (didn't). A forecast's error on one pick is
(chance - result)^2, the Brier score: say 60% and it hits -> (0.6-1)^2 = 0.16; it misses ->
(0.6-0)^2 = 0.36. Lower is better; always saying 50% scores 0.25. Averaged over every pick, the
forecast with the lower number was closer to the truth. Log loss (-ln of the chance you gave the
thing that actually happened) is the same idea but punishes confident misses harder.

The book's chance is de-vigged: DK's raw implied chances on Over + Under add up to ~105%, so the
raw Over number overstates the book's real belief. We divide by the main line's over+under total.
"""
from __future__ import annotations

import argparse
import math
import sys
from datetime import datetime, timezone

from app import sport, store

SCHEMA = """
CREATE TABLE IF NOT EXISTS pick_log (
    slate_date TEXT, player_id INTEGER, player_name TEXT, game_id TEXT, team_abbr TEXT, opp_abbr TEXT,
    market TEXT, line REAL, over_odds INTEGER, is_alt INTEGER,
    our_chance REAL, book_raw REAL, book_fair REAL, vig REAL,
    edge_tier TEXT, mismatch TEXT, matchup_diff_pct REAL, last_season_diff REAL,
    snapshot_at TEXT,
    actual REAL, hit INTEGER, result TEXT,          -- result: hit | miss | void (DNP) | NULL (ungraded)
    side TEXT DEFAULT 'over',                       -- over | under (over_odds = the price of this side)
    PRIMARY KEY (slate_date, player_id, market)
);
"""


def init() -> None:
    store.init_db()
    with store.db() as con:
        con.executescript(SCHEMA)
    store.init_db()


def implied(american: float) -> float:
    return 100 / (american + 100) if american > 0 else abs(american) / (abs(american) + 100)


def main_line_vig(date: str) -> dict[tuple, float]:
    """(player_id, market) -> over+under implied total on DK's main line (e.g. 1.045)."""
    rows = store.query(
        "SELECT p.player_id, p.market, p.over_odds, p.under_odds FROM props p JOIN games g ON g.game_id = p.game_id "
        "WHERE g.game_date=? AND p.is_alt=0 AND p.over_odds IS NOT NULL AND p.under_odds IS NOT NULL", (date,))
    return {(r["player_id"], r["market"]): implied(r["over_odds"]) + implied(r["under_odds"]) for r in rows}


TYPICAL_VIG = 1.045      # used when we can't see that player's Under price


def book_fair(over_odds: float, vig: float | None) -> float:
    return min(implied(over_odds) / (vig or TYPICAL_VIG), 0.99)


# ------------------------------------------------------------------ snapshot
def snapshot(date: str | None = None, n: int = 80, only_games: set[str] | None = None) -> dict:
    """Log the singles list exactly as the Browse > All singles tab builds it. Priced lines only.
    Re-running before tip replaces that night's log (latest prices); after grading it refuses.

    NFL: a week's games kick off over several days, so a snapshot only replaces the picks of games
    that haven't started (or just `only_games`); picks already logged for started games stay."""
    from app.mismatches import context, order
    from app.search import build
    init()
    ctx = context(date)
    date = ctx.date_et
    nfl = sport.is_nfl()
    if not nfl and store.query("SELECT 1 FROM pick_log WHERE slate_date=? AND result IS NOT NULL LIMIT 1", (date,)):
        return {"ok": False, "message": f"{date} is already graded; not overwriting."}
    res = build({"mismatches": list(order()), "target_odds": 300, "target_legs": 2, "target_hit": {},
                 "mode": "recommended", "min_edge": "lean"}, ctx)
    vig = main_line_vig(date)
    started = {g["game_id"] for g in ctx.games if g.get("tip_utc") and g["tip_utc"] <= store.now_iso()}
    rows, skipped = [], {"no_price": 0, "started": 0}
    for l in res.get("singles", []):
        e = l.get("edge") or {}
        if l.get("over_odds") is None or e.get("our_chance") is None:
            skipped["no_price"] += 1
            continue
        if l.get("game_id") in started:
            skipped["started"] += 1
            continue
        if only_games is not None and l.get("game_id") not in only_games:
            continue
        v = vig.get((l["player_id"], l["market"]))
        ls = e.get("last_season") or {}
        rows.append({
            "slate_date": date, "player_id": int(l["player_id"]), "player_name": l.get("player_name"),
            "game_id": l.get("game_id"), "team_abbr": l.get("team_abbr"), "opp_abbr": l.get("opp_abbr"),
            "market": l["market"], "line": float(l["line"]), "over_odds": int(l["over_odds"]),
            "is_alt": int(bool(l.get("is_alt"))),
            "our_chance": float(e["our_chance"]), "book_raw": round(implied(l["over_odds"]), 4),
            "book_fair": round(book_fair(l["over_odds"], v), 4), "vig": None if v is None else round(v, 4),
            "edge_tier": l.get("edge_tier"), "mismatch": l.get("mismatch") or ",".join(l.get("mismatches") or []),
            "matchup_diff_pct": e.get("matchup_diff_pct"), "last_season_diff": ls.get("matchup_diff"),
            "snapshot_at": store.now_iso(), "actual": None, "hit": None, "result": None,
            "side": l.get("side") or "over",
        })
        if len(rows) == n:
            break
    if nfl:
        keep = started if only_games is None else (
            {g["game_id"] for g in ctx.games} - set(only_games))
        ph = ",".join("?" * len(keep))
        where = "slate_date=? AND result IS NULL" + (f" AND game_id NOT IN ({ph})" if keep else "")
        store.replace_rows("pick_log", rows, where, (date, *keep))
    else:
        store.replace_rows("pick_log", rows, "slate_date=?", (date,))
    return {"ok": True, "message": f"{date}: logged {len(rows)} picks", "skipped": skipped, "n": len(rows)}


# ------------------------------------------------------------------ grade
STAT_SQL = {"pts": "pts", "reb": "reb", "ast": "ast", "3pm": "fg3m", "pra": "pts+reb+ast",
            "stl": "stl", "blk": "blk",
            "dd2": "(((pts>=10)+(reb>=10)+(ast>=10)+(stl>=10)+(blk>=10))>=2)",
            "td3": "(((pts>=10)+(reb>=10)+(ast>=10)+(stl>=10)+(blk>=10))>=3)",
            **{m: m for m in ("pass_yds", "pass_td", "rush_yds", "rec_yds", "rec", "rr_yds", "td")},
            **{m: m for m in ("goals", "sog", "ppp", "saves")}}


def today() -> str:
    from app.data import nba
    return nba.today_et().isoformat()


def pull_box_scores() -> None:
    """Fresh box scores for grading: one NBA request, or the nflverse weekly stats for the NFL."""
    if sport.is_nfl():
        from app.nfl.data import refresh_stats_for_grading
        refresh_stats_for_grading()
    elif sport.is_nhl():
        from app.nhl.data import refresh_stats_for_grading as nhl_grading
        nhl_grading()
    else:
        from app.data import nba
        nba._pull_game_logs()


def grade(date: str | None = None, refresh: bool = True) -> dict:
    """Pull fresh box scores (game logs), then mark each pick hit / miss / void (didn't play)."""
    init()
    date = date or today()
    picks = store.query("SELECT * FROM pick_log WHERE slate_date=?", (date,))
    if not picks:
        return {"ok": False, "message": f"no picks logged for {date}"}
    if refresh:
        pull_box_scores()                          # box scores only (one request)
    gids = sorted({p["game_id"] for p in picks if p["game_id"]})
    done = {r["game_id"] for r in store.query(
        f"SELECT DISTINCT game_id FROM game_logs WHERE game_id IN ({','.join('?' * len(gids))})", tuple(gids))} \
        if gids else set()
    counts = {"hit": 0, "miss": 0, "void": 0, "pending": 0}
    with store.db() as con:
        for p in picks:
            if p["game_id"] not in done:          # game not final / not in the logs yet
                counts["pending"] += 1
                continue
            r = con.execute(f"SELECT {STAT_SQL[p['market']]} AS v FROM game_logs WHERE player_id=? AND game_id=?",
                            (p["player_id"], p["game_id"])).fetchone()
            if r is None or r["v"] is None:       # DNP: no row (logs skip 0-minute games)
                actual, hit, result = None, None, "void"
            else:
                actual = float(r["v"])
                from app.board import hit_of
                hit = hit_of(actual, p["line"], p.get("side"))
                result = "hit" if hit else "miss"
            counts[result] += 1
            con.execute("UPDATE pick_log SET actual=?, hit=?, result=? WHERE slate_date=? AND player_id=? AND market=?",
                        (actual, hit, result, date, p["player_id"], p["market"]))
    msg = f"{date}: {counts['hit']} hit, {counts['miss']} missed, {counts['void']} didn't play"
    if counts["pending"]:
        msg += f", {counts['pending']} still waiting on final scores"
    return {"ok": True, "message": msg, **counts}


# ------------------------------------------------------------------ score
def brier(p: float, y: int) -> float:
    return (p - y) ** 2


def logloss(p: float, y: int) -> float:
    p = min(max(p, 1e-4), 1 - 1e-4)
    return -math.log(p if y else 1 - p)


def score(picks: list[dict]) -> dict:
    """Compare our chance vs the book's (de-vigged) chance on graded picks."""
    g = [p for p in picks if p.get("result") in ("hit", "miss")]
    n = len(g)
    if not n:
        return {"n": 0}
    hits = sum(p["hit"] for p in g)
    out = {"n": n, "hits": hits, "hit_rate": hits / n,
           "our_avg": sum(p["our_chance"] for p in g) / n,
           "book_avg": sum(p["book_fair"] for p in g) / n}
    for who, key in (("our", "our_chance"), ("book", "book_fair")):
        out[f"{who}_brier"] = sum(brier(p[key], p["hit"]) for p in g) / n
        out[f"{who}_logloss"] = sum(logloss(p[key], p["hit"]) for p in g) / n
    # Paired difference per pick: positive = we were closer on that pick.
    d = [brier(p["book_fair"], p["hit"]) - brier(p["our_chance"], p["hit"]) for p in g]
    mean = sum(d) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in d) / (n - 1)) if n > 1 else 0.0
    se = sd / math.sqrt(n) if n > 1 else float("inf")
    out.update(diff=mean, diff_se=se, z=(mean / se if se else 0.0),
               closer_count=sum(1 for x in d if x > 0))
    # Flat $1 on every pick at DK's price.
    out["roi"] = sum((american_profit(p["over_odds"]) if p["hit"] else -1.0) for p in g) / n
    # Calibration buckets on OUR chance: when we said ~X%, how often did it hit?
    buckets = []
    for lo in (0.0, 0.5, 0.6, 0.7, 0.8):
        hi = {0.0: 0.5, 0.5: 0.6, 0.6: 0.7, 0.7: 0.8, 0.8: 1.01}[lo]
        b = [p for p in g if lo <= p["our_chance"] < hi]
        if b:
            buckets.append({"range": f"{int(lo * 100)}-{min(int(hi * 100), 100)}%", "n": len(b),
                            "our_avg": sum(p["our_chance"] for p in b) / len(b),
                            "book_avg": sum(p["book_fair"] for p in b) / len(b),
                            "hit_rate": sum(p["hit"] for p in b) / len(b)})
    out["buckets"] = buckets
    return out


def american_profit(odds: float) -> float:
    return odds / 100 if odds > 0 else 100 / abs(odds)


def verdict(s: dict) -> str:
    if not s.get("n"):
        return "Nothing graded yet."
    who = "We were" if s["diff"] > 0 else "The book was"
    strength = ("could easily be luck" if abs(s["z"]) < 1 else
                "a hint, not proof" if abs(s["z"]) < 2 else "unlikely to be luck")
    return (f"{who} closer on average over {s['n']} picks (Brier {s['our_brier']:.4f} us vs "
            f"{s['book_brier']:.4f} book). Gap is {abs(s['z']):.1f} standard errors: {strength}.")


def report(date: str | None = None) -> dict:
    init()
    sql, params = ("SELECT * FROM pick_log WHERE slate_date=?", (date,)) if date else ("SELECT * FROM pick_log", ())
    picks = store.query(sql, params)
    s = score(picks)
    s["verdict"] = verdict(s)
    s["logged"] = len(picks)
    s["voids"] = sum(1 for p in picks if p["result"] == "void")
    s["ungraded"] = sum(1 for p in picks if p["result"] is None)
    return s


# ------------------------------------------------------------------ app hooks (Results tab)
def grade_all() -> dict:
    """Grade every slate that still has ungraded picks, pulling box scores once."""
    init()
    today_ = today()
    dates = [r["slate_date"] for r in store.query(
        "SELECT DISTINCT slate_date FROM pick_log WHERE result IS NULL AND slate_date<=? ORDER BY slate_date", (today_,))]
    from app import board
    board.init()
    board_waiting = store.query("SELECT 1 FROM board_leg l JOIN board_entry e ON e.id=l.entry_id "
                                "WHERE l.result IS NULL AND e.slate_date<=? LIMIT 1", (today_,))
    if not dates and not board_waiting:
        return {"ok": True, "message": "Everything logged is already graded.", "dates": []}
    pull_box_scores()
    out = [grade(d, refresh=False) for d in dates]
    if board_waiting:
        out.append(board.grade(today_))
    store.mark_refresh("results", True, "; ".join(r["message"] for r in out))
    return {"ok": True, "message": "; ".join(r["message"] for r in out), "dates": dates}


def ensure_snapshot(date: str | None = None) -> dict | None:
    """Log the night's singles once per date, automatically: only if nothing is logged yet, DK lines
    are in, and no game has tipped (so every pick is a true before-the-game call)."""
    from app.mismatches import context
    init()
    ctx = context(date)
    d = ctx.date_et
    if sport.is_nfl():
        return _ensure_nfl_snapshot(ctx)
    if store.query("SELECT 1 FROM pick_log WHERE slate_date=? LIMIT 1", (d,)) or not ctx.games:
        return None
    first_tip = min((g["tip_utc"] for g in ctx.games if g.get("tip_utc")), default=None)
    if first_tip and first_tip <= store.now_iso():
        return None
    ids = [g["game_id"] for g in ctx.games]
    n_props = store.query(f"SELECT COUNT(*) n FROM props WHERE game_id IN ({','.join('?' * len(ids))})",
                          tuple(ids))[0]["n"]
    if not n_props:
        return None
    return snapshot(d)


NFL_LEAD_H = 24          # log a game day's NFL picks from 24 hours before its first kickoff


def _ensure_nfl_snapshot(ctx) -> dict | None:
    """NFL: log each game day (Thu / Sun / Mon) once, between 24 hours before its first kickoff and that
    kickoff, so the picks see that week's injury report; earlier game days' picks stay as logged."""
    from datetime import datetime, timedelta, timezone
    now = store.now_iso()
    soon = (datetime.now(timezone.utc) + timedelta(hours=NFL_LEAD_H)).strftime("%Y-%m-%dT%H:%M:%S")
    days: dict[str, list[dict]] = {}
    for g in ctx.games:
        days.setdefault(g.get("kick_date") or ctx.date_et, []).append(g)
    for day in sorted(days):
        gs = days[day]
        tips = sorted(g["tip_utc"] for g in gs if g.get("tip_utc"))
        if not tips or tips[0] <= now:
            continue                                   # that day has started (or no kickoff time yet)
        if tips[0][:19] > soon:
            return None                                # next game day is more than a day away
        ids = [g["game_id"] for g in gs]
        ph = ",".join("?" * len(ids))
        if store.query(f"SELECT 1 FROM pick_log WHERE slate_date=? AND game_id IN ({ph}) LIMIT 1", (ctx.date_et, *ids)):
            return None
        if not store.query(f"SELECT COUNT(*) n FROM props WHERE game_id IN ({ph})", tuple(ids))[0]["n"]:
            return None
        return snapshot(ctx.date_et, only_games=set(ids))
    return None


def period_range(period: str, date: str | None, today: str) -> tuple[str, str, str]:
    """-> (start, end, label). day = one slate (default yesterday); week = Monday..today;
    month = the 1st..today; all = everything."""
    import datetime as dt
    t = dt.date.fromisoformat(today)
    if period == "day":
        if sport.is_nfl() and not date:
            # the latest week with something graded (or the current week)
            r = store.query("SELECT MAX(slate_date) d FROM pick_log WHERE result IS NOT NULL AND slate_date<=?", (today,))
            from app.nfl.data import slate_key
            date = (r[0]["d"] if r and r[0]["d"] else None) or slate_key(t)
        d = date or (t - dt.timedelta(days=1)).isoformat()
        return d, d, d
    if period == "week":
        s = t - dt.timedelta(days=t.weekday())
        return s.isoformat(), today, f"This week ({s:%b} {s.day} - today)"
    if period == "month":
        s = t.replace(day=1)
        return s.isoformat(), today, f"This month ({s:%B})"
    return "0000-00-00", "9999-99-99", "All time"


def results(period: str = "day", date: str | None = None) -> dict:
    init()
    start, end, label = period_range(period, date, today())
    picks = store.query("SELECT * FROM pick_log WHERE slate_date BETWEEN ? AND ? ORDER BY slate_date, our_chance DESC",
                        (start, end))
    s = score(picks)
    s["verdict"] = verdict(s)
    graded = [p for p in picks if p["result"] in ("hit", "miss")]
    s.update(label=label, start=start, end=end, period=period, logged=len(picks),
             voids=sum(1 for p in picks if p["result"] == "void"),
             ungraded=sum(1 for p in picks if p["result"] is None),
             our_expected=sum(p["our_chance"] for p in graded), book_expected=sum(p["book_fair"] for p in graded))
    days = []
    for d in sorted({p["slate_date"] for p in picks}, reverse=True):
        dp = [p for p in picks if p["slate_date"] == d]
        ds = score(dp)
        days.append({"date": d, "logged": len(dp), "n": ds.get("n", 0), "hits": ds.get("hits"),
                     "ungraded": sum(1 for p in dp if p["result"] is None),
                     "our_expected": sum(p["our_chance"] for p in dp if p["result"] in ("hit", "miss")),
                     "book_expected": sum(p["book_fair"] for p in dp if p["result"] in ("hit", "miss")),
                     "our_brier": ds.get("our_brier"), "book_brier": ds.get("book_brier"), "diff": ds.get("diff")})
    s["days"] = days
    if period == "day":
        for p in picks:
            if p["result"] in ("hit", "miss"):
                p["our_pen"] = brier(p["our_chance"], p["hit"])
                p["book_pen"] = brier(p["book_fair"], p["hit"])
        s["picks"] = picks
    s["all_dates"] = [r["slate_date"] for r in store.query(
        "SELECT DISTINCT slate_date FROM pick_log ORDER BY slate_date DESC")]
    st = store.refresh_status().get("results")
    s["last_graded"] = st["last_ok"] if st else None
    return s


def _print_report(s: dict) -> None:
    print(f"logged {s['logged']}  graded {s.get('n', 0)}  void {s['voids']}  ungraded {s['ungraded']}")
    if not s.get("n"):
        print(s["verdict"])
        return
    print(f"went over: {s['hits']}/{s['n']} = {s['hit_rate']:.1%}   we predicted {s['our_avg']:.1%} on average, "
          f"book {s['book_avg']:.1%}")
    print(f"Brier     us {s['our_brier']:.4f}   book {s['book_brier']:.4f}   (lower = closer; 0.25 = coin flip)")
    print(f"Log loss  us {s['our_logloss']:.4f}   book {s['book_logloss']:.4f}")
    print(f"we were closer on {s['closer_count']} of {s['n']} picks; flat $1 ROI at DK prices {s['roi']:+.1%}")
    print("calibration (by our chance):")
    for b in s["buckets"]:
        print(f"  {b['range']:>8}  n={b['n']:3}  we said {b['our_avg']:.0%}  book said {b['book_avg']:.0%}  "
              f"actually hit {b['hit_rate']:.0%}")
    print(s["verdict"])


def cli() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["snapshot", "grade", "report"])
    ap.add_argument("--date")
    ap.add_argument("-n", type=int, default=80)
    a = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    if a.cmd == "snapshot":
        print(snapshot(a.date, a.n))
    elif a.cmd == "grade":
        print(grade(a.date))
    else:
        _print_report(report(a.date))


if __name__ == "__main__":
    cli()
