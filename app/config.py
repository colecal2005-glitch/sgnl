"""All tunable constants in one place."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "cache.db"

SEASON = "2026-27"
SEASON_TYPE = "Regular Season"

# --- data source politeness ---
NBA_TIMEOUT_S = 30
NBA_MIN_INTERVAL_S = 1.0          # at most ~1 request / second
NBA_RETRIES = 3
NBA_REFRESH_HOURS = 24
DK_REFRESH_MINUTES = 10           # min gap between Odds API pulls (each pull ~5 credits per game)
DK_REGION = "dkusoh"              # Ohio
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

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
USAGE_MIN_GAMES_WITHOUT = 3

# --- search ---
TOP_K = 40
W_ODDS = 1.0
W_LEGS = 0.5
W_HIT = 2.0
N_RESULTS = 5
