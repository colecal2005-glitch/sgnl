"""Shared scoring math + data context for the 7 mismatch scorers.

Scorer contract (every module in app/mismatches/ registers one Scorer):

    Scorer(
        key="pnr", label="PnR ball handler vs PnR-friendly defense", group="Play type",
        markets={"pts", "ast", "pra"},
        score=fn(ctx) -> dict[int, ScoreResult],    # player_id -> result, for players in TONIGHT's games
        defense_pcts=fn(ctx) -> dict[str, float],   # team_abbr -> defense-side percentile for ALL 30 teams
        player_side=..., defense_side=..., data_source=...   # text for the UI detail box
    )

`score` returns results only for players who are playing tonight (team in ctx.games), measured
against tonight's opponent. Include non-qualifying players too (qualifies=False) so the CLI/UI can
explain why something is missing; downstream filters on .qualifies.

`defense_pcts` powers the drill-down "edge evidence": the player's game logs are split by whether the
opponent in each game was top-third or bottom-third on that same defense metric.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property
from typing import Callable
from zoneinfo import ZoneInfo

import pandas as pd
from nba_api.stats.static import teams as nba_teams

from app import store
from app.config import PPP_SHRINK_K, QUALIFY_PCT

ET = ZoneInfo("America/New_York")


# ---------------------------------------------------------------- math
def percentile(values: pd.Series) -> pd.Series:
    """Percentile rank in (0, 1]; highest value -> 1.0. NaN stays NaN. Ties share the average rank."""
    return values.rank(pct=True, method="average")


def inverse_percentile(values: pd.Series) -> pd.Series:
    """Percentile where LOW raw values are good (e.g. opponent's rebound % for scorer #5)."""
    return (-values).rank(pct=True, method="average")


def shrink_ppp(ppp: float, n: float, league_ppp: float, k: float = PPP_SHRINK_K) -> float:
    """Shrink points-per-possession toward league average: (n*ppp + k*league) / (n + k)."""
    if n is None or n <= 0 or ppp is None or (isinstance(ppp, float) and math.isnan(ppp)):
        return league_ppp
    return (n * ppp + k * league_ppp) / (n + k)


def geo_score(p_player: float, p_defense: float) -> float:
    """Mismatch score S = sqrt(p_player * p_defense)."""
    if p_player is None or p_defense is None:
        return 0.0
    return math.sqrt(max(p_player, 0.0) * max(p_defense, 0.0))


def qualifies(p_player: float | None, p_defense: float | None, threshold: float = QUALIFY_PCT) -> bool:
    return p_player is not None and p_defense is not None and p_player >= threshold and p_defense >= threshold


def ordinal(n: int) -> str:
    suf = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suf}"


def pct_label(p: float) -> str:
    """0.883 -> '88th pct'."""
    return f"{ordinal(int(round(p * 100)))} pct"


def rank_desc(series: pd.Series, key) -> int:
    """1-based rank of series[key] with highest = 1 (e.g. '4th-most')."""
    return int(series.rank(ascending=False, method="min")[key])


# ---------------------------------------------------------------- result
@dataclass
class ScoreResult:
    player_id: int
    team_abbr: str
    opp_abbr: str
    score: float
    player_pct: float | None
    defense_pct: float | None
    qualifies: bool
    reason: str
    # Structured evidence for the drill-down panel. Each metric:
    #   {"label": str, "value": float, "unit": str, "pct": float|None, "rank": int|None,
    #    "of": int|None, "league_avg": float|None}
    player_metrics: list[dict] = field(default_factory=list)
    defense_metrics: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)   # e.g. "small sample", "bonus: no true C"
    boost: float = 0.0                                # #6/#7 style boosts already folded into score

    def to_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class Scorer:
    key: str
    label: str
    group: str
    markets: set[str]
    score: Callable[["Context"], dict[int, ScoreResult]]
    defense_pcts: Callable[["Context"], dict[str, float]]
    player_side: str = ""
    defense_side: str = ""
    data_source: str = ""
    # Backtest hook: which of this player's past games look like tonight's situation?
    #   fn(ctx, player_id, logs) -> (bool mask aligned to logs.index, plain-English label)
    # None = default: games vs opponents in the friendliest third of defense_pcts (app/edge.py).
    similar_games: Callable[["Context", int, pd.DataFrame], tuple[pd.Series, str]] | None = None
    # One plain-English sentence a fresh reader understands, e.g.
    # "He runs a lot of pick-and-rolls, and Miami lets opponents run a lot of them."
    plain: str = ""


