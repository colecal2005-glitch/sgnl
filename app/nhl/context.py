"""NHLContext: the NBA Context's interface over the NHL tables, so legs / edge / search / tracker run as-is.

A slate is one night (ET date), like the NBA. `logs` hold this season and last, newest first, only games
before the slate; `player_logs` (what the model reads) is this season only (a past night's sheet must not see its own results); `min` is time on ice in minutes.
"""
from __future__ import annotations

import datetime as dt
from functools import cached_property

import pandas as pd

from app import store
from app.mismatches.base import Context

REG_F, REG_D, PP_N = 6, 4, 5      # regulars: top 6 forwards / top 4 D by ice time, the 5 on the first PP unit


class NHLContext(Context):
    def __init__(self, date_et: str | None = None):
        if date_et is None:
            from app.nhl.data import today_et
            date_et = today_et().isoformat()
        self.date_et = date_et

    @cached_property
    def team_abbr_by_id(self) -> dict[int, str]:
        return {}

    def with_abbr(self, df: pd.DataFrame) -> pd.DataFrame:
        return df

    @cached_property
    def lineups(self) -> pd.DataFrame:
        return pd.DataFrame(columns=["game_id", "team_id", "team_abbr", "player_id", "is_starter"])

    @cached_property
    def logs(self) -> pd.DataFrame:
        try:
            df = store.read_df("game_logs")
        except Exception:  # noqa: BLE001  (not built yet)
            return pd.DataFrame(columns=["player_id", "game_id", "game_date", "opp_abbr", "min", "position"])
        df = df[df["game_date"] < self.date_et] if len(df) else df
        return df.sort_values(["game_date", "game_id"], ascending=False)

    @cached_property
    def season(self) -> int:
        d = dt.date.fromisoformat(self.date_et)
        return d.year if d.month >= 8 else d.year - 1

    @cached_property
    def _by_player(self) -> dict[int, pd.DataFrame]:
        """His games THIS season only, as for the NBA: averages, hit rates and similar games all come from these.
        (Last season stays in `logs` for things like who the regulars are and back-to-backs.)"""
        L = self.logs
        if not len(L):
            return {}
        if "season" in L:
            L = L[L["season"] == self.season]
        return {int(k): g for k, g in L.groupby("player_id", sort=False)}

    def player_logs(self, player_id: int) -> pd.DataFrame:
        g = self._by_player.get(int(player_id))
        return g if g is not None else self.logs.iloc[0:0]

    @cached_property
    def player_index(self) -> pd.DataFrame:
        return self.players.set_index("player_id")

    @cached_property
    def min_l10(self) -> dict[int, float]:
        top = self.logs.groupby("player_id").head(10)
        return top.groupby("player_id")["min"].mean().to_dict()

    # ------------------------------------------------------------ tonight's game
    @cached_property
    def teams(self) -> pd.DataFrame:
        """team -> its numbers as of now and league ranks (nhl_team_today)."""
        try:
            return store.read_df("nhl_team_today").set_index("team")
        except Exception:  # noqa: BLE001
            return pd.DataFrame()

    @cached_property
    def b2b(self) -> dict[str, bool]:
        """team -> played the night before this slate."""
        y = (dt.date.fromisoformat(self.date_et) - dt.timedelta(days=1)).isoformat()
        rows = store.query("SELECT home_abbr, away_abbr FROM games WHERE game_date=?", (y,))
        played = {r["home_abbr"] for r in rows} | {r["away_abbr"] for r in rows}
        if not played and len(self.logs):
            played = set(self.logs[self.logs["game_date"] == y]["team_abbr"])
        return {t: t in played for t in self.opponent}

    @cached_property
    def home_of(self) -> dict[str, int]:
        out = {}
        for g in self.games:
            out[g["home_abbr"]], out[g["away_abbr"]] = 1, 0
        return out

    @cached_property
    def goalies(self) -> pd.DataFrame:
        try:
            return store.read_df("nhl_goalies")
        except Exception:  # noqa: BLE001
            return pd.DataFrame(columns=["team", "player_id", "name", "starts", "starts10", "sv", "sv_pct", "expected"])

    @cached_property
    def starter(self) -> dict[str, dict]:
        """team -> tonight's expected starting goalie. A goalie with a saves line tonight is the starter
        (the books only list the one expected to play); else the one with most of the last 10 starts,
        unless he started last night (back-to-back): then the other one."""
        G = self.goalies
        if not len(G):
            return {}
        ids = [g["game_id"] for g in self.games]
        listed = set()
        if ids:
            listed = {int(r["player_id"]) for r in store.query(
                f"SELECT DISTINCT player_id FROM props WHERE market='saves' AND player_id IS NOT NULL AND game_id IN "
                f"({','.join('?' * len(ids))})", tuple(ids))}
        y = (dt.date.fromisoformat(self.date_et) - dt.timedelta(days=1)).isoformat()
        out = {}
        for team, g in G.groupby("team"):
            g = g[~g["player_id"].map(self.is_out)]
            if not len(g):
                continue
            pick = g[g["player_id"].isin(listed)]
            how = "has a saves line tonight"
            if not len(pick):
                g = g.sort_values(["starts10", "starts"], ascending=False)
                pick = g.head(1)
                how = "usual starter"
                if self.b2b.get(team) and str(pick.iloc[0].get("last_start")) == y and len(g) > 1:
                    pick, how = g.iloc[1:2], "the other goalie on a back-to-back"
            r = pick.iloc[0]
            share = r["starts"] / max(g["starts"].sum(), 1)
            out[team] = {"player_id": int(r["player_id"]), "name": r["name"], "sv": float(r["sv"]),
                         "sv_pct": float(r["sv_pct"]), "backup": bool(share < 0.40 and g["starts"].sum() >= 8),
                         "how": how}
        return out

    # ------------------------------------------------------------ who's missing
    @cached_property
    def regulars(self) -> dict[str, list[dict]]:
        """team -> its regulars over its last 10 games this season: top 6 forwards and top 4 D by ice
        time, and the first power-play unit, each with games played, ice time and PP time."""
        L = self.logs
        if not len(L):
            return {}
        cur = L[(L["season"] == self.season) & (L["position"] != "G")]
        out = {}
        for team, t in cur.groupby("team_abbr"):
            ids = list(t.drop_duplicates("game_id").sort_values("game_date")["game_id"])
            win = set(ids[-10:])
            w = t[t["game_id"].isin(win)]
            agg = w.groupby("player_id").agg(toi=("min", "sum"), pp=("pp_min", "sum"), name=("name", "last"),
                                             pos=("position", "last"), gp=("game_id", "nunique"))
            agg["toi"] /= len(win)
            agg["pp"] /= len(win)
            gp_season = t.groupby("player_id")["game_id"].nunique()
            agg = agg[gp_season.reindex(agg.index).fillna(0) >= 5]
            on_team = self.players.set_index("player_id")["team_abbr"]
            agg = agg[on_team.reindex(agg.index) == team]
            regs = {}
            for grp, top in (("F", REG_F), ("D", REG_D)):
                pool = agg[(agg["pos"] == "D") == (grp == "D")].sort_values("toi", ascending=False).head(top)
                for pid, r in pool.iterrows():
                    regs[int(pid)] = {"player_id": int(pid), "name": r["name"], "role": grp, "toi": round(r["toi"], 1),
                                      "pp": round(r["pp"], 1), "pp1": False}
            for pid, r in agg.sort_values("pp", ascending=False).head(PP_N).iterrows():
                if r["pp"] > 0.5:
                    m = regs.setdefault(int(pid), {"player_id": int(pid), "name": r["name"],
                                                   "role": "D" if r["pos"] == "D" else "F", "toi": round(r["toi"], 1),
                                                   "pp": round(r["pp"], 1), "pp1": True})
                    m["pp1"] = True
            for m in regs.values():
                played = set(t[t["player_id"] == m["player_id"]]["game_id"])
                n = 0
                for g in reversed(ids):
                    if g in played:
                        break
                    n += 1
                m["missed_last"] = n
                m["absent"] = sorted(set(ids) - played)
                st = self.status.get(m["player_id"])
                m["injury"] = st
                if st == "Out":
                    m["status"] = "out"
                elif m["player_id"] in self.with_props:
                    m["status"] = "in"                      # a line tonight: the books expect him to play
                elif st == "Questionable":
                    m["status"] = "questionable"
                else:
                    m["status"] = "out" if n >= 1 else "in"  # missed the last game, no word: still out
            out[team] = list(regs.values())
        return out

    @cached_property
    def with_props(self) -> set[int]:
        ids = [g["game_id"] for g in self.games]
        if not ids:
            return set()
        return {int(r["player_id"]) for r in store.query(
            f"SELECT DISTINCT player_id FROM props WHERE player_id IS NOT NULL AND game_id IN ({','.join('?' * len(ids))})",
            tuple(ids))}

    def mates_out(self, team: str) -> list[dict]:
        """Regulars not expected to play tonight: ruled Out, or missing the team's last game(s) with no word."""
        return [m for m in self.regulars.get(team, []) if m["status"] == "out"]

    @cached_property
    def mates_hist(self) -> pd.DataFrame:
        try:
            return store.read_df("nhl_mates_out")
        except Exception:  # noqa: BLE001
            return pd.DataFrame(columns=["game_id", "team", "player_id", "role"])
