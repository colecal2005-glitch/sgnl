"""Size (#5 big rebounder) and personnel (#6 key defender out, #7 teammate out -> usage bump) scorers.

#5 REB     Player: mean of percentiles of REB_CHANCES/game (pt_reb) and REB_PCT (player_adv), ranked among
           players averaging >= POOL_MIN_MPG season minutes. Eligible only if a starter tonight and
           min_l10 >= REBOUNDER_MIN_MIN. Defense: mean of inverse pct of team REB_PCT (low = good) and pct
           of OPP_OREB_PCT (OREB% allowed, high = good). +NO_CENTER_BONUS if tonight's opposing starting
           lineup lists no C (tonight only; defense_pcts() returns the un-bonused value).
#6 DEFOUT  Per team: rim protector = max pct(BLK/36) + pct(contested 2PT/36) among >= KEY_DEFENDER_MIN_MPG;
           perimeter defender = max (deflections + contested 3PT)/36 among guards/wings >= 20 mpg.
           Results only exist when such a defender is Out tonight.
#7 USAGE   Out teammates averaging >= USAGE_STAR_PTS pts or >= USAGE_STAR_USG usage; healthy teammates'
           per-36 PRA with vs without the star from game logs.
"""
from __future__ import annotations

import math

import pandas as pd

from app.config import (
    KEY_DEFENDER_MIN_MPG, MIN_AVG_MINUTES_L10, QUALIFY_PCT, REBOUNDER_MIN_MIN, USAGE_MIN_GAMES_WITHOUT,
    USAGE_STAR_MIN_GP, USAGE_STAR_MIN_MPG, USAGE_STAR_PTS, USAGE_STAR_USG,
)
from app.mismatches.base import (
    Context, Scorer, ScoreResult, geo_score, inverse_percentile, ordinal, pct_label, percentile, qualifies,
    rank_desc, team_pct_dict,
)

NO_CENTER_BONUS = 0.10           # #5: added to defense pct when opp starts no listed C
POOL_MIN_MPG = MIN_AVG_MINUTES_L10   # league percentile pools: players averaging >= 15 mpg
PERIMETER_MIN_MPG = 20
GUARD_WING_SLOTS = {"PG", "SG", "SF"}
BIG_CONTEST_SHARE = 0.75         # #6: unknown-position player whose contests are >75% 2PT is treated as a big
USAGE_MIN_CANDIDATES_FOR_PCT = 5  # #7: below this many candidates, map the increase with a logistic
USAGE_LOGISTIC_SCALE = 4.0       # #7: +4 PRA/36 -> 0.73, +8 -> 0.88, 0 -> 0.50
USAGE_MIN_GAMES_WITH = 3         # #7: also need a real "with" baseline (otherwise -> small sample)
USAGE_MIN_SPLIT_MINUTES = 60.0   # #7: each side needs >= 60 total minutes, or per-36 is noise
STATS = ("pts", "reb", "ast", "pra")


