"""Refresh every data source.  Usage: python -m app.refresh [--force]"""
from __future__ import annotations

import argparse
import logging
import sys
import traceback

from app import store


def refresh_all(force: bool = False) -> dict[str, dict]:
    from app.data import draftkings, injuries, nba

    store.init_db()
    steps = (("nba", lambda: nba.refresh_nba(force=force)),
             ("injuries", injuries.refresh_injuries),
             ("lineups", injuries.refresh_lineups),
             ("odds", lambda: draftkings.refresh_props(force=force)))
    out: dict[str, dict] = {}
    for name, fn in steps:
        try:
            res = fn()
            out[name] = {"ok": bool(res.get("ok")), "message": res.get("message", "")}
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            msg = f"{type(exc).__name__}: {exc}"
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
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    res = refresh_all(force=args.force)
    print("STATUS")
    for src, r in res.items():
        print(f"  {src:9} {'ok' if r['ok'] else 'FAILED':7} {r['message']}")
    print("ROW COUNTS")
    for t, n in table_counts().items():
        print(f"  {t:18} {n}")


if __name__ == "__main__":
    main()
