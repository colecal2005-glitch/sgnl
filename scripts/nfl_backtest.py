"""Backtest the NFL signal candidates on 2023-2025, the way app/edge.py scores an NBA signal.

    python scripts/nfl_backtest.py [--out docs/nfl_backtest.json]

There are no free historical prop lines, so each game gets a stand-in line: his average over the 8
games before it, set to the .5 just above the whole number (64.3 yards -> 64.5; 4.1 catches -> 4.5;
anytime TD -> 0.5). The stand-in market chance is his own smoothed record of clearing a line that far
from his average in his earlier games (this season + last), which is what app/edge.py calls p_all.
A real book is sharper than that, so a signal that can't beat it can't beat a book either; one that
does beat it is a candidate, not proof.

For every candidate signal and bet type we measure, on games where the signal was on:
  lift      hit rate at the stand-in line, signal on vs off (two-proportion z)
  model     Brier of app/edge.py's chance (similar games + recent form + the market prior) vs the
            stand-in market's Brier. Positive = the signal's history adds information.
  filters   the NBA tools: cleared tonight's line in 85%+ of his similar games (4+), and 65%+ recent
  validated the NBA 'validated' rule: 8%+ better in similar games (4+), beat-rate 60%+, Solid edge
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

from app.nfl import features as F  # noqa: E402

BASE = 8                  # "his usual" = average of the 8 games before
K, M, W = 6, 10, 0.5      # app/edge.py: EDGE_SHRINK_GAMES, EDGE_MARKET_GAMES, EDGE_L20_WEIGHT
TARGET_SEASONS = (2023, 2024, 2025)
TOP = 2 / 3

POS_MARKETS = {"QB": ["pass_yds", "pass_td", "rush_yds"],
               "RB": ["rush_yds", "rec", "rec_yds", "rr_yds", "td"],
               "WR": ["rec_yds", "rec", "td"],
               "TE": ["rec_yds", "rec", "td"]}
MIN_USUAL = {"pass_yds": 150, "pass_td": 0.8, "rush_yds": 15, "rec_yds": 20, "rec": 2, "rr_yds": 40, "td": 0.15}


# ---------------------------------------------------------------- the candidates (each a per-game flag, known pre-game)
def facet_pct(L: pd.DataFrame, market: str, facet_of) -> pd.Series:
    out = pd.Series(np.nan, index=L.index)
    for pos in ("QB", "RB", "WR", "TE"):
        f = facet_of(pos, market)
        if f and f"opp_{f}_pct" in L:
            m = L["position"] == pos
            out[m] = L.loc[m, f"opp_{f}_pct"]
    return out


def pass_facet(pos, market):
    if market in ("pass_yds", "pass_td"):
        return "QB_pass_yds" if pos == "QB" else None
    if market in ("rec_yds", "rec"):
        return f"{pos}_rec_yds" if pos in ("RB", "WR", "TE") else None
    return None


def run_facet(pos, market):
    if market in ("rush_yds", "rr_yds"):
        return f"{pos}_rush_yds" if pos in ("QB", "RB") else None
    return None


def td_facet(pos, market):
    return f"{pos}_td" if market == "td" and pos in ("RB", "WR", "TE") else None


SIGNALS = {
    # key: (label, markets it can apply to, fn(L, market) -> bool Series)
    "pass_d": ("Opponent soft vs his position through the air", {"pass_yds", "pass_td", "rec_yds", "rec"},
               lambda L, m: facet_pct(L, m, pass_facet) >= TOP),
    "run_d": ("Opponent soft vs his position on the ground", {"rush_yds", "rr_yds"},
              lambda L, m: facet_pct(L, m, run_facet) >= TOP),
    "td_d": ("Opponent gives up the most TDs to his position", {"td"},
             lambda L, m: facet_pct(L, m, td_facet) >= TOP),
    "redzone": ("Opponent allows the most red-zone plays", {"td", "pass_td"},
                lambda L, m: L["opp_rz_allowed_pct"] >= TOP),
    "pace": ("Opponent faces the most plays (pace)", set(F.MARKETS),
             lambda L, m: L["opp_plays_pct"] >= TOP),
    "mate_out": ("Key teammate out", {"rec_yds", "rec", "rush_yds", "rr_yds", "td"}, None),     # special-cased
    "script_high": ("High team total (implied 24.5+)", set(F.MARKETS), lambda L, m: L["implied"] >= 24.5),
    "script_dog": ("Underdog by 6+ (throwing to catch up)", {"pass_yds", "pass_td", "rec_yds", "rec"},
                   lambda L, m: L["spread"] <= -6),
    "script_fav": ("Favored by 6+ (running out the clock)", {"rush_yds", "rr_yds", "td"},
                   lambda L, m: L["spread"] >= 6),
    "indoor": ("Dome or closed roof", {"pass_yds", "pass_td", "rec_yds", "rec"}, lambda L, m: L["indoor"] == 1),
    "weather_bad": ("Wind 15+ mph or 25F or colder, outdoors", {"pass_yds", "pass_td", "rec_yds", "rec"},
                    lambda L, m: (L["indoor"] == 0) & ((L["wind"] >= 15) | (L["temp"] <= 25))),
    "short_rest": ("Short week (4 days rest or less)", set(F.MARKETS), lambda L, m: L["rest"] <= 4),
    "long_rest": ("Extra rest (10+ days, off a bye)", set(F.MARKETS), lambda L, m: L["rest"] >= 10),
    "snap_up": ("Snap share rising (last 2 games 12+ pts above the 6 before)", set(F.MARKETS),
                lambda L, m: L["snap_up"] == 1),
    "rz_role": ("Big red-zone role (25%+ of team red-zone looks)", {"td"},
                lambda L, m: L["rz_share_pre"] >= 0.25),
}
KEYS = list(SIGNALS)
KEEP = ["pass_d", "run_d", "mate_out", "script_high"]      # what made the cut (docs/nfl-signals.md)


def mate_roles(market: str) -> set[str]:
    if market in ("rec_yds", "rec"):
        return {"target"}
    if market == "rush_yds":
        return {"carry"}
    return {"target", "carry"}


# ---------------------------------------------------------------- engine
def run(L: pd.DataFrame, mo: pd.DataFrame) -> pd.DataFrame:
    L = L.sort_values(["gsis", "season", "week"]).reset_index(drop=True)
    outs = F.mates_out_by_game(mo)
    out_sets = [frozenset(g for g, r in outs.get((gid, tm), []) if g != me)
                for gid, tm, me in zip(L["game_id"], L["team"], L["gsis"])]
    out_roles = [{g: r for g, r in outs.get((gid, tm), []) if g != me}
                 for gid, tm, me in zip(L["game_id"], L["team"], L["gsis"])]
    recs = []
    for market in F.MARKETS:
        flags = {}
        for k, (_, mk, fn) in SIGNALS.items():
            if market in mk and fn is not None:
                flags[k] = fn(L, market).fillna(False).to_numpy(bool)
        for gsis, idx in L.groupby("gsis", sort=False).indices.items():
            pos = L.at[idx[0], "position"]
            if market not in POS_MARKETS.get(pos, []):
                continue
            stat = L.loc[idx, market].to_numpy(float)
            season = L.loc[idx, "season"].to_numpy()
            snaps = L.loc[idx, "min"].to_numpy(float)
            n = len(idx)
            if n < 10:
                continue
            usual = pd.Series(stat).shift(1).rolling(BASE, min_periods=3).mean().to_numpy()
            snap3 = pd.Series(snaps).shift(1).rolling(3, min_periods=2).mean().to_numpy()
            beat = stat - usual
            for t in range(6, n):
                if season[t] not in TARGET_SEASONS or np.isnan(usual[t]):
                    continue
                if usual[t] < MIN_USUAL[market] or not (snap3[t] >= 35):
                    continue
                w = np.where((np.arange(n) < t) & (season >= season[t] - 1))[0]
                if len(w) < 6:
                    continue
                line = 0.5 if market == "td" else math.floor(usual[t]) + 0.5
                gap = line - usual[t]
                y = int(stat[t] > line)
                bw, sw, snw = beat[w], stat[w], snaps[w]
                ok = ~np.isnan(bw)
                beats_all, n_all = int((bw[ok] > gap).sum()), int(ok.sum())
                p_all = (beats_all + 1) / (n_all + 2)
                rec20 = stat[max(0, t - 20):t]
                rec10 = stat[max(0, t - 10):t]
                h20, n20 = int((rec20 > line).sum()), len(rec20)
                our0 = (K * p_all + M * p_all + W * h20) / (K + M + W * n20)      # same formula, no signal
                base = {"market": market, "pos": pos, "gsis": gsis, "season": int(season[t]), "y": y, "our0": our0,
                        "line": line, "usual": float(usual[t]), "stat": float(stat[t]), "p_mkt": p_all,
                        "r20": h20 / n20, "r10": float((rec10 > line).mean()), "rwin": float((sw > line).mean()),
                        "n20": n20, "nwin": len(w)}
                gi = idx[t]
                for k in KEYS:
                    if k == "mate_out":
                        if market not in SIGNALS[k][1]:
                            continue
                        roles = mate_roles(market)
                        mates = {g for g, r in out_roles[gi].items() if r in roles}
                        on = bool(mates)
                        simw = np.array([bool(mates & out_sets[idx[j]]) for j in w]) if on else np.zeros(len(w), bool)
                    elif k in flags:
                        on = bool(flags[k][gi])
                        simw = flags[k][idx[w]]
                    else:
                        continue
                    nsim = int((simw & ok).sum())
                    beats = int((simw & ok & (bw > gap)).sum())
                    our = (beats + K * p_all + M * p_all + W * h20) / (nsim + K + M + W * n20)
                    s_all, o_all = sw[simw], sw[~simw]
                    sn_s, sn_o = snw[simw], snw[~simw]
                    avg_s = float(s_all.mean()) if len(s_all) else np.nan
                    avg_o = float(o_all.mean()) if len(o_all) else np.nan
                    recs.append({**base, "signal": k, "on": int(on), "our": our, "nsim": nsim, "beats": beats,
                                 "snap_gap": (float(np.nanmean(sn_s)) - float(np.nanmean(sn_o)))
                                 if len(sn_s) and len(sn_o) and not np.isnan(sn_s).all() and not np.isnan(sn_o).all() else np.nan,
                                 "sim_n": len(s_all), "sim_hits": int((s_all > line).sum()),
                                 "oth_n": len(o_all), "oth_hits": int((o_all > line).sum()),
                                 "diff_pct": (avg_s - avg_o) / max(line, 0.5) if len(s_all) and len(o_all) else np.nan})
    return pd.DataFrame(recs)


# ---------------------------------------------------------------- reports
def brier(p, y):
    return (np.asarray(p) - np.asarray(y)) ** 2


def calibrate(R: pd.DataFrame) -> pd.DataFrame:
    """Market stand-in = his record at this line + recent form (our0), shifted per bet type so that over
    all games it's right on average (a real book is at least that well calibrated)."""
    base = R.drop_duplicates(["gsis", "market", "season", "usual", "stat"])
    bias = (base["y"] - base["our0"]).groupby(base["market"]).mean()
    R = R.copy()
    R["mkt"] = (R["our0"] + R["market"].map(bias)).clip(0.02, 0.98)
    R["our_c"] = (R["our"] + R["market"].map(bias)).clip(0.02, 0.98)
    return R


