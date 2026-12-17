"""Registry of the 7 mismatch scorers, keyed by the API's mismatch id."""
from __future__ import annotations

from app.mismatches.base import Context, Scorer, ScoreResult  # noqa: F401

ORDER = ["pnr", "roll", "rim", "three", "reb", "defout", "usage"]


def registry() -> dict[str, Scorer]:
    from app.mismatches.playtype import PNR, ROLL
    from app.mismatches.shotloc import RIM, THREE
    from app.mismatches.size_personnel import DEFOUT, REB, USAGE

    found = {s.key: s for s in (PNR, ROLL, RIM, THREE, REB, DEFOUT, USAGE)}
    return {k: found[k] for k in ORDER}


def get(key: str) -> Scorer:
    reg = registry()
    if key not in reg:
        raise KeyError(f"unknown mismatch {key!r}; choose from {', '.join(ORDER)}")
    return reg[key]
