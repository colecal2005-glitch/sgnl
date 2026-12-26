"""Refresh every data source.  Usage: python -m app.refresh [--force]"""
from __future__ import annotations

import argparse
import logging
import sys
import traceback

from app import store


def _short(exc: Exception) -> str:
    """A readable one-liner for the refresh banner (the full traceback still goes to the console)."""
    if isinstance(exc, ImportError):
        mod = getattr(exc, "name", None) or ("pyarrow" if "pyarrow" in str(exc) else None)
        return (f"a package is missing ({mod}). Close SGNL and open it again so it can finish installing."
                if mod else "a package is missing. Close SGNL and open it again so it can finish installing.")
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
    return f"{type(exc).__name__}: {text[:200]}"


def refresh_all(force: bool = False, date: str | None = None) -> dict[str, dict]:
    """Refresh everything for a slate date (default today).

    NBA season stats/logs are shared across dates (daily cache). For a future date we also pull that
    date's schedule; injuries, lineups and DK lines are stored per date.
    """
    import datetime as dt

    from app import sport
    from app.data import injuries, lines, nba

    store.init_db()
    if sport.is_nfl():
        return _refresh_nfl(force, date)
    if sport.is_nhl():
        return _refresh_nhl(force, date)
    today = nba.today_et()
    day = dt.date.fromisoformat(date) if date else today
    steps = [("nba", lambda: nba.refresh_nba(force=force)),
             ("nba_prev", lambda: nba.refresh_prev_season())]
    def games_step():
        # Today's schedule is pulled inside the stats step, which is skipped for 24h after it runs: an app
        # last refreshed yesterday would have no games tonight (and so no lines). Pull it whenever it's missing.
        have = store.query("SELECT COUNT(*) n FROM games WHERE game_date=?", (day.isoformat(),))[0]["n"]
        if day == today and have:
            return {"ok": True, "message": f"{day}: {have} games"}
        return nba.refresh_games(day)
    steps.append(("games", games_step))
    steps += [("injuries", lambda: injuries.refresh_injuries(day)),
              ("lineups", lambda: injuries.refresh_lineups(day)),
              ("odds", lambda: lines.refresh_lines(force=force, date_et=day.isoformat()))]
    out: dict[str, dict] = {}
    for name, fn in steps:
        try:
            res = fn()
            out[name] = {"ok": bool(res.get("ok")), "message": res.get("message", "")}
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            msg = _short(exc)
            store.mark_refresh(name, False, msg)
            out[name] = {"ok": False, "message": msg}
    return out


def _refresh_nfl(force: bool, date: str | None) -> dict[str, dict]:
    """NFL: nflverse stats/schedule/injuries (one step, 12h cache), then that week's lines."""
    from app.data import lines
    from app.nfl import cautions
    from app.nfl import data as nfl
    out: dict[str, dict] = {}
    steps = [("nfl", lambda: nfl.refresh_nfl(force=force)),
             ("weather", lambda: cautions.refresh_weather(date or nfl.slate_key())),
             ("odds", lambda: lines.refresh_lines(force=force, date_et=date or nfl.slate_key()))]
    for name, fn in steps:
        try:
            res = fn()
            out[name] = {"ok": bool(res.get("ok")), "message": res.get("message", "")}
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            msg = _short(exc)
            store.mark_refresh(name, False, msg)
            out[name] = {"ok": False, "message": msg}
    return out


def _refresh_nhl(force: bool, date: str | None) -> dict[str, dict]:
    """NHL: stats service + schedule + ESPN injuries (one step, 6h cache), then that night's lines."""
    from app.data import lines
    from app.nhl import data as nhl
    out: dict[str, dict] = {}
    steps = [("nhl", lambda: nhl.refresh_nhl(force=force)),
             ("odds", lambda: lines.refresh_lines(force=force, date_et=date or nhl.today_et().isoformat()))]
    for name, fn in steps:
        try:
            res = fn()
            out[name] = {"ok": bool(res.get("ok")), "message": res.get("message", "")}
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            msg = _short(exc)
            store.mark_refresh(name, False, msg)
            out[name] = {"ok": False, "message": msg}
    return out


def table_counts() -> dict[str, int]:
    names = [r["name"] for r in store.query(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    return {n: store.query(f'SELECT COUNT(*) AS n FROM "{n}"')[0]["n"] for n in names}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--force", action="store_true", help="ignore the 24h NBA cache window")
    ap.add_argument("--date", help="slate date YYYY-MM-DD (default today, US/Eastern)")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    res = refresh_all(force=args.force, date=args.date)
    print("STATUS")
    for src, r in res.items():
        print(f"  {src:9} {'ok' if r['ok'] else 'FAILED':7} {r['message']}")
    print("ROW COUNTS")
    for t, n in table_counts().items():
        print(f"  {t:18} {n}")


if __name__ == "__main__":
    main()
