"""Shared player-name normalization and matching (NBA.com, injury PDF, DraftKings)."""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

OVERRIDES_PATH = Path(__file__).resolve().parent / "data" / "name_overrides.json"
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


def norm_name(s: str) -> str:
    """'Dereck Lively II' -> 'dereck lively'; 'Nikola Jokić' -> 'nikola jokic'."""
    if not s:
        return ""
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).lower()
    s = re.sub(r"[.'’`,]", "", s)   # drop apostrophes/periods/commas: De'Aaron -> deaaron
    s = s.replace("-", " ")               # hyphens separate name parts
    parts = [p for p in s.split() if p not in SUFFIXES]
    return " ".join(parts)


def load_overrides() -> dict[str, str]:
    """Raw source name -> NBA official full name, from app/data/name_overrides.json."""
    try:
        return json.loads(OVERRIDES_PATH.read_text(encoding="utf-8")) or {}
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def match_player(raw_name: str, candidates: dict[str, int],
                 overrides: dict[str, str] | None = None) -> int | None:
    """candidates: norm_name(official name) -> player_id."""
    if not raw_name:
        return None
    ov = load_overrides() if overrides is None else overrides
    if raw_name in ov:
        pid = candidates.get(norm_name(ov[raw_name]))
        if pid is not None:
            return pid
    key = norm_name(raw_name)
    if key in candidates:
        return candidates[key]
    parts = key.split()
    if len(parts) < 2:
        return None
    first_init, last = parts[0][0], parts[-1]
    hits = {pid for k, pid in candidates.items()
            if (kp := k.split()) and len(kp) >= 2 and kp[-1] == last and kp[0][0] == first_init}
    return hits.pop() if len(hits) == 1 else None


def player_index(team_abbrs: list[str] | None = None) -> dict[str, int]:
    """norm_name(name) -> player_id from the players table (optionally limited to teams)."""
    from app import store
    if team_abbrs:
        qs = ",".join("?" * len(team_abbrs))
        rows = store.query(f"SELECT player_id, name FROM players WHERE team_abbr IN ({qs})",
                           tuple(team_abbrs))
    else:
        rows = store.query("SELECT player_id, name FROM players")
    return {norm_name(r["name"]): r["player_id"] for r in rows if r["name"]}
