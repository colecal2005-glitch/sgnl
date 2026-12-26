"""NHL cautions: situations that pushed hit rates DOWN in every season of the backtest (scripts/nhl_backtest.py),
applied in full (a signal's boost gets half its measured effect; a caution gets all of it, as for the NFL):

  own_b2b      his team played last night (skaters: fewer points, assists, goals, PP points)
  home_saves   a goalie at home faces fewer shots than on the road
  weak_offense the other team scores the fewest goals: fewer shots for his goalie to stop
  outshoot     his own team takes the most shots: the puck lives in the other end
  home_blocks  shot blockers get fewer blocks at home (road scorers count more of them)
  rink_blocks  ...and in the rinks that count the most shots (blocks go to shots instead)

Values are log-odds around his expected hit rate. Only bet types where the effect pointed the same way
in every season with z <= -2 are kept; the rest of the backtest's rows are in docs/nhl_backtest.json.
"""
from __future__ import annotations

import json
import math
from types import SimpleNamespace

from app.config import ROOT

MAX_TOTAL = -0.8
SPECS = {   # key: (backtest signal, label, why, applies(ctx, player row, market) -> detail or None)
    "own_b2b": ("own_b2b", "Back-to-back", "Skaters on the second night of a back-to-back score less."),
    "home_saves": ("home", "Goalie at home", "Home goalies face fewer shots than road goalies."),
    "weak_offense": ("opp_weak_o", "Weak offense", "Teams that score the least also shoot the least."),
    "outshoot": ("own_strong_o", "His team outshoots", "When his team has the puck, his goalie has less to do."),
    "home_blocks": ("home", "Home ice (blocks)", "Shot blockers get credited with fewer blocks at home."),
    "rink_blocks": ("rink_high", "Generous rink (blocks)", "Rinks that count the most shots credit fewer blocks."),
}
MARKETS_FOR = {"own_b2b": {"goals", "ast", "pts", "ppp", "sog"}, "home_saves": {"saves"}, "weak_offense": {"saves"},
               "outshoot": {"saves"}, "home_blocks": {"blk"}, "rink_blocks": {"blk"}}


def _lifts() -> dict[str, dict[str, float]]:
    try:
        rows = json.loads((ROOT / "docs" / "nhl_backtest.json").read_text())["summary"]
    except Exception:  # noqa: BLE001
        return {}
    bt = {(r["signal"], r["market"]): r for r in rows}
    out: dict[str, dict[str, float]] = {}
    for key, (sig, _, _) in SPECS.items():
        for m in MARKETS_FOR[key]:
            r = bt.get((sig, m))
            if not r or not r.get("same_way") or (r.get("resid_z") or 0) > -2 or (r.get("resid_lift_pts") or 0) >= 0:
                continue
            p = min(max(r["exp_on"], 0.05), 0.95)
            q = min(max(p + r["resid_lift_pts"] / 100, 0.02), 0.95)
            out.setdefault(key, {})[m] = round(math.log(q / (1 - q)) - math.log(p / (1 - p)), 3)
    return out


LIFTS = _lifts()


def for_player(ctx, player_id: int, market: str) -> list[dict]:
    """[{key, label, why, lift, detail}] that apply to this player tonight, for this bet type."""
    p = ctx.player_index
    if int(player_id) not in p.index:
        return []
    team = p.at[int(player_id), "team_abbr"]
    opp = ctx.opponent.get(team)
    out = []

    def add(key, detail):
        v = LIFTS.get(key, {}).get(market)
        if v:
            out.append({"key": key, "label": SPECS[key][1], "why": SPECS[key][2], "lift": v, "detail": detail,
                        "measured": "2024-2027"})
    T = ctx.teams
    if ctx.b2b.get(team):
        add("own_b2b", f"{team} played last night")
    if ctx.home_of.get(team) == 1:
        add("home_saves", f"{team} is at home")
        add("home_blocks", f"{team} is at home")
    if opp and len(T) and opp in T.index and T.at[opp, "gf_pct"] <= 1 / 3:
        add("weak_offense", f"{opp} scores {T.at[opp, 'gf']:.1f} goals a game (bottom third)")
    if len(T) and team in T.index and T.at[team, "sf_pct"] >= 2 / 3:
        add("outshoot", f"{team} takes {T.at[team, 'sf']:.1f} shots a game (top third)")
    if market == "blk":
        from app.nhl.signals import _rink
        got = _rink(ctx, SimpleNamespace(team_abbr=team, player_id=int(player_id)))
        if got and got[0]:
            add("rink_blocks", got[1])
    return out


def total(cautions: list[dict]) -> float:
    return max(MAX_TOTAL, sum(c["lift"] for c in cautions))
