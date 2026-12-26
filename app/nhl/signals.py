"""The NHL signals that held up in the 2024-2027 backtest (scripts/nhl_backtest.py, docs/nhl-signals.md).
Same Scorer contract as app/mismatches and app/nfl/signals.py: score(ctx) -> {player_id: ScoreResult}
for tonight's players; similar_games(ctx, pid, logs) -> which of his past games looked like tonight
(every pre-game number in game_logs was computed from earlier games only, app/nhl/features.py).

Each signal only lists the bet types where it beat the stand-in market in every season. situation_lift:
half the backtest's lift for that signal and bet type, in log-odds (the NFL rule: the full lift
overshoots; half is what app/edge.py adds to our chance).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pandas as pd

from app.config import ROOT
from app.mismatches.base import Scorer, ScoreResult, ordinal

MARKETS = ["goals", "ast", "pts", "sog", "blk", "ppp", "saves"]
TOP, LOW = 2 / 3, 1 / 3
SKATER = {"goals", "ast", "pts", "sog", "blk", "ppp"}


@dataclass
class Spec:
    key: str
    label: str
    group: str
    markets: set[str]
    tonight: Callable                  # (ctx, player row) -> (on, reason, metrics) or None
    hist: Callable                     # (logs) -> bool Series: his past games like tonight
    similar_label: str
    plain: str
    player_side: str
    defense_side: str
    goalie: bool = False               # a goalie signal (saves) vs a skater one


# ---------------------------------------------------------------- helpers
def _m(label, value, unit="", pct=None, rank=None, of=None) -> dict:
    return {"label": label, "value": None if value is None or pd.isna(value) else float(value), "unit": unit,
            "pct": None if pct is None or pd.isna(pct) else float(pct), "rank": rank, "of": of, "league_avg": None}


def _team(ctx, abbr: str) -> pd.Series | None:
    T = ctx.teams
    return T.loc[abbr] if len(T) and abbr in T.index else None


def _rank(ctx, col: str, abbr: str) -> int | None:
    T = ctx.teams
    if not len(T) or abbr not in T.index or col not in T:
        return None
    return int(T[col].rank(ascending=False, method="min")[abbr])


def _col(logs: pd.DataFrame, c: str) -> pd.Series:
    return logs[c] if c in logs else pd.Series(float("nan"), index=logs.index)


def _recent(ctx, pid: int, n: int = 10) -> pd.DataFrame:
    return ctx.player_logs(pid).head(n)


def _pp_share(ctx, pid: int) -> float | None:
    lg = _recent(ctx, pid)
    if not len(lg) or "pp_min" not in lg:
        return None
    # his share of his team's power-play time in his last 10: the team's PP time ~ its top PP skater's
    L = ctx.logs
    t = L[L["game_id"].isin(lg["game_id"]) & (L["team_abbr"] == lg["team_abbr"].iloc[0])]
    team_pp = t.groupby("game_id")["pp_min"].max()
    tot = team_pp.reindex(lg["game_id"]).sum()
    return float(lg["pp_min"].sum() / tot) if tot else None


def _xgf(ctx, team: str, opp: str) -> float | None:
    a, b = _team(ctx, team), _team(ctx, opp)
    if a is None or b is None:
        return None
    return float((a["gf"] + b["ga"]) / 2)


def _xgf_pct(ctx, team: str) -> float | None:
    vals = {t: _xgf(ctx, t, o) for t, o in ctx.opponent.items()}
    s = pd.Series({k: v for k, v in vals.items() if v is not None})
    return float(s.rank(pct=True)[team]) if team in s.index and len(s) >= 4 else None


# ---------------------------------------------------------------- tonight's checks
def _opp_rank_check(col: str, words: str, unit: str, low: bool = False):
    """The opponent is in the top (or bottom) third of the league at `col` (nhl_team_today)."""
    def f(ctx, r):
        opp = ctx.opponent.get(r.team_abbr)
        o = _team(ctx, opp) if opp else None
        if o is None or pd.isna(o.get(col + "_pct")):
            return None
        p = float(o[col + "_pct"])
        rk = _rank(ctx, col, opp)
        on = p <= LOW if low else p >= TOP
        n = 33 - rk if low and rk else rk
        reason = f"{opp} {words} ({o[col]:.1f} a game, {ordinal(n) if n else '?'}-{'fewest' if low else 'most'} in the league)"
        return on, reason, [_m(words[:1].upper() + words[1:], o[col], unit, p, rk, len(ctx.teams))]
    return f


def _own_rank_check(col: str, words: str, unit: str):
    def f(ctx, r):
        o = _team(ctx, r.team_abbr)
        if o is None or pd.isna(o.get(col + "_pct")):
            return None
        p = float(o[col + "_pct"])
        rk = _rank(ctx, col, r.team_abbr)
        return p >= TOP, f"{r.team_abbr} {words} ({o[col]:.1f} a game, {ordinal(rk) if rk else '?'}-most)", \
            [_m(words[:1].upper() + words[1:], o[col], unit, p, rk, len(ctx.teams))]
    return f


def _weak_goalie(ctx, r):
    opp = ctx.opponent.get(r.team_abbr)
    g = ctx.starter.get(opp) if opp else None
    if not g:
        return None
    return g["sv_pct"] <= LOW, (f"{opp}'s expected goalie {g['name']} ({g['how']}) has a {g['sv']:.3f} save % "
                                f"(shrunk to the league; bottom third)"), \
        [_m("Opposing goalie save %", g["sv"], "", g["sv_pct"])]


def _backup_goalie(ctx, r):
    opp = ctx.opponent.get(r.team_abbr)
    g = ctx.starter.get(opp) if opp else None
    if not g:
        return None
    return bool(g["backup"]), f"{opp} is expected to start {g['name']}, not its usual starter ({g['how']})", \
        [_m("Opposing goalie save %", g["sv"], "", g["sv_pct"])]


def _pp_chance(ctx, r):
    opp = ctx.opponent.get(r.team_abbr)
    o = _team(ctx, opp) if opp else None
    sh = _pp_share(ctx, r.player_id)
    if o is None or sh is None:
        return None
    on = sh >= 0.5 and float(o["pen_pct"]) >= TOP
    rk = _rank(ctx, "pen", opp)
    return on, (f"He's on the first power-play unit ({sh:.0%} of his team's PP time) and {opp} takes the "
                f"{ordinal(rk) if rk else '?'}-most penalties ({o['pen']:.1f} minors a game)"), \
        [_m("His share of team PP time, last 10", sh, "%"),
         _m("Minor penalties taken a game", o["pen"], "", float(o["pen_pct"]), rk, len(ctx.teams))]


def _pp1(ctx, r):
    sh = _pp_share(ctx, r.player_id)
    if sh is None:
        return None
    return sh >= 0.5, f"He's on the first power-play unit ({sh:.0%} of his team's PP time, last 10 games)", \
        [_m("His share of team PP time, last 10", sh, "%")]


def _high_xgf(ctx, r):
    opp = ctx.opponent.get(r.team_abbr)
    x, p = _xgf(ctx, r.team_abbr, opp) if opp else None, _xgf_pct(ctx, r.team_abbr)
    if x is None or p is None:
        return None
    return p >= TOP, (f"{r.team_abbr} should score about {x:.1f} (its goals a game and {opp}'s goals allowed, "
                      f"top third of tonight's teams)"), [_m("Expected team goals", x, "", p)]


def _opp_b2b(ctx, r):
    opp = ctx.opponent.get(r.team_abbr)
    if not opp:
        return None
    on = bool(ctx.b2b.get(opp)) and not ctx.b2b.get(r.team_abbr)
    return on, f"{opp} played last night (second of a back-to-back) and {r.team_abbr} is rested", []


def _toi_up(ctx, r):
    lg = ctx.player_logs(r.player_id)
    if len(lg) < 8:
        return None
    a, b = lg.head(3)["min"].mean(), lg.iloc[3:13]["min"].mean()
    return (a - b) >= 2.0, f"His ice time is up: {a:.1f} minutes over his last 3 games vs {b:.1f} the 10 before", \
        [_m("Ice time, last 3", a, " min"), _m("Ice time, 10 before", b, " min")]


def _home(ctx, r):
    return ctx.home_of.get(r.team_abbr) == 1, f"{r.team_abbr} is at home", []


def _rink(ctx, r):
    """Tonight's arena records more shots than those teams get elsewhere (home scorer)."""
    home = next((g["home_abbr"] for g in ctx.games if r.team_abbr in (g["home_abbr"], g["away_abbr"])), None)
    L = ctx.logs
    if not home or "rink_pre" not in L:
        return None
    h = L[(L["team_abbr"] == home) & (L["home"] == 1)].dropna(subset=["rink_pre"])
    if not len(h):
        return None
    v = float(h.iloc[0]["rink_pre"])
    cut = float(L["rink_pre"].dropna().quantile(TOP))
    return v >= cut, f"{home}'s arena records {v - 1:+.0%} shots vs what those teams get in other rinks", \
        [_m("Rink shot recording vs elsewhere", v, "x")]


