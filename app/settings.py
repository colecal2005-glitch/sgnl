"""Per-user settings: API keys and preferences.

Looked up in this order: environment variable, then settings.json in the data folder (what the in-app
Settings screen writes), then a .env file in the project root (the original developer setup).
The data folder is SGNL_DATA when the desktop launcher runs the app, else <project>/data. Updates replace
the code folder only, so settings, the Kalshi key and your positions survive them.
"""
from __future__ import annotations

import json
import os
import threading

from app.config import DATA_DIR, ROOT

SETTINGS_PATH = DATA_DIR / "settings.json"
KEY_PATH = DATA_DIR / "kalshi_key.pem"
_lock = threading.Lock()


def _file() -> dict:
    try:
        return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _dotenv(name: str) -> str | None:
    env = ROOT / ".env"
    if not env.exists():
        return None
    for line in env.read_text().splitlines():
        k, _, val = line.partition("=")
        if k.strip() == name and val.strip():
            return val.split("#", 1)[0].strip().strip('"').strip("'") or None
    return None


def get(name: str, default: str | None = None) -> str | None:
    v = os.environ.get(name)
    if v and v.strip():
        return v.strip()
    v = _file().get(name)
    if isinstance(v, str) and v.strip():
        return v.strip()
    return _dotenv(name) or default


def save(updates: dict) -> None:
    """Merge into settings.json. A value of None or "" removes that setting."""
    with _lock:
        cur = _file()
        for k, v in updates.items():
            if v is None or (isinstance(v, str) and not v.strip()):
                cur.pop(k, None)
            else:
                cur[k] = v.strip() if isinstance(v, str) else v
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cur, indent=2), encoding="utf-8")
        tmp.replace(SETTINGS_PATH)


def source(name: str) -> str | None:
    """Where a setting comes from: env | app | dotenv | None (for the Settings screen)."""
    if (os.environ.get(name) or "").strip():
        return "env"
    if isinstance(_file().get(name), str) and _file()[name].strip():
        return "app"
    return "dotenv" if _dotenv(name) else None
