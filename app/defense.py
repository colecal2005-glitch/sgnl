"""The other side of a leg: what tonight's defense gives up in this stat, and every signal for AND against him.

defense_profile: per-game totals the opponent allows (team, to his position, last 10), its league rank, and how
often players beat their own season average against it vs against everyone.

signals_both_sides: all 12 signal types for this player tonight. "For" = the signal qualifies (he's good at it and
this defense is weak at it). "Against" = he's good at it (player side >= QUALIFY_PCT) but this defense is in the
toughest third at stopping it. Each comes with his average vs the friendly / tough third of defenses this season.
"""
from __future__ import annotations

import pandas as pd

from app.config import QUALIFY_PCT
from app.hitrates import STAT_COL

TOUGH = 1 / 3            # defense percentile at or below this = one of the 10 best at stopping it
FRIENDLY = 2 / 3
ROTATION_MIN = 20        # "players vs them" counts only real minutes
POS_NAME = {"G": "guards", "F": "forwards", "C": "centers"}
PERSONNEL = {"defout", "usage"}   # who's out tonight, not a team tendency: no "against" side


def _stat(df: pd.DataFrame, market: str) -> pd.Series:
    col = STAT_COL[market]
    return (df["pts"] + df["reb"] + df["ast"]) if col not in df.columns else df[col]


def _per_team_allowed(df: pd.DataFrame, market: str) -> pd.Series:
    """Defending team -> average per game of this stat its opponents put up (df rows are the scorers)."""
    if df.empty:
        return pd.Series(dtype=float)
    g = df.assign(_v=_stat(df, market).astype(float)).groupby(["opp_abbr", "game_id"])["_v"].sum()
    return g.groupby(level=0).mean()


def _rank(series: pd.Series, team: str) -> int | None:
    if team not in series.index:
        return None
    return int(series.rank(ascending=False, method="min")[team])


def defense_profile(ctx, opp: str | None, market: str, player_id: int) -> dict | None:
    if not opp:
        return None
    logs = ctx.logs
    if logs.empty or opp not in set(logs["opp_abbr"]):
        return None
    pos_row = ctx.players.loc[ctx.players["player_id"] == int(player_id), "position"]
    pos = str(pos_row.iloc[0])[:1] if len(pos_row) and pd.notna(pos_row.iloc[0]) else None

    team = _per_team_allowed(logs, market)
    out = {"opp": opp, "market": market, "teams": int(len(team)),
           "allowed": round(float(team[opp]), 1), "rank": _rank(team, opp),
           "league_avg": round(float(team.mean()), 1)}
    out["vs_avg_pct"] = round((out["allowed"] / out["league_avg"] - 1), 3) if out["league_avg"] else None

    # last 10 games they played
    their = logs[logs["opp_abbr"] == opp]
    last_ids = their.drop_duplicates("game_id").sort_values("game_date", ascending=False)["game_id"].head(10)
    l10 = _per_team_allowed(their[their["game_id"].isin(last_ids)], market)
    out["last10"] = round(float(l10[opp]), 1) if opp in l10.index else None
    out["games"] = int(their["game_id"].nunique())

    # to his position
    if pos in POS_NAME:
        pmap = dict(zip(ctx.players["player_id"].astype(int), ctx.players["position"].astype(str).str[:1]))
        at_pos = logs[logs["player_id"].astype(int).map(pmap) == pos]
        pteam = _per_team_allowed(at_pos, market)
        if opp in pteam.index:
            out["pos"] = POS_NAME[pos]
            out["pos_allowed"] = round(float(pteam[opp]), 1)
            out["pos_rank"] = _rank(pteam, opp)
            out["pos_league_avg"] = round(float(pteam.mean()), 1)

    # how often players beat their own season average against them (rotation players only)
    rot = logs[logs["min"] >= ROTATION_MIN].assign(_v=lambda d: _stat(d, market).astype(float))
    if not rot.empty:
        avg = rot.groupby("player_id")["_v"].transform("mean")
        beat = rot["_v"] > avg
        vs = rot["opp_abbr"] == opp
        if vs.any():
            out["beat_rate"] = round(float(beat[vs].mean()), 3)
            out["beat_n"] = int(vs.sum())
            out["beat_league"] = round(float(beat.mean()), 3)
    return out


def _split(ctx, scorer, player_id: int, market: str) -> dict | None:
    """His average this season vs the friendliest third and the toughest third of defenses at this."""
    try:
        dp = scorer.defense_pcts(ctx)
    except Exception:  # noqa: BLE001
        return None
    logs = ctx.player_logs(player_id)
    if logs.empty or not dp:
        return None
    v = _stat(logs, market).astype(float)
    p = logs["opp_abbr"].map(dp)
    fr, tg = v[p >= FRIENDLY], v[p <= TOUGH]
    return {"friendly_avg": round(float(fr.mean()), 1) if len(fr) else None, "friendly_n": int(len(fr)),
            "tough_avg": round(float(tg.mean()), 1) if len(tg) else None, "tough_n": int(len(tg)),
            "all_avg": round(float(v.mean()), 1)}


