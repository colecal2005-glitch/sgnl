"""Play-type mismatches (#1 PnR ball handler, #2 roll man) from NBA.com Synergy tables.

Player side: offensive possessions per game for the play type; only players at or above the volume
threshold are ranked (percentile among qualifiers). Players under the threshold still get a result
(qualifies=False, player_pct=None) so the UI can explain why they're missing. Players absent from the
Synergy table are under NBA.com's own volume cutoff and are skipped entirely.

Defense side: 0.7 * pct(possessions faced per game) + 0.3 * pct(shrunk PPP allowed), over all 30 teams.
"""
from __future__ import annotations

import pandas as pd

from app.config import PNR_HANDLER_MIN_POSS, ROLLMAN_MIN_POSS
from app.mismatches.base import (
    Context, Scorer, ScoreResult, geo_score, ordinal, pct_label, percentile, qualifies, rank_desc,
    shrink_ppp, team_pct_dict,
)

W_VOLUME = 0.7
W_PPP = 0.3


# ---------------------------------------------------------------- pure helpers (unit-tested)
def aggregate_players(off: pd.DataFrame) -> pd.DataFrame:
    """Collapse traded players' multiple team rows into one row per PLAYER_ID (GP-weighted).

    Returns columns PLAYER_ID, PLAYER_NAME, TEAM_ABBREVIATION (team with most GP), GP, POSS (per game),
    PPP (possession-weighted), TOTAL_POSS.
    """
    df = off.dropna(subset=["PLAYER_ID"]).copy()
    df["PLAYER_ID"] = df["PLAYER_ID"].astype(int)
    df["TOTAL_POSS"] = df["POSS"].astype(float) * df["GP"].astype(float)
    df["TOTAL_PTS"] = df["PPP"].astype(float) * df["TOTAL_POSS"]
    df = df.sort_values("GP", ascending=False)
    g = df.groupby("PLAYER_ID", sort=False)
    out = g.agg(PLAYER_NAME=("PLAYER_NAME", "first"), TEAM_ABBREVIATION=("TEAM_ABBREVIATION", "first"),
                GP=("GP", "sum"), TOTAL_POSS=("TOTAL_POSS", "sum"), TOTAL_PTS=("TOTAL_PTS", "sum"))
    out["POSS"] = out["TOTAL_POSS"] / out["GP"].where(out["GP"] > 0)
    out["PPP"] = out["TOTAL_PTS"] / out["TOTAL_POSS"].where(out["TOTAL_POSS"] > 0)
    return out.reset_index()[["PLAYER_ID", "PLAYER_NAME", "TEAM_ABBREVIATION", "GP", "POSS", "PPP", "TOTAL_POSS"]]


def player_percentiles(players: pd.DataFrame, min_poss: float) -> pd.DataFrame:
    """Add QUALIFIED, PCT (percentile of POSS among qualifiers, NaN otherwise), RANK and N_QUAL."""
    df = players.copy()
    df["QUALIFIED"] = df["POSS"] >= min_poss
    q = df.loc[df["QUALIFIED"], "POSS"]
    df["PCT"] = percentile(q).reindex(df.index)
    df["RANK"] = q.rank(ascending=False, method="min").reindex(df.index)
    df["N_QUAL"] = int(len(q))
    return df


def defense_table(team_def: pd.DataFrame, ppp_weight: float = W_PPP) -> pd.DataFrame:
    """Team defensive Synergy rows -> per-team POSS, PPP, PPP_ADJ, POSS_PCT_RANK..., DEF_PCT.

    PPP_ADJ shrinks toward the possession-weighted league PPP using n = POSS * GP total possessions.
    Higher volume faced and higher PPP allowed are both good for the offensive player.
    ppp_weight=0 -> volume only (transition: PPP allowed is noise per the brief).
    """
    df = team_def.dropna(subset=["TEAM_ABBREVIATION"]).copy()
    df["POSS"] = df["POSS"].astype(float)
    df["PPP"] = df["PPP"].astype(float)
    df["N"] = df["POSS"] * df["GP"].astype(float)
    league = float((df["PPP"] * df["N"]).sum() / df["N"].sum()) if df["N"].sum() > 0 else float(df["PPP"].mean())
    df["PPP_ADJ"] = [shrink_ppp(p, n, league) for p, n in zip(df["PPP"], df["N"])]
    df["LEAGUE_PPP"] = league
    df["VOL_PCT"] = percentile(df["POSS"])
    df["PPP_PCT"] = percentile(df["PPP_ADJ"])
    df["DEF_PCT"] = (1 - ppp_weight) * df["VOL_PCT"] + ppp_weight * df["PPP_PCT"]
    df = df.set_index("TEAM_ABBREVIATION")
    df["VOL_RANK"] = df["POSS"].rank(ascending=False, method="min").astype(int)
    df["PPP_RANK"] = df["PPP_ADJ"].rank(ascending=False, method="min").astype(int)
    return df


def _most_label(rank: int) -> str:
    return "the most" if rank == 1 else f"the {ordinal(rank)}-most"