def _mate_out(ctx, r):
    ms = ctx.mates_out(r.team_abbr)
    grp = "D" if r.position == "D" else "F"
    ms = [m for m in ms if m["player_id"] != int(r.player_id) and (m["role"] == grp or m.get("pp1"))]
    if not ms:
        return None
    top = max(ms, key=lambda m: (m.get("pp1"), m["toi"]))
    why = "out" if top["injury"] == "Out" else f"out (missed the last {top['missed_last']} game" + \
        ("s" if top["missed_last"] != 1 else "") + ", no word yet)"
    reason = (f"{top['name']} ({top['toi']:.1f} min a night" + (", first PP unit" if top.get("pp1") else "") +
              f") is {why}" + (f", plus {len(ms) - 1} more" if len(ms) > 1 else ""))
    return True, reason, [_m("Out regular's ice time", top["toi"], " min")], ms


def _mate_hist(ctx, pid, logs):
    team = logs["team_abbr"].iloc[0] if len(logs) else None
    pos = logs["position"].iloc[0] if len(logs) else None
    grp = "D" if pos == "D" else "F"
    ms = [m for m in ctx.mates_out(team) if m["player_id"] != int(pid) and (m["role"] == grp or m.get("pp1"))] if team else []
    if not ms:
        return pd.Series(False, index=logs.index), "games without the injured teammate"
    gids = set().union(*(set(m["absent"]) for m in ms))
    who = " or ".join(m["name"] for m in ms[:2]) + (" (and others)" if len(ms) > 2 else "")
    return logs["game_id"].isin(gids), f"games without {who}"


