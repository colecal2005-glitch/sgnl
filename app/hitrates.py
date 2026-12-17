"""Hit rates against tonight's line: share of last N games played with stat STRICTLY above the line."""
from __future__ import annotations

import pandas as pd

STAT_COL = {"pts": "pts", "reb": "reb", "ast": "ast", "3pm": "fg3m", "pra": "pra"}
WINDOWS = (5, 10, 20)


def hit_rates(logs: pd.DataFrame, market: str, line: float) -> dict:
    """logs: one player's games, newest first, DNPs excluded (must contain pts/reb/ast/fg3m).

    Returns {"l5": .8, "l5_n": 5, "l10": ..., "l20": ..., "small_sample": bool, "avg_min_l10": float}.
    Rate is computed on what's available if fewer than N games.
    """
    if "pra" not in logs.columns:
        logs = logs.assign(pra=logs["pts"] + logs["reb"] + logs["ast"])
    vals = logs[STAT_COL[market]].tolist()
    out: dict = {}
    for n in WINDOWS:
        window = vals[:n]
        out[f"l{n}_n"] = len(window)
        out[f"l{n}"] = (sum(v > line for v in window) / len(window)) if window else None
    out["small_sample"] = len(vals) < max(WINDOWS)
    out["avg_min_l10"] = float(logs["min"].head(10).mean()) if len(logs) else 0.0
    return out
