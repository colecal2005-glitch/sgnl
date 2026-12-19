# NFL signals: research and backtest

The NBA sheet works by finding **signals**: repeatable situations where a player's numbers move,
checked against his own past games ("games like tonight vs the rest"), turned into a chance, and
compared with the market's de-vigged chance. This note covers which NFL situations behave that way,
how they were tested, which ones made the cut, and how the app uses them.

Reproduce it with `python scripts/nfl_backtest.py`. The raw numbers are in `docs/nfl_backtest.json`.

## Data

All of it is free nflverse data: weekly player stats, snap counts, play-by-play (for red-zone looks),
schedules (closing spread and total, roof, weather, rest days) and injuries. Seasons 2022–2025 are
used; 2022 is history only. Two details matter:

- **Zero-stat games are included.** nflverse's weekly stats leave out a receiver who played 40% of
  snaps and caught nothing. Without those games, hit rates run too high. The snap counts put them
  back in as real 0s (about 720 games a season).
- **Every situation is known before the game.** Defense ranks use only that defense's earlier games
  that season, shrunk toward last season early on (last season counts like 4 games). Roles (target
  share, carry share, red-zone share) use earlier games only. Game script uses the closing spread and
  total. A player's own stat line never labels the game it came from.

## How each candidate was scored

There are no free historical prop lines, so every game gets a **stand-in line**: the player's average
over his 8 games before it, rounded to the next .5 (64.3 yards becomes 64.5; anytime TD is 0.5).
Only bettable roles count: at least 35% of snaps lately and a usual of at least 20 receiving yards,
15 rushing yards, 150 passing yards, 2 catches, and so on.

The **stand-in market** for that line is what `app/edge.py` builds when it has no signal: his own record
of clearing a line that far from his average (this season and last), blended with his last-20 record
at the exact line, then shifted per bet type so it's right on average. A real book is sharper than
this, so a signal that can't beat the stand-in can't beat a book. One that does beat it is a candidate,
not proof.

Each candidate × bet type was then checked on 2023–2025 (about 22,000 player-games):

| Check | Question |
|---|---|
| **Lift** | Does he clear the stand-in line more often when the signal is on than when it's off, after allowing for his own record? Reported in percentage points, with a z-score and the per-season figure. |
| **His own games like tonight** | Does `app/edge.py`'s full chance, which adds his record in past similar games, beat the same formula without them (Brier score)? |
| **NBA filters** | Of the picks that cleared tonight's line in 85%+ of his similar games (4+ games) and 65%+ of his last 20, how many hit? |

We kept a signal only if its lift was positive and clear: z of about 2.5 or more against his own record,
the same sign in all three seasons, and an over-the-line direction, because the sheet only bets overs.
About 60 tests were run, so a lone z near 2 is likely noise.

## Results

Lift is percentage points of hit rate at the stand-in line, signal on vs off, net of his own record.
Seasons are 2023 / 2024 / 2025.

### Kept

| Signal | Bet type | Games with signal on | Lift | z | By season |
|---|---|---:|---:|---:|---|
| **Soft pass defense vs his position** (`pass_d`) | Passing yards | 472 | **+10.4** | 3.7 | +11.3 / +11.1 / +8.8 |
| | Receptions | 2,241 | **+4.6** | 3.6 | +6.4 / +4.4 / +3.0 |
| | Receiving yards | 2,165 | **+3.7** | 2.8 | +5.6 / +1.5 / +4.2 |
| **Soft run defense vs his position** (`run_d`) | Rushing yards | 908 | **+8.5** | 4.2 | +13.9 / +11.7 / −0.4 |
| | Rush + rec yards | 621 | **+9.0** | 3.7 | +18.1 / +6.4 / +2.1 |
| **Key teammate out** (`mate_out`) | Receptions | 1,256 | **+5.5** | 3.6 | +5.5 / +4.0 / +7.5 |
| | Receiving yards | 1,227 | **+5.5** | 3.5 | +6.6 / +4.4 / +6.6 |
| | Rushing yards | 233 | **+12.2** | 3.6 | +15.2 / +5.9 / +14.5 |
| **High team total, 24.5+ implied** (`script_high`) | Anytime TD | 1,864 | **+5.1** | 3.8 | +6.6 / +3.9 / +5.3 |
| | Passing TDs | 473 | **+7.4** | 2.6 | +7.5 / +7.2 / +6.9 |
| | Rushing yards | 841 | **+4.5** | 2.2 | +2.7 / +6.9 / +3.3 |

