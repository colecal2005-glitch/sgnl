"""Registry of the mismatch scorers (brief's 7 + extras), keyed by the API's mismatch id.

The NBA scorers live here; the NFL's live in app/nfl/signals.py. registry() / get() / order() /
context() answer for the current sport (app/sport.py), so the rest of the app doesn't care which.
"""
from __future__ import annotations

from app import sport
from app.mismatches.base import Context, Scorer, ScoreResult  # noqa: F401

ORDER = ["pnr", "roll", "rim", "three", "reb", "defout", "usage",
         "pace", "playmaker", "iso", "transition", "post",
         "steal", "block", "stuff"]


def _nba_registry() -> dict[str, Scorer]:
    from app.mismatches.playtype import PNR, ROLL
    from app.mismatches.shotloc import RIM, THREE
    from app.mismatches.size_personnel import DEFOUT, REB, USAGE
    from app.mismatches.extra import ISO, PACE, PLAYMAKER, POST, TRANSITION
    from app.mismatches.hustle import BLOCK, STEAL, STUFF

    found = {s.key: s for s in (PNR, ROLL, RIM, THREE, REB, DEFOUT, USAGE,
                                PACE, PLAYMAKER, ISO, TRANSITION, POST, STEAL, BLOCK, STUFF)}
    return {k: found[k] for k in ORDER}


def order() -> list[str]:
    """Signal keys for the current sport, in display order."""
    if sport.is_nfl():
        from app.nfl.signals import ORDER as NFL_ORDER
        return list(NFL_ORDER)
    if sport.is_nhl():
        from app.nhl.signals import ORDER as NHL_ORDER
        return list(NHL_ORDER)
    return list(ORDER)


def registry() -> dict[str, Scorer]:
    if sport.is_nfl():
        from app.nfl.signals import registry as nfl_registry
        return nfl_registry()
    if sport.is_nhl():
        from app.nhl.signals import registry as nhl_registry
        return nhl_registry()
    return _nba_registry()


def get(key: str) -> Scorer:
    reg = registry()
    if key not in reg:
        raise KeyError(f"unknown mismatch {key!r}; choose from {', '.join(reg)}")
    return reg[key]


def context(date_et: str | None = None) -> Context:
    """The data context for the current sport's slate (NBA: a day; NFL: a week, keyed by its first game day)."""
    if sport.is_nfl():
        from app.nfl.context import NFLContext
        return NFLContext(date_et)
    if sport.is_nhl():
        from app.nhl.context import NHLContext
        return NHLContext(date_et)
    return Context(date_et)


def markets() -> list[str]:
    """Bet types for the current sport."""
    if sport.is_nfl():
        from app.nfl.signals import MARKETS
        return list(MARKETS)
    if sport.is_nhl():
        from app.nhl.signals import MARKETS as NHL_MARKETS
        return list(NHL_MARKETS)
    return ["pts", "reb", "ast", "3pm", "pra", "stl", "blk", "dd2", "td3"]
