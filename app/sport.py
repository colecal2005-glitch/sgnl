"""Which sport a request (or a background job) is working on: "nba" (default), "nfl" or "nhl".

The two sports share all the app code (edges, the sheet, the track record, positions) and keep their
data apart: each sport has its own SQLite file (store.connect picks it), its own signal registry, its own
data refresh and its own live feed. Code asks `sport.get()`; the API sets it per request from ?sport=,
and the background loops wrap each sport's turn in `with sport.use("nfl"):`.
"""
from __future__ import annotations

import contextvars
from contextlib import contextmanager
from dataclasses import dataclass

SPORTS = ("nba", "nfl", "nhl")
_current: contextvars.ContextVar[str] = contextvars.ContextVar("sport", default="nba")


def get() -> str:
    return _current.get()


def is_nfl() -> bool:
    return _current.get() == "nfl"


def is_nhl() -> bool:
    """Hockey plays most nights like the NBA: a slate is one date, so the NBA's date paths apply."""
    return _current.get() == "nhl"


def set_(name: str):
    if name not in SPORTS:
        raise ValueError(f"unknown sport {name!r}; choose from {', '.join(SPORTS)}")
    return _current.set(name)


@contextmanager
def use(name: str):
    tok = set_(name)
    try:
        yield
    finally:
        _current.reset(tok)


@dataclass(frozen=True)
class Tuning:
    """The few numbers that differ by sport. NBA values are exactly the ones app/config.py always had."""
    baseline_games: int          # "his usual" = average of this many recent games
    recent_n: int                # the "last 20" form window, in games
    recent_label: str            # how the UI names that window
    min_role: float              # legs need this much L10 playing time (NBA minutes / NFL offensive snap % /
                                 # NHL time on ice, minutes)
    stale_days: int              # flag a player who hasn't played in this long


TUNING = {
    "nba": Tuning(baseline_games=10, recent_n=20, recent_label="Last 20", min_role=15, stale_days=7),
    # NFL: one game a week, this season only (the user's call: last season's roles and teams are too different).
    "nfl": Tuning(baseline_games=8, recent_n=20, recent_label="This season", min_role=35, stale_days=16),
    # NHL: 82 games, a usual of 10 like the backtest (scripts/nhl_backtest.py); 10+ minutes a night
    "nhl": Tuning(baseline_games=10, recent_n=20, recent_label="Last 20", min_role=10, stale_days=8),
}


def tuning() -> Tuning:
    return TUNING[get()]
