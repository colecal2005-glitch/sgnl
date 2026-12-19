"""NFL: the second sport. Same app, same edge math (app/edge.py); only the data and the signals differ.

    features.py   nflverse files -> one row per player-game, with the game situation and no-lookahead
                  defense ranks (shared by the live app and scripts/nfl_backtest.py)
    data.py       download/refresh nflverse + build the NFL tables (games = a week's slate)
    signals.py    the NFL signal scorers (same Scorer contract as app/mismatches)
    context.py    NFLContext: the NBA Context's interface over the NFL tables
    live.py       ESPN NFL scoreboard + box scores for Positions and the finals grading
"""
