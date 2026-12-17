# NBA Parlay Builder — Build Brief for Claude Code

## How to work with me (read first)
- **Before you write any code, give me your plan back** (stack, files, order of work) and wait for my OK. Don't start building or running things until I say go.
- Then build in the milestones at the bottom, one at a time. After each one, show me what works and what you verified.
- Anything in this brief marked **[VERIFY]** came from memory, not from testing. Confirm it against the live source before relying on it, and tell me if it's wrong.
- Use LaTeX when you show me equations.

---

## 1. What we're building
A **local app** (runs on my computer) that builds NBA player-prop parlays for tonight's slate.

The user sets:
1. **Slate**: which games, whether legs can come from any selected game or one game only, and which bet types are allowed.
2. **Targets** (soft, not hard cutoffs): target odds, target number of legs, target hit rate (last 5 / last 10 / last 20).
3. **One mismatch theme** from a fixed list of 7. Every leg has to be justified by that mismatch.

The app returns the **5 parlays closest to the targets**. Each leg shows a one-line "why it's a mismatch" reason plus its hit rates against tonight's line.

**Out of scope for v1:** expected value / "value" measurement, placing bets, logging in to DraftKings, any paid data source.

---

## 2. Stack (suggested — push back in your plan if you'd do it differently)
- **Python 3.11+**
- **FastAPI** backend and **SQLite** cache (one file, `data/cache.db`)
- **`nba_api`** package for NBA.com stats (`pip install nba_api`)
- **`httpx`** (or `requests`) for DraftKings
- **Frontend**: one static page (HTML + vanilla JS, or a small Vite/React app if you prefer) served by FastAPI
- Launch with one command, e.g. `python run.py`, which opens `http://localhost:8000`

Folder sketch:
```
parlay-builder/
  run.py
  app/
    api.py              # FastAPI routes
    data/nba.py         # NBA.com pulls
    data/draftkings.py  # DK props pull
    data/injuries.py    # injury report + lineups
    store.py            # SQLite cache
    hitrates.py
    mismatches.py       # 7 scorers
    search.py           # parlay search + closeness score
  web/index.html        # UI
  scripts/probe_*.py    # one probe script per data source
  tests/
```

---

## 3. Data sources

### 3a. NBA.com stats (via `nba_api`) — free
These usually block cloud servers but work from a home connection. Use `nba_api`'s default headers, a 30-second timeout, retry with backoff, and **at most about 1 request per second**. Cache everything in SQLite and refresh **once per day** (plus a manual "refresh" button).

All endpoint and parameter names below are **[VERIFY]**. Check them against the `nba_api` docs or source.

| Need | Endpoint (nba_api) | Key params |
|---|---|---|
| Tonight's games | `ScoreboardV2` or `ScoreboardV3` (or the live `cdn.nba.com` scoreboard JSON) | game date |
| Player game logs (hit rates) | `PlayerGameLogs` | season, season type = Regular Season |
| Play types, player and team, offense and defense | `SynergyPlayTypes` | `play_type_nullable` = `PRBallHandler` / `PRRollman`; `type_grouping_nullable` = `offensive` / `defensive`; `player_or_team_abbreviation` = `P` / `T`; `per_mode_simple` = `PerGame` |
| Team opponent shooting by zone (attempts allowed) | `LeagueDashTeamShotLocations` | `measure_type_simple` = `Opponent`, `distance_range` = `By Zone` |
| Player shooting by zone | `LeagueDashPlayerShotLocations` | `distance_range` = `By Zone` |
| Team opponent stats (opp 3PA, opp FGA, opp FTA) | `LeagueDashTeamStats` | `measure_type_detailed_defense` = `Opponent` |
| Team pace, DREB%, OREB% | `LeagueDashTeamStats` | `measure_type_detailed_defense` = `Advanced` |
| Opponent FT rate | `LeagueDashTeamStats` | `measure_type_detailed_defense` = `Four Factors` |
| Rebound chances | `LeagueDashPtStats` | `pt_measure_type` = `Rebounding`, player |
| Catch-and-shoot 3PA | `LeagueDashPtStats` | `pt_measure_type` = `CatchShoot`, player |
| Contests / deflections (finding key defenders) | `LeagueHustleStatsPlayer` | season |
| Rosters, positions | `CommonTeamRoster` | team id |

