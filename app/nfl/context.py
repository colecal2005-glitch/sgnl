"""NFLContext: the NBA Context's interface over the NFL tables, so legs / edge / search / tracker run as-is.

The slate is a week (keyed by its first game day). `logs` hold this season only, newest first; `min` is offensive snap share.
"""
from __future__ import annotations

from functools import cached_property

import pandas as pd

from app import store
from app.mismatches.base import Context


class NFLContext(Context):
    def __init__(self, date_et: str | None = None):
        if date_et is None:
            from app.nfl.data import slate_key
            date_et = slate_key()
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
            return pd.DataFrame(columns=["player_id", "game_id", "game_date", "opp_abbr", "min"])
        # only games before this slate (a past week's sheet must not see its own results), this season only
        df = df[df["game_date"] < self.date_et] if len(df) else df
        if len(df):
            season = self.week[0] if self.week else int(df["season"].max())
            df = df[df["season"] == season]
        return df.sort_values(["game_date", "game_id"], ascending=False)

    @cached_property
    def _by_player(self) -> dict[int, pd.DataFrame]:
        return {int(k): g for k, g in self.logs.groupby("player_id", sort=False)} if len(self.logs) else {}

    @cached_property
    def player_index(self) -> pd.DataFrame:
        return self.players.set_index("player_id")

    def raw_player_logs(self, player_id: int) -> pd.DataFrame:
        """Every game he played this season, newest first."""
        g = self._by_player.get(int(player_id))
        return g if g is not None else self.logs.iloc[0:0]

    def model_logs(self, player_id: int, exempt_roles: frozenset = frozenset(),
                   market: str | None = None) -> tuple[pd.DataFrame, dict]:
        """His games that match this week's lineup for this bet type (app/nfl/lineup.py), and what changed."""
        from app.nfl.lineup import model_logs
        cache = self.__dict__.setdefault("_model_logs", {})
        key = (int(player_id), exempt_roles, market)
        if key not in cache:
            cache[key] = model_logs(self, int(player_id), self.raw_player_logs(player_id), exempt_roles, market)
        return cache[key]

    def player_logs(self, player_id: int) -> pd.DataFrame:
        """The games the model uses (any bet type): out-teammate handling only."""
        return self.model_logs(player_id)[0]

    def player_logs_for(self, player_id: int, market: str) -> pd.DataFrame:
        """The games the model uses for one bet type (adds the teammate-back spike filter)."""
        return self.model_logs(player_id, market=market)[0]

    def last_played(self, player_id: int) -> str | None:
        r = self.raw_player_logs(player_id)
        return str(r["game_date"].iloc[0]) if len(r) else None

    @cached_property
    def week(self) -> tuple[int, int] | None:
        r = store.query("SELECT season, week FROM games WHERE game_date=? LIMIT 1", (self.date_et,))
        return (int(r[0]["season"]), int(r[0]["week"])) if r else None

    @cached_property
    def defense(self) -> pd.DataFrame:
        """team -> this week's pre-game defense ranks (every facet's *_pct column)."""
        if not self.week:
            return pd.DataFrame()
        df = store.read_df("SELECT * FROM nfl_defense WHERE season=? AND week=?", self.week)
        return df.set_index("team")

    @cached_property
    def situation(self) -> pd.DataFrame:
        """team -> this week's game script (implied total, spread, total, roof, rest)."""
        if not self.week:
            return pd.DataFrame()
        df = store.read_df("SELECT * FROM nfl_situation WHERE season=? AND week=?", self.week)
        return df.set_index("team")

    @cached_property
    def mates_out_hist(self) -> pd.DataFrame:
        try:
            df = store.read_df("nfl_mates_out")
            return df[df["season"] == self.week[0]] if self.week and "season" in df else df
        except Exception:  # noqa: BLE001
            return pd.DataFrame(columns=["game_id", "team", "gsis_out", "role"])

    @cached_property
    def gsis_of(self) -> dict[int, str]:
        p = self.players
        return dict(zip(p["player_id"].astype(int), p["gsis"])) if "gsis" in p else {}
