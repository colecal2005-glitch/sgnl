"""The NFL signals that held up in the 2023-2025 backtest (docs/nfl-signals.md). Same Scorer contract as
app/mismatches: score(ctx) -> {player_id: ScoreResult} for this week's players, similar_games(ctx, pid,
logs) -> which of his past games (this season and last) looked like this week.

    pass_d       the opponent is in the softest third at what it allows through the air to his position
    run_d        ...on the ground
    mate_out     a key teammate (18%+ of targets or 40%+ of carries) is out; similar = games he missed
    script_high  the closing line implies 24.5+ points for his team

Every pre-game rank is computed from earlier games only (app/nfl/features.py), for this week and for
each of his past games, so "games like this week" means what it meant at the time.

situation_lift: half the backtest's lift for that signal and bet type, in log-odds (the full lift overshot
out of season; half beat the stand-in market's Brier, z 2.3). app/edge.py adds it to our chance.
"""
from __future__ import annotations

import pandas as pd

from app.mismatches.base import Scorer, ScoreResult, ordinal, percentile

MARKETS = ["pass_yds", "pass_td", "rush_yds", "rec_yds", "rec", "rr_yds", "td"]
ORDER = ["pass_d", "run_d", "mate_out", "script_high"]
TOP = 2 / 3                      # the softest third of the league (backtest rule)
HIGH_TOTAL = 24.5
KEY_TGT, KEY_CARRY = 0.18, 0.40
POS_WORD = {"QB": "QBs", "RB": "RBs", "WR": "WRs", "TE": "TEs"}

SITUATION_LIFT = {   # 0.5 x measured lift in log-odds (scripts/nfl_backtest.py, 2023-2025)
    "pass_d": {"pass_yds": 0.21, "rec": 0.098, "rec_yds": 0.08},
    "run_d": {"rush_yds": 0.181, "rr_yds": 0.19},
    "mate_out": {"rec": 0.128, "rec_yds": 0.12, "rush_yds": 0.269},
    "script_high": {"td": 0.078, "pass_td": 0.147, "rush_yds": 0.091},
}


# ---------------------------------------------------------------- helpers
def _slate_players(ctx) -> pd.DataFrame:
    """This week's skill players with at least one game this season or last, on a team that plays."""
    p = ctx.tonight_players
    return p[p["position"].isin(["QB", "RB", "WR", "TE"])]


def _recent(ctx, pid: int, n: int = 8) -> pd.DataFrame:
    return ctx.player_logs(pid).head(n)


def _season_shares(ctx) -> pd.DataFrame:
    """player_id -> this season's (or, early on, last season's) share of team targets and carries."""
    key = "_nfl_shares"
    if key in ctx.__dict__:
        return ctx.__dict__[key]
    L = ctx.logs
    if not len(L):
        ctx.__dict__[key] = pd.DataFrame(columns=["tgt_share", "carry_share", "games", "team_abbr"])
        return ctx.__dict__[key]
    season = int(L["season"].max())
    cur = L[L["season"] == season]
    team = cur.groupby(["game_id", "team_abbr"])[["targets", "carries"]].sum().rename(
        columns={"targets": "tt", "carries": "tc"})
    cur = cur.merge(team, left_on=["game_id", "team_abbr"], right_index=True)
    g = cur.groupby(["player_id", "team_abbr"]).agg(targets=("targets", "sum"), tt=("tt", "sum"),
                                                    carries=("carries", "sum"), tc=("tc", "sum"),
                                                    games=("game_id", "nunique"), last=("game_date", "max"))
    g["tgt_share"] = g["targets"] / g["tt"].where(g["tt"] > 0)
    g["carry_share"] = g["carries"] / g["tc"].where(g["tc"] > 0)
    g = g.reset_index().sort_values("last").groupby("player_id").tail(1).set_index("player_id")
    ctx.__dict__[key] = g
    return g


def _pos(ctx, pid: int) -> str | None:
    from app.nfl.lineup import pidx
    p = pidx(ctx)
    return p["position"].get(int(pid)) if int(pid) in p.index else None


def _metric(label, value, unit="", pct=None, rank=None, of=None, league_avg=None) -> dict:
    return {"label": label, "value": None if value is None or pd.isna(value) else float(value), "unit": unit,
            "pct": None if pct is None or pd.isna(pct) else float(pct), "rank": rank, "of": of,
            "league_avg": league_avg}


