"""Registry of the mismatch scorers (brief's 7 + extras), keyed by the API's mismatch id."""
from __future__ import annotations

from app.mismatches.base import Context, Scorer, ScoreResult  # noqa: F401

ORDER = ["pnr", "roll", "rim", "three", "reb", "defout", "usage",
         "pace", "playmaker", "iso", "transition", "post"]


def registry() -> dict[str, Scorer]:
    from app.mismatches.playtype import PNR, ROLL
    from app.mismatches.shotloc import RIM, THREE
    from app.mismatches.size_personnel import DEFOUT, REB, USAGE
    from app.mismatches.extra import ISO, PACE, PLAYMAKER, POST, TRANSITION

    found = {s.key: s for s in (PNR, ROLL, RIM, THREE, REB, DEFOUT, USAGE,
                                PACE, PLAYMAKER, ISO, TRANSITION, POST)}
    return {k: found[k] for k in ORDER}


def get(key: str) -> Scorer:
    reg = registry()
    if key not in reg:
        raise KeyError(f"unknown mismatch {key!r}; choose from {', '.join(ORDER)}")
    return reg[key]
