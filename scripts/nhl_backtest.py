"""Backtest the NHL signal candidates the way scripts/nfl_backtest.py does for the NFL.

    python scripts/nhl_backtest.py [--out docs/nhl_backtest.json]

There are no free historical prop lines, so each game gets a stand-in line from his usual (average of
his previous 10 games): goals, assists, power-play points 0.5; points 0.5 (1.5 if he averages 1.1+);
shots, blocked shots and saves the .5 just above his usual (2.7 shots -> 2.5... floor + 0.5).
The stand-in market chance is his own smoothed record of clearing that line in his previous 100 games
plus his last 20, calibrated per bet type so it's right on average. A real book is sharper than that,
so a signal that can't beat it can't beat a book either; one that does is a candidate, not proof.

For every candidate signal and bet type, on games where it was on:
  resid_lift_pts  his hit rate beyond what the stand-in market expected, on vs off (in points)
  resid_z         its z score;  by_season: the same lift in each season (must point the same way)
  brier_gain      our chance (adds his record in games like this one) vs the stand-in market
Who counts: skaters averaging 10+ minutes over their last 10 games; goalies who started.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.nhl import features as F  # noqa: E402

BASE, WIN, REC = 10, 100, 20
K, M, W = 6, 10, 0.5                    # app/edge.py: shrink games, market games, recent-form weight
TOP, LOW = 2 / 3, 1 / 3


def line_for(market: str, usual: np.ndarray) -> np.ndarray:
    if market in ("goals", "ast", "ppp"):
        return np.full_like(usual, 0.5)
    if market == "pts":
        return np.where(usual >= 1.1, 1.5, 0.5)
    return np.floor(usual) + 0.5


def candidates(X: pd.DataFrame, mates: pd.DataFrame) -> dict[str, tuple[set, pd.Series]]:
    """key -> (bet types, per-row flag known before the game)."""
    f = {}
    sk = {"goals", "ast", "pts", "ppp"}
    f["shots_d"] = ({"sog", "goals", "pts", "ast", "ppp"}, X["opp_sa_pct"] >= TOP)
    f["attempts_d"] = ({"sog", "goals"}, X["opp_att_against_pct"] >= TOP)
    f["leaky_d"] = (sk, X["opp_ga_pct"] >= TOP)
    f["weak_goalie"] = (sk | {"sog"}, X["opp_sv_pct"] <= LOW)
    f["backup_goalie"] = (sk, X["opp_backup"] == 1)
    f["pp_chance"] = ({"ppp", "pts", "ast", "goals"}, (X["pp1"] == 1) & (X["opp_pen_pct"] >= TOP))
    f["pp1"] = ({"ppp", "pts", "ast", "goals", "sog"}, X["pp1"] == 1)
    f["high_xgf"] = (sk | {"sog"}, X["xgf_pct"] >= TOP)
    f["opp_b2b"] = (sk | {"sog", "saves"}, (X["opp_b2b"] == 1) & (X["b2b"] == 0))
    f["own_b2b"] = (sk | {"sog", "saves", "blk"}, X["b2b"] == 1)
    f["toi_up"] = (sk | {"sog", "blk"}, X["toi_up"] == 1)
    f["home"] = (set(F.MARKETS), X["home"] == 1)
    f["rink_high"] = ({"sog", "saves", "blk"}, X["rink_pre"] >= X["rink_pre"].quantile(TOP))
    f["opp_shoots"] = ({"blk", "saves"}, X["opp_att_for_pct"] >= TOP)
    f["opp_shoots_sog"] = ({"saves"}, X["opp_sf_pct"] >= TOP)
    f["own_leaky"] = ({"saves", "blk"}, X["sa_pct"] >= TOP)
    f["own_strong_o"] = ({"saves"}, X["sf_pct"] >= TOP)        # his team shoots a lot: fewer shots against?
    f["opp_weak_o"] = ({"saves"}, X["opp_gf_pct"] <= LOW)
    # a regular at his position group is out (forwards for forwards, D for D, PP1 for his PP points)
    if len(mates):
        mo = mates.groupby(["game_id", "team"])["role"].apply(set)
        key = list(zip(X["game_id"], X["team_abbr"]))
        roles = [mo.get(k, set()) for k in key]
        grp = np.where(X["position"] == "D", "D", np.where(X["position"] == "G", "G", "F"))
        on = [(g in r) or ("PP" in r and g != "G") for g, r in zip(grp, roles)]
        f["mate_out"] = ({"goals", "ast", "pts", "sog", "ppp", "blk"}, pd.Series(on, index=X.index))
    return {k: (m, v.fillna(False).astype(bool)) for k, (m, v) in f.items()}


def _prev_sum(v: np.ndarray, starts: np.ndarray, n: int) -> np.ndarray:
    """Sum of v over each row's previous n rows within its player block (rows sorted by player, date)."""
    c = np.concatenate([[0.0], np.cumsum(v)])
    idx = np.arange(len(v))
    lo = np.maximum(idx - n, starts)
    return c[idx] - c[lo]


