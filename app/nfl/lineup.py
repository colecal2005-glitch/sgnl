"""Usage in and out: does each of his past games look like this week's lineup?

In the NFL a player's numbers move most when a teammate who gets a big share of the ball comes or goes.
A receiver who caught 9 a game while the team's top target was hurt is not a 9-catch receiver once that
teammate is back. So before any signal is scored, his games are matched to this week's lineup:

- teammate BACK: a key teammate is expected to play this week but missed some of his games this season,
  and his numbers for this bet type spiked in those games (25%+ above his other games, and at least
  10 yards / 1 catch / 0.2 TDs more). Those games are left out (his usual, his last 20, the similar games,
  the hit rates), as long as 6+ remain. Measured on 2023-2025 (scripts/nfl_cautions.py): in exactly those
  cases leaving them out predicts his next game better for every skill-player bet type; when his numbers
  didn't spike, or for QBs, it made predictions worse, so those games stay in.
- teammate OUT: a key teammate is out this week. If he has 4+ games without him this season, only those
  games are used. With fewer, nobody knows the new usage yet: the edge pulls our chance halfway to the market
  and the card says so.

Key teammate: this season's share on his current team of 18%+ of targets or 40%+ of carries (2+ games), or
the starting QB (60%+ of the team's pass attempts over its last 4 games).
Expected to play: not Out / Doubtful, and he played the team's last game, has a prop line posted this week,
or is on the report as Questionable. Anyone else (a player on IR drops off the report) counts as still out,
which is what his recent games already reflect.
"""
from __future__ import annotations

import pandas as pd

from app import store

KEY_TGT, KEY_CARRY, QB_SHARE = 0.18, 0.40, 0.60
SPIKE_RATIO = 1.25
SPIKE_MIN = {"rec": 1.0, "td": 0.2, "pass_td": 0.3}      # everything else: 10 yards
MIN_KEEP = 6           # leave "teammate back" games out only if this many games remain
MIN_WITHOUT = 4        # games without an out teammate needed to model the new usage
UNCERTAIN_PULL = 0.5   # how far our chance moves to the market when the new usage is unknown


def pidx(ctx) -> pd.DataFrame:
    """players indexed by player_id (cached on NFLContext)."""
    p = getattr(ctx, "player_index", None)
    return p if isinstance(p, pd.DataFrame) else ctx.players.set_index("player_id")


def _cache(ctx) -> dict:
    return ctx.__dict__.setdefault("_lineup", {})


def _cur(ctx) -> pd.DataFrame:
    c = _cache(ctx)
    if "cur" not in c:
        L = ctx.logs
        c["cur"] = L[L["season"] == L["season"].max()] if len(L) else L
    return c["cur"]


def _with_props(ctx) -> set[int]:
    c = _cache(ctx)
    if "props" not in c:
        ids = [g["game_id"] for g in ctx.games]
        rows = store.query(f"SELECT DISTINCT player_id FROM props WHERE player_id IS NOT NULL AND game_id IN "
                           f"({','.join('?' * len(ids))})", tuple(ids)) if ids else []
        c["props"] = {int(r["player_id"]) for r in rows}
    return c["props"]


def expected(ctx, pid: int, team: str) -> str:
    """'in' (expected to play), 'out', or 'unknown' (missing lately with no word: treat as still out)."""
    st = ctx.status.get(int(pid))
    if st in ("Out", "Doubtful"):
        return "out"
    cur = _cur(ctx)
    t = cur[cur["team_abbr"] == team]
    if len(t):
        last = t["game_date"].max()
        if ((t["game_date"] == last) & (t["player_id"] == int(pid))).any():
            return "in"
    if int(pid) in _with_props(ctx) or st in ("Questionable", "Probable"):
        return "in"
    return "unknown"


