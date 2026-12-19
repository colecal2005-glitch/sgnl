"""NFLContext: the NBA Context's interface over the NFL tables, so legs / edge / search / tracker run as-is.

The slate is a week (keyed by its first game day). `logs` hold this season and last (17 games a
season is too few on its own), newest first; `min` is offensive snap share.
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
        # only games before this slate (a past week's sheet must not see its own results)
        df = df[df["game_date"] < self.date_et] if len(df) else df
        return df.sort_values(["game_date", "game_id"], ascending=False)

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
            return store.read_df("nfl_mates_out")
        except Exception:  # noqa: BLE001
            return pd.DataFrame(columns=["game_id", "team", "gsis_out", "role"])

    @cached_property
    def gsis_of(self) -> dict[int, str]:
        p = self.players
        return dict(zip(p["player_id"].astype(int), p["gsis"])) if "gsis" in p else {}
