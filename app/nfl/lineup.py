"""His room: is this week's lineup around him the one his numbers came from?

In the NFL a player's numbers move most when the players who share his job come and go: the starting QB, and
the other regulars at his position (Seattle's three running backs trading carries, a WR2 who catches 9 a game
while the WR1 is hurt). So before any signal is scored, his games are matched to this week's room:

  room      the team's starting QB (60%+ of its pass attempts over its last 4 games) plus the regulars at his
            position this season, on the team now, 2+ games: RBs with 20%+ of the carries or 35%+ of the snaps
            in their games, WRs with 12%+ of the targets or 50%+ of the snaps, TEs with 10%+ / 50%+
  absent    every team game this season a room member missed (from week 1, unless he joined from another
            team mid-season)
  this week in (playing), or out (Out / Doubtful, or missing lately with no word, e.g. on IR)

For each room member whose status this week differs from some of his games (he's back, or he's out), his
numbers for this bet type are compared with and without him. Only a substantial difference counts (25%+ and
at least 10 yards / 1 catch / 0.2 TDs, over 2+ games on each side), or the starting QB being out this week, or
a big part of the room (QB, an RB with 35%+ of the carries, a WR/TE with 18%+ of the targets) in a different
state this week from most of his games (the RB2 whose numbers came from weeks the RB1 was hurt, now back). Then the games that don't match this week are left out of everything (his usual,
the hit rates, the similar games), as long as 4+ games remain. With fewer, nobody knows how the work will
split: all games stay in, our chance is pulled halfway to the market, and the card says so.
Anything smaller changes nothing and isn't shown.
"""
from __future__ import annotations

import pandas as pd

from app import store

QB_SHARE = 0.60
ROOM = {"RB": ("carry", 0.20, 35.0), "WR": ("target", 0.12, 50.0), "TE": ("target", 0.10, 50.0)}
MOVE_RATIO = 0.25     # "substantial": smaller differences change nothing and aren't shown
BIG = {"RB": 0.35, "WR": 0.18, "TE": 0.18}   # a big part of the room (share of carries / targets)
SPIKE_MIN = {"rec": 1.0, "td": 0.2, "pass_td": 0.3}      # everything else: 10 yards
MIN_SPLIT = 2          # a teammate's effect needs 2+ games on the other side (one game is noise)
MIN_KEEP = 4           # games that must match this week's room to use only those
UNCERTAIN_PULL = 0.5   # how far our chance moves to the market when the lineup is unclear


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


def _starters(ctx) -> pd.DataFrame:
    """Each team-game's starting QB this season: the QB with the most pass attempts (box score)."""
    c = _cache(ctx)
    if "qb_start" not in c:
        cur = _cur(ctx)
        q = cur[cur["position"] == "QB"].sort_values("pass_att", ascending=False)
        c["qb_start"] = q.drop_duplicates(["game_id", "team_abbr"])[["game_id", "team_abbr", "player_id", "name"]]
    return c["qb_start"]


def room(ctx, team: str) -> list[dict]:
    """This season's room members on `team`: QB starter + position regulars, with games missed and status."""
    c = _cache(ctx).setdefault("room", {})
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
    played = t.groupby("player_id")["game_id"].apply(set)
    agg = t.groupby("player_id").agg(targets=("targets", "sum"), carries=("carries", "sum"), snaps=("min", "mean"),
                                     games=("game_id", "nunique"), pos=("position", "first"))
    for pid, r in agg.iterrows():
        pid = int(pid)
        if now.get(pid) != team or r["games"] < 2 or r["pos"] not in ROOM:
            continue
        kind, share_min, snap_min = ROOM[r["pos"]]
        gids = list(played[pid])
        denom = tot.loc[gids, "targets" if kind == "target" else "carries"].sum()
        share = (r["targets"] if kind == "target" else r["carries"]) / denom if denom else 0.0
        if share >= share_min or r["snaps"] >= snap_min:
            out.append({"player_id": pid, "role": r["pos"], "share": float(share), "kind": kind,
                        "snaps": float(r["snaps"])})
    recent = dates.sort_values().tail(4).index
    qb = t[t["game_id"].isin(recent) & (t["position"] == "QB")].groupby("player_id")["pass_att"].sum()
    if len(qb):
        top = int(qb.idxmax())
        att = tot.loc[recent, "pass_att"].sum()
        if att and qb.max() / att >= QB_SHARE and now.get(top) == team:
            out.append({"player_id": top, "role": "qb", "share": float(qb.max() / att), "kind": "pass", "snaps": None})
    # joined mid-season from another team: his absences count from his first game here
    elsewhere = cur[(cur["team_abbr"] != team) & cur["player_id"].isin([m["player_id"] for m in out])]
    for m in out:
        mine = t[t["player_id"] == m["player_id"]]
        other = elsewhere[elsewhere["player_id"] == m["player_id"]]
        start = mine["game_date"].min() if len(other) and other["game_date"].min() < mine["game_date"].min() else ""
        m["name"] = names.get(m["player_id"], str(m["player_id"]))
        if m["role"] == "qb":
            started = set(_starters(ctx)[lambda x: (x["team_abbr"] == team) & (x["player_id"] == m["player_id"])]["game_id"])
            m["absent"] = {g for g, d in dates.items() if d >= start} - started
        else:
            m["absent"] = {g for g, d in dates.items() if d >= start} - played[m["player_id"]]
        m["status"] = expected(ctx, m["player_id"], team)
        m["injury"] = ctx.status.get(int(m["player_id"]))
    c[team] = out
    return out