def signals_both_sides(ctx, player_id: int, market: str) -> dict:
    from app.legs import _scores
    from app.mismatches import ORDER, get

    pro, con = [], []
    for key in ORDER:
        scorer = get(key)
        if market not in scorer.markets:
            continue
        try:
            res = _scores(ctx, key).get(int(player_id))
        except Exception:  # noqa: BLE001  (a stat table missing)
            continue
        if res is None or res.player_pct is None:
            continue
        item = {"key": key, "label": scorer.label, "plain": scorer.plain, "score": round(res.score, 3),
                "player_pct": res.player_pct, "defense_pct": res.defense_pct, "reason": res.reason}
        if res.qualifies:
            item["split"] = _split(ctx, scorer, player_id, market) if key not in PERSONNEL else None
            pro.append(item)
        elif (key not in PERSONNEL and res.player_pct >= QUALIFY_PCT
              and res.defense_pct is not None and res.defense_pct <= TOUGH):
            item["split"] = _split(ctx, scorer, player_id, market)
            con.append(item)
    pro.sort(key=lambda i: -i["score"])
    con.sort(key=lambda i: i["defense_pct"])
    return {"for": pro, "against": con}


# ------------------------------------------------------------------ the plot behind each signal
LOW_MIN = 15   # games he played fewer minutes than this are drawn faded (injury exits, blowouts)


BOX_COLS = ("pts", "reb", "ast", "fg3m", "fg3a", "fga", "fta", "stl", "blk", "tov")


def _box(r) -> dict:
    """His box score that night, for the plot's hover (only the columns this sport's logs have)."""
    out = {}
    for c in BOX_COLS:
        v = getattr(r, c, None)
        if v is not None and v == v:
            out[c] = int(v) if float(v).is_integer() else round(float(v), 1)
    return out


def _pts(logs: pd.DataFrame, y: pd.Series) -> list[dict]:
    return [{"y": float(v), "opp": r.opp_abbr, "date": str(r.game_date), "min": round(float(r.min or 0), 1), "box": _box(r)}
            for v, r in zip(y, logs.itertuples())]


def signal_plot(ctx, key: str, player_id: int, market: str, line: float | None, opp: str | None) -> dict | None:
    """Every game he's played this season, placed by how soft that night's defense was at what this signal
    measures (x: defense percentile, right = easier for him), against what he put up (y), with a least-squares
    fit. Personnel signals (teammate out, their defender out) are yes/no, so they come back as two groups."""
    import numpy as np
    from app.mismatches import get

    scorer = get(key)
    logs = ctx.player_logs(player_id)
    if logs.empty:
        return None
    y = _stat(logs, market).astype(float)
    base = {"key": key, "label": scorer.label, "market": market, "line": line, "opp": opp}
    if scorer.similar_games is not None:
        mask, label = scorer.similar_games(ctx, int(player_id), logs)
        mask = mask.reindex(logs.index).fillna(False).astype(bool)
        groups = []
        for name, m in ((label[:1].upper() + label[1:], mask), ("All other games", ~mask)):
            ys = y[m]
            groups.append({"name": name, "tonight": name != "All other games", "points": _pts(logs[m], ys),
                           "n": int(m.sum()), "avg": round(float(ys.mean()), 2) if len(ys) else None,
                           "hit": round(float((ys > line).mean()), 3) if line is not None and len(ys) else None})
        return {**base, "kind": "binary", "groups": groups}

    dp = scorer.defense_pcts(ctx) or {}
    x = logs["opp_abbr"].map(dp)
    ok = x.notna()
    if ok.sum() < 3 or len(set(dp.values())) < 3:
        return None
    xs, ys, lg = x[ok].astype(float), y[ok], logs[ok]
    pts = _pts(lg, ys)
    for p, xv in zip(pts, xs):
        p["x"] = round(float(xv), 3)
    slope, icept = (np.polyfit(xs, ys, 1) if xs.nunique() > 1 else (0.0, float(ys.mean())))
    r = float(np.corrcoef(xs, ys)[0, 1]) if xs.nunique() > 1 and ys.nunique() > 1 else 0.0
    tx = dp.get(opp) if opp else None
    return {**base, "kind": "scatter", "points": pts, "n": int(len(pts)),
            "fit": {"slope": round(float(slope), 3), "intercept": round(float(icept), 3), "r": round(r, 3),
                    "r2": round(r * r, 3)},
            "tonight_x": None if tx is None else round(float(tx), 3),
            "tonight_fit": None if tx is None else round(float(icept + slope * tx), 2),
            "avg": round(float(ys.mean()), 2)}


def signal_plots(ctx, player_id: int, market: str, line: float | None, opp: str | None,
                 lead: str | None, sides: dict | None) -> list[dict]:
    """The leg's own signal first, then the others working for him, then those working against him."""
    keys, tag = [], {}
    if lead:
        keys.append(lead); tag[lead] = "lead"
    for side, items in (("for", (sides or {}).get("for", [])), ("against", (sides or {}).get("against", []))):
        for i in items:
            if i["key"] not in tag:
                keys.append(i["key"]); tag[i["key"]] = side
    out = []
    for k in keys:
        try:
            p = signal_plot(ctx, k, player_id, market, line, opp)
        except Exception:  # noqa: BLE001  (one signal's tables missing shouldn't hide the rest)
            p = None
        if p:
            p["side"] = "for" if tag[k] == "lead" else tag[k]
            p["lead"] = tag[k] == "lead"
            out.append(p)
    return out