### 3b. Injury report and starting lineups
- **Official injury report**: the NBA posts PDFs several times a day. The URL pattern is roughly `https://ak-static.cms.nba.com/referee/injury/Injury-Report_YYYY-MM-DD_HH_MMPM.pdf` **[VERIFY]**. Pull the latest one for today and parse it (e.g. `pdfplumber`) into: team, player, status (Out / Doubtful / Questionable / Probable / Available), reason.
- **Starting lineups**: nba.com shows projected and confirmed starters on its "Today's Lineups" page. Open that page in a browser's dev tools, find the JSON it loads, and use that **[VERIFY]**. If you can't find a stable source, fall back to: starters = the players with the most starts in the last 10 games, minus anyone listed Out. Show "projected" vs "confirmed" in the UI.

### 3c. DraftKings player props — no official API
- DraftKings has no public API. The sportsbook website loads its odds from JSON endpoints, and the app should read those same endpoints.
- **Discover the current endpoints yourself:** open `sportsbook.draftkings.com` → NBA → Player Props (Points, Rebounds, Assists, Threes, PRA) in a browser, open dev tools → Network → filter to Fetch/XHR, and copy the request URLs.
- Starting hint **[VERIFY — this changes often]**: in the past the pattern looked like
  `https://sportsbook-nash.draftkings.com/api/sportscontent/{region}/v1/leagues/42648/categories/{categoryId}/subcategories/{subcategoryId}`
  where `42648` was the NBA league id and `{region}` is a state code like `dkusoh` (Ohio). Category and subcategory ids differ per prop type. Find them from the Network tab.
- Rules:
  - **Never log in.** Use no account, cookies or credentials. Read only the public odds pages.
  - Send a normal browser User-Agent. Refresh at most **every 10 minutes**, and cache results.
  - Keep all DK-specific parsing in `data/draftkings.py` with a clear schema, so it's easy to fix when DK changes its format.
  - Normalize every prop to: `player_name, team, opponent, game_id, market (pts/reb/ast/3pm/pra), line, over_odds, under_odds (American), fetched_at`.
  - **Match player names** between DK and NBA.com: normalize accents, punctuation and suffixes (Jr., III). Keep a small manual override table for misses. Log any prop whose player can't be matched.
- v1 only needs **overs** on points, rebounds, assists, 3PT made and PRA. Spreads and totals can come later.

---

## 4. Hit rates (against tonight's line)
For each candidate prop, using the player's game logs this season:
- L5, L10 and L20 = share of the player's last 5 / 10 / 20 **games played** where the stat was **strictly greater than** tonight's line.
- Skip DNPs. If the player has fewer than N games, report the rate on what's available and flag the small sample.
- Also store the player's average minutes over the last 10 games. Hide players averaging under 15 minutes, or who are listed Out.

---

## 5. The 7 mismatches

### General rules
- **Defense side uses volume, not percentages.** Measure how often a defense *allows* something (attempts, possessions, chances per game or per 100 possessions), not the percentage opponents shoot. Opponent 3P% and transition points per possession allowed are mostly noise, so **don't use them**.
- Where points per possession (PPP) is used, shrink it toward the league average:
  $\text{PPP}_{adj} = \frac{n \cdot \text{PPP} + k \cdot \text{PPP}_{league}}{n + k}$ with $k = 100$ possessions.
- Convert each metric to a **percentile** among qualifying players (or the 30 teams).
- **Mismatch score** for a player against tonight's opponent is the geometric mean of the player-side and defense-side percentiles, so both have to be high:
  $S = \sqrt{p_{player} \cdot p_{defense}}$
  A leg **qualifies** only if both percentiles are ≥ 0.60 (make the threshold a constant I can change).
- Each scorer returns `{score, player_pct, defense_pct, reason}`. `reason` is one plain-English sentence with the real numbers, e.g.:
  *"Takes 9.1 PnR ball-handler possessions per game (88th pct); MIA faces the 4th-most handler possessions in the league."*
