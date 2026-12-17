"""Drill-down data for one leg: game log vs tonight's line + historical "edge evidence" splits.

These splits show a *tendency* (how this player has done against defenses like tonight's), not that
DK's price is wrong. The UI says so.
"""
from __future__ import annotations

import pandas as pd

from app.hitrates import STAT_COL
from app.mismatches import Context, get

TIER_TOP = 2 / 3      # defense pct >= this -> "friendly" third (good for the player)
TIER_BOTTOM = 1 / 3   # defense pct <= this -> "tough" third
SMALL_N = 5


def _split(df: pd.DataFrame, col: str, line: float, label: str) -> dict:
    n = len(df)
    return {
        "label": label,
        "n": n,
        "avg": round(float(df[col].mean()), 1) if n else None,
        "avg_min": round(float(df["min"].mean()), 1) if n else None,
        "hit_rate": round(float((df[col] > line).mean()), 3) if n else None,
        "small_sample": n < SMALL_N,
    }


def game_log_rows(logs: pd.DataFrame, market: str, line: float, n: int = 20) -> list[dict]:
    col = STAT_COL[market]
    rows = []
    for r in logs.head(n).itertuples():
        v = float(getattr(r, col))
        rows.append({"game_date": r.game_date, "opp": r.opp_abbr, "home": bool(r.home),
                     "min": round(float(r.min), 1), "value": v, "over": v > line,
                     "pts": r.pts, "reb": r.reb, "ast": r.ast, "fg3m": r.fg3m})
    return rows


def leg_evidence(ctx: Context, player_id: int, market: str, line: float, mismatch: str) -> dict:
    scorer = get(mismatch)
    logs = ctx.player_logs(player_id)
    if "pra" not in logs.columns:
        logs = logs.assign(pra=logs["pts"] + logs["reb"] + logs["ast"])
    col = STAT_COL[market]
    team = logs["team_abbr"].iloc[0] if len(logs) else None
    opp = ctx.opponent.get(team)

    dpct = scorer.defense_pcts(ctx)
    tagged = logs.assign(def_pct=logs["opp_abbr"].map(dpct))
    friendly = tagged[tagged["def_pct"] >= TIER_TOP]
    tough = tagged[tagged["def_pct"] <= TIER_BOTTOM]

    splits = [
        _split(logs, col, line, "Season, all games"),
        _split(friendly, col, line, f"vs defenses in the friendliest third for this mismatch"),
        _split(tough, col, line, f"vs defenses in the toughest third"),
    ]
    if opp:
        splits.append(_split(logs[logs["opp_abbr"] == opp], col, line, f"vs {opp} this season"))
    home_tonight = next((g["home_abbr"] == team for g in ctx.games if team in (g["home_abbr"], g["away_abbr"])), None)
    if home_tonight is not None:
        splits.append(_split(logs[logs["home"] == int(home_tonight)], col, line,
                             "Home games" if home_tonight else "Road games"))

    res = (ctx.__dict__.get("_score_cache", {}).get(mismatch) or scorer.score(ctx)).get(int(player_id))
    f, t = splits[1], splits[2]
    edge = None
    if f["n"] and t["n"]:
        edge = {
            "avg_diff": round(f["avg"] - t["avg"], 1),
            "hit_diff": round(f["hit_rate"] - t["hit_rate"], 3),
            "summary": (f"Averages {f['avg']} {market} vs friendly defenses ({f['n']} g) and "
                        f"{t['avg']} vs tough ones ({t['n']} g); clears {line} in "
                        f"{f['hit_rate']:.0%} vs {t['hit_rate']:.0%}."),
            "small_sample": f["small_sample"] or t["small_sample"],
        }
    names = ctx.players.set_index("player_id")["name"]
    return {
        "player_id": int(player_id), "player_name": names.get(int(player_id)), "team": team, "opp": opp, "market": market, "line": line,
        "mismatch": mismatch, "mismatch_label": scorer.label,
        "tonight_def_pct": dpct.get(opp),
        "game_log": game_log_rows(logs, market, line),
        "splits": splits,
        "edge": edge,
        "score": None if res is None else res.to_dict(),
        "explain": {"player_side": scorer.player_side, "defense_side": scorer.defense_side,
                    "data_source": scorer.data_source},
        "disclaimer": "Historical splits show a tendency, not proof that tonight's price is wrong.",
    }
