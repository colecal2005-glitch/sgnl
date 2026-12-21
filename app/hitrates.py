"""Hit rates against tonight's line: share of last N games played with stat STRICTLY above the line."""
from __future__ import annotations

from datetime import date

import pandas as pd


STAT_COL = {"pts": "pts", "reb": "reb", "ast": "ast", "3pm": "fg3m", "pra": "pra",
            # NFL (app/nfl): its game_logs carry one column per bet type
            "pass_yds": "pass_yds", "pass_td": "pass_td", "rush_yds": "rush_yds", "rec_yds": "rec_yds",
            "rec": "rec", "rr_yds": "rr_yds", "td": "td"}
WINDOWS = (5, 10, 20)


def hit_rates(logs: pd.DataFrame, market: str, line: float, today: str | None = None) -> dict:
    """logs: one player's games, newest first, DNPs excluded (must contain pts/reb/ast/fg3m).

    Returns {"l5": .8, "l5_n": 5, "l10": ..., "l20": ..., "last20": [newest..oldest values], "small_sample": bool, "avg_min_l10": float}.
    Rate is computed on what's available if fewer than N games.
    """
    if "pra" not in logs.columns and "pts" in logs.columns:
        logs = logs.assign(pra=logs["pts"] + logs["reb"] + logs["ast"])
    from app import sport
    stale_days = sport.tuning().stale_days
    vals = logs[STAT_COL[market]].tolist()
    out: dict = {}
    for n in WINDOWS:
        window = vals[:n]
        out[f"l{n}_n"] = len(window)
        out[f"l{n}"] = (sum(v > line for v in window) / len(window)) if window else None
    out["last20"] = [round(float(v), 1) for v in vals[:20]]   # newest first; the UI colors each vs the line
    out["last20_ids"] = [str(g) for g in logs["game_id"].head(20)] if "game_id" in logs else []
    out["small_sample"] = len(vals) < max(WINDOWS)
    out["avg_min_l10"] = float(logs["min"].head(10).mean()) if len(logs) else 0.0
    out["last_game_date"] = str(logs["game_date"].iloc[0]) if len(logs) and "game_date" in logs else None
    if out["last_game_date"] and today:
        out["days_since_last"] = (date.fromisoformat(today) - date.fromisoformat(out["last_game_date"])).days
    else:
        out["days_since_last"] = None
    out["stale"] = bool(out["days_since_last"] is not None and out["days_since_last"] > stale_days)
    return out


def use_last_played(hr: dict, ctx, player_id: int, today: str | None) -> dict:
    """NFL: the model's games can leave out his most recent ones (lineup changes); "hasn't played in N days"
    must still count from the last game he actually played."""
    lp = getattr(ctx, "last_played", None)
    if lp is None:
        return hr
    last = lp(player_id)
    hr["last_game_date"] = last
    hr["days_since_last"] = (date.fromisoformat(today) - date.fromisoformat(last)).days if last and today else None
    from app import sport
    hr["stale"] = bool(hr["days_since_last"] is not None and hr["days_since_last"] > sport.tuning().stale_days)
    return hr