Definitions:

- **Soft pass/run defense:** the opponent is in the friendliest third of the league, before this game,
  at what it gives up to his position. That's passing yards to QBs, receiving yards to WRs, TEs or RBs,
  and rushing yards to RBs or QBs. It's the NFL version of the NBA's play-type matchups. Position is
  the closest free stand-in for route type; nflverse has no free route-level data.
- **Key teammate out:** a teammate with 18%+ of the team's targets, or 40%+ of its carries, season to
  date, doesn't play. His similar games are the games that same teammate missed, this season and last,
  exactly like the NBA usage signal.
- **High team total:** the closing total and spread imply the team scores 24.5 or more, about the top
  third of games.

Run defense faded in 2025 (−0.4 on rushing yards), and rushing yards under a high team total is the
weakest of the kept rows. Both stay in, labeled as such, and the Track record will show whether they
hold up.

### Dropped

| Candidate | What happened |
|---|---|
| Pace (opponent faces the most plays) | Lift of 0 to +2 points everywhere, z under 1.2. Not a signal in the NFL. |
| Opponent allows the most TDs to his position | −0.4 points. TDs allowed are too noisy to rank defenses. |
| Opponent allows the most red-zone plays | +2.1 on anytime TD (z 1.6), +3.1 on passing TDs (z 1.1). Too weak. |
| Red-zone role (25%+ of team red-zone looks) | Hit rate +15.8 points, but +1.0 once his own record is counted. It's who he is, not a situation, and his TD history already shows it. It is still shown on TD picks as context. |
| Indoor / dome | +5.6 on passing yards (z 2.0), +1.7 on receptions. Positive but under the bar. |
| Underdog by 6+ (passing to catch up) | Wrong direction: receiving yards −4.8 (z −2.9). |
| Favored by 6+ (running out the clock) | Anytime TD +4.1, but it's mostly the same games as the high team total, which beats it. Merged into that signal. |
| Wind 15+ mph or 25°F or colder | Real, but it only points to unders: passing yards −14.0 (z −2.8), receiving yards −8.9 (z −3.8). The sheet only bets overs, and free forecasts aren't available before kickoff. |
| Short week (Thursday games) | Mixed: receptions +5.5 (z 2.2), everything else near 0 and inconsistent by season. |
| Extra rest (off a bye) | Rushing yards +8.2 (z 2.9), every other bet type flat or negative. Looks like one lucky row. |
| Snap share rising (last 2 games 12+ points above the 6 before) | Big lift (receptions +7.9, z 4.8), but it is a **role change**. Most of the "lift" is likely the stand-in line lagging his new role, and a real book moves its line on a new role. The NBA side learned the same lesson: gaps caused by role or minutes changes were misleading. Dropped as a signal; the role check below uses it instead. |

### Games like tonight: the NFL is a small-sample sport

On the NBA side, a player's own record in games like tonight drives the edge. In the NFL it mostly
doesn't, on average. Adding his similar-games record to the chance made the Brier score slightly worse
than the same formula without it, for 9 of the 11 kept rows (see `brier_gain` in the JSON). The
exceptions are rushing yards when a key teammate is out and passing yards against a soft pass defense.
A 17-game season gives 4 to 8 similar games, so the record is mostly noise.

What does work is the **situation itself**. So the NFL chance adds a **situation prior**: half of each
kept signal's lift, measured in log-odds and learned out of season, so each season is scored only on
lifts learned from the other two. On games with a signal on, that beat the stand-in market's Brier,
modestly but clearly (z 2.3). The full lift overshoots out of season; half is about right. Those
numbers are in `app/nfl/signals.py` as `SITUATION_LIFT`.

### The NBA filters still work

Pooled over the kept signals, the two NBA filters pick winners:

| Picks with a kept signal on | Picks | Hit rate | Stand-in market |
|---|---:|---:|---:|
| All | 13,982 | 43.3% | 41.6% |
| Cleared tonight's line in 85%+ of similar games (4+) | 236 | 61.9% | 51.7% |
| Over tonight's line in 65%+ of his last 20 | 874 | 58.8% | 53.6% |
| **Both** | **114** | **69.3%** | **57.2%** |

So the "Similar 85%+" and "Last 20 65%+" tools carry over as they are. The individual similar-games
record is too noisy to price, but it's a good filter at its extreme.

**Role check.** The NBA lesson was that similar-vs-other gaps caused by a role change mislead. Among
the "both" picks, the 24 whose similar games came with a bigger role (snap share 10+ points higher)
hit 70.8%, and the other 120 hit 68.3%. The sample is too small to say the lesson repeats in the NFL,
so the sheet flags those picks ("bigger role in those games") instead of dropping them.

### The "last 20" window

With 17 games a season, a last-10 window is thin, and the best window runs back into last season.
At "over tonight's line in 65%+ of the window", by bet type:

| Bet type | Last 10 | Last 20, across seasons | This season + last |
|---|---|---|---|
| Receiving yards | 43.9% (n 155) | **54.0%** (n 341) | 55.2% (n 248) |
| Rushing yards | 31.6% (n 98) | **51.0%** (n 245) | 50.0% (n 188) |
| Receptions | 50.5% (n 287) | **53.4%** (n 528) | 52.9% (n 418) |
| Passing yards | 55.0% (n 149) | **56.4%** (n 236) | 58.5% (n 195) |

Last 20 across seasons gives the best Brier for every bet type and keeps the samples largest. That's
the NFL "Last 20": by mid-season it's this season's games plus the end of last season, which is the
"last 10 games plus last season" idea with a fixed size. The UI calls it "Last 20 (2 seasons)".

## How the app uses this

- **Same engine.** `app/edge.py` runs unchanged: his usual (8 games for the NFL), the gap to tonight's
  line, his similar-games record, his last 20 at the exact line, and the market's price. The NFL adds
  the situation prior above and uses this season plus last for similar games.
- **The slate is a week** (Thursday to Monday). Picks are logged per game day, before that day's first
  kickoff, and graded when each game is final.
- **Lines** come from `app/data/lines.py`. Kalshi's public NFL markets (passing, rushing and receiving
  yards, receptions, passing TDs, rush + rec yards, touchdowns) are free. The DraftKings feed through
  The Odds API (`americanfootball_nfl`) is used only when the account has enough credits for the week.
- **Live** numbers and finals grading come from ESPN's public NFL scoreboard and game summaries.
  ESPN lists a player only once he has a stat line, so a player missing from a final box score is
  left for the nflverse game logs, whose snap counts tell a 0-yard game apart from not playing.
- **Role check.** A card says "bigger role" when his snap share in the similar games was 10+ points
  higher than in his other games, because that part of the gap is his role, not the matchup.
- **Switching sports.** The top bar has an NBA / NFL switch. Each sport has its own database
  (`data/cache.db`, `data/nfl.db`), its own signals and its own refresh. Every API call takes `?sport=`.

## Limits

- **Real lines would be a better test.** The stand-in line follows his 8-game average. A real book
  also prices injuries, game script and matchups, partly or fully. Treat the lifts above as how much
  each situation moves the numbers, not as profit. The Track record tab, which compares the model to
  the market's de-vigged price on real lines, is the real test.
- Route type, coverage and weather forecasts aren't in free data.
- Only regular-season games are used.

## Usage in and out, and cautions (added after the first build)

Measured on 2023-2025 with `scripts/nfl_cautions.py` (results in `docs/nfl_cautions.json`, 25,346 player-games).
"Drop" is the change in how often he cleared his usual, in points.

