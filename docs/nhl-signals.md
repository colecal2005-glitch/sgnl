# NHL signals: what we tested, what we kept

Every bet type Kalshi or DraftKings lists for the NHL is on the sheet: **goals, assists, points, shots on goal,
blocked shots, power-play points and goalie saves**. Kalshi (free) has goals, assists, points and saves
(series KXNHLGOAL, KXNHLAST, KXNHLPTS, KXNHLSAVE). Shots on goal, blocks and PP points only come from DraftKings
through The Odds API, which costs credits.

## How a signal earns its place

`scripts/nhl_backtest.py` replays four seasons (2023-24 to 2026-27 so far, 172,575 player-games from the NHL's
own stats service). For each player-game it uses:

- a stand-in line from his usual output (the average of his prior 10 games): 0.5 for goals, assists and PP
  points, 0.5 or 1.5 for points, and his usual rounded down plus 0.5 for shots, blocks and saves;
- a stand-in market price: his own smoothed hit record at that line (previous 100 games, plus the last 20),
  calibrated per bet type, so a signal has to beat what his history already says.

A signal is **kept for a bet type** only if it raised the hit rate beyond that expectation **in every season**,
with z ≥ 2 (z ≥ 1.5 for "teammate out", which has fewer games). Once kept, a signal adds half its measured
effect to our chance, in log-odds. Effects that pushed hit rates **down** every season (z ≤ -2) become
**cautions** instead (`app/nhl/cautions.py`), and those apply in full.

All the numbers are in `docs/nhl_backtest.json`. The app reads that file, so rerunning the backtest updates the
sheet.

## Kept signals (lift = hit-rate points beyond expectation)

| Signal | What it means tonight | Kept for |
|---|---|---|
| Opponent gives up shots | Top third at shots allowed | SOG +3.5, Pts +3.1, A +2.5, G +1.5 |
| Opponent gives up goals | Top third at goals allowed | Pts +3.1, A +2.4, G +1.4, PPP +0.8 |
| Weak goalie in net | Tonight's expected starter is bottom third at save % (shrunk to the league) | Pts +1.5, A +1.4, G +0.8, PPP +0.7 |
| Backup goalie starting | The other team starts someone other than its usual starter | Pts +1.1, A +1.0, G +0.6 |
| Power-play chance | He's on PP1 and the opponent takes the most penalties | PPP +2.3, A +1.2, G +1.0 |
| High team scoring night | His team's expected goals are top third tonight | SOG +1.1 |
| Opponent on a back-to-back | They played last night | SOG +2.9, Pts +2.4, A +2.3, G +0.9, PPP +0.8 |
| Ice time rising | Last 3 games ≥ 2 minutes more than the 10 before | SOG +4.0, Pts +3.0, Blk +2.2, A +2.2, G +1.7, PPP +1.3 |
| Generous rink | Tonight's rink records the most shots (scorer bias) | SOG +1.0 |
| Opponent shoots a lot | Top third at shot attempts | Saves +12.9, Blk +3.5 |
| Opponent gets shots on goal | Top third at shots on goal | Saves +13.2 |
| Teammate out | A top-6 forward, top-4 defenseman or PP regular is missing (scored on his games during that absence) | Pts +1.5, SOG +1.7, Blk +1.7, A +1.0, G +0.9 |

Signals are tied to the bet types they were measured on. "Opponent shoots a lot" shows on saves and blocks, never
on goals. Saves signals only fire for the goalie expected to start tonight.

## Cautions (lower our chance)

| Caution | Applies to | Effect |
|---|---|---|
| Back-to-back (his team) | Pts -2.3, A -1.6, G -1.2, PPP -0.6 | Second night of a back-to-back |
| Goalie at home | Saves -4.7 | Road goalies face more shots |
| Weak offense | Saves -4.5 | Opponent bottom third at goals scored |
| His team outshoots | Saves -3.2 | Top third at shots for: less work for his goalie |
| Home ice (blocks) | Blk -1.0 | Road scorers credit more blocks |
| Generous rink (blocks) | Blk -0.8 | Shot-happy rinks count blocks as shots |

## Tested and dropped

- **Opponent gives up shot attempts** passed (SOG +2.8, G +1.4) but picks the same teams as "gives up
  shots", so it would double-count. Only shots allowed is shown.
- **Home ice** helps skaters a little, but half the league is at home every night and books price it in.
  It shows up only as the blocks and saves cautions above.
- **PP1 alone** is already in a player's averages, so it only counts together with an opponent that takes
  penalties ("Power-play chance").
- **Weak goalie for shots on goal**, **high-scoring night for goals and points**, **teammate out for PP
  points**, and **backup goalie for PP points** didn't point the same way every season.
- **Goalie back-to-back for saves** (z 2.6) points the wrong way for a caution: tired goalies face *more*
  shots. It isn't consistent enough to use as a signal yet.

## How our chance is counted in hockey

Most NHL stats are 0, 1 or 2. The NBA rule, "cleared a line that far below his average", breaks down here
because a 0-goal game can count as clearing it. For the NHL we count how often he went **over tonight's exact
line** in the games like tonight, which is the same rule the backtest used.

## Research behind the candidates

- Opponent shot volume drives shot props: Action Network and Daily Faceoff prop guides; CBS Sports NHL
  prop articles.
- Rink scorer bias for shots, hits, blocks and assists: Schuckers & Macdonald, arXiv:1412.1035;
  FiveThirtyEight on home-scorer assists; HockeyViz scorer-bias charts.
- Goalie back-to-backs: the save-percentage drop is smaller than folklore says (NHL.com analysis). Single-season
  save % repeats only weakly, which is why we shrink it toward the league (1,500 shots).
- Starting goalies: confirmed and expected starters (Daily Faceoff, StatPick). In the app, a goalie with a
  saves line tonight counts as the starter.
- Data endpoints: the NHL stats service (api.nhle.com/stats/rest) and the game-center API (api-web.nhle.com),
  documented at github.com/Zmalski/NHL-API-Reference; injuries from ESPN.