# ---------------------------------------------------------------- data context
class Context:
    """Loads cached tables once per build. All properties are lazy + cached."""

    def __init__(self, date_et: str | None = None):
        self.date_et = date_et or datetime.now(ET).date().isoformat()

    # --- teams
    @cached_property
    def team_abbr_by_id(self) -> dict[int, str]:
        return {t["id"]: t["abbreviation"] for t in nba_teams.get_teams()}

    def with_abbr(self, df: pd.DataFrame) -> pd.DataFrame:
        """Add TEAM_ABBREVIATION to team tables keyed by TEAM_ID."""
        if "TEAM_ABBREVIATION" not in df.columns:
            df = df.copy()
            df["TEAM_ABBREVIATION"] = df["TEAM_ID"].astype(int).map(self.team_abbr_by_id)
        return df

    # --- tonight
    @cached_property
    def games(self) -> list[dict]:
        return store.query("SELECT * FROM games WHERE game_date=?", (self.date_et,))

    @cached_property
    def opponent(self) -> dict[str, str]:
        """team_abbr -> tonight's opponent abbr."""
        out = {}
        for g in self.games:
            out[g["home_abbr"]] = g["away_abbr"]
            out[g["away_abbr"]] = g["home_abbr"]
        return out

    @cached_property
    def game_of_team(self) -> dict[str, str]:
        out = {}
        for g in self.games:
            out[g["home_abbr"]] = g["game_id"]
            out[g["away_abbr"]] = g["game_id"]
        return out

    @cached_property
    def players(self) -> pd.DataFrame:
        return store.read_df("players")

    @cached_property
    def tonight_players(self) -> pd.DataFrame:
        """players on teams playing tonight (by players.team_abbr)."""
        return self.players[self.players["team_abbr"].isin(self.opponent.keys())]

    @cached_property
    def injuries(self) -> pd.DataFrame:
        return store.read_df("SELECT * FROM injuries WHERE game_date=?", (self.date_et,))

    @cached_property
    def status(self) -> dict[int, str]:
        """player_id -> injury status (Out/Doubtful/Questionable/Probable/Available)."""
        df = self.injuries.dropna(subset=["player_id"])
        return {int(r.player_id): r.status for r in df.itertuples()}

    def is_out(self, player_id: int) -> bool:
        return self.status.get(int(player_id)) == "Out"

    @cached_property
    def lineups(self) -> pd.DataFrame:
        ids = [g["game_id"] for g in self.games]
        if not ids:
            return store.read_df("SELECT * FROM lineups WHERE 1=0")
        return store.read_df(f"SELECT * FROM lineups WHERE game_id IN ({','.join('?' * len(ids))})", tuple(ids))

    @cached_property
    def starters(self) -> pd.DataFrame:
        return self.lineups[self.lineups["is_starter"] == 1]

    # --- logs
    @cached_property
    def logs(self) -> pd.DataFrame:
        """All game logs (DNPs already excluded), sorted newest first."""
        df = store.read_df("game_logs")
        from app.hitrates import add_derived
        df = add_derived(df)
        df["3pm"] = df["fg3m"]
        return df.sort_values("game_date", ascending=False)

    @cached_property
    def _logs_by_player(self) -> dict[int, pd.DataFrame]:
        return {int(k): g for k, g in self.logs.groupby("player_id", sort=False)}

    def player_logs(self, player_id: int) -> pd.DataFrame:
        """His games, newest first (one split, reused: a slate asks for the same player thousands of times)."""
        g = self._logs_by_player.get(int(player_id))
        return g if g is not None else self.logs.iloc[0:0]

    @cached_property
    def min_l10(self) -> dict[int, float]:
        """player_id -> average minutes over last 10 games played."""
        top = self.logs.groupby("player_id").head(10)
        return top.groupby("player_id")["min"].mean().to_dict()

    # --- stat tables (raw nba_api result sets)
    def table(self, name: str) -> pd.DataFrame:
        if not hasattr(self, "_tables"):
            self._tables = {}
        if name not in self._tables:
            df = store.read_df(name)
            if name.startswith("team_"):
                df = self.with_abbr(df)
            self._tables[name] = df
        return self._tables[name]

    def synergy(self, play_type: str, grouping: str, level: str) -> pd.DataFrame:
        """play_type 'PRBallHandler'|'PRRollMan', grouping 'Offensive'|'Defensive', level 'P'|'T'.
        Case-insensitive on play_type/grouping (API returns PRRollMan / Offensive)."""
        df = self.table("synergy")
        m = (df["PLAY_TYPE"].str.lower() == play_type.lower()) & \
            (df["TYPE_GROUPING"].str.lower() == grouping.lower()) & (df["LEVEL"] == level)
        return df[m].copy()


class PrevSeasonContext(Context):
    """Same scorers, last season's numbers: reads prev_game_logs and prev_<stat table>.
    Only used to rank teams (defense_pcts) and split a player's logs, never to score tonight."""

    prefix = "prev_"

    @cached_property
    def logs(self) -> pd.DataFrame:
        try:
            df = store.read_df(self.prefix + "game_logs")
        except Exception:  # noqa: BLE001  (not fetched yet)
            return pd.DataFrame(columns=["player_id", "game_id", "game_date", "opp_abbr"])
        from app.hitrates import add_derived
        df = add_derived(df)
        df["3pm"] = df["fg3m"]
        return df.sort_values("game_date", ascending=False)

    def table(self, name: str) -> pd.DataFrame:
        if not hasattr(self, "_tables"):
            self._tables = {}
        if name not in self._tables:
            df = store.read_df(self.prefix + name)
            if name.startswith("team_"):
                df = self.with_abbr(df)
            self._tables[name] = df
        return self._tables[name]


def team_pct_dict(abbrs: pd.Series, pcts: pd.Series) -> dict[str, float]:
    return {a: float(p) for a, p in zip(abbrs, pcts) if pd.notna(p)}