### Teammates in and out (`app/nfl/lineup.py`)
- **Key teammates** are the team's top target-share (18%+) and carry-share (40%+) players this season, plus the
  starting QB (60%+ of the team's attempts over its last 4 games).
- **Teammate back.** If a key teammate missed games this season and is expected to play this week, and the player's
  numbers for this bet type spiked in those games (25%+ above his other games, and at least 10 yards, 1 catch or
  0.2 TDs more), those games are left out of everything: his usual, his last 20, the similar games and the hit rates.
  This applies only if 6+ games remain. On history, leaving them out made predictions better in exactly those cases
  (rec_yds error 24.9 → 24.3, rush_yds 26.7 → 25.4, td 0.55 → 0.48). Leaving them out when nothing spiked, or for
  QBs, made predictions worse, so those games stay in. The card shows "Washington back · 8.0→4.2".
- **Teammate out.** If a key teammate is out this week and the player has 4+ games without him, only those games are
  used. If he has fewer, nobody knows the new usage yet, and our chance is pulled halfway to the market's.
- Example (week 15): Jakobi Meyers' 3 games without Parker Washington averaged 8.0 catches against 4.2 otherwise.
  With those games left out, his over 3.5 catches drops from 77% to 54%.

### Cautions for this week's game (`app/nfl/cautions.py`)
These only lower our chance, by the full measured effect (a signal's boost gets half its effect).
| Caution | When | Bet types it lowers (drop, z) |
|---|---|---|
| Big underdog | his team is a 7+ point underdog | rec_yds −6.3 (z −3.4, every season), rr_yds −14.0 (−4.1), pass_yds −10.3 (−2.2), td −4.6 (−2.4) |
| Underdog: fewer carries | 3+ point underdog | rush_yds −7.9 (−3.6, every season) |
| Wind or cold | open-air stadium, forecast wind 15+ mph or 25°F or colder | pass_yds −15.3 (−3.0), rec_yds −8.5 (−3.5), rec −4.6, td −4.2, pass_td |
| Rain or snow | open-air stadium, 50%+ chance of rain/snow at kickoff | rec_yds −9.2 (−3.7), rec −6.3 (−2.5), td −5.2 (−2.0), pass_td −9.9 |
| Backup QB | the team's usual starter is out | td −5.8 (−3.7), rec_yds −3.0 (−1.9) |

Cautions stack but cap at −0.8 log-odds. Weather comes from Open-Meteo's free forecast (no key) for the kickoff hours
at each open-air home stadium. It refreshes with the NFL data. Rushing showed no weather effect, so it gets none.

### What we tested and did not use
- **Leaving outlier games (bad weather, blowouts, early exits) out of his usual** made predictions worse for every bet
  type (rec_yds error 25.0 → 26.1). One odd game is still information about him. So the model handles outliers by
  adjusting for this week's conditions instead, plus one guard: in the NFL, a signal only counts as **Validated**
  if its gap still holds without his single best similar game.
- Favorites do a bit better (rush_yds +5.8 when favored by 3-6.5, td +3.5). That is mostly what the "high implied
  total" signal already covers, so it is not added again.

### Marks on his past games (`app/nfl/gameflags.py`)
The last-20 bars on each card and the game log in the drawer now show every game he played. Each game carries
ticks for the three things that change an NFL player's numbers the most, so you can judge those games yourself:
- **QB out** (purple): his team's usual starting QB (most starts that season, from nflverse games.csv) didn't start.
- **Starter at his position out** (orange): one of his team's regular starters at his position (WR: top 3 by
  snaps, RB/TE: top 1, each averaging 50%+ of snaps over 3+ games) was with the team but didn't play.
- **Extreme weather** (teal): an open-air game with 15+ mph wind, 25°F or colder, 2+ mm of rain or any snow
  during the game. This comes from Open-Meteo's historical forecast for the 3 hours from kickoff, fetched once
  per game. 2+ mm agreed with the official game weather notes on 13 of 15 games.
The marks don't change the model's numbers. The model's own lineup and caution handling (above) is about this week.

### This season only
At the user's request, the NFL model uses only this season's games: his usual, the "last 20" (now "this season",
at most 17 games), the similar games, hit rates, teammates in and out, and the game marks. The backtest above was
run with a window reaching into last season. With fewer games, more picks carry a "small sample" tag and fewer
reach Validated (17 instead of 29 in week 15 of 2026). The database still holds last season, so going back is a
one-line change in `NFLContext.logs` (`app/nfl/context.py`).

### His room comes first (replaces "Teammates in and out" above)
Seattle's backfield showed the gap: three RBs trading carries, Zach Charbonnet missing weeks 1-7 and Emanuel Wilson
weeks 8-12. The old rule only tracked teammates with 40%+ of the carries, and counted absences from a player's
first game, so Charbonnet's seven missed games never counted. Now (`app/nfl/lineup.py`):
- **Room** = the starting QB (by the box score: most pass attempts) plus the regulars at his position this season:
  RBs with 20%+ of the carries or 35%+ of the snaps, WRs with 12%+ of the targets or 50%+ of the snaps, TEs with
  10%+ / 50%+. Absences count from week 1.
- **Matching:** for each room member whose status this week (in, or out/IR) differs from some of his games, his
  numbers for the bet type are compared with and without that member. If they move by 15%+ (and at least 10 yards,
  1 catch or 0.2 TDs, over 2+ games), or the member is the starting QB, the games that don't match this week's room
  are left out of everything, as long as 4+ remain.
- **Lineup unclear:** with fewer than 4 matching games, all games stay in and our chance is pulled halfway to the
  market. Wilson (Charbonnet back, Price out) has 2 matching games of 9, so his over 59.5 rushing yards went from the
  #1 pick to a market-leaning 45%.
- The card's first line is the room: each member who matters, in or out, with his averages with and without them.
- The **teammate-out signal** now fires for any room regular at his position ruled Out or Doubtful (it was 18%+ of
  the targets or 40%+ of the carries), comparing his games without that teammate.
- The game marks use the same room. QB marks come from box scores, because nflverse's starting-QB columns were
  wrong for 2026 (they listed Drew Lock as Seattle's starter in weeks 3-6; Sam Darnold threw every pass).
- Not yet backtested: these thresholds are judgment calls. The earlier 2023-2025 measurement supports leaving out
  games where his numbers moved with a teammate. It doesn't cover the smaller-share RBs and WRs added here.

## Simpler sheet: only what changed a lot, plus the big-favorite signal

**Only substantial room changes are shown, or used.** A room member's coming or going counts only if:
- his numbers for this bet type moved 25%+ (and at least 10 yards / 1 catch / 0.2 TDs, 2+ games on each side), or
- the starting QB is out this week, or
- a big part of the room (the QB, an RB with 35%+ of the carries, a WR/TE with 18%+ of the targets) was in a different
  state for most of his games. Example: an RB2 whose games mostly came while the RB1 was hurt, and the RB1 is back.

Anything smaller changes nothing and isn't mentioned. A backup-QB game is no longer dropped just because it was a
backup game; it's dropped only if his numbers in it were substantially different.

**On the card**
- One alert line, only when something above applies, e.g. "Charbonnet playing (Q) 79.5 Rush with him (2g) vs
  57.6 without (7g) · Price out … · only 2 of 9 games match, so we lean on the market". Caution badges sit on the
  same line.
- One game line: his side of the spread, the points his team is expected to score, the defense rank for matchup
  signals, and the forecast only if it's extreme.
- The bars highlight only the games that match this week's lineup; the others are faded, with an "x/y this
  lineup" count. With no substantial change there's no highlight. The QB / position / weather ticks moved to
  the details panel's game log.

**Big favorite (6+), RBs, rushing yards.** On 2023-2025 (`docs/nfl_backtest.pkl`, `script_fav`, RBs only), favored
by 6+ cleared the stand-in line 50.6% of the time against 41.8% otherwise. The stand-in market expected 42.3% vs
41.5%, so that's +8.0 points beyond expectation (z 2.7), positive every season (+6.7 / +10.2 / +6.8). Lift = half
of that in log-odds = 0.16. In 82% of these games the team total was also 24.5+, and the other 18% still ran +10.1
points beyond expectation, so it isn't just the high-total signal again. Its rushing + receiving and TD results
(+3.7 and +4.7 points, z 1.2 and 1.6) weren't strong enough to include.