def key_mates(ctx, team: str) -> list[dict]:
    """Kept for callers of the old name: the room."""
    return room(ctx, team)


def my_room(ctx, pid: int) -> list[dict]:
    """The room members that matter to this player: the starting QB (unless he is one) and his position mates."""
    team = pidx(ctx)["team_abbr"].get(int(pid))
    pos = pidx(ctx)["position"].get(int(pid)) if "position" in pidx(ctx) else None
    if not team:
        return []
    return [m for m in room(ctx, team) if m["player_id"] != int(pid)
            and ((m["role"] == "qb" and pos != "QB") or m["role"] == pos)]


def _moves(a: float, b: float, market: str) -> bool:
    return abs(a - b) >= max(MOVE_RATIO * max(abs(a), abs(b)), SPIKE_MIN.get(market, 10.0))


def model_logs(ctx, pid: int, raw: pd.DataFrame, exempt_roles: frozenset = frozenset(),
               market: str | None = None) -> tuple[pd.DataFrame, dict]:
    """(his games that match this week's room for this bet type, what was found). exempt_roles: room roles
    whose OUT member the signal itself compares with and without (key teammate out), so those games stay.
    market None: no matching (signal scoring uses all his games)."""
    if market is None or not len(raw) or market not in raw:
        return raw, {}
    ids = set(raw["game_id"])
    drop: set = set()
    members, unclear = [], False
    for m in my_room(ctx, pid):
        playing = m["status"] == "in"
        with_ids = ids - m["absent"]
        mismatch = (ids & m["absent"]) if playing else with_ids
        w, wo = raw[raw["game_id"].isin(with_ids)], raw[~raw["game_id"].isin(with_ids)]
        d = {"name": m["name"], "role": m["role"], "status": "in" if playing else "out", "injury": m["injury"],
             "share": round(m["share"], 3), "n_with": len(w), "n_without": len(wo),
             "avg_with": round(float(w[market].mean()), 2) if len(w) else None,
             "avg_without": round(float(wo[market].mean()), 2) if len(wo) else None, "matters": False}
        if mismatch:
            match = raw[~raw["game_id"].isin(mismatch)]
            mis = raw[raw["game_id"].isin(mismatch)]
            big = m["role"] == "qb" or m["share"] >= BIG.get(m["role"], 1.0)
            if not len(match):
                if big:                         # never played with this week's version of the room
                    d["matters"] = True
                    unclear = True
            elif big and len(mis) > len(match):
                d["matters"] = True             # most of his games came with a different version of a big role
            elif m["role"] == "qb" and not playing:
                d["matters"] = True
            elif len(mis) >= MIN_SPLIT and _moves(float(mis[market].mean()), float(match[market].mean()), market):
                d["matters"] = True
            if d["matters"] and not (not playing and m["role"] in exempt_roles):
                drop |= mismatch
        if d["matters"]:
            members.append(d)
    if not members:
        return raw, {}
    # most important first: a backup QB, then the biggest roles; a starting QB who's playing goes last
    members.sort(key=lambda d: (0 if d["role"] == "qb" and d["status"] == "out" else 2 if d["role"] == "qb" else 1,
                                -d["share"]))
    info: dict = {"room": members, "n_all": len(raw)}
    if drop:
        kept = raw[~raw["game_id"].isin(drop)]
        info["n_match"] = len(kept)
        if len(kept) >= MIN_KEEP:
            info["mode"] = "matched"
            info["dropped_ids"] = sorted(drop)
            m_ = kept[market].mean()
            info["avg_match"], info["avg_all"] = round(float(m_), 2), round(float(raw[market].mean()), 2)
            return kept, info
        unclear = True
    if unclear:
        info["mode"] = "unclear"
        info["n_match"] = info.get("n_match", 0)
        info["other_ids"] = sorted(drop)        # kept in the model, but the sheet still shows which games match
    return raw, info


def describe(info: dict, raw: pd.DataFrame = None, col: str = None) -> dict | None:
    """What the card and drawer show: only room members whose difference is substantial, and which of his
    games had a different lineup (left out when matched; kept but shown faded when unclear), so the sheet
    highlights only the games that match this week."""
    if not info:
        return None
    out = {k: v for k, v in info.items() if k not in ("dropped_ids", "other_ids")}
    out["other_ids"] = [str(g) for g in info.get("dropped_ids", info.get("other_ids", []))]
    return out