def _rank_from_pct(series: pd.Series, team: str) -> int | None:
    """1 = gives up the most."""
    if team not in series.index or pd.isna(series.get(team)):
        return None
    return int(series.rank(ascending=False, method="min")[team])


# ---------------------------------------------------------------- opponent defense vs his position
def _facet(kind: str, pos: str) -> str | None:
    if kind == "pass":
        return "QB_pass_yds" if pos == "QB" else (f"{pos}_rec_yds" if pos in ("RB", "WR", "TE") else None)
    return f"{pos}_rush_yds" if pos in ("QB", "RB") else None


FACET_WORDS = {"QB_pass_yds": "passing yards to QBs", "RB_rec_yds": "receiving yards to RBs",
               "WR_rec_yds": "receiving yards to WRs", "TE_rec_yds": "receiving yards to TEs",
               "RB_rush_yds": "rushing yards to RBs", "QB_rush_yds": "rushing yards to QBs"}


def _defense_scorer(kind: str):
    def score(ctx) -> dict[int, ScoreResult]:
        out = {}
        d = ctx.defense
        if d is None or not len(d):
            return out
        players = _slate_players(ctx)
        shares = _season_shares(ctx)
        # player side: his volume in that phase, ranked among this week's players at his position
        vol = {}
        for r in players.itertuples():
            lg = _recent(ctx, r.player_id)
            if not len(lg):
                continue
            if kind == "pass":
                v = lg["pass_att"].mean() if r.position == "QB" else lg["targets"].mean()
            else:
                v = lg["carries"].mean()
            vol[int(r.player_id)] = (r.position, float(v))
        vdf = pd.DataFrame([(pid, pos, v) for pid, (pos, v) in vol.items()], columns=["pid", "pos", "v"])
        if not len(vdf):
            return out
        vdf["pct"] = vdf.groupby("pos")["v"].transform(percentile)
        team_of = players.set_index("player_id")["team_abbr"]
        for r in vdf.itertuples():
            team = team_of.get(r.pid)
            opp = ctx.opponent.get(team)
            f = _facet(kind, r.pos)
            if not f or opp is None or f + "_pct" not in d.columns or opp not in d.index:
                continue
            dp = float(d.at[opp, f + "_pct"])
            rank = _rank_from_pct(d[f], opp)
            unit_word = "att/g" if (kind == "pass" and r.pos == "QB") else ("tgt/g" if kind == "pass" else "car/g")
            pp = float(r.pct)
            sh = shares["tgt_share" if kind == "pass" else "carry_share"].get(r.pid) if len(shares) else None
            res = ScoreResult(
                player_id=r.pid, team_abbr=team, opp_abbr=opp, score=(max(pp, 0) * max(dp, 0)) ** 0.5,
                player_pct=pp, defense_pct=dp, qualifies=dp >= TOP,
                reason=f"{opp} gives up the {ordinal(rank) if rank else '?'}-most {FACET_WORDS[f]} "
                       f"({d.at[opp, f]:.0f} a game, before this week)",
                player_metrics=[_metric({"att/g": "Pass attempts per game", "tgt/g": "Targets per game",
                                         "car/g": "Carries per game"}[unit_word], r.v, "/g", pp)]
                + ([_metric("Share of team " + ("targets" if kind == "pass" else "carries"), sh, "%")] if sh is not None
                   and not pd.isna(sh) else []),
                defense_metrics=[_metric(FACET_WORDS[f][:1].upper() + FACET_WORDS[f][1:] + " allowed", d.at[opp, f], "/g", dp, rank, len(d))])
            out[r.pid] = res
        return out

    def defense_pcts(ctx) -> dict[str, float]:
        d = ctx.defense
        f = "QB_pass_yds_pct" if kind == "pass" else "RB_rush_yds_pct"
        return {} if d is None or not len(d) or f not in d else {t: float(v) for t, v in d[f].items() if pd.notna(v)}

    def similar(ctx, pid: int, logs: pd.DataFrame):
        pos = _pos(ctx, pid) or (logs["position"].iloc[0] if len(logs) else None)
        f = _facet(kind, pos) if pos else None
        col = f"opp_{f}_pct" if f else None
        if not col or col not in logs:
            return pd.Series(False, index=logs.index), "games like this week"
        mask = logs[col].fillna(0) >= TOP
        return mask, f"games against defenses in the softest third at {FACET_WORDS[f]} (at the time)"
    return score, defense_pcts, similar