# ---------------------------------------------------------------- scorer factory
def _make(key: str, label: str, play_type: str, noun: str, faced_label: str, faced: str,
          min_poss: float, markets: set[str], ppp_weight: float = W_PPP, plain: str = "") -> Scorer:
    def _defense(ctx: Context) -> pd.DataFrame:
        cache = ctx.__dict__.setdefault("_playtype_def", {})
        if play_type not in cache:
            cache[play_type] = defense_table(ctx.synergy(play_type, "Defensive", "T"), ppp_weight)
        return cache[play_type]

    def defense_pcts(ctx: Context) -> dict[str, float]:
        d = _defense(ctx)
        return team_pct_dict(pd.Series(d.index), d["DEF_PCT"].reset_index(drop=True))

    def score(ctx: Context) -> dict[int, ScoreResult]:
        d = _defense(ctx)
        pl = player_percentiles(aggregate_players(ctx.synergy(play_type, "Offensive", "P")), min_poss)
        cur_team = dict(zip(ctx.players["player_id"].astype(int), ctx.players["team_abbr"]))
        league_poss = float(pl["POSS"].mean()) if len(pl) else None
        league_def_poss = float(d["POSS"].mean())
        out: dict[int, ScoreResult] = {}
        for r in pl.itertuples():
            pid = int(r.PLAYER_ID)
            team = cur_team.get(pid) or r.TEAM_ABBREVIATION
            opp = ctx.opponent.get(team)
            if opp is None or ctx.is_out(pid):
                continue
            p_pct = None if pd.isna(r.PCT) else float(r.PCT)
            has_def = opp in d.index
            d_pct = float(d.at[opp, "DEF_PCT"]) if has_def else None
            s = geo_score(p_pct, d_pct) if p_pct is not None and d_pct is not None else 0.0

            player_metrics = [{
                "label": f"{noun} poss/game", "value": round(float(r.POSS), 1), "unit": "poss/g",
                "pct": p_pct, "rank": None if pd.isna(r.RANK) else int(r.RANK),
                "of": int(r.N_QUAL), "league_avg": round(league_poss, 1) if league_poss is not None else None,
            }]
            defense_metrics, notes = [], []
            if has_def:
                row = d.loc[opp]
                defense_metrics = [
                    {"label": f"{faced_label} poss faced/game",
                     "value": round(float(row["POSS"]), 1), "unit": "poss/g", "pct": float(row["VOL_PCT"]),
                     "rank": int(row["VOL_RANK"]), "of": len(d), "league_avg": round(league_def_poss, 1)},
                ]
                if ppp_weight > 0:
                    defense_metrics.append(
                    {"label": "Adj. PPP allowed", "value": round(float(row["PPP_ADJ"]), 3), "unit": "PPP",
                     "pct": float(row["PPP_PCT"]), "rank": int(row["PPP_RANK"]), "of": len(d),
                     "league_avg": round(float(row["LEAGUE_PPP"]), 3)})

            # reason
            if p_pct is None:
                head = (f"Takes {r.POSS:.1f} {noun} possessions per game, below the {min_poss:g}/game "
                        f"threshold to be ranked")
            else:
                head = f"Takes {r.POSS:.1f} {noun} possessions per game ({pct_label(p_pct)})"
            if has_def:
                row = d.loc[opp]
                tail = f"{opp} faces {_most_label(int(row['VOL_RANK']))} {faced} possessions in the league"
                pr = int(row["PPP_RANK"])
                if ppp_weight <= 0:
                    pass
                elif pr <= 5:
                    tail += f" and allows the {ordinal(pr)}-highest adj. PPP ({row['PPP_ADJ']:.2f})"
                elif pr >= len(d) - 4:
                    tail += f" but allows the {ordinal(len(d) - pr + 1)}-lowest adj. PPP ({row['PPP_ADJ']:.2f})"
                reason = f"{head}; {tail}."
            else:
                reason = f"{head}; no Synergy defense data for {opp}."
                notes.append("missing defense data")

            out[pid] = ScoreResult(
                player_id=pid, team_abbr=team, opp_abbr=opp, score=s, player_pct=p_pct, defense_pct=d_pct,
                qualifies=qualifies(p_pct, d_pct), reason=reason,
                player_metrics=player_metrics, defense_metrics=defense_metrics, notes=notes,
            )
        return out

    return Scorer(
        key=key, label=label, group="Play type", markets=markets, score=score, defense_pcts=defense_pcts,
        player_side=f"{noun} possessions per game (Synergy); ranked only at "
                    f"≥ {min_poss:g}/game.",
        defense_side=(f"Team {noun} possessions faced per game (volume only; PPP allowed here is noise)."
                      if ppp_weight <= 0 else
                      f"Team {noun} possessions faced per game ({1 - ppp_weight:.0%}) blended with PPP allowed, "
                      f"shrunk toward league average with k=100 possessions ({ppp_weight:.0%})."),
        data_source=f"NBA.com Synergy play types ({play_type}), per-game, regular season.",
        plain=plain,
    )


PNR = _make("pnr", "PnR ball handler vs PnR-friendly defense", "PRBallHandler", "PnR ball-handler",
            "PnR handler", "handler", PNR_HANDLER_MIN_POSS, {"pts", "ast", "pra"},
            plain="He runs a lot of pick-and-rolls as the ball handler, and tonight's opponent lets teams "
                  "run a lot of them against it.")
ROLL = _make("roll", "Roll man vs roll-friendly defense", "PRRollMan", "PnR roll-man",
             "PnR roll-man", "roll-man", ROLLMAN_MIN_POSS, {"pts", "reb"},
             plain="He's the big who sets the screen and dives to the basket on pick-and-rolls, and tonight's "
                   "opponent gives up a lot of those plays.")