def key_mates(ctx, team: str) -> list[dict]:
    """This season's key players on `team`: who, role, share, and the team games he missed since joining."""
    c = _cache(ctx).setdefault("mates", {})
    if team in c:
        return c[team]
    cur = _cur(ctx)
    t = cur[cur["team_abbr"] == team]
    out: list[dict] = []
    if not len(t):
        c[team] = out
        return out
    now = pidx(ctx)["team_abbr"]
    names = pidx(ctx)["name"]
    tot = t.groupby("game_id")[["targets", "carries", "pass_att"]].sum()
    dates = t.groupby("game_id")["game_date"].first()
    agg = t.groupby("player_id").agg(targets=("targets", "sum"), carries=("carries", "sum"),
                                     games=("game_id", "nunique"), pos=("position", "first"))
    played = t.groupby("player_id")["game_id"].apply(set)
    for pid, r in agg.iterrows():
        pid = int(pid)
        if now.get(pid) != team or r["games"] < 2:
            continue                                     # traded away / barely played
        gids = played[pid]
        tt, tc = tot.loc[list(gids), "targets"].sum(), tot.loc[list(gids), "carries"].sum()
        tgt = r["targets"] / tt if tt else 0.0
        car = r["carries"] / tc if tc else 0.0
        role = "target" if tgt >= KEY_TGT else ("carry" if car >= KEY_CARRY else None)
        if role:
            out.append({"player_id": pid, "role": role, "share": float(tgt if role == "target" else car)})
    # the starting QB: most of the team's attempts over its last 4 games
    recent = dates.sort_values().tail(4).index
    qb = t[t["game_id"].isin(recent) & (t["position"] == "QB")].groupby("player_id")["pass_att"].sum()
    if len(qb):
        top = int(qb.idxmax())
        att = tot.loc[recent, "pass_att"].sum()
        if att and qb.max() / att >= QB_SHARE and now.get(top) == team:
            out = [m for m in out if m["player_id"] != top]
            out.append({"player_id": top, "role": "qb", "share": float(qb.max() / att)})
    for m in out:
        mine = t[t["player_id"] == m["player_id"]]
        first = mine["game_date"].min()
        m["name"] = names.get(m["player_id"], str(m["player_id"]))
        m["absent"] = {g for g, d in dates.items() if d >= first} - played[m["player_id"]]
        m["status"] = expected(ctx, m["player_id"], team)
    c[team] = out
    return out


def model_logs(ctx, pid: int, raw: pd.DataFrame, exempt_roles: frozenset = frozenset(),
               market: str | None = None) -> tuple[pd.DataFrame, dict]:
    """(his games that match this week's lineup, what was changed). exempt_roles: out-teammate roles the
    signal itself is about (key teammate out), which it compares with and without instead. market: the bet
    type, for the teammate-back spike test (None: no teammate-back filtering)."""
    pos = pidx(ctx)["team_abbr"]
    team = pos.get(int(pid))
    info: dict = {}
    if not team or not len(raw):
        return raw, info
    mates = [m for m in key_mates(ctx, team) if m["player_id"] != int(pid)]
    logs = raw
    back = [m for m in mates if m["status"] == "in" and m["absent"] & set(raw["game_id"])]
    is_qb = (raw["position"].iloc[0] == "QB") if "position" in raw else False
    if back and market and market in raw and not is_qb:
        drop = set().union(*(m["absent"] for m in back)) & set(raw["game_id"])
        kept = raw[~raw["game_id"].isin(drop)]
        gone = raw[raw["game_id"].isin(drop)]
        a, b = float(gone[market].mean()), float(kept[market].mean()) if len(kept) else 0.0
        spiked = a >= SPIKE_RATIO * max(b, 1e-9) and a - b >= SPIKE_MIN.get(market, 10.0)
        if spiked and len(kept) >= MIN_KEEP:
            logs = kept
            info["back"] = [{"name": m["name"], "role": m["role"],
                             "missed": len(m["absent"] & set(raw["game_id"]))} for m in back]
            info["dropped_ids"] = sorted(drop)
    outs = [m for m in mates if m["status"] == "out" and m["role"] not in exempt_roles]
    if outs:
        without = set.intersection(*(m["absent"] for m in outs))
        w = logs[logs["game_id"].isin(without)]
        info["out"] = [{"name": m["name"], "role": m["role"]} for m in outs]
        info["n_without"] = len(w)
        if len(w) >= MIN_WITHOUT:
            info["out_mode"] = "without"
            info["out_kept_ids"] = sorted(w["game_id"])
            logs = w
        else:
            info["out_mode"] = "uncertain"
    return logs, info


def describe(info: dict, raw: pd.DataFrame, col: str) -> dict | None:
    """The badge's numbers for one bet type: his average with this week's lineup vs the games left out."""
    if not info:
        return None
    d: dict = {k: v for k, v in info.items() if k not in ("dropped_ids", "out_kept_ids")}
    if info.get("dropped_ids") and col in raw:
        gone = raw["game_id"].isin(info["dropped_ids"])
        d["n_dropped"] = int(gone.sum())
        d["avg_dropped"] = round(float(raw.loc[gone, col].mean()), 2)
        d["avg_kept"] = round(float(raw.loc[~gone, col].mean()), 2) if (~gone).any() else None
    if info.get("out_kept_ids") and col in raw:
        w = raw["game_id"].isin(info["out_kept_ids"])
        d["avg_without"] = round(float(raw.loc[w, col].mean()), 2)
        d["avg_with"] = round(float(raw.loc[~w, col].mean()), 2) if (~w).any() else None
    return d