_ps, _pd, _psim = _defense_scorer("pass")
_rs, _rd, _rsim = _defense_scorer("run")

PASS_D = Scorer(
    key="pass_d", label="Soft pass defense vs his position", group="Matchup",
    markets={"pass_yds", "rec", "rec_yds"}, score=_ps, defense_pcts=_pd, similar_games=_psim,
    player_side="His passing volume (QB attempts, or targets for receivers), ranked among this week's players at his position.",
    defense_side="What the opponent has allowed through the air to his position this season before this week "
                 "(QBs: passing yards; WR/TE/RB: receiving yards), shrunk toward last season early on.",
    data_source="nflverse weekly player stats",
    plain="He gets the ball through the air, and this defense has been giving the most yards to players like him.")
RUN_D = Scorer(
    key="run_d", label="Soft run defense vs his position", group="Matchup",
    markets={"rush_yds", "rr_yds"}, score=_rs, defense_pcts=_rd, similar_games=_rsim,
    player_side="His carries per game, ranked among this week's players at his position.",
    defense_side="Rushing yards the opponent has allowed to his position this season before this week.",
    data_source="nflverse weekly player stats",
    plain="He gets the carries, and this defense has been giving up the most rushing yards to his position.")


# ---------------------------------------------------------------- key teammate out
def _key_mates_out(ctx) -> dict[str, list[dict]]:
    """team -> key players ruled Out (or Doubtful) this week, with their role and share."""
    key = "_nfl_mates"
    if key in ctx.__dict__:
        return ctx.__dict__[key]
    shares = _season_shares(ctx)
    from app.nfl.lineup import pidx
    names = pidx(ctx)["name"]
    out: dict[str, list[dict]] = {}
    for pid, st in ctx.status.items():
        if st not in ("Out", "Doubtful") or pid not in shares.index:
            continue
        s = shares.loc[pid]
        if s["games"] < 2:
            continue
        role = "target" if s["tgt_share"] >= KEY_TGT else ("carry" if s["carry_share"] >= KEY_CARRY else None)
        if not role:
            continue
        out.setdefault(s["team_abbr"], []).append({"player_id": int(pid), "gsis": ctx.gsis_of.get(int(pid)),
                                                    "name": names.get(int(pid)), "role": role, "status": st,
                                                    "share": float(s["tgt_share"] if role == "target" else s["carry_share"])})
    ctx.__dict__[key] = out
    return out


ROLE_MARKETS = {"target": {"rec", "rec_yds"}, "carry": {"rush_yds"}}


def _mate_score(ctx) -> dict[int, ScoreResult]:
    out = {}
    mates = _key_mates_out(ctx)
    if not mates:
        return out
    players = _slate_players(ctx)
    shares = _season_shares(ctx)
    for r in players.itertuples():
        pid = int(r.player_id)
        ms = [m for m in mates.get(r.team_abbr, []) if m["player_id"] != pid]
        if not ms or ctx.is_out(pid):
            continue
        roles = {m["role"] for m in ms}
        if r.position == "QB" or (roles == {"carry"} and r.position != "RB"):
            continue
        sh = shares.get("tgt_share", pd.Series(dtype=float)).get(pid) if len(shares) else None
        top = max(ms, key=lambda m: m["share"])
        res = ScoreResult(
            player_id=pid, team_abbr=r.team_abbr, opp_abbr=ctx.opponent.get(r.team_abbr), score=0.0,
            player_pct=None, defense_pct=None, qualifies=True,
            reason=f"{top['name']} ({top['share']:.0%} of the team's {'targets' if top['role'] == 'target' else 'carries'}) "
                   f"is {top['status'].lower()}" + (f", plus {len(ms) - 1} more" if len(ms) > 1 else ""),
            player_metrics=[_metric("His share of team targets", sh, "%")] if sh is not None and not pd.isna(sh) else [],
            notes=[f"out: {m['name']}" for m in ms])
        res.__dict__["mates"] = ms
        out[pid] = res
    return out


