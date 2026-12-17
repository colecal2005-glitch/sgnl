"""Start the app:  python run.py   (opens http://localhost:8000)

On start it refreshes stale data in the background-safe order (NBA daily cache, injuries, lineups,
DK lines), then serves the UI. Use --no-refresh to skip, --no-browser to not open a tab.
"""
import argparse
import sys
import threading
import webbrowser

import uvicorn

PORT = 8000


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-refresh", action="store_true")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--port", type=int, default=PORT)
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

    from app import store
    store.init_db()
    if not args.no_refresh:
        from app.refresh import refresh_all
        print("Refreshing data (NBA stats are cached for 24h)...")
        for src, r in refresh_all().items():
            print(f"  {src:9} {'ok' if r['ok'] else 'FAILED':7} {r['message']}")

    url = f"http://localhost:{args.port}"
    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print(f"Serving {url}  (Ctrl+C to stop)")
    uvicorn.run("app.api:app", host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
