"""Hit rates against tonight's line: share of last N games played with stat STRICTLY above the line."""
from __future__ import annotations

from datetime import date

import pandas as pd


STAT_COL = {"pts": "pts", "reb": "reb", "ast": "ast", "3pm": "fg3m", "pra": "pra",
            "stl": "stl", "blk": "blk", "dd2": "dd2", "td3": "td3",   # dd2/td3: 1 if he got one, else 0
            # NFL (app/nfl): its game_logs carry one column per bet type
            "pass_yds": "pass_yds", "pass_td": "pass_td", "rush_yds": "rush_yds", "rec_yds": "rec_yds",
            "rec": "rec", "rr_yds": "rr_yds", "td": "td",
            # NHL (app/nhl): pts / ast / blk reuse the NBA keys (points, assists, blocked shots)
            "goals": "goals", "sog": "sog", "ppp": "ppp", "saves": "saves"}
WINDOWS = (5, 10, 20)
# Yes/No bets stored as Over 0.5 (the stat is 1 when it happened).
YES_NO = {"dd2", "td3"}


def add_derived(df: pd.DataFrame) -> pd.DataFrame:
    """NBA box-score logs + pra, dd2 (double-double: 10+ in two of pts/reb/ast/stl/blk) and td3 (three)."""
    if "pts" not in df.columns or "reb" not in df.columns or {"pra", "dd2", "td3"} <= set(df.columns):
        return df
    df = df.copy()
    if "pra" not in df.columns:
        df["pra"] = df["pts"] + df["reb"] + df["ast"]
    if "dd2" not in df.columns:
        cats = [c for c in ("pts", "reb", "ast", "stl", "blk") if c in df.columns]
        tens = sum((df[c].fillna(0) >= 10).astype(int) for c in cats)
        df["dd2"] = (tens >= 2).astype(int)
        df["td3"] = (tens >= 3).astype(int)
    return df


def hit_rates(logs: pd.DataFrame, market: str, line: float, today: str | None = None) -> dict:
    """logs: one player's games, newest first, DNPs excluded (must contain pts/reb/ast/fg3m).

    Returns {"l5": .8, "l5_n": 5, "l10": ..., "l20": ..., "last20": [newest..oldest values], "small_sample": bool, "avg_min_l10": float}.
    Rate is computed on what's available if fewer than N games.
    """
    logs = add_derived(logs)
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