# ---------------------------------------------------------------- pure helpers (unit-tested)
def _f(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(v) else v


def _one_per_player(df: pd.DataFrame, gp_col: str = "GP") -> pd.DataFrame:
    df = df.dropna(subset=["PLAYER_ID"]).copy()
    df["PLAYER_ID"] = df["PLAYER_ID"].astype(int)
    if gp_col in df.columns:
        df = df.sort_values(gp_col, ascending=False)
    return df.drop_duplicates("PLAYER_ID")


def no_center_bonus(def_pct: float, opp_starter_positions: list[str] | None) -> tuple[float, bool]:
    """Apply the #5 'no true center' bonus. Unknown lineup (None/empty) -> no bonus."""
    if not opp_starter_positions:
        return def_pct, False
    if any(str(p).strip().upper() == "C" for p in opp_starter_positions):
        return def_pct, False
    return min(1.0, def_pct + NO_CENTER_BONUS), True


def reb_defense_table(team_adv: pd.DataFrame, team_ff: pd.DataFrame) -> pd.DataFrame:
    """Per-team #5 defense pct, indexed by TEAM_ABBREVIATION."""
    a = team_adv.set_index("TEAM_ABBREVIATION")[["REB_PCT"]].astype(float)
    f = team_ff.set_index("TEAM_ABBREVIATION")[["OPP_OREB_PCT"]].astype(float)
    df = a.join(f, how="inner")
    df["REB_PCT_PCT"] = inverse_percentile(df["REB_PCT"])
    df["OPP_OREB_PCT_PCT"] = percentile(df["OPP_OREB_PCT"])
    df["DEF_PCT"] = (df["REB_PCT_PCT"] + df["OPP_OREB_PCT_PCT"]) / 2
    df["REB_RANK_LOW"] = df["REB_PCT"].rank(method="min").astype(int)          # 1 = worst rebounding
    df["OREB_ALLOWED_RANK"] = df["OPP_OREB_PCT"].rank(ascending=False, method="min").astype(int)
    return df


def identify_key_defenders(df: pd.DataFrame, min_mpg: float = KEY_DEFENDER_MIN_MPG,
                           perim_min_mpg: float = PERIMETER_MIN_MPG) -> dict[str, dict]:
    """df columns: PLAYER_ID, TEAM, MPG, BLK36, CS2_36, DEFL36, CS3_36, IS_PERIM (bool).

    Returns {team: {"rim": {...}|None, "perim": {...}|None}} where each entry has PLAYER_ID, VALUE
    (composite) and STRENGTH (percentile of the composite in the league-wide eligible pool).
    Rim composite = pct(BLK36) + pct(CS2_36) (pct among the >= min_mpg pool).
    Perimeter composite = DEFL36 + CS3_36 (raw per-36 sum) among IS_PERIM & >= perim_min_mpg.
    """
    out: dict[str, dict] = {}
    rim = df[df["MPG"] >= min_mpg].copy()
    rim["VALUE"] = percentile(rim["BLK36"]) + percentile(rim["CS2_36"])
    rim["STRENGTH"] = percentile(rim["VALUE"])
    per = df[(df["MPG"] >= perim_min_mpg) & df["IS_PERIM"].astype(bool)].copy()
    per["VALUE"] = per["DEFL36"] + per["CS3_36"]
    per["STRENGTH"] = percentile(per["VALUE"])
    for kind, pool in (("rim", rim), ("perim", per)):
        pool = pool.dropna(subset=["VALUE"])
        for team, g in pool.groupby("TEAM"):
            best = g.loc[g["VALUE"].idxmax()]
            out.setdefault(team, {"rim": None, "perim": None})[kind] = {
                "PLAYER_ID": int(best["PLAYER_ID"]), "VALUE": float(best["VALUE"]),
                "STRENGTH": float(best["STRENGTH"]),
            }
    return out


def with_without_split(logs: pd.DataFrame, player_id: int, star_id: int, team: str) -> dict:
    """Per-36 pts/reb/ast/pra for `player_id` in `team`'s games with vs without `star_id`.

    Team games = game_ids where anyone logged for `team`, restricted to games on/after the star's first
    game with `team` (so pre-trade games don't count as 'without'). Only games the player played count.
    Returns {"n_with", "n_without", "with": {stat: per36}, "without": {stat: per36}}.
    """
    t = logs[logs["team_abbr"] == team]
    star = t[t["player_id"] == int(star_id)]
    if len(star):
        t = t[t["game_date"] >= star["game_date"].min()]
    star_games = set(star["game_id"])
    me = t[t["player_id"] == int(player_id)]
    me = me.assign(pra=me["pts"] + me["reb"] + me["ast"]) if "pra" not in me.columns else me
    w = me[me["game_id"].isin(star_games)]
    wo = me[~me["game_id"].isin(star_games)]

    def per36(g: pd.DataFrame) -> dict:
        mins = float(g["min"].sum())
        return {s: (float(g[s].sum()) / mins * 36 if mins > 0 else float("nan")) for s in STATS}

    return {"n_with": int(len(w)), "n_without": int(len(wo)), "min_with": float(w["min"].sum()),
            "min_without": float(wo["min"].sum()), "with": per36(w), "without": per36(wo)}


def games_without_mask(player_logs: pd.DataFrame, all_logs: pd.DataFrame, star_ids: list[int],
                       team: str, min_games: int = USAGE_MIN_GAMES_WITHOUT) -> tuple[pd.Series, str]:
    """#7 backtest: which of the player's games (rows of `player_logs`, for `team`) were played without
    the Out star(s)? Per star, only games on/after his first game with `team` count (pre-trade games
    aren't 'without'); a star with no games for `team` at all is missing from every game.
    Multiple stars: games without ALL of them; if that leaves < min_games, games without ANY of them.
    Returns (bool mask aligned to player_logs.index, "and"|"or")."""
    mine = player_logs["team_abbr"] == team
    t = all_logs[all_logs["team_abbr"] == team]
    per_star = []
    for sid in star_ids:
        st = t[t["player_id"] == int(sid)]
        missing = ~player_logs["game_id"].isin(set(st["game_id"]))
        if len(st):
            missing &= player_logs["game_date"] >= st["game_date"].min()
        per_star.append(missing)
    if not per_star:
        return pd.Series(False, index=player_logs.index), "and"
    m_all = mine & pd.concat(per_star, axis=1).all(axis=1)
    if len(per_star) > 1 and m_all.sum() < min_games:
        return mine & pd.concat(per_star, axis=1).any(axis=1), "or"
    return m_all, "and"


def defender_absent_mask(player_logs: pd.DataFrame, all_logs: pd.DataFrame,
                         defenders: dict[str, list[int]]) -> pd.Series:
    """#6 backtest: True where the opponent in that game was missing one of its key defenders
    (`defenders` = {team: [player_id, ...]}, identified on current-season numbers). A defender only
    counts as missing on/after his first game for that team (so pre-trade games don't count)."""
    ids = {int(p) for v in defenders.values() for p in v}
    d = all_logs[all_logs["player_id"].isin(ids)]
    played = set(zip(d["game_id"], d["player_id"].astype(int)))
    first = d.groupby(["player_id", "team_abbr"])["game_date"].min().to_dict()
    out = []
    for gid, opp, date in zip(player_logs["game_id"], player_logs["opp_abbr"], player_logs["game_date"]):
        absent = False
        for pid in defenders.get(opp, []):
            f = first.get((int(pid), opp))
            if f is not None and date >= f and (gid, int(pid)) not in played:
                absent = True
                break
        out.append(absent)
    return pd.Series(out, index=player_logs.index, dtype=bool)


def split_is_reliable(sp: dict) -> bool:
    """>= USAGE_MIN_GAMES_WITHOUT games without (brief), plus a usable 'with' baseline and enough minutes."""
    return (sp["n_without"] >= USAGE_MIN_GAMES_WITHOUT and sp["n_with"] >= USAGE_MIN_GAMES_WITH
            and sp["min_without"] >= USAGE_MIN_SPLIT_MINUTES and sp["min_with"] >= USAGE_MIN_SPLIT_MINUTES)


def increase_to_pct(increases: pd.Series, min_candidates: int = USAGE_MIN_CANDIDATES_FOR_PCT) -> pd.Series:
    """Map per-36 PRA increases to (0, 1].

    >= min_candidates: percentile among tonight's candidates, but a non-positive increase is capped at
    0.5 (being the 'least negative' isn't a bump). Fewer: logistic 1/(1+exp(-x/scale)), so a lone
    candidate isn't auto-ranked 100th pct.
    """
    s = increases.astype(float)
    if s.notna().sum() >= min_candidates:
        p = percentile(s)
        return p.where(s > 0, p.clip(upper=0.5))
    return s.map(lambda x: float("nan") if pd.isna(x) else 1 / (1 + math.exp(-x / USAGE_LOGISTIC_SCALE)))


def metric(label, value, unit="", pct=None, rank=None, of=None, league_avg=None) -> dict:
    r = lambda v, n=3: None if v is None or (isinstance(v, float) and math.isnan(v)) else round(float(v), n)
    return {"label": label, "value": r(value, 3), "unit": unit, "pct": r(pct, 3),
            "rank": None if rank is None else int(rank), "of": None if of is None else int(of),
            "league_avg": r(league_avg, 3)}


# ---------------------------------------------------------------- context-backed frames
def _cache(ctx: Context) -> dict:
    if not hasattr(ctx, "_size_personnel_cache"):
        ctx._size_personnel_cache = {}
    return ctx._size_personnel_cache


def _roster(ctx: Context) -> pd.DataFrame:
    """Tonight's players: player_id, team, name. Lineups (fresh) win over players.team_abbr."""
    c = _cache(ctx)
    if "roster" in c:
        return c["roster"]
    teams = set(ctx.opponent)
    lu = ctx.lineups[ctx.lineups["team_abbr"].isin(teams)].dropna(subset=["player_id"])
    a = pd.DataFrame({"player_id": lu["player_id"].astype(int), "team": lu["team_abbr"],
                      "name": lu["player_name"]})
    tp = ctx.tonight_players.dropna(subset=["player_id"])
    b = pd.DataFrame({"player_id": tp["player_id"].astype(int), "team": tp["team_abbr"], "name": tp["name"]})
    df = pd.concat([a, b]).drop_duplicates("player_id").reset_index(drop=True)
    c["roster"] = df
    return df


def _names(ctx: Context) -> dict[int, str]:
    c = _cache(ctx)
    if "names" not in c:
        names = {int(r.player_id): r.name for r in ctx.players.dropna(subset=["player_id"]).itertuples()}
        for r in _one_per_player(ctx.table("player_base")).itertuples():
            names.setdefault(int(r.PLAYER_ID), r.PLAYER_NAME)
        names.update({int(r.player_id): r.name for r in _roster(ctx).itertuples()})
        c["names"] = names
    return c["names"]


def _player_team(ctx: Context) -> dict[int, str]:
    """Current team: players table, overridden by tonight's lineups, fallback stat-table team."""
    c = _cache(ctx)
    if "pteam" not in c:
        m = {int(r.PLAYER_ID): r.TEAM_ABBREVIATION for r in _one_per_player(ctx.table("player_base")).itertuples()}
        m.update({int(r.player_id): r.team_abbr for r in ctx.players.dropna(subset=["player_id", "team_abbr"]).itertuples()})
        m.update({int(r.player_id): r.team for r in _roster(ctx).itertuples()})
        c["pteam"] = m
    return c["pteam"]


def _starter_pos(ctx: Context) -> dict[int, str]:
    s = ctx.starters.dropna(subset=["player_id"])
    return {int(r.player_id): str(r.position or "") for r in s.itertuples()}


def _reb_players(ctx: Context) -> pd.DataFrame:
    """pt_reb + REB_PCT, >= POOL_MIN_MPG, with REB_CH_PCT / REB_PCT_PCT / PLAYER_PCT, indexed by PLAYER_ID."""
    c = _cache(ctx)
    if "reb" in c:
        return c["reb"]
    r = _one_per_player(ctx.table("pt_reb"))[["PLAYER_ID", "MIN", "REB", "REB_CHANCES", "REB_CHANCE_PCT"]]
    a = _one_per_player(ctx.table("player_adv"))[["PLAYER_ID", "REB_PCT"]]
    df = r.merge(a, on="PLAYER_ID", how="inner")
    df = df[df["MIN"].astype(float) >= POOL_MIN_MPG].set_index("PLAYER_ID")
    df["REB_CH_PCT"] = percentile(df["REB_CHANCES"].astype(float))
    df["REB_PCT_PCT"] = percentile(df["REB_PCT"].astype(float))
    df["PLAYER_PCT"] = (df["REB_CH_PCT"] + df["REB_PCT_PCT"]) / 2
    c["reb"] = df
    return df


def _reb_eligible(ctx: Context, pid: int) -> tuple[bool, str | None]:
    if pid not in set(ctx.starters["player_id"].dropna().astype(int)):
        return False, "not a starter tonight"
    m = ctx.min_l10.get(pid)
    if m is None or m < REBOUNDER_MIN_MIN:
        return False, f"{0 if m is None else m:.1f} min over last 10 (< {REBOUNDER_MIN_MIN})"
    return True, None


def _rim_attackers(ctx: Context) -> pd.DataFrame:
    """Small local #3 player side: RA FGA/game + FTA/game (both per game), pct among >= POOL_MIN_MPG."""
    c = _cache(ctx)
    if "rim" in c:
        return c["rim"]
    sl = _one_per_player(ctx.table("player_shot_loc"), gp_col="AGE")[["PLAYER_ID", "Restricted Area|FGA"]]
    b = _one_per_player(ctx.table("player_base"))[["PLAYER_ID", "MIN", "FTA"]]
    df = sl.merge(b, on="PLAYER_ID").rename(columns={"Restricted Area|FGA": "RA_FGA"})
    df = df[df["MIN"].astype(float) >= POOL_MIN_MPG].set_index("PLAYER_ID")
    df["RIM_VOL"] = df["RA_FGA"].astype(float) + df["FTA"].astype(float)
    df["PCT"] = percentile(df["RIM_VOL"])
    c["rim"] = df
    return df


def _usage(ctx: Context) -> pd.DataFrame:
    c = _cache(ctx)
    if "usg" not in c:
        a = _one_per_player(ctx.table("player_adv"))[["PLAYER_ID", "USG_PCT", "MIN"]]
        a = a[a["MIN"].astype(float) >= POOL_MIN_MPG].set_index("PLAYER_ID")
        a["PCT"] = percentile(a["USG_PCT"].astype(float))
        c["usg"] = a
    return c["usg"]


def _defender_frame(ctx: Context) -> pd.DataFrame:
    base = _one_per_player(ctx.table("player_base"))[["PLAYER_ID", "MIN"]].rename(columns={"MIN": "MPG"})
    p36 = _one_per_player(ctx.table("player_per36"))[["PLAYER_ID", "BLK"]].rename(columns={"BLK": "BLK36"})
    h = _one_per_player(ctx.table("hustle"), gp_col="G")[
        ["PLAYER_ID", "MIN", "DEFLECTIONS", "CONTESTED_SHOTS_2PT", "CONTESTED_SHOTS_3PT"]]
    df = base.merge(p36, on="PLAYER_ID").merge(h, on="PLAYER_ID")
    hm = df["MIN"].astype(float).where(df["MIN"].astype(float) > 0)
    df["CS2_36"] = df["CONTESTED_SHOTS_2PT"].astype(float) / hm * 36
    df["CS3_36"] = df["CONTESTED_SHOTS_3PT"].astype(float) / hm * 36
    df["DEFL36"] = df["DEFLECTIONS"].astype(float) / hm * 36
    df["MPG"] = df["MPG"].astype(float)
    pteam = _player_team(ctx)
    df["TEAM"] = df["PLAYER_ID"].map(pteam)
    roster_pos = {int(r.player_id): str(r.position) for r in ctx.players.dropna(subset=["player_id", "position"]).itertuples()}
    spos = _starter_pos(ctx)
    tot = (df["CONTESTED_SHOTS_2PT"].astype(float) + df["CONTESTED_SHOTS_3PT"].astype(float))
    share2 = df["CONTESTED_SHOTS_2PT"].astype(float) / tot.where(tot > 0)

    def is_perim(pid, s2):
        sp = spos.get(pid, "")
        if sp:
            return sp in GUARD_WING_SLOTS
        rp = roster_pos.get(pid)
        if rp:
            return "G" in rp or (rp.startswith("F") and "C" not in rp)
        # Unknown position (most rows): include unless contest profile looks like a big.
        return not (pd.notna(s2) and s2 > BIG_CONTEST_SHARE)

    df["IS_PERIM"] = [is_perim(p, s) for p, s in zip(df["PLAYER_ID"], share2)]
    return df.dropna(subset=["TEAM"])


def _key_defenders(ctx: Context) -> dict[str, dict]:
    c = _cache(ctx)
    if "kd" not in c:
        c["kd"] = identify_key_defenders(_defender_frame(ctx))
    return c["kd"]


def _missing_defenders(ctx: Context) -> dict[str, list[tuple[str, dict]]]:
    """team -> [(kind, defender)] for key defenders listed Out tonight."""
    out: dict[str, list] = {}
    for team in ctx.opponent:
        for kind, d in (_key_defenders(ctx).get(team) or {}).items():
            if d and ctx.is_out(d["PLAYER_ID"]):
                out.setdefault(team, []).append((kind, d))
    return out


# ---------------------------------------------------------------- #5 big rebounder
def _nth_lowest(rank: int) -> str:
    return "lowest" if rank == 1 else f"{ordinal(rank)}-lowest"


def reb_defense_pcts(ctx: Context) -> dict[str, float]:
    d = reb_defense_table(ctx.table("team_adv"), ctx.table("team_ff"))
    return team_pct_dict(pd.Series(d.index), d["DEF_PCT"])


def score_reb(ctx: Context) -> dict[int, ScoreResult]:
    players = _reb_players(ctx)
    dtab = reb_defense_table(ctx.table("team_adv"), ctx.table("team_ff"))
    lg_reb, lg_oreb = float(dtab["REB_PCT"].mean()), float(dtab["OPP_OREB_PCT"].mean())
    n = len(players)
    starters = ctx.starters
    out: dict[int, ScoreResult] = {}
    for r in _roster(ctx).itertuples():
        pid, team = int(r.player_id), r.team
        if pid not in players.index or ctx.is_out(pid):
            continue
        opp = ctx.opponent.get(team)
        if opp not in dtab.index:
            continue
        p = players.loc[pid]
        d = dtab.loc[opp]
        opp_pos = list(starters.loc[starters["team_abbr"] == opp, "position"])
        dpct, bonus = no_center_bonus(float(d["DEF_PCT"]), opp_pos)
        eligible, why = _reb_eligible(ctx, pid)
        ppct = float(p["PLAYER_PCT"])
        notes = []
        if bonus:
            notes.append(f"bonus: {opp} starts no true C (+{NO_CENTER_BONUS:.2f} defense)")
        if why:
            notes.append(f"ineligible: {why}")
        reason = (f"{p['REB_CHANCES']:.1f} rebound chances/game and {p['REB_PCT'] * 100:.1f}% REB% "
                  f"({pct_label(ppct)}); {opp} has the {_nth_lowest(int(d['REB_RANK_LOW']))} team REB% "
                  f"({d['REB_PCT'] * 100:.1f}%) and allows {d['OPP_OREB_PCT'] * 100:.1f}% OREB"
                  + (" with no true C starting." if bonus else "."))
        out[pid] = ScoreResult(
            player_id=pid, team_abbr=team, opp_abbr=opp, score=geo_score(ppct, dpct), player_pct=ppct,
            defense_pct=dpct, qualifies=eligible and qualifies(ppct, dpct), reason=reason,
            player_metrics=[
                metric("Rebound chances", p["REB_CHANCES"], "/g", p["REB_CH_PCT"],
                       rank_desc(players["REB_CHANCES"], pid), n, players["REB_CHANCES"].mean()),
                metric("Rebound %", p["REB_PCT"], "%", p["REB_PCT_PCT"],
                       rank_desc(players["REB_PCT"], pid), n, players["REB_PCT"].mean()),
                metric("Minutes (L10)", ctx.min_l10.get(pid), "min"),
            ],
            defense_metrics=[
                metric("Team REB%", d["REB_PCT"], "%", d["REB_PCT_PCT"], int(d["REB_RANK_LOW"]), len(dtab), lg_reb),
                metric("OREB% allowed", d["OPP_OREB_PCT"], "%", d["OPP_OREB_PCT_PCT"],
                       int(d["OREB_ALLOWED_RANK"]), len(dtab), lg_oreb),
            ],
            notes=notes, boost=NO_CENTER_BONUS if bonus else 0.0,
        )
    return out


# ---------------------------------------------------------------- #6 key defender out
def _defout_dpct(strength: float) -> float:
    return 0.5 + 0.5 * strength


def defout_defense_pcts(ctx: Context) -> dict[str, float]:
    out = {a: 0.5 for a in ctx.team_abbr_by_id.values()}
    for team, missing in _missing_defenders(ctx).items():
        out[team] = max(_defout_dpct(d["STRENGTH"]) for _, d in missing)
    return out


def score_defout(ctx: Context) -> dict[int, ScoreResult]:
    names = _names(ctx)
    roster = _roster(ctx)
    rim, reb, usg = _rim_attackers(ctx), _reb_players(ctx), _usage(ctx)
    spos = _starter_pos(ctx)
    roster_pos = {int(r.player_id): str(r.position) for r in ctx.players.dropna(subset=["player_id", "position"]).itertuples()}
    out: dict[int, ScoreResult] = {}

    def add(pid, team, opp, ppct, dpct, reason, pm, dm, notes):
        cur = out.get(pid)
        s = geo_score(ppct, dpct)
        if cur and cur.score >= s:
            cur.notes.extend(notes)
            return
        res = ScoreResult(player_id=pid, team_abbr=team, opp_abbr=opp, score=s, player_pct=ppct,
                          defense_pct=dpct, qualifies=qualifies(ppct, dpct), reason=reason,
                          player_metrics=pm, defense_metrics=dm, notes=notes + (cur.notes if cur else []),
                          boost=dpct - 0.5)
        out[pid] = res

    for dteam, missing in _missing_defenders(ctx).items():
        team = ctx.opponent[dteam]           # the team FACING the depleted defense
        mates = [int(p) for p in roster.loc[roster["team"] == team, "player_id"] if not ctx.is_out(int(p))]
        for kind, d in missing:
            dname = names.get(d["PLAYER_ID"], str(d["PLAYER_ID"]))
            dpct = _defout_dpct(d["STRENGTH"])
            role = "rim protector" if kind == "rim" else "top perimeter defender"
            dm = [metric(f"{dname} ({role}) strength", d["VALUE"], "", d["STRENGTH"])]
            if kind == "rim":
                for pid in mates:
                    rp = float(rim.loc[pid, "PCT"]) if pid in rim.index else None
                    bp = float(reb.loc[pid, "PLAYER_PCT"]) if pid in reb.index and _reb_eligible(ctx, pid)[0] else None
                    cands = [(x, k) for x, k in ((rp, "rim"), (bp, "reb")) if x is not None and x >= QUALIFY_PCT]
                    if not cands:
                        continue
                    ppct, k = max(cands)
                    if k == "rim":
                        row = rim.loc[pid]
                        reason = (f"{dteam}'s rim protector {dname} is out; {names.get(pid)} takes "
                                  f"{row['RA_FGA']:.1f} shots at the rim and {row['FTA']:.1f} FTA per game.")
                        pm = [metric("Rim FGA + FTA", row["RIM_VOL"], "/g", ppct, rank_desc(rim["RIM_VOL"], pid), len(rim))]
                    else:
                        row = reb.loc[pid]
                        reason = (f"{dteam}'s rim protector {dname} is out; {names.get(pid)} grabs "
                                  f"{row['REB']:.1f} reb on {row['REB_CHANCES']:.1f} chances per game.")
                        pm = [metric("Rebounder pct (#5)", ppct, "", ppct)]
                    add(pid, team, dteam, ppct, dpct, reason, pm, dm, [f"{dname} out ({role})"])
            else:
                def gw(pid):
                    sp = spos.get(pid, "")
                    if sp:
                        return sp in GUARD_WING_SLOTS
                    rp = roster_pos.get(pid, "")
                    return "C" not in rp or "G" in rp
                pool = [p for p in mates if p in usg.index and gw(p)]
                if not pool:
                    continue
                pid = max(pool, key=lambda p: float(usg.loc[p, "USG_PCT"]))
                ppct = float(usg.loc[pid, "PCT"])
                u = float(usg.loc[pid, "USG_PCT"])
                reason = (f"{dteam}'s top perimeter defender {dname} is out; {names.get(pid)} is {team}'s "
                          f"highest-usage guard/wing at {u * 100:.1f}% usage.")
                pm = [metric("Usage rate", u, "%", ppct, rank_desc(usg["USG_PCT"], pid), len(usg), usg["USG_PCT"].mean())]
                add(pid, team, dteam, ppct, dpct, reason, pm, dm, [f"{dname} out ({role})"])
    return out


# ---------------------------------------------------------------- #7 teammate out -> usage bump
def is_rotation_player(base: pd.DataFrame, pid: int) -> bool:
    """Starter or real rotation player: >= USAGE_STAR_MIN_MPG minutes a game over >= USAGE_STAR_MIN_GP games."""
    if pid not in base.index:
        return False
    return (_f(base.loc[pid, "MIN"]) or 0) >= USAGE_STAR_MIN_MPG and (_f(base.loc[pid, "GP"]) or 0) >= USAGE_STAR_MIN_GP


def _usage_stars(ctx: Context, team: str) -> list[int]:
    b = _one_per_player(ctx.table("player_base")).set_index("PLAYER_ID")
    a = _one_per_player(ctx.table("player_adv")).set_index("PLAYER_ID")
    pteam = _player_team(ctx)
    stars = []
    for pid, st in ctx.status.items():
        if st != "Out" or pteam.get(pid) != team:
            continue
        if not is_rotation_player(b, pid):
            continue          # a deep-bench player being out frees up nothing
        pts = _f(b.loc[pid, "PTS"])
        usg = _f(a.loc[pid, "USG_PCT"]) if pid in a.index else None   # fraction, e.g. 0.28
        if (pts or 0) >= USAGE_STAR_PTS or (usg or 0) >= USAGE_STAR_USG:
            stars.append(pid)
    return stars


def score_usage(ctx: Context) -> dict[int, ScoreResult]:
    names = _names(ctx)
    roster = _roster(ctx)
    usg = _usage(ctx)
    logs = ctx.logs
    rows = []
    for team in ctx.opponent:
        stars = _usage_stars(ctx, team)
        if not stars:
            continue
        for pid in roster.loc[roster["team"] == team, "player_id"].astype(int):
            if ctx.is_out(pid) or ctx.min_l10.get(pid, 0) < MIN_AVG_MINUTES_L10:
                continue
            best = None
            for sid in stars:
                sp = with_without_split(logs, pid, sid, team)
                ok = split_is_reliable(sp)
                inc = sp["without"]["pra"] - sp["with"]["pra"] if ok else float("nan")
                key = (ok, inc if ok else 0.0)
                if best is None or key > best[0]:
                    best = (key, sid, sp, ok, inc)
            _, sid, sp, ok, inc = best
            rows.append({"pid": pid, "team": team, "star": sid, "split": sp, "ok": ok, "inc": inc,
                         "others": [s for s in stars if s != sid]})
    if not rows:
        return {}
    df = pd.DataFrame(rows)
    df["inc_pct"] = increase_to_pct(df["inc"].where(df["ok"]))
    out: dict[int, ScoreResult] = {}
    for r in df.itertuples():
        star, me, sp = names.get(r.star, str(r.star)), names.get(r.pid, str(r.pid)), r.split
        notes = [f"also out: {names.get(s, s)}" for s in r.others]
        u = float(usg.loc[r.pid, "USG_PCT"]) if r.pid in usg.index else None
        upct = float(usg.loc[r.pid, "PCT"]) if r.pid in usg.index else None
        pm = []
        if r.ok:
            ppct = float(r.inc_pct)
            reason = (f"{star} is out; {me} averages {sp['without']['pts']:.1f} pts/36 "
                      f"({sp['without']['pra']:.1f} PRA/36) in {sp['n_without']} games without him vs "
                      f"{sp['with']['pts']:.1f} ({sp['with']['pra']:.1f}) with.")
            pm.append(metric("PRA/36 increase", r.inc, "/36", ppct))
            for s in ("pts", "reb", "ast"):
                pm.append(metric(f"{s.upper()}/36 without vs with", sp["without"][s] - sp["with"][s], "/36"))
        else:
            notes.append(f"small sample: {sp['n_without']} games ({sp['min_without']:.0f} min) without, "
                         f"{sp['n_with']} ({sp['min_with']:.0f} min) with; using usage rate")
            ppct = upct
            reason = (f"{star} is out; too small a with/without sample, so ranked on {me}'s "
                      f"{(u or 0) * 100:.1f}% usage ({pct_label(ppct) if ppct else 'unranked'}).")
        if u is not None:
            pm.append(metric("Usage rate", u, "%", upct, rank_desc(usg["USG_PCT"], r.pid), len(usg), usg["USG_PCT"].mean()))
        dpct = 0.5
        out[r.pid] = ScoreResult(
            player_id=r.pid, team_abbr=r.team, opp_abbr=ctx.opponent[r.team],
            score=geo_score(ppct, dpct) if ppct is not None else 0.0, player_pct=ppct, defense_pct=dpct,
            # DEVIATION: defense side is fixed at league-average 0.5 per the brief, so base.qualifies()
            # (both >= QUALIFY_PCT) could never pass; #7 qualifies on the player side alone.
            qualifies=ppct is not None and ppct >= QUALIFY_PCT, reason=reason, player_metrics=pm,
            defense_metrics=[metric("Defense (league average)", 0.5, "", 0.5)], notes=notes,
        )
    return out


def usage_defense_pcts(ctx: Context) -> dict[str, float]:
    return {a: 0.5 for a in ctx.team_abbr_by_id.values()}


def _join_names(names: list[str], word: str) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" {word} " + names[-1]


def usage_similar_games(ctx: Context, player_id: int, logs: pd.DataFrame) -> tuple[pd.Series, str]:
    """Games this season without tonight's Out star teammate(s)."""
    pid = int(player_id)
    team = _player_team(ctx).get(pid)
    stars = [s for s in (_usage_stars(ctx, team) if team else []) if s != pid]
    if not stars:
        return pd.Series(False, index=logs.index), "games without an injured star teammate (none out tonight)"
    mask, mode = games_without_mask(logs, ctx.logs, stars, team)
    names = _names(ctx)
    who = [names.get(s, str(s)) for s in stars]
    return mask, "games without " + _join_names(who, "and" if mode == "and" else "or")


def defout_similar_games(ctx: Context, player_id: int, logs: pd.DataFrame) -> tuple[pd.Series, str]:
    """Games vs opponents that were missing their key defender (the kind that is Out tonight for this
    player's opponent; if none is out, either kind). Defenders are each team's CURRENT rim protector /
    top perimeter defender, and 'missing' = he didn't log minutes in that game (any reason)."""
    team = _player_team(ctx).get(int(player_id))
    opp = ctx.opponent.get(team)
    kinds = [k for k, _ in _missing_defenders(ctx).get(opp, [])] or ["rim", "perim"]
    kd = _key_defenders(ctx)
    defenders = {t: [d[k]["PLAYER_ID"] for k in kinds if d.get(k)] for t, d in kd.items()}
    mask = defender_absent_mask(logs, ctx.logs, defenders)
    role = {("rim",): "their rim protector", ("perim",): "their top perimeter defender"}.get(
        tuple(sorted(set(kinds))), "a key defender")
    return mask, f"games vs opponents missing {role}"


# ---------------------------------------------------------------- scorers
REB = Scorer(
    key="reb", label="Big rebounder vs small / weak-boarding team", group="Size", markets={"reb", "pra", "dd2"},
    score=score_reb, defense_pcts=reb_defense_pcts,
    player_side="Rebound chances per game and rebound % (avg of percentiles, players >= 15 mpg). Starter, "
                ">= 24 min over the last 10.",
    defense_side=f"Opponent team REB% (low = good) averaged with OREB% allowed; +{NO_CENTER_BONUS:.2f} if the "
                 "opponent starts no listed C.",
    data_source="NBA.com tracking rebounding (LeagueDashPtStats), player/team advanced, four factors, lineups.",
    plain="He's a starter who grabs a lot of rebounds, and tonight's opponent is a weak rebounding team "
          "that lets teams get second chances.",
)

DEFOUT = Scorer(
    key="defout", label="Their key defender is out", group="Personnel", markets={"pts", "reb"},
    score=score_defout, defense_pcts=defout_defense_pcts,
    player_side="Rim protector out: rim attackers (rim FGA + FTA/game) or #5 rebounders. Perimeter defender "
                "out: the facing team's highest-usage guard/wing.",
    defense_side="0.5 + 0.5 x the missing defender's strength percentile (rim: BLK/36 + contested 2s/36 pcts; "
                 "perimeter: deflections + contested 3s per 36).",
    data_source="NBA.com Base Per36, hustle stats, shot locations, advanced; official injury report.",
    similar_games=defout_similar_games,
    plain="Tonight's opponent is missing its best defender, which should make it easier for him to score "
          "or rebound.",
)

USAGE = Scorer(
    key="usage", label="Teammate out -> usage bump", group="Personnel", markets={"pts", "pra", "ast"},
    score=score_usage, defense_pcts=usage_defense_pcts,
    player_side=f"Per-36 PRA without vs with an Out teammate who plays >= {USAGE_STAR_MIN_MPG} min/game and "
                f"averages >= {USAGE_STAR_PTS} ppg or >= {USAGE_STAR_USG:.0%} usage; < {USAGE_MIN_GAMES_WITHOUT} "
                "games without -> usage rate.",
    defense_side="League average (0.5). Qualifies on the player side alone.",
    data_source="Game logs this season, NBA.com advanced (USG%), official injury report.",
    similar_games=usage_similar_games,
    plain="One of his team's top scorers is out tonight, so more shots and touches should come his "
          "way, and his numbers have gone up in games that player missed.",
)
