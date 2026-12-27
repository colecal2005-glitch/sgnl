"""Open an NBA.com game in Google Chrome, whatever the default browser is: NBA TV / League Pass is signed in
there. Only NBA.com addresses are opened, and the user signs in to NBA.com in Chrome themselves."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# Only these: a game page (away-vs-home-gameId) or NBA.com's watch pages.
_OK = re.compile(r"^https://www\.nba\.com/(game/[a-z]{3}-vs-[a-z]{3}-\d{10}|watch(/[a-z0-9-]+)?)/?$")


def allowed(url: str) -> bool:
    return bool(_OK.match(url or ""))


def find_chrome() -> str | None:
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
            if base:
                p = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
                if p.is_file():
                    return str(p)
        try:
            import winreg
            for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    with winreg.OpenKey(root, r"Software\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe") as k:
                        p = winreg.QueryValue(k, None)
                        if p and Path(p).is_file():
                            return p
                except OSError:
                    pass
        except ImportError:
            pass
        return None
    if sys.platform == "darwin":
        p = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        return p if Path(p).is_file() else None
    return shutil.which("google-chrome") or shutil.which("google-chrome-stable") or shutil.which("chromium")


EXTENSION = Path(__file__).resolve().parent.parent / "extension" / "nba-windowed-fullscreen"


def show_extension() -> dict:
    """Opens the windowed-fullscreen extension's folder in Explorer / Finder so it can be loaded in Chrome."""
    if not (EXTENSION / "manifest.json").is_file():
        return {"ok": False, "message": "The extension folder is missing from this copy of SGNL."}
    try:
        if sys.platform == "win32":
            os.startfile(str(EXTENSION))  # noqa: S606 - our own folder, fixed path
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(EXTENSION)])
        else:
            subprocess.Popen(["xdg-open", str(EXTENSION)])
    except OSError:
        pass
    return {"ok": True, "path": str(EXTENSION)}


def _int(v, lo: int, hi: int) -> int | None:
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return None


def open_in_chrome(url: str, w=None, h=None, x=None, y=None) -> dict:
    if not allowed(url):
        return {"ok": False, "message": "Only NBA.com game and watch pages open from here."}
    exe = find_chrome()
    if not exe:
        return {"ok": False, "chrome": False, "message": "Google Chrome isn't installed on this computer."}
    # An app-style window (no tabs or address bar) on your normal Chrome profile, so the NBA.com sign-in sticks.
    args = [exe, f"--app={url}"]
    w, h, x, y = _int(w, 480, 4000), _int(h, 320, 3000), _int(x, -4000, 8000), _int(y, -2000, 4000)
    if w and h:
        args.append(f"--window-size={w},{h}")
    if x is not None and y is not None:
        args.append(f"--window-position={x},{y}")
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     close_fds=True, creationflags=flags if sys.platform == "win32" else 0)
    return {"ok": True, "chrome": True}