- Each mismatch only allows certain markets (listed below). Ignore props outside them.

### Play type
**1. PnR ball handler vs PnR-friendly defense** — markets: points, assists, PRA
- Player: `PRBallHandler` offensive possessions per game. Qualify at ≥ 3 per game.
- Defense: team `PRBallHandler` **defensive** possessions faced per game (volume), blended 70/30 with adjusted PPP allowed.

**2. Roll man vs roll-friendly defense** — markets: points, rebounds
- Player: `PRRollman` offensive possessions per game. Qualify at ≥ 1.5 per game.
- Defense: team `PRRollman` defensive possessions per game, blended 70/30 with adjusted PPP allowed.

### Shot location
**3. Rim attacker vs rim-friendly defense** — markets: points
- Player: restricted-area FGA per game plus FTA per game.
- Defense: opponent restricted-area FGA per 100 possessions, plus opponent FT rate (FTA/FGA). Average the two percentiles.

**4. Volume shooter vs three-conceding defense** — markets: 3PT made, points
- Player: 3PA per game. Catch-and-shoot 3PA counts for more, since those are the threes defenses give up by scheme.
- Defense: opponent 3PA rate (3PA / FGA). **Not** opponent 3P%.

### Size
**5. Big rebounder vs small / weak-boarding team** — markets: rebounds, PRA
- Player: rebound chances per game and rebound %. Starter, ≥ 24 minutes over the last 10 games.
- Defense: opponent's team rebound % (low = good for us) and OREB% allowed. Add a bonus if tonight's opponent starting lineup has no true center (no listed C among the starters).

### Personnel
**6. Their key defender is out** — markets: points, rebounds
- For each team, identify its **rim protector** (highest blocks per 36 plus contested 2-pt shots, among players with ≥ 20 minutes per game) and its **top perimeter defender** (deflections plus contested 3-pt shots per 36 among guards and wings with ≥ 20 minutes per game).
- If either is listed **Out** tonight:
  - Rim protector out: boost the opponent's players who qualify for #3 (rim attacker) or #5 (rebounder).
  - Perimeter defender out: boost the opponent's highest-usage guard or wing.
- Reason example: *"DEN's rim protector [Name] is out; [Player] takes 7.2 shots at the rim per game."*

**7. Teammate out → usage bump** — markets: points, PRA, assists
- If a teammate who averages ≥ 15 points or ≥ 25% usage is Out, compare the player's per-36 stats in games this season **without** that teammate vs **with** him (game logs). Require ≥ 3 games without him. Otherwise flag it as "small sample" and use usage rate alone.
- Player-side percentile = size of the increase. Defense side = league-average (0.5) unless another scorer applies too.

---

## 6. Parlay search and "closest to target"

### Candidate legs
1. All DK overs in the selected games and bet types.
2. Keep only props that qualify for the **chosen mismatch**.
3. Attach hit rates and the mismatch score.
4. Keep the top K = 40 by mismatch score.

### Combine
- Sizes: target legs − 1, target, target + 1 (never below 2).
- Rules: one leg per player. If "same game only" is on, every leg must come from one game. Don't combine a player's points with his PRA.
- Combined odds: convert American to decimal ($d = 1 + \frac{A}{100}$ if $A > 0$, else $d = 1 + \frac{100}{|A|}$), then multiply. Label it **"approx."**, because DK's same-game-parlay price can differ from the straight product.
- With K = 40 and up to 4 legs that's about 100k combos. Brute force is fine. If it gets bigger, prune by odds first.

### Closeness score (lower = closer, shown as 0–100 where 100 = perfect)
- Odds distance in log space: $D_o = \left|\ln d_{parlay} - \ln d_{target}\right|$
- Leg distance: $D_l = |n - N|$
- Hit-rate shortfall, averaged over legs and over L5/L10/L20: $D_h = \text{mean}\left(\max(0,\; h_{target} - h_{leg})\right)$
- Total: $D = w_o D_o + w_l D_l + w_h D_h$, starting weights $w_o = 1.0$, $w_l = 0.5$, $w_h = 2.0$. Keep the weights as constants I can tune.
- Tie-breaker: higher average mismatch score.
- Return the **5 lowest-D parlays**, always, even if none matches the targets exactly.

