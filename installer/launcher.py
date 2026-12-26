"""SGNL desktop launcher: check for an update, install it, then run the app.

Lives in the install folder (default %LOCALAPPDATA%\\SGNL) next to:
    app\\          the code (replaced on every update)
    data\\         your data: NBA cache, positions, settings, Kalshi key (never touched by updates)
    .venv\\        Python + packages (managed with bin\\uv.exe)
    update.json   {"repo": "owner/name"}  where releases come from; or {"local": "C:/dir"} for testing
    version.txt   the release tag that's installed

Standard library only, so it runs before anything else is installed. Each release carries:
    sgnl-app.zip  the code     launcher.py  this file (self-updates)     seed.db  starter NBA data (optional)
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
import webbrowser
import zipfile
from pathlib import Path

HOME = Path(os.environ.get("SGNL_HOME") or Path(__file__).resolve().parent)
APP, DATA, VENV = HOME / "app", HOME / "data", HOME / ".venv"
UV = HOME / "bin" / ("uv.exe" if os.name == "nt" else "uv")
PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
VERSION_FILE = HOME / "version.txt"
PORT = int(os.environ.get("SGNL_PORT") or 8000)
UA = {"User-Agent": "sgnl-launcher", "Accept": "application/vnd.github+json"}
RESTART: dict = {}       # set when an update replaced this launcher: hand over to the new one


def say(msg: str) -> None:
    print(msg, flush=True)


def pause(msg: str) -> None:
    try:
        input(msg)
    except EOFError:
        pass


def config() -> dict:
    try:
        return json.loads((HOME / "update.json").read_text(encoding="utf-8-sig"))   # PowerShell 5 writes a BOM
    except (OSError, ValueError) as e:
        say(f"Can't read update.json ({e.__class__.__name__}); updates are off.")
        return {}


def installed() -> str | None:
    try:
        return VERSION_FILE.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None


# ------------------------------------------------------------------ where releases come from
def _get_json(url: str):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=10) as r:
        return json.loads(r.read().decode())


def latest(cfg: dict) -> dict | None:
    """{"tag", "app", "launcher", "seed"}: URLs (or local paths) of the newest release's files."""
    if cfg.get("local"):
        d = Path(cfg["local"])
        info = json.loads((d / "latest.json").read_text(encoding="utf-8-sig"))
        return {"tag": info["tag"], **{k: str(d / v) for k, v in info.get("files", {}).items()}}
    repo = cfg.get("repo")
    if not repo:
        return None
    rel = _get_json(f"https://api.github.com/repos/{repo}/releases/latest")
    files = {a["name"]: a["browser_download_url"] for a in rel.get("assets", [])}
    out = {"tag": rel["tag_name"], "app": files.get("sgnl-app.zip"), "launcher": files.get("launcher.py"),
           "seed": files.get("seed.db"), "seed_nfl": files.get("seed-nfl.db"),
           "seed_nhl": files.get("seed-nhl.db")}
    if not out["seed"] or not out["seed_nfl"] or not out["seed_nhl"]:   # starter data is only attached now and then: take the newest
        try:
            for r in _get_json(f"https://api.github.com/repos/{repo}/releases?per_page=20"):
                names = {a["name"]: a["browser_download_url"] for a in r.get("assets", [])}
                out["seed"] = out["seed"] or names.get("seed.db")
                out["seed_nfl"] = out["seed_nfl"] or names.get("seed-nfl.db")
                out["seed_nhl"] = out["seed_nhl"] or names.get("seed-nhl.db")
                if out["seed"] and out["seed_nfl"] and out["seed_nhl"]:
                    break
        except Exception:
            pass
    return out


