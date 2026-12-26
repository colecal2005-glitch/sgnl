"""All tunable constants in one place."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# your own data (NBA cache, positions, settings, Kalshi key): <project>/data, or SGNL_DATA from the desktop launcher
DATA_DIR = Path(os.environ.get("SGNL_DATA") or ROOT / "data")
DB_PATH = DATA_DIR / "cache.db"
NFL_DB_PATH = DATA_DIR / "nfl.db"   # the NFL side keeps its own file (app/sport.py)
NHL_DB_PATH = DATA_DIR / "nhl.db"   # ...and so does the NHL
APP_VERSION = os.environ.get("SGNL_VERSION") or "dev"

SEASON = "2026-27"
SEASON_TYPE = "Regular Season"
PREV_SEASON = "2025-26"          # last season: only for the "last season" matchup split
PREV_PREFIX = "prev_"             # its tables are stored as prev_game_logs, prev_team_adv, ...

# --- data source politeness ---
NBA_TIMEOUT_S = 30
NBA_MIN_INTERVAL_S = 1.0          # at most ~1 request / second
NBA_RETRIES = 3
NBA_REFRESH_HOURS = 24
DK_REFRESH_MINUTES = 10           # min gap between Odds API pulls (~5 credits per game, ~10 with alt lines)
DK_REGION = "dkusoh"              # Ohio
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# --- alternate lines (DK alt ladders via The Odds API; doubles credits per refresh) ---
INCLUDE_ALT_LINES = True          # fetch alt ladders on refresh (user can still turn them off per build)
ALT_ODDS_MIN = -400               # drop alt overs priced shorter than this (near-certain, adds nothing)
ALT_ODDS_MAX = 400                # ...or longer than this (lottery tickets)

# --- hit rates / filters ---
MIN_AVG_MINUTES_L10 = 15
STALE_DAYS = 7                    # flag legs whose player hasn't played in more than this many days
SMALL_SAMPLE_GAMES = {5: 5, 10: 10, 20: 20}

# --- mismatch scoring ---
QUALIFY_PCT = 0.60
PPP_SHRINK_K = 100
PNR_HANDLER_MIN_POSS = 3.0
ROLLMAN_MIN_POSS = 1.5
REBOUNDER_MIN_MIN = 24
KEY_DEFENDER_MIN_MPG = 20
USAGE_STAR_PTS = 15
USAGE_STAR_USG = 0.25
USAGE_STAR_MIN_MPG = 20           # ...and the Out teammate must be a rotation player: >= 20 min/game
USAGE_STAR_MIN_GP = 2             #    over at least this many games (a 1-game cameo doesn't count)
USAGE_MIN_GAMES_WITHOUT = 3

# --- edge (line-relative projection + backtest, app/edge.py) ---
BASELINE_GAMES = 10               # "his usual" = average of this many recent games
EDGE_SHRINK_GAMES = 6             # small-sample shrink: count n/(n+this) of the matchup boost
EDGE_MARKET_GAMES = 10            # the price's implied chance counts like this many games in our estimate
EDGE_MIN_SAMPLE = 4               # similar games needed before a pick can be Solid/Strong
EDGE_SOLID_PTS = 0.04             # our chance beats the price's implied chance by >= 4 points
EDGE_STRONG_PTS = 0.08            # ... >= 8 points
EDGE_L20_WEIGHT = 0.5            # each of his last 20 games at tonight's exact line counts this much
EDGE_STRONG_DIFF = 0.05           # Strong also needs: avg vs these teams beats his other games by >= 5% of the line
DEFAULT_MIN_EDGE = "lean"         # filter: any | lean (projection over line) | solid | strong
EDGE_TARGET_PTS = 0.08            # search prefers legs whose edge is >= this many points...
W_EDGE = 2.0                      # ...weighted like this in the closeness distance

# --- "Today's best picks" (recommended mode) ---
REC_MIN_ODDS = -400               # favorites are fine if they keep cashing (e.g. -300 that hit 19 of 20)...
REC_MAX_ODDS = 150                # ...and no long shots
REC_MIN_CHANCE = 0.45             # our chance of the leg hitting
REC_MIN_HIT20 = 0.65              # gone over tonight's exact line in >= 65% of his last 20
REC_MIN_DIFF_PCT = 0.03           # avg vs these teams must beat his other games (> this share of the line)
REC_MIN_TIER = "solid"            # edge tier floor
REC_TOP_PICKS = 10                # singles listed above the parlays
SINGLES_MAX = 80                  # Singles browse: max rows (one per player + bet type)
# Best mismatches browse: the backtest has to show a real, repeated difference in this matchup type
BM_MIN_DIFF_PCT = 0.08            # averages >= 8% of the line more vs these teams than in other games
BM_MIN_GAMES = 4                  # ...across at least this many games like tonight
BM_MIN_BEAT_RATE = 0.6            # and cleared a line set this far from his average in >= 60% of them
BM_MAX = 40

# --- search ---
TOP_K = 40                        # candidate (player, market) groups kept; each may hold several lines
W_ODDS = 1.0
W_LEGS = 0.5
W_HIT = 2.0
N_RESULTS = 5

# --- extra mismatches (app/mismatches/extra.py) ---
PACE_MIN_MPG_L10 = 28             # pace-up: heavy-minute players only
ISO_MIN_POSS = 2.0
TRANSITION_MIN_POSS = 2.5
POSTUP_MIN_POSS = 1.5
