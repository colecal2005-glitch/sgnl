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


def _split(df: pd.DataFrame, col: str, line: float, label: str, under: bool = False) -> dict:
    n = len(df)
    won = (df[col] < line) if under else (df[col] > line)
    return {
        "label": label,
        "n": n,
        "avg": round(float(df[col].mean()), 1) if n else None,
        "avg_min": round(float(df["min"].mean()), 1) if n else None,
        "hit_rate": round(float(won.mean()), 3) if n else None,     # share that won THIS side
        "small_sample": n < SMALL_N,
    }


def game_log_rows(logs: pd.DataFrame, market: str, line: float, n: int = 20) -> list[dict]:
    col = STAT_COL[market]
    rows = []
    for r in logs.head(n).itertuples():
        v = float(getattr(r, col))
        row = {"game_date": r.game_date, "opp": r.opp_abbr, "home": bool(r.home),
               "min": round(float(r.min), 1), "value": v, "over": v > line}
        for k in ("pts", "reb", "ast", "fg3m", "pass_yds", "pass_td", "rush_yds", "rec_yds", "rec", "td", "week"):
            if hasattr(r, k):
                x = getattr(r, k)
                row[k] = None if pd.isna(x) else (int(x) if k == "week" else float(x))
        rows.append(row)
    return rows


def leg_evidence(ctx: Context, player_id: int, market: str, line: float, mismatch: str,
                 over_odds: float | None = None, side: str = "over") -> dict:
    """side="under": the No pick (app/unders.py); over_odds is then the Under's price, similar games are the
    toughest third of matchups, and every 'hit' counts games he stayed under."""
    from app import store
    from app.edge import STAT_NAME, edge_for, with_usual

    scorer = get(mismatch)
    logs = ctx.player_logs_for(player_id, market) if hasattr(ctx, "player_logs_for") else ctx.player_logs(player_id)
    from app.hitrates import add_derived
    logs = add_derived(logs)
    col = STAT_COL[market]
    team = logs["team_abbr"].iloc[0] if len(logs) else None
    opp = ctx.opponent.get(team)
    under = side == "under"
    price_col = "under_odds" if under else "over_odds"
    if over_odds is None:
        row = store.query(f"SELECT {price_col} AS p FROM props WHERE player_id=? AND market=? AND line=? AND {price_col} IS NOT NULL "
                          "ORDER BY COALESCE(is_alt,0) LIMIT 1", (int(player_id), market, float(line)))
        over_odds = row[0]["p"] if row else -110

    if under:
        from app.unders import under_edge
        edge = under_edge(ctx, scorer, player_id, market, line, over_odds)
    else:
        edge = edge_for(ctx, scorer, player_id, market, line, over_odds)
    similar_ids = set(edge.get("similar_game_ids") or [])
    sim = logs[logs["game_id"].isin(similar_ids)]
    other = logs[~logs["game_id"].isin(similar_ids)]

    splits = [
        _split(logs, col, line, "All games this season", under=under),
        {**_split(sim, col, line, (lambda t: t[:1].upper() + t[1:])(edge.get("similar_label") or "similar games"), under=under), "similar": True},
        _split(other, col, line, "All other games", under=under),
    ]
    if opp:
        splits.append(_split(logs[logs["opp_abbr"] == opp], col, line,
                             f"vs {opp}" + ("" if "week" in logs.columns else " this season"), under=under))
    home_tonight = next((g["home_abbr"] == team for g in ctx.games if team in (g["home_abbr"], g["away_abbr"])), None)
    if home_tonight is not None:
        splits.append(_split(logs[logs["home"] == int(home_tonight)], col, line,
                             "Home games" if home_tonight else "Road games", under=under))

    # game log with each game's pre-game "usual" and whether it was a game like tonight
    u = with_usual(logs, market).set_index("game_id")
    # NFL: show every game he played, marking the ones the model left out because the lineup differed
    shown = ctx.raw_player_logs(player_id) if hasattr(ctx, "raw_player_logs") else logs
    kept_ids = set(logs["game_id"])
    glog = game_log_rows(shown, market, line)
    flag = None
    if hasattr(ctx, "raw_player_logs"):
        from app.nfl.gameflags import for_game
        flag = for_game
    for g, r, rd in zip(glog, shown.head(len(glog)).itertuples(), shown.head(len(glog)).to_dict("records")):
        g["similar"] = r.game_id in similar_ids
        if flag:
            g["flags"] = flag(ctx, rd)
        g["left_out"] = r.game_id not in kept_ids
        uv = u["usual"].get(r.game_id)
        g["usual"] = None if uv is None or uv != uv else round(float(uv), 1)

    res = (ctx.__dict__.get("_score_cache", {}).get(mismatch) or scorer.score(ctx)).get(int(player_id))
    names = ctx.players.set_index("player_id")["name"]
    stat = STAT_NAME[market]
    from app.defense import defense_profile, signal_plots, signals_both_sides
    try:
        defense = defense_profile(ctx, opp, market, player_id)
    except Exception:  # noqa: BLE001  (extra context only: never break the drawer)
        defense = None
    try:
        sides = signals_both_sides(ctx, player_id, market)
    except Exception:  # noqa: BLE001
        sides = None
    try:
        plots = signal_plots(ctx, player_id, market, line, opp, mismatch, sides)
    except Exception:  # noqa: BLE001
        plots = []
    return {
        "player_id": int(player_id), "player_name": names.get(int(player_id)), "team": team, "opp": opp,
        "market": market, "stat_name": stat, "line": line, "over_odds": over_odds, "side": "under" if under else "over",
        "mismatch": mismatch, "mismatch_label": scorer.label, "mismatch_plain": scorer.plain,
        "tonight_def_pct": scorer.defense_pcts(ctx).get(opp),
        "edge": edge,
        "lineup": edge.get("lineup"),
        "game_log": glog,
        "splits": splits,
        "score": None if res is None else res.to_dict(),
        "defense": defense,
        "sides": sides,
        "plots": plots,
        "explain": {"player_side": scorer.player_side, "defense_side": scorer.defense_side,
                    "data_source": scorer.data_source},
        "disclaimer": ("This is a pattern in past games, not a guarantee. Small samples swing a lot, and the "
                       "sportsbook's price already reflects plenty of what we can see."),
    }