def fetch(src: str, dest: Path, label: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    if not src.startswith(("http://", "https://")):
        shutil.copyfile(src, tmp)
    else:
        with urllib.request.urlopen(urllib.request.Request(src, headers={"User-Agent": UA["User-Agent"]}), timeout=60) as r, open(tmp, "wb") as f:
            total, got, last = int(r.headers.get("Content-Length") or 0), 0, 0.0
            while chunk := r.read(1 << 16):
                f.write(chunk)
                got += len(chunk)
                if time.time() - last > 0.5:
                    last = time.time()
                    pct = f" {got * 100 // total}%" if total else ""
                    print(f"\r  {label}: {got / 1e6:.1f} MB{pct}   ", end="", flush=True)
        print(f"\r  {label}: done ({got / 1e6:.1f} MB)        ", flush=True)
    tmp.replace(dest)


def needs_data(db: Path) -> bool:
    """True when a data file is missing or empty (opening a tab early can leave a blank file behind)."""
    if not db.exists() or db.stat().st_size < 64 * 1024:
        return True
    try:
        with sqlite3.connect(db) as c:
            return not c.execute("SELECT 1 FROM games LIMIT 1").fetchone()
    except sqlite3.Error:
        return True


def get_seed(url: str | None, db: Path, label: str, fallback: str) -> None:
    if not url or not needs_data(db):
        return
    say(f"Downloading starter {label} data (first time only)...")
    try:
        if db.exists():
            db.unlink()
        fetch(url, db, f"{label} data")
    except Exception as e:
        say(f"  Couldn't get starter {label} data ({e}); {fallback}")


# ------------------------------------------------------------------ install / update
def ensure_venv() -> None:
    if PY.exists():
        return
    say("Setting up Python (first time only)...")
    subprocess.run([str(UV), "venv", str(VENV), "--python", "3.12"], check=True)


def install_packages() -> None:
    say("Installing packages...")
    subprocess.run([str(UV), "pip", "install", "--python", str(PY), "-r", str(APP / "requirements.txt")], check=True)


PKG_MARK = HOME / "installed-requirements.txt"   # the requirements.txt that last installed cleanly


def ensure_packages() -> None:
    """Install packages whenever the app's requirements differ from the last clean install, so a failed or
    interrupted install is retried on the next start instead of being skipped."""
    reqs = APP / "requirements.txt"
    if not reqs.exists():
        return
    want = reqs.read_text(encoding="utf-8")
    if PY.exists() and PKG_MARK.exists() and PKG_MARK.read_text(encoding="utf-8") == want:
        return
    ensure_venv()
    install_packages()
    PKG_MARK.write_text(want, encoding="utf-8")


def update(cfg: dict) -> None:
    cur = installed()
    try:
        info = latest(cfg)
    except Exception as e:
        say(f"Couldn't check for updates ({e.__class__.__name__}); starting the version you have.")
        return
    if not info or not info.get("app"):
        say("No update source set up; starting the version you have.")
        return
    if info["tag"] == cur and (APP / "run.py").exists():
        say(f"SGNL {cur} is up to date.")
    else:
        say(f"Updating SGNL {cur or '(new install)'} -> {info['tag']}...")
        work = Path(tempfile.mkdtemp(prefix="sgnl-", dir=HOME))
        try:
            fetch(info["app"], work / "app.zip", "app")
            new = work / "app"
            with zipfile.ZipFile(work / "app.zip") as z:
                z.extractall(new)
            if not (new / "run.py").exists():
                raise RuntimeError("the download doesn't look like SGNL (no run.py)")
            old = HOME / "app.old"
            shutil.rmtree(old, ignore_errors=True)
            if APP.exists():
                APP.rename(old)
            new.rename(APP)
            shutil.rmtree(old, ignore_errors=True)
            ensure_packages()
            # the next start uses the newest launcher too
            if (APP / "installer" / "launcher.py").exists():
                new_l = (APP / "installer" / "launcher.py").read_bytes()
                if new_l != (HOME / "launcher.py").read_bytes():
                    (HOME / "launcher.py").write_bytes(new_l)
                    RESTART["launcher"] = True
            if (APP / "installer" / "sgnl.ico").exists():
                shutil.copyfile(APP / "installer" / "sgnl.ico", HOME / "sgnl.ico")
            VERSION_FILE.write_text(info["tag"], encoding="utf-8")
            say(f"Updated to {info['tag']}.")
        except Exception as e:
            say(f"Update failed ({e}); starting the version you have.")
            if not APP.exists() and (HOME / "app.old").exists():
                (HOME / "app.old").rename(APP)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    get_seed(info.get("seed"), DATA / "cache.db", "NBA", "SGNL will build it from NBA.com instead (slower).")
    get_seed(info.get("seed_nfl"), DATA / "nfl.db", "NFL", "the NFL tab will build it on its first refresh.")
    get_seed(info.get("seed_nhl"), DATA / "nhl.db", "NHL", "the NHL tab will build it on its first refresh.")


# ------------------------------------------------------------------ run
def port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def is_sgnl(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/settings", timeout=2) as r:
            return "kalshi" in r.read().decode()
    except Exception:
        return False


def run() -> int:
    port = PORT
    if port_open(port):
        if is_sgnl(port):
            say(f"SGNL is already running. Opening http://localhost:{port}")
            webbrowser.open(f"http://localhost:{port}")
            return 0
        port = next(p for p in range(PORT + 10, PORT + 60) if not port_open(p))
    env = dict(os.environ, SGNL_DATA=str(DATA), SGNL_VERSION=installed() or "dev", SGNL_HOME=str(HOME))
    DATA.mkdir(parents=True, exist_ok=True)
    say(f"Starting SGNL on http://localhost:{port} -- keep this window open while you use it; close it to quit.")
    extra = ["--no-browser"] if os.environ.get("SGNL_NO_BROWSER") else []
    return subprocess.call([str(PY), str(APP / "run.py"), "--port", str(port), *extra], cwd=str(APP), env=env)


def main() -> int:
    os.system("title SGNL") if os.name == "nt" else None
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    cfg = config()
    if port_open(PORT) and is_sgnl(PORT):   # already running: don't swap files under it, just show it
        say(f"SGNL is already running. Opening http://localhost:{PORT}")
        webbrowser.open(f"http://localhost:{PORT}")
        return 0
    if "--after-update" in sys.argv:
        try:
            info = latest(cfg)
        except Exception:
            info = None
        if info:
            get_seed(info.get("seed"), DATA / "cache.db", "NBA", "SGNL will build it from NBA.com instead (slower).")
            get_seed(info.get("seed_nfl"), DATA / "nfl.db", "NFL", "the NFL tab will build it on its first refresh.")
            get_seed(info.get("seed_nhl"), DATA / "nhl.db", "NHL", "the NHL tab will build it on its first refresh.")
    if "--no-update" not in sys.argv:
        update(cfg)
        if RESTART:   # this file was just replaced: let the new launcher finish the job (starter data, start-up)
            return subprocess.call([sys.executable, str(HOME / "launcher.py"), "--no-update", "--after-update"])
    if not (APP / "run.py").exists():
        say("SGNL isn't installed yet and the download didn't work. Check your internet connection and open SGNL again.")
        pause("Press Enter to close.")
        return 1
    try:
        ensure_packages()
    except Exception as e:  # noqa: BLE001
        say(f"Installing packages didn't finish ({e.__class__.__name__}). SGNL will try again next time you open it.")
    code = run()
    if code not in (0, None) and "--no-pause" not in sys.argv:
        pause(f"SGNL stopped (code {code}). Press Enter to close.")
    return code or 0


if __name__ == "__main__":
    sys.exit(main())