# ---------------------------------------------------------------- the candidates
SPECS = [
    Spec("shots_d", "Opponent gives up shots", "Matchup", {"sog", "goals", "pts", "ast", "ppp"},
         _opp_rank_check("sa", "gives up shots", "/g"), lambda L: _col(L, "opp_sa_pct") >= TOP,
         "games against teams in the top third at shots allowed (at the time)",
         "This defense lets teams shoot a lot, so his shots (and chances) go up.",
         "His shots per game.", "Shots on goal the opponent allows a game, last 20 games (blended with last season early on)."),
    Spec("leaky_d", "Opponent gives up goals", "Matchup", {"goals", "pts", "ast", "ppp"},
         _opp_rank_check("ga", "gives up goals", "/g"), lambda L: _col(L, "opp_ga_pct") >= TOP,
         "games against teams in the top third at goals allowed (at the time)",
         "This team has been giving up goals, so there's more scoring to go around.",
         "His points.", "Goals the opponent allows a game, last 20 games."),
    Spec("weak_goalie", "Weak goalie in net", "Goalie", {"goals", "pts", "ast", "ppp", "sog"},
         _weak_goalie, lambda L: _col(L, "opp_sv_pct") <= LOW,
         "games against a starting goalie in the bottom third at save % (at the time)",
         "The goalie he's shooting at tonight stops fewer pucks than most.",
         "Any skater who shoots or sets up shots.",
         "Expected starter's save % this season and last, shrunk toward the league (1,500 shots of league average)."),
    Spec("backup_goalie", "Backup goalie starting", "Goalie", {"goals", "pts", "ast"},
         _backup_goalie, lambda L: _col(L, "opp_backup") == 1,
         "games against a team's backup goalie",
         "The other team is starting its backup tonight.",
         "Any skater.", "The expected starter has started under 40% of his team's games this season."),
    Spec("pp_chance", "Power-play chance", "Special teams", {"ppp", "pts", "ast", "goals"},
         _pp_chance, lambda L: (_col(L, "pp1") == 1) & (_col(L, "opp_pen_pct") >= TOP),
         "games on the first PP unit against a top-third penalty team",
         "He's on the first power play, and this opponent takes a lot of penalties.",
         "His share of his team's power-play time over his last 10 games (50%+ = the first unit).",
         "Minor penalties the opponent takes a game, last 20 games."),
    Spec("high_xgf", "High team scoring night", "Game script", {"goals", "pts", "ast", "ppp", "sog"},
         _high_xgf, lambda L: _col(L, "xgf_pct") >= TOP,
         "games where his team's expected goals were in the top third that night",
         "His team scores a lot and the other team gives up a lot: more goals to share.",
         "Any skater.", "(His team's goals a game + the opponent's goals allowed) / 2, last 20 games each."),
    Spec("opp_b2b", "Opponent on a back-to-back", "Schedule", {"goals", "pts", "ast", "ppp", "sog", "saves"},
         _opp_b2b, lambda L: (_col(L, "opp_b2b") == 1) & (_col(L, "b2b") == 0),
         "games against a team on the second night of a back-to-back",
         "The other team played last night and his team is rested.",
         "Any player.", "The opponent's schedule."),
    Spec("toi_up", "Ice time rising", "Role", {"goals", "pts", "ast", "sog", "blk", "ppp"},
         _toi_up, lambda L: _col(L, "toi_up") == 1, "games when his ice time had just gone up",
         "He's been playing more lately (a line promotion), which hasn't fully shown in his averages.",
         "Ice time over his last 3 games vs the 10 before (2+ minutes more).", "No defense side."),
    Spec("rink_high", "Generous scorer's rink", "Rink", {"sog", "saves", "blk"},
         _rink, lambda L: _col(L, "rink_pre") >= _col(L, "rink_pre").quantile(TOP),
         "games in rinks that record the most shots", "Tonight's arena's scorers count shots generously.",
         "Any player.", "Shots on goal recorded in that arena's last 40 home games vs what those teams record elsewhere."),
    Spec("opp_shoots", "Opponent shoots a lot", "Matchup", {"blk", "saves"},
         _opp_rank_check("att_for", "takes shot attempts", "/g"), lambda L: _col(L, "opp_att_for_pct") >= TOP,
         "games against teams in the top third at shot attempts",
         "The other team throws a lot of pucks at the net: more to block and more to save.",
         "Blocked shots: defensemen and shot blockers. Saves: the starting goalie.",
         "Shot attempts the opponent takes a game, last 20 games."),
    Spec("opp_shoots_sog", "Opponent gets shots on goal", "Matchup", {"saves"},
         _opp_rank_check("sf", "gets shots on goal", "/g"), lambda L: _col(L, "opp_sf_pct") >= TOP,
         "games against teams in the top third at shots on goal", "The other team gets a lot of shots on net.",
         "The starting goalie.", "Shots on goal the opponent takes a game, last 20 games.", goalie=True),
    Spec("own_leaky", "His team allows shots", "Team", {"saves", "blk"},
         _own_rank_check("sa", "allows shots", "/g"), lambda L: _col(L, "sa_pct") >= TOP,
         "games when his team was in the top third at shots allowed", "His own team lets opponents shoot a lot.",
         "The starting goalie (saves) or a shot blocker.", "Shots his team allows a game, last 20 games.", goalie=False),
    Spec("mate_out", "Teammate out", "Personnel", {"goals", "ast", "pts", "sog", "ppp", "blk"},
         _mate_out, lambda L: pd.Series(False, index=L.index), "games without the injured teammate",
         "A regular at his position (or on his power-play unit) is out, and his minutes go somewhere.",
         "A top-6 forward, top-4 defenseman or first-unit PP player on his team is out tonight (ruled Out, or "
         "missing the team's recent games with no word).", "No defense side: the signal is who's missing."),
]