def run(X: pd.DataFrame, flags: dict) -> pd.DataFrame:
    recs = []
    for market in F.MARKETS:
        if market == "saves":
            D = X[(X["position"] == "G") & (X["started"] == 1)].copy()
        else:
            D = X[(X["position"] != "G")].copy()
        D = D[D[market].notna()].sort_values(["player_id", "game_date"]).reset_index()
        if not len(D):
            continue
        pid = D["player_id"].to_numpy()
        first = np.r_[True, pid[1:] != pid[:-1]]
        starts = np.maximum.accumulate(np.where(first, np.arange(len(D)), 0))
        stat = D[market].to_numpy(float)
        n_prev = np.arange(len(D)) - starts
        usual = _prev_sum(stat, starts, BASE) / np.clip(np.minimum(n_prev, BASE), 1, None)
        ok = (n_prev >= 6) & (D["season"].to_numpy() >= D["season"].min() + 1)
        if market != "saves":
            ok &= D["toi10"].to_numpy(float) >= 10
        line = line_for(market, usual)
        y = (stat > line).astype(float)
        # his record at this line: previous WIN games and last REC games
        uniq = np.unique(line[ok])
        hit_win = np.zeros(len(D)); hit_rec = np.zeros(len(D))
        by_line = {}
        for L in uniq:
            ind = (stat > L).astype(float)
            m = line == L
            hw = _prev_sum(ind, starts, WIN); hr = _prev_sum(ind, starts, REC)
            hit_win[m], hit_rec[m] = hw[m], hr[m]
            by_line[L] = ind
        n_win = np.minimum(n_prev, WIN).astype(float)
        n_rec = np.minimum(n_prev, REC).astype(float)
        p_all = (hit_win + 1) / (n_win + 2)
        our0 = (K * p_all + M * p_all + W * hit_rec) / (K + M + W * n_rec)
        base = pd.DataFrame({"market": market, "season": D["season"], "y": y, "our0": our0, "pid": pid})[ok]
        bias = (base["y"] - base["our0"]).mean()
        for key, (mk, flag) in flags.items():
            if market not in mk:
                continue
            fl = flag.reindex(D["index"]).to_numpy(bool)
            nsim = _prev_sum(fl.astype(float), starts, WIN)
            beats = np.zeros(len(D))
            for L in uniq:
                m = line == L
                beats[m] = _prev_sum(fl * by_line[L], starts, WIN)[m]
            our = (beats + K * p_all + M * p_all + W * hit_rec) / (nsim + K + M + W * n_rec)
            recs.append(pd.DataFrame({"signal": key, "market": market, "season": D["season"].to_numpy()[ok],
                                      "on": fl[ok].astype(int), "y": y[ok],
                                      "mkt": np.clip(our0[ok] + bias, .02, .98), "our": np.clip(our[ok] + bias, .02, .98),
                                      "nsim": nsim[ok], "beats": beats[ok], "usual": usual[ok], "line": line[ok]}))
    return pd.concat(recs, ignore_index=True)


def summarize(R: pd.DataFrame) -> list[dict]:
    rows = []
    for (k, m), g in R.groupby(["signal", "market"]):
        on, off = g[g["on"] == 1], g[g["on"] == 0]
        if len(on) < 200 or len(off) < 200:
            continue
        r1, r0 = (on["y"] - on["mkt"]).mean(), (off["y"] - off["mkt"]).mean()
        se = math.sqrt(on["y"].var() / len(on) + off["y"].var() / len(off))
        by = {}
        for s, x in on.groupby("season"):
            o = off[off["season"] == s]
            if len(x) >= 50 and len(o) >= 50:
                by[int(s)] = round(((x["y"] - x["mkt"]).mean() - (o["y"] - o["mkt"]).mean()) * 100, 1)
        d = (on["mkt"] - on["y"]) ** 2 - (on["our"] - on["y"]) ** 2
        rows.append({"signal": k, "market": m, "n_on": len(on), "n_off": len(off),
                     "hit_on": round(on["y"].mean(), 4), "hit_off": round(off["y"].mean(), 4),
                     "exp_on": round(on["mkt"].mean(), 4),
                     "resid_lift_pts": round((r1 - r0) * 100, 2), "resid_z": round((r1 - r0) / se, 2) if se else None,
                     "by_season": by, "same_way": bool(by) and (all(v > 0 for v in by.values()) or all(v < 0 for v in by.values())),
                     "brier_gain": round(float(d.mean()) * 1000, 3),
                     "brier_gain_z": round(float(d.mean() / (d.std() / math.sqrt(len(d)))), 2) if d.std() else None})
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs" / "nhl_backtest.json"))
    a = ap.parse_args()
    t0 = time.time()
    b = F.build()
    X = b["logs"]
    print(f"built {len(X)} player-games in {time.time() - t0:.0f}s", flush=True)
    flags = candidates(X, b.get("mates_out", pd.DataFrame()))
    R = run(X, flags)
    rows = summarize(R)
    rows.sort(key=lambda r: (r["market"], -abs(r["resid_z"] or 0)))
    Path(a.out).write_text(json.dumps({"summary": rows, "n_games": int(len(X))}, indent=1))
    for r in rows:
        mark = "*" if r["same_way"] and abs(r["resid_z"] or 0) >= 2 else " "
        print(f"{mark} {r['market']:6} {r['signal']:15} n={r['n_on']:6} hit {r['hit_on']:.3f} vs exp {r['exp_on']:.3f}"
              f"  lift {r['resid_lift_pts']:+6.2f} z {r['resid_z']:+5.2f}  {r['by_season']}  brier {r['brier_gain']:+.2f}")
    print(f"done in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