def summarize(R: pd.DataFrame) -> list[dict]:
    rows = []
    for (k, m), g in R.groupby(["signal", "market"]):
        on, off = g[g["on"] == 1], g[g["on"] == 0]
        if len(on) < 30:
            continue
        p1, p0 = on["y"].mean(), off["y"].mean() if len(off) else np.nan
        pool = g["y"].mean()
        se = math.sqrt(pool * (1 - pool) * (1 / len(on) + 1 / max(len(off), 1)))
        # beat vs expectation: did he clear the line more often than his own record said?
        ex1, ex0 = on["mkt"].mean(), off["mkt"].mean() if len(off) else np.nan
        se_r = math.sqrt(on["y"].var() / len(on) + (off["y"].var() / len(off) if len(off) > 1 else 0))
        # does HIS record in games like this add anything beyond his overall record + form? (our vs our0)
        d = brier(on["mkt"], on["y"]) - brier(on["our_c"], on["y"])
        resid1 = (on["y"] - on["mkt"]).mean()
        resid0 = (off["y"] - off["mkt"]).mean() if len(off) else np.nan
        by_season = {int(sea): round(float((x["y"] - x["mkt"]).mean() - (off[off["season"] == sea]["y"]
                                                                          - off[off["season"] == sea]["mkt"]).mean()) * 100, 1)
                     for sea, x in on.groupby("season")}
        filt = on[(on["sim_n"] >= 4) & (on["sim_hits"] / on["sim_n"].clip(lower=1) >= 0.85) & (on["r20"] >= 0.65)]
        val = on[(on["nsim"] >= 4) & (on["diff_pct"] >= 0.08) & (on["beats"] / on["nsim"].clip(lower=1) >= 0.6)
                 & (on["our_c"] - on["mkt"] >= 0.04)]
        rows.append({
            "signal": k, "market": m, "n_on": len(on), "n_off": len(off),
            "hit_on": round(p1, 4), "hit_off": round(p0, 4), "lift_pts": round((p1 - p0) * 100, 2),
            "z": round((p1 - p0) / se, 2) if se else None,
            "exp_on": round(ex1, 4), "exp_off": round(ex0, 4),
            "resid_lift_pts": round((resid1 - resid0) * 100, 2), "resid_z": round((resid1 - resid0) / se_r, 2) if se_r else None,
            "resid_by_season": by_season,
            "brier_gain": round(float(d.mean()) * 1000, 3), "brier_gain_z": round(float(d.mean() / (d.std() / math.sqrt(len(d)))), 2) if d.std() else None,
            "filter_n": len(filt), "filter_hit": round(filt["y"].mean(), 3) if len(filt) else None,
            "filter_exp": round(filt["mkt"].mean(), 3) if len(filt) else None,
            "validated_n": len(val), "validated_hit": round(val["y"].mean(), 3) if len(val) else None,
            "validated_exp": round(val["mkt"].mean(), 3) if len(val) else None,
            "validated_our": round(val["our_c"].mean(), 3) if len(val) else None,
        })
    return rows


