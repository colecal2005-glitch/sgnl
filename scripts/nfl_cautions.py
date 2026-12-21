"""NFL cautions: what should make us LESS sure of an over. Measured on 2023-2025 like scripts/nfl_backtest.py.

    python scripts/nfl_cautions.py [--out docs/nfl_cautions.json]

Each player-game gets the same stand-in line (the .5 above his 8-game average) and the same stand-in
market (his own smoothed record of clearing a line that far from his average, plus his last 20).
residual = went over (1/0) - that stand-in chance. A condition whose residual is below the rest is
something the player's own history misses: a caution.

1. Game script: his team's closing spread, in buckets (underdog by 7+ ... favored by 7+).
2. Weather this game: wind 15+ mph or 25F or colder outdoors; rain or snow (play-by-play weather text).
3. Starting QB change: his team starts a different QB than the one who started most of its last 4 games.
4. Teammate back: a key teammate who missed some of his last 8 games is back on the field.
5. Outlier games in his baseline: does his 8-game average predict the next game better if past games that
   were outliers (bad weather, a 21+ point blowout, or a game he played under 60% of his usual snaps) are
   left out? And does leaving out the games a returning teammate missed help? (mean absolute error)
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.nfl import features as F  # noqa: E402

BASE, K, M, W = 8, 6, 10, 0.5
TARGET = (2023, 2024, 2025)
POS_MARKETS = {"QB": ["pass_yds", "pass_td", "rush_yds"], "RB": ["rush_yds", "rec", "rec_yds", "rr_yds", "td"],
               "WR": ["rec_yds", "rec", "td"], "TE": ["rec_yds", "rec", "td"]}
MIN_USUAL = {"pass_yds": 150, "pass_td": 0.8, "rush_yds": 15, "rec_yds": 20, "rec": 2, "rr_yds": 40, "td": 0.15}
SCRIPT = [("dog7", -99, -7), ("dog3", -6.5, -3), ("close", -2.5, 2.5), ("fav3", 3, 6.5), ("fav7", 7, 99)]
WET = re.compile(r"rain|snow|shower|sleet|drizzle|flurr|storm", re.I)


def game_extras(raw_dir: Path, seasons: list[int]) -> pd.DataFrame:
    """(game_id) -> wet (rain/snow in the play-by-play weather text), home margin, home/away starting QBs."""
    w = []
    for y in seasons:
        f = raw_dir / f"pbp_{y}.parquet"
        if f.exists():
            w.append(pd.read_parquet(f, columns=["game_id", "weather"]).drop_duplicates("game_id"))
    wx = pd.concat(w, ignore_index=True)
    wx["wet"] = wx["weather"].fillna("").str.contains(WET).astype(int)
    s = pd.read_csv(raw_dir / "games.csv", low_memory=False)
    s["margin"] = s["home_score"] - s["away_score"]
    return s[["game_id", "home_team", "away_team", "margin", "home_qb_id", "away_qb_id", "gameday"]].merge(
        wx[["game_id", "wet"]], on="game_id", how="left")


def run(L: pd.DataFrame, mo: pd.DataFrame, ex: pd.DataFrame) -> pd.DataFrame:
    ex = ex.set_index("game_id")
    L = L.copy()
    L["wet"] = L["game_id"].map(ex["wet"]).fillna(0)
    home = L["team"] == L["game_id"].map(ex["home_team"])
    L["margin"] = np.where(home, 1, -1) * L["game_id"].map(ex["margin"])
    L["qb"] = np.where(home, L["game_id"].map(ex["home_qb_id"]), L["game_id"].map(ex["away_qb_id"]))
    L["bad_wx"] = ((L["indoor"] == 0) & ((L["wind"] >= 15) | (L["temp"] <= 25))).astype(int)
    # starting QB change: this game's starter vs the team's most common starter over its previous 4 games
    tq = L.drop_duplicates(["game_id", "team"])[["team", "season", "week", "game_id", "qb"]].sort_values(
        ["team", "season", "week"])
    prev = []
    for _, g in tq.groupby("team"):
        q = g["qb"].tolist()
        for i in range(len(q)):
            p = [x for x in q[max(0, i - 4):i] if isinstance(x, str)]
            prev.append(max(set(p), key=p.count) if p else None)
    tq["qb_prev"] = prev
    L = L.merge(tq[["game_id", "team", "qb_prev"]], on=["game_id", "team"], how="left")
    L["qb_change"] = (L["qb_prev"].notna() & L["qb"].notna() & (L["qb"] != L["qb_prev"])).astype(int)
    played = set(zip(L["game_id"], L["gsis"]))
    outs = F.mates_out_by_game(mo)
    L = L.sort_values(["gsis", "season", "week"]).reset_index(drop=True)
    recs = []
    for gsis, idx in L.groupby("gsis", sort=False).indices.items():
        pos = L.at[idx[0], "position"]
        G = L.loc[idx]
        snaps = G["min"].to_numpy(float)
        gids, teams = G["game_id"].tolist(), G["team"].tolist()
        out_here = [{g for g, _ in outs.get((gi, tm), []) if g != gsis} for gi, tm in zip(gids, teams)]
        outlier = ((G["bad_wx"] == 1) | (G["wet"] == 1) | (G["margin"].abs() >= 21)).to_numpy()
        outlier_wx = ((G["bad_wx"] == 1) | (G["wet"] == 1)).to_numpy()
        blow = (G["margin"].abs() >= 21).to_numpy()
        for market in POS_MARKETS.get(pos, []):
            stat = G[market].to_numpy(float)
            n = len(idx)
            for t in range(8, n):
                if G["season"].iat[t] not in TARGET:
                    continue
                prior = list(range(t - BASE, t))
                usual = float(stat[prior].mean())
                if usual < MIN_USUAL[market] or not (np.nanmean(snaps[t - 3:t]) >= 35):
                    continue
                w = [j for j in range(t) if G["season"].iat[j] >= G["season"].iat[t] - 1]
                line = 0.5 if market == "td" else math.floor(usual) + 0.5
                gap = line - usual
                beat = [stat[j] - stat[max(0, j - BASE):j].mean() for j in w if j >= 3]
                p_all = (sum(b > gap for b in beat) + 1) / (len(beat) + 2)
                r20 = stat[max(0, t - 20):t]
                our0 = (K * p_all + M * p_all + W * (r20 > line).sum()) / (K + M + W * len(r20))
                y = int(stat[t] > line)
                # baseline variants
                med = np.nanmedian(snaps[prior])
                early = snaps[prior] < 0.6 * med
                clean = [j for j, e in zip(prior, early) if not (outlier[j] or e)]
                u_clean = float(stat[clean].mean()) if len(clean) >= 4 else usual
                def u_without(bad):
                    keep_ = [j for j, b in zip(prior, bad) if not b]
                    return float(stat[keep_].mean()) if len(keep_) >= 4 else usual
                u_early = u_without(early)
                u_wx = u_without([outlier_wx[j] for j in prior])
                u_blow = u_without([blow[j] for j in prior])
                back = {g for j in prior if teams[j] == teams[t] for g in out_here[j]} - out_here[t]
                back = {g for g in back if (gids[t], g) in played}
                keep = [j for j in prior if not (out_here[j] & back)]
                u_back = float(stat[keep].mean()) if back and len(keep) >= 3 else usual
                gone = [j for j in prior if (out_here[j] & back)]
                spike = bool(back and gone and len(keep) >= 3 and stat[gone].mean() >= 1.25 * max(stat[keep].mean(), 1e-9)
                             and stat[gone].mean() - stat[keep].mean() >= {"rec": 1, "td": 0.2, "pass_td": 0.3}.get(market, 10))
                wts = np.array([0.5 if (out_here[j] & back) else 1.0 for j in prior])
                u_half = float((stat[prior] * wts).sum() / wts.sum()) if back else usual
                sp = G["spread"].iat[t]
                bucket = next((b for b, lo, hi in SCRIPT if lo <= sp <= hi), None) if pd.notna(sp) else None
                recs.append({"market": market, "pos": pos, "season": int(G["season"].iat[t]), "y": y, "our0": our0,
                             "res": y - our0, "stat": stat[t], "usual": usual, "u_clean": u_clean, "u_back": u_back,
                             "u_early": u_early, "u_wx": u_wx, "u_blow": u_blow, "u_half": u_half, "spike": int(spike),
                             "script": bucket, "spread": sp, "bad_wx": int(G["bad_wx"].iat[t]),
                             "wet": int(G["wet"].iat[t]), "qb_change": int(G["qb_change"].iat[t]) if pos != "QB" else 0,
                             "back": int(bool(back)), "n_clean_dropped": BASE - len(clean)})
    return pd.DataFrame(recs)


def lift(R: pd.DataFrame, on: pd.Series) -> dict:
    a, b = R.loc[on, "res"], R.loc[~on, "res"]
    if len(a) < 30:
        return {"n": int(len(a))}
    d = a.mean() - b.mean()
    se = math.sqrt(a.var() / len(a) + b.var() / len(b))
    by = {int(s): round(float(R.loc[on & (R["season"] == s), "res"].mean() - R.loc[~on & (R["season"] == s), "res"].mean()) * 100, 1)
          for s in TARGET if (on & (R["season"] == s)).sum() >= 10}
    return {"n": int(len(a)), "hit_on": round(float(R.loc[on, "y"].mean()), 3), "resid_pts": round(d * 100, 1),
            "z": round(d / se, 2), "by_season": by, "half_logit": round(2 * d, 3)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs" / "nfl_cautions.json"))
    a = ap.parse_args()
    raw_dir = ROOT / "data" / "raw" / "nfl"
    seasons = [2022, 2023, 2024, 2025]
    b = F.build(F.load_raw(raw_dir, seasons))
    R = run(b["logs"], b["mates_out"], game_extras(raw_dir, seasons))
    out = {"n": len(R), "script": {}, "weather": {}, "qb_change": {}, "back": {}, "baseline": {}}
    for m, Rm in R.groupby("market"):
        out["script"][m] = {bk: lift(Rm, Rm["script"] == bk) for bk, _, _ in SCRIPT}
        out["weather"][m] = {"bad_wx": lift(Rm, Rm["bad_wx"] == 1), "wet": lift(Rm, Rm["wet"] == 1)}
        out["qb_change"][m] = lift(Rm, Rm["qb_change"] == 1)
        out["back"][m] = lift(Rm, Rm["back"] == 1)
        mae = lambda u: float((Rm["stat"] - Rm[u]).abs().mean())  # noqa: E731
        bk = Rm[Rm["back"] == 1]
        out["baseline"][m] = {
            "mae_all": round(mae("usual"), 3), "mae_clean": round(mae("u_clean"), 3),
            "rows_changed_clean": int((Rm["u_clean"] != Rm["usual"]).sum()),
            "back_rows": int(len(bk)),
            "mae_back_all": round(float((bk["stat"] - bk["usual"]).abs().mean()), 3) if len(bk) else None,
            "mae_back_kept": round(float((bk["stat"] - bk["u_back"]).abs().mean()), 3) if len(bk) else None,
            "back_actual_minus_usual": round(float((bk["stat"] - bk["usual"]).mean()), 2) if len(bk) else None,
            "mae_early": round(mae("u_early"), 3), "mae_wx": round(mae("u_wx"), 3), "mae_blow": round(mae("u_blow"), 3),
            "mae_back_half": round(float((bk["stat"] - bk["u_half"]).abs().mean()), 3) if len(bk) else None,
        }
        sp = Rm[Rm["spike"] == 1]
        out["baseline"][m].update({
            "spike_rows": int(len(sp)),
            "mae_spike_all": round(float((sp["stat"] - sp["usual"]).abs().mean()), 3) if len(sp) else None,
            "mae_spike_kept": round(float((sp["stat"] - sp["u_back"]).abs().mean()), 3) if len(sp) else None,
            "mae_spike_half": round(float((sp["stat"] - sp["u_half"]).abs().mean()), 3) if len(sp) else None,
            "spike_actual_minus_usual": round(float((sp["stat"] - sp["usual"]).mean()), 2) if len(sp) else None,
            "spike_actual_minus_kept": round(float((sp["stat"] - sp["u_back"]).mean()), 2) if len(sp) else None})
        out["spike"] = out.get("spike", {})
        out["spike"][m] = lift(Rm, Rm["spike"] == 1)
    Path(a.out).write_text(json.dumps(out, indent=1, default=float))
    print(json.dumps(out, indent=1, default=float))


if __name__ == "__main__":
    main()