---

## 7. API
- `GET /api/slate` → tonight's games (id, teams, tip time) and whether DK props were found for each.
- `POST /api/build` with:
```json
{
  "game_ids": ["..."], "same_game_only": false,
  "markets": ["pts","reb","ast","3pm","pra"],
  "target_odds": 500, "target_legs": 3,
  "target_hit": {"l5": 4, "l10": 7, "l20": 0.60},
  "mismatch": "pnr | roll | rim | three | reb | defout | usage"
}
```
  → up to 5 parlays: approx. combined odds, closeness score, how far each target was missed, and per leg: player, market, line, odds, L5/L10/L20, mismatch score, reason.
- `POST /api/refresh` → re-pull data, returning a status for each source (ok / failed + why).
- `GET /api/health` → last successful pull time for each source.

---

## 8. UI (match my mockup)
Dark, sportsbook-style design. Two columns: the step panel on the left, a "Your request" summary on the right that updates live. Stacks to one column on a phone.
- Colors: background `#0F1115`, panels `#171A21`, cards `#1C2029`, borders `#2A2F3A`, text `#E8EAED`, muted text `#9AA3B2`, accent `#F59E0B`. Selected state: background `#2B2112`, border `#F59E0B`, text `#FDE68A`.
- Fonts: Space Grotesk (headings), Inter (body), from Google Fonts.
- Step tabs at the top, Back / Next at the bottom of the panel.

Steps:
1. **Slate**: toggle cards for tonight's games (matchup and tip time, from `/api/slate`); "Any selected game" / "Same game only" chips; bet-type chips (Points, Rebounds, Assists, 3PT made, Pts+Reb+Ast).
2. **Targets**: odds quick-pick chips (+200 / +300 / +500 / +800 / +1000) and −/+ steppers for target odds (step 50), target legs (2–6), and hit rate L5 (x/5), L10 (x/10), L20 (%, step 5). Subtext: *"None of these is a hard cutoff; results are ranked by how close they get."*
3. **Mismatch**: 7 cards in a 2-column grid, each with a small group label (Play type / Shot location / Size / Personnel). Below the grid, a detail box for the selected one: Player side · Defense side · Where the data comes from · Props it leans toward.
4. **Review**: a "Build parlay" button; then up to 5 result cards. Each card shows three tiles (Odds: actual vs target, Legs: actual vs target, Hit rate: average vs target), a closeness score, then one row per leg with "Why it's a mismatch: …" and its hit rates.

Also: a data-freshness line in the header (e.g. "NBA stats 9:02 AM · DK lines 6:41 PM") and a Refresh button. Clear empty states, e.g. "No props found for this mismatch tonight. Try another mismatch or add games."

---

## 9. Milestones (stop and show me after each)
1. **Probes**: one script per source (`scripts/probe_nba.py`, `probe_dk.py`, `probe_injuries.py`) that pulls tonight's data and prints a sample. Confirm every **[VERIFY]** item. Tell me what was wrong in this brief.
2. **Cache and normalize**: SQLite tables, the daily refresh, DK↔NBA name matching (report the match rate).
3. **Hit rates and the 7 scorers**: a CLI that prints tonight's top 10 legs for each mismatch, with reasons. Unit tests for the percentile and score math.
4. **Search**: a CLI `python -m app.search --mismatch pnr --odds 500 --legs 3` that prints the top 5 parlays. Tests for odds conversion and the closeness score.
5. **API and UI**: wire everything up, then run one full end-to-end build on tonight's slate.

## 10. Done when
- From one command, I can pick games, set targets and a mismatch, and get up to 5 parlays built from **real DK lines** within ~10 seconds (after the daily cache).
- Every leg has a specific, numeric reason tied to the chosen mismatch.
- If a source fails, the UI says which one and why, instead of crashing.