def windows(R: pd.DataFrame) -> list[dict]:
    """Which 'recent form' window predicts best? One row per bet type, de-duplicated across signals."""
    base = R.drop_duplicates(["gsis", "market", "season", "usual", "stat"])
    out = []
    for m, g in base.groupby("market"):
        row = {"market": m, "n": len(g), "base_hit": round(g["y"].mean(), 4)}
        for col, name in (("r10", "last10"), ("r20", "last20"), ("rwin", "season+last")):
            hi = g[g[col] >= 0.65]
            row[name + "_n"] = len(hi)
            row[name + "_hit"] = round(hi["y"].mean(), 4) if len(hi) else None
            row[name + "_exp"] = round(hi["p_mkt"].mean(), 4) if len(hi) else None      # his record alone
            # Brier of the window rate itself (shrunk) as a forecast
            p = (g[col] * 10 + g["p_mkt"] * 10) / 20
            row[name + "_brier_gain"] = round(float((brier(g["p_mkt"], g["y"]) - brier(p, g["y"])).mean()) * 1000, 3)
        out.append(row)
    return out


def filters_overall(R: pd.DataFrame) -> dict:
    """The NBA learning, re-checked here: does 'cleared tonight's line in 85%+ of similar games' plus
    '65%+ recent' pick winners, pooled over every signal that was on?"""
    on = R[(R["on"] == 1) & R["signal"].isin(KEEP)].drop_duplicates(["gsis", "market", "season", "usual", "stat", "signal"])
    res = {}
    sim85 = (on["sim_n"] >= 4) & (on["sim_hits"] / on["sim_n"].clip(lower=1) >= 0.85)
    both = sim85 & (on["r20"] >= 0.65)
    for name, m in {
        "all signal-on": np.ones(len(on), bool),
        "similar 85%+ (4+ games)": ((on["sim_n"] >= 4) & (on["sim_hits"] / on["sim_n"].clip(lower=1) >= 0.85)).to_numpy(),
        "recent 65%+ (last 20)": (on["r20"] >= 0.65).to_numpy(),
        "both": both.to_numpy(),
        "both, similar games had a bigger role (snaps +10)": (both & (on["snap_gap"] >= 10)).to_numpy(),
        "both, same role (snap gap under 10)": (both & ~(on["snap_gap"] >= 10)).to_numpy(),
    }.items():
        g = on[m].drop_duplicates(["gsis", "market", "season", "usual", "stat"])
        res[name] = {"n": len(g), "hit": round(g["y"].mean(), 4) if len(g) else None,
                     "market_standin": round(g["mkt"].mean(), 4) if len(g) else None,
                     "model": round(g["our_c"].mean(), 4) if len(g) else None}
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "docs" / "nfl_backtest.json"))
    ap.add_argument("--raw", default=str(ROOT / "data" / "raw" / "nfl"))
    a = ap.parse_args()
    t0 = time.time()
    raw = F.load_raw(Path(a.raw), [2022, 2023, 2024, 2025])
    b = F.build(raw)
    print(f"features: {len(b['logs'])} player-games in {time.time() - t0:.0f}s")
    R = calibrate(run(b["logs"], b["mates_out"]))
    R.to_pickle(Path(a.out).with_suffix(".pkl"))
    print(f"backtest: {len(R)} (game, bet, signal) rows in {time.time() - t0:.0f}s")
    out = {"summary": summarize(R), "windows": windows(R), "filters": filters_overall(R),
           "labels": {k: v[0] for k, v in SIGNALS.items()},
           "n_target_games": int(R.drop_duplicates(["gsis", "market", "season", "usual", "stat"]).shape[0])}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1, default=float))
    pd.set_option("display.width", 250)
    cols = ["signal", "market", "n_on", "hit_on", "hit_off", "lift_pts", "z", "resid_lift_pts", "resid_z",
            "resid_by_season", "brier_gain", "brier_gain_z", "filter_n", "filter_hit", "filter_exp",
            "validated_n", "validated_hit", "validated_exp"]
    print(pd.DataFrame(out["summary"]).sort_values(["signal", "market"])[cols].to_string(index=False))
    print(pd.DataFrame(out["windows"]).to_string(index=False))
    print(json.dumps(out["filters"], indent=1))


if __name__ == "__main__":
    main()