def _mate_similar(ctx, pid: int, logs: pd.DataFrame):
    team = logs["team_abbr"].iloc[0] if len(logs) else None
    ms = [m for m in _key_mates_out(ctx).get(team, []) if m["player_id"] != int(pid)]
    if not ms:
        return pd.Series(False, index=logs.index), "games without the injured teammate"
    h = ctx.mates_out_hist
    gids = set(h[h["gsis_out"].isin({m["gsis"] for m in ms})]["game_id"])
    who = " or ".join(m["name"] for m in ms[:2]) + (" (and others)" if len(ms) > 2 else "")
    return logs["game_id"].isin(gids), f"games without {who}"


def _mate_market_ok(res: ScoreResult, market: str) -> bool:
    roles = {m["role"] for m in res.__dict__.get("mates", [])}
    return any(market in ROLE_MARKETS[r] for r in roles)


MATE_OUT = Scorer(
    key="mate_out", label="Key teammate out", group="Personnel",
    markets={"rec", "rec_yds", "rush_yds"}, score=_mate_score, defense_pcts=lambda ctx: {},
    similar_games=_mate_similar,
    player_side="A teammate with 18%+ of the targets (or 40%+ of the carries) is ruled out; his looks go somewhere.",
    defense_side="No defense side: the signal is who's missing.",
    data_source="nflverse injury report + weekly stats (games each teammate missed)",
    plain="A teammate who gets a big share of the ball is out, and he's picked up the slack in the games that teammate missed.")
MATE_OUT.__dict__["market_ok"] = _mate_market_ok
# this signal compares games with and without the out teammate itself, so the lineup layer leaves those in
MATE_OUT.__dict__["lineup_exempt"] = frozenset({"target", "carry"})


# ---------------------------------------------------------------- high team total
def _implied(ctx) -> pd.Series:
    s = ctx.situation
    return s["implied"].astype(float) if s is not None and len(s) and "implied" in s else pd.Series(dtype=float)


def _fav_word(margin) -> str:
    m = float(margin)
    return "a pick'em" if m == 0 else (f"favored by {m:g}" if m > 0 else f"{-m:g}-point underdog")


def _script_score(ctx) -> dict[int, ScoreResult]:
    out = {}
    imp = _implied(ctx)
    if not len(imp):
        return out
    pct = percentile(imp)
    players = _slate_players(ctx)
    for r in players.itertuples():
        t = r.team_abbr
        if t not in imp.index or pd.isna(imp[t]):
            continue
        lg = _recent(ctx, r.player_id)
        if not len(lg):
            continue
        rz = lg["rz_looks"].sum() if "rz_looks" in lg else 0
        res = ScoreResult(
            player_id=int(r.player_id), team_abbr=t, opp_abbr=ctx.opponent.get(t), score=float(pct[t]),
            player_pct=None, defense_pct=float(pct[t]), qualifies=bool(imp[t] >= HIGH_TOTAL),
            reason=f"{t} is expected to score {imp[t]:.1f} ({_fav_word(ctx.situation.at[t, 'spread'])}, "
                   f"total {ctx.situation.at[t, 'total']:g})",
            player_metrics=[_metric("Red-zone looks, last 8 games", rz, "")],
            defense_metrics=[_metric("Implied team points", imp[t], "", float(pct[t]),
                                     int(imp.rank(ascending=False, method="min")[t]), len(imp))])
        out[int(r.player_id)] = res
    return out


SCRIPT_HIGH = Scorer(
    key="script_high", label="High team total (24.5+ implied)", group="Game script",
    markets={"td", "pass_td", "rush_yds"}, score=_script_score,
    defense_pcts=lambda ctx: {t: float(v) for t, v in percentile(_implied(ctx)).items()} if len(_implied(ctx)) else {},
    similar_games=lambda ctx, pid, logs: ((logs["implied"].fillna(0) >= HIGH_TOTAL) if "implied" in logs
                                          else pd.Series(False, index=logs.index),
                                          "games where his team was expected to score 24.5+"),
    player_side="Any player in the game plan: more expected points means more trips to the red zone.",
    defense_side="The closing spread and total: (total + his team's margin) / 2 = points his team is expected to score.",
    data_source="nflverse schedules (closing spread and total)",
    plain="The betting line says his team will score a lot, and more points means more touchdowns and more carries to close it out.")


for _s in (PASS_D, RUN_D, MATE_OUT, SCRIPT_HIGH):
    _s.__dict__["situation_lift"] = SITUATION_LIFT[_s.key]


def registry() -> dict[str, Scorer]:
    return {s.key: s for s in (PASS_D, RUN_D, MATE_OUT, SCRIPT_HIGH)}