def _load_backtest() -> dict[tuple[str, str], dict]:
    p = ROOT / "docs" / "nhl_backtest.json"
    try:
        return {(r["signal"], r["market"]): r for r in json.loads(p.read_text())["summary"]}
    except Exception:  # noqa: BLE001
        return {}


import math  # noqa: E402

PASS_Z = 2.0


def _kept(spec: Spec, bt: dict) -> dict[str, float]:
    """market -> situation lift (log-odds) for the bet types where this signal held up: same way every
    season and z >= 2 (or the 'every season, z 1.5+' rule for the teammate signal, measured on few games).
    Lift = half the measured gain beyond expectation, in log-odds around his hit rate."""
    out = {}
    for m in spec.markets:
        r = bt.get((spec.key, m))
        if not r or not r.get("same_way") or (r.get("resid_lift_pts") or 0) <= 0:
            continue
        if (r.get("resid_z") or 0) < (1.5 if spec.key == "mate_out" else PASS_Z):
            continue
        p = min(max(r["exp_on"], 0.05), 0.95)
        q = min(max(p + r["resid_lift_pts"] / 100, 0.05), 0.95)
        out[m] = round(0.5 * (math.log(q / (1 - q)) - math.log(p / (1 - p))), 3)
    return out


# ---------------------------------------------------------------- Scorer objects
def _scorer(spec: Spec, lifts: dict[str, float]) -> Scorer:
    def score(ctx) -> dict[int, ScoreResult]:
        out = {}
        P = ctx.tonight_players
        if not len(P):
            return out
        for r in P.itertuples():
            is_g = r.position == "G"
            if is_g and not (lifts.keys() & {"saves"}):
                continue
            if not is_g and not (lifts.keys() & SKATER):
                continue
            if is_g and ctx.starter.get(r.team_abbr, {}).get("player_id") != int(r.player_id):
                continue                     # saves: only tonight's expected starter
            if ctx.is_out(r.player_id) or not len(ctx.player_logs(r.player_id)):
                continue
            got = spec.tonight(ctx, r)
            if not got:
                continue
            on, reason, metrics = got[0], got[1], got[2]
            res = ScoreResult(player_id=int(r.player_id), team_abbr=r.team_abbr, opp_abbr=ctx.opponent.get(r.team_abbr),
                              score=1.0 if on else 0.0, player_pct=None, defense_pct=None, qualifies=bool(on),
                              reason=reason, player_metrics=[], defense_metrics=metrics)
            res.__dict__["goalie"] = is_g
            if len(got) > 3:
                res.__dict__["mates"] = got[3]
            out[int(r.player_id)] = res
        return out

    def similar(ctx, pid, logs):
        if spec.key == "mate_out":
            return _mate_hist(ctx, pid, logs)
        return spec.hist(logs).fillna(False).astype(bool), spec.similar_label

    def market_ok(res, market):
        if market not in lifts:
            return False
        return (market == "saves") == bool(res.__dict__.get("goalie"))

    s = Scorer(key=spec.key, label=spec.label, group=spec.group, markets=set(lifts), score=score,
               defense_pcts=lambda ctx: {}, player_side=spec.player_side, defense_side=spec.defense_side,
               data_source="NHL stats service (per-game box scores), NHL schedule, ESPN injuries",
               similar_games=similar, plain=spec.plain)
    s.__dict__["market_ok"] = market_ok
    s.__dict__["situation_lift"] = dict(lifts)
    return s


def _build() -> tuple[list[str], dict[str, Scorer]]:
    bt = _load_backtest()
    reg = {}
    for spec in SPECS:
        lifts = _kept(spec, bt)
        if lifts:
            reg[spec.key] = _scorer(spec, lifts)
    return list(reg), reg


ORDER, _REG = _build()


def registry() -> dict[str, Scorer]:
    return dict(_REG)
