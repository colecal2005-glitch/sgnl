/* NBA Parlay Builder — vanilla JS front end. All API strings go through textContent (see h()). */
(function () {
  "use strict";

  // ------------------------------------------------------------------ sport (NBA / NFL)
  // One app, two sports: ?sport=nfl (or the last choice, kept in this browser). Every API call carries it.
  var SPORT = (function () {
    var q = /[?&]sport=(nba|nfl|nhl)\b/i.exec(location.search), v = q ? q[1].toLowerCase() : null;
    try { v = v || localStorage.getItem("signals-sport"); } catch (e) { /* private mode */ }
    return v === "nfl" || v === "nhl" ? v : "nba";
  })();
  var NFL = SPORT === "nfl";
  var NHL = SPORT === "nhl";      // hockey runs nightly like the NBA: only its bet types, words and sources differ
  var NTEAMS = NFL || NHL ? 32 : 30;
  function switchSport(sp) {
    try { localStorage.setItem("signals-sport", sp); } catch (e) { /* private mode */ }
    location.href = location.pathname + (sp !== "nba" ? "?sport=" + sp : "");
  }
  // Sport-specific words
  var W = NFL ? { tip: "kickoff", beforeTip: "Before kickoff", day: "Last week", today: "This week", night: "week",
    role: "snap %", teams: 32, usualN: 8 }
    : NHL ? { tip: "puck drop", beforeTip: "Before puck drop", day: "Yesterday", today: "Today", night: "night", role: "min",
      teams: 32, usualN: 10 }
    : { tip: "tip", beforeTip: "Before tip", day: "Yesterday", today: "Today", night: "night", role: "min", teams: 30, usualN: 10 };
  // Where the lines came from: DraftKings (The Odds API) or Kalshi. NBA keeps its "DK" wording.
  function BK() {
    if (!NFL && !NHL) return "DK";
    var o = state && state.freshness && state.freshness.odds;
    return o && /^Kalshi/.test(o.message || "") ? "Kalshi" : "DK";
  }

  // ------------------------------------------------------------------ constants
  var MARKETS = NHL ? [
    { key: "goals", name: "Goals", short: "G" },
    { key: "ast", name: "Assists", short: "A" },
    { key: "pts", name: "Points", short: "Pts" },
    { key: "sog", name: "Shots on goal", short: "SOG" },
    { key: "blk", name: "Blocked shots", short: "Blk" },
    { key: "ppp", name: "Power-play points", short: "PPP" },
    { key: "saves", name: "Saves", short: "Sv" }
  ] : NFL ? [
    { key: "pass_yds", name: "Passing yards", short: "Pass" },
    { key: "pass_td", name: "Passing TDs", short: "Pass TD" },
    { key: "rush_yds", name: "Rushing yards", short: "Rush" },
    { key: "rec_yds", name: "Receiving yards", short: "Rec yds" },
    { key: "rec", name: "Receptions", short: "Rec" },
    { key: "rr_yds", name: "Rush+Rec yards", short: "R+R" },
    { key: "td", name: "Anytime TD", short: "TD" }
  ] : [
    { key: "pts", name: "Points", short: "Pts" },
    { key: "reb", name: "Rebounds", short: "Reb" },
    { key: "ast", name: "Assists", short: "Ast" },
    { key: "3pm", name: "3PT made", short: "3PM" },
    { key: "pra", name: "Pts+Reb+Ast", short: "PRA" },
    { key: "stl", name: "Steals", short: "Stl" },
    { key: "blk", name: "Blocks", short: "Blk" },
    { key: "dd2", name: "Double-double", short: "DD" },
    { key: "td3", name: "Triple-double", short: "TD" }
  ];
  var MARKET_BY_KEY = {};
  MARKETS.forEach(function (m) { MARKET_BY_KEY[m.key] = m; });
  // Lines come from DraftKings (The Odds API) or, when that's out of credits, Kalshi: label the chip by where they came from.
  function srcName(src, r) { return src.key === "odds" && /^Kalshi/.test((r && r.message) || "") ? "Kalshi lines" : src.name; }
  var SOURCES = NHL ? [
    { key: "nhl", name: "NHL stats" },
    { key: "injuries", name: "Injuries" },
    { key: "odds", name: "Lines" }
  ] : NFL ? [
    { key: "nfl", name: "NFL stats" },
    { key: "injuries", name: "Injuries" },
    { key: "odds", name: "DK lines" }
  ] : [
    { key: "nba", name: "NBA stats" },
    { key: "injuries", name: "Injuries" },
    { key: "lineups", name: "Lineups" },
    { key: "odds", name: "DK lines" }
  ];
  var STEPS = ["Signal sheet", "Positions", "Live", "Track record", "Friends"];
  var ST = { sheet: 0, pos: 1, live: 2, track: 3, friends: 4 };
  var ODDS_PICKS = [200, 300, 500, 800, 1000];
  var SVGNS = "http://www.w3.org/2000/svg";
  var TIERS = ["Strong", "Solid", "Lean", "None"];
  var TIER_COLOR = { Strong: "var(--up)", Solid: "var(--up)", Lean: "var(--accent)", None: "var(--muted)" };
  var MIN_EDGE = [
    { key: "any", name: "Any", help: "No edge filter. Legs are picked on hit rate and matchup alone, even if the price already accounts for them." },
    { key: "lean", name: "Has an edge", help: "Only legs where our estimate beats the chance the price implies, by any amount." },
    { key: "solid", name: "Solid or better", help: "Only legs that beat the price by a fair margin, backed by enough past games." },
    { key: "strong", name: "Strong only", help: "Only legs that beat the price by a wide margin. Fewer legs, so parlays may land further from your targets." }
  ];
  // Plain-English definitions. Used by the drawer glossary and the "?" buttons next to jargon.
  var GLOSSARY = {
    line: ["Line", "The number the sportsbook picks. An “over 6.5 rebounds” bet wins if he gets 7 or more."],
    usual: ["His usual", "His average for this stat over his last " + W.usualN + " games. It's our stand-in for where a line would normally sit."],
    edge: ["Edge", "Our estimated chance he goes over, minus the chance the price implies. +9 points means we think it hits 9% more often than the price assumes."],
    backtest: ["Backtest", "Checking his past games in the same situation: how often he cleared a line set as far from his average as tonight's."],
    price: ["Price / implied chance", "The odds (e.g. −160) turned into a percentage. −160 means you risk 160 to win 100, which only breaks even if it hits about 62% of the time."],
    percentile: ["Percentile", "Where he ranks against everyone else. 90th percentile means better than 90% of players (or teams)."],
    alt: ["Alt line", "A DraftKings alternate line: a lower number at shorter odds or a higher one at longer odds than the main line."],
    sample: ["Sample size", "How many games a number is based on. Under about 5 games, results swing a lot, so treat them with care."],
    similar: ["Similar games", "Past games in the same situation as tonight, spelled out on each pick: e.g. games against the 10 fastest-paced teams, or games without an injured teammate."]
  };
  var JARGON = [
    { re: /reb%|rebound %|oreb%/i, term: "REB%", def: "Rebound percentage: the share of available missed shots a player or team grabs while on the floor." },
    { re: /rebound chances/i, term: "Rebound chances", def: "Times per game he was close enough to a missed shot to have a real shot at the rebound." },
    { re: /usage/i, term: "Usage", def: "The share of his team's plays that end with him shooting, getting to the line or turning it over while he's on the floor." },
    { re: /ppp/i, term: "PPP", def: "Points per possession: how many points a team gives up each time an opponent runs this kind of play." },
    { re: /c&s|catch-and-shoot/i, term: "Catch-and-shoot", def: "Shots taken right off a pass, without dribbling first." },
    { re: /restricted.area|\brim\b/i, term: "Restricted area", def: "The small half-circle right under the basket: layups and dunks." },
    { re: /ft rate|fta/i, term: "FT rate / FTA", def: "Free throw attempts. FT rate is free throws per field goal attempt: how often a team sends opponents to the line." },
    { re: /pace/i, term: "Pace", def: "How many possessions a team uses per 48 minutes. Faster pace means more shots and more stats for everyone." },
    { re: /poss/i, term: "Possessions", def: "One trip down the floor with the ball. Per 100 possessions puts fast and slow teams on equal footing." },
    { re: /\/36/i, term: "Per 36", def: "A stat scaled to 36 minutes of playing time, so starters and bench players compare fairly." },
    { re: /3pa|fga/i, term: "FGA / 3PA", def: "Field goal attempts / three-point attempts: shots taken, made or missed." },
    { re: /assist %/i, term: "Assist %", def: "The share of teammates' baskets he assisted on while on the floor." }
  ];

  // ------------------------------------------------------------------ state
  var state = {
    step: 0,
    slateDate: null,
    games: [],
    slateError: null,
    slateLoading: true,
    selected: {},          // game_id -> bool
    sameGame: false,
    includeAlt: true,         // allow DK alternate lines as legs
    markets: (function () { var o = {}; MARKETS.forEach(function (m) { o[m.key] = true; }); return o; })(),
    targetOdds: 500,
    legs: 3,
    l5: 4,
    l10: 7,
    l20: 60,               // percent in the UI; sent as fraction
    minEdge: "lean",       // any | lean | solid | strong
    positionsOnly: false,  // Hit my targets: build only from today's positions
    ignoreTargets: false,  // Hit my targets: skip odds/hit targets, just the best-value parlays
    draft: null,           // Hit my targets: edits waiting for the Build button
    date: null,            // slate date YYYY-MM-DD; null = today (server decides)
    dates: [],             // [{date, label: Today|Tomorrow, games, props}]
    mode: "recommended",   // recommended (Today's best picks) | targets = closest to odds/legs/hit targets; best_value = biggest edges
    mismatches: [],
    mismatchError: null,
    mismatch: NFL ? "pass_d" : "pnr",          // mismatch shown in the detail box (last one clicked)
    picked: {},               // mismatches the build will use (one or more); all by default
    browseTab: "singles",     // singles | parlays
    propQuery: "",            // search bar: player / team / bet type
    propHits: null,           // /api/props results for propQuery (every prop on the slate, not only signals)
    provenOnly: false,        // singles: only picks whose matchup is proven in his past games
    simLineOnly: false,       // singles: only picks that cleared tonight's line in 85%+ of similar games
    fitOnly: false,           // singles: only picks whose signal fits his games (r >= FIT_MIN)
    l20Only: false,           // singles: only picks over tonight's line in 65%+ of his last 20
    filtersOpen: false,
    browseMarket: "all",      // bet-type filter on the singles lists
    browseSide: "all",        // all | over | under (Kalshi NO)
    singlesSort: "edge",
    singlesView: "cards",     // cards (big, phone-friendly) | table (dense)
    lineOverrides: {},        // "player|market" -> leg repriced at a line the user picked
    lineLoading: {},
    slips: [],                // my parlays: [{id, name, legs: [leg]}], saved per slate date in this browser
    activeSlip: null,
    addMenu: null,            // which "Add to…" menu is open
    resultKey: null,          // request the current result was built for
    errorKey: null,
    freshness: null,
    building: false,
    result: null,
    buildError: null,
    refreshing: false
  };
  var legCache = {};
  var lastFocus = null;
  var drawerToken = 0;

  // ------------------------------------------------------------------ helpers
  function $(id) { return document.getElementById(id); }

  function append(el, kids) {
    for (var i = 0; i < kids.length; i++) {
      var k = kids[i];
      if (k == null || k === false) continue;
      if (Array.isArray(k)) { append(el, k); continue; }
      el.appendChild(typeof k === "object" ? k : document.createTextNode(words(String(k))));
    }
    return el;
  }

  /** h(tag, attrs, ...children): DOM builder. Text children become text nodes (safe). */
  function h(tag, attrs) {
    var el = document.createElement(tag);
    setAttrs(el, attrs);
    return append(el, Array.prototype.slice.call(arguments, 2));
  }

  /** s(tag, attrs, ...children): same for SVG elements. */
  function s(tag, attrs) {
    var el = document.createElementNS(SVGNS, tag);
    setAttrs(el, attrs);
    return append(el, Array.prototype.slice.call(arguments, 2));
  }

  function setAttrs(el, attrs) {
    if (!attrs) return;
    Object.keys(attrs).forEach(function (k) {
      var v = attrs[k];
      if (v == null || v === false) return;
      if (k === "class") el.setAttribute("class", v);
      else if (k === "text") el.textContent = words(String(v));
      else if (k.slice(0, 2) === "on" && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k === "style" && typeof v === "object") Object.keys(v).forEach(function (p) { if (p.slice(0, 2) === "--") el.style.setProperty(p, v[p]); else el.style[p] = v[p]; });
      else el.setAttribute(k, v === true ? "" : (k === "title" || k === "aria-label") ? words(String(v)) : String(v));
    });
  }
  // NFL: the slate is a week, not a night. One place rewrites the NBA wording in text and tooltips.
  var NFL_WORDS = [[/\btonight's\b/g, "this week's"], [/\bTonight's\b/g, "This week's"], [/\btonight\b/g, "this week"],
    [/\bTonight\b/g, "This week"], [/\bfirst tip\b/g, "first kickoff"], [/\bbefore tip\b/g, "before kickoff"],
    [/\bhas tipped\b/g, "has kicked off"], [/\bMinutes\b/g, "Snap %"], [/\beach day before\b/g, "each game day before"],
    // NFL uses this season only: at most 17 games, so "last 20" means "this season"
    [/\bLast 20 65%\+/g, "Season 65%+"], [/\bhis last 20 games\b/g, "his games this season"], [/\bLast 20 games\b/g, "This season's games"],
    [/\bLast 20\b/g, "This season"],
    // NFL lines may come from Kalshi or DraftKings: say "the book" in the shared help text
    [/\bDraftKings'/g, "the book's"], [/\bDraftKings\b/g, "the book"], [/\bDK's\b/g, "the book's"], [/\bat DK prices\b/g, "at the book's prices"]];
  function words(t) {
    if (!NFL || !t) return t;
    for (var i = 0; i < NFL_WORDS.length; i++) t = t.replace(NFL_WORDS[i][0], NFL_WORDS[i][1]);
    return t;
  }

  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }

  function api(path, opts) {
    opts = opts || {};
    var init = { method: opts.method || "GET", headers: Object.assign({}, opts.headers || {}) };
    if (opts.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.body);
    }
    if (location.protocol === "file:") {
      return Promise.reject(new Error("This page was opened as a file. Start the app with `python run.py` and use http://localhost:8000 instead."));
    }
    if (SPORT !== "nba") path += (path.indexOf("?") >= 0 ? "&" : "?") + "sport=" + SPORT;
    return fetch(path, init).catch(function () {
      throw new Error("Can't reach the app server. It isn't running (or was restarted). " +
        "Start it with `python run.py`, then open http://localhost:8000.");
    }).then(function (res) {
      return res.text().then(function (txt) {
        var data = null;
        try { data = txt ? JSON.parse(txt) : null; } catch (e) { data = null; }
        if (!res.ok) {
          var msg = "Request failed (" + res.status + ")";
          if (data && data.error) msg = data.error;
          else if (data && typeof data.detail === "string") msg = data.detail;
          else if (data && Array.isArray(data.detail)) {
            msg = data.detail.map(function (d) { return (d.loc || []).slice(1).join(".") + ": " + d.msg; }).join("; ");
          }
          throw new Error(msg);
        }
        if (data === null) throw new Error("Server sent an unreadable response.");
        return data;
      });
    }, function () {
      throw new Error("Can't reach the local server. Is it still running?");
    });
  }

  function fmtOdds(a) {
    if (a == null || isNaN(a)) return "—";
    a = Math.round(Number(a));
    return a > 0 ? "+" + a : "−" + Math.abs(a);
  }
  function fmtPct(x, digits) {
    if (x == null || isNaN(x)) return "—";
    return (Number(x) * 100).toFixed(digits || 0) + "%";
  }
  function fmtNum(x, digits) {
    if (x == null || isNaN(x)) return "—";
    var n = Number(x);
    return digits == null ? String(Math.round(n * 10) / 10) : n.toFixed(digits);
  }
  function fmtTime(iso) {
    if (!iso) return null;
    var d = new Date(iso);
    if (isNaN(d)) return null;
    var t = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    var today = new Date();
    if (d.toDateString() !== today.toDateString()) {
      t = d.toLocaleDateString([], { month: "short", day: "numeric" }) + " " + t;
    }
    return t;
  }
  function fmtGameDate(ymd) {
    if (!ymd) return "";
    var p = String(ymd).slice(0, 10).split("-");
    var d = new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
    if (isNaN(d)) return String(ymd);
    return d.toLocaleDateString([], { month: "short", day: "numeric" });
  }
  function longDate(ymd) {
    var p = String(ymd).slice(0, 10).split("-");
    var d = new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
    return isNaN(d) ? String(ymd) : d.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric", year: "numeric" });
  }
  function rank2(n) { return n < 10 ? "0" + n : String(n); }
  /** Page header in the research-note voice: small kicker, serif title, one-paragraph lede. */
  function pageHead(title, meta, extra) {
    return h("header", { class: "page-head" },
      h("h2", { class: "page-title" }, title),
      meta ? h("span", { class: "page-meta" }, meta) : null, extra || null);
  }
  function pct1(x) { return x == null || isNaN(x) ? "—" : (Number(x) * 100).toFixed(1); }
  function pts1(frac) {
    if (frac == null || isNaN(frac)) return "—";
    var v = Number(frac) * 100;
    return (v > 0.05 ? "+" : v < -0.05 ? "−" : "") + Math.abs(v).toFixed(1);
  }
  function hitCount(frac, n) {
    if (frac == null || !n) return "—";
    return Math.round(frac * n) + "/" + n;
  }
  function marketShort(k) { return (MARKET_BY_KEY[k] && MARKET_BY_KEY[k].short) || k; }
  function marketName(k) { return (MARKET_BY_KEY[k] && MARKET_BY_KEY[k].name) || k; }
  // Double-/triple-doubles are Yes/No bets stored as Over 0.5: say "Double-double · Yes", not "Over 0.5".
  var YES_NO = { dd2: 1, td3: 1 };
  // Under picks (Kalshi NO contracts) carry side "under"; their over_odds is the price of the Under.
  function isUnder(l) { return !!l && l.side === "under"; }
  var UNDER_PRE = { "Over ": "Under ", "over ": "under ", "O ": "U ", "o": "u" };
  function bet(l, pre, nameFn) {
    if (YES_NO[l.market]) return nameFn(l.market) + (isUnder(l) ? " · No" : " · Yes");
    return (isUnder(l) ? UNDER_PRE[pre] || pre : pre) + l.line + " " + nameFn(l.market);
  }
  // Every count and % is how often THIS bet cashed (an Under: he stayed below the line), so bigger is always better
  function fitOf(l, e) { e = e || (l && l.edge) || {}; return e.fit_r == null ? null : isUnder(l) ? -e.fit_r : e.fit_r; }   // + = fits the bet
  function won(l, v, line) { return isUnder(l) ? v < line : v > line; }   // did this game cash the pick
  function fmtMetricValue(m) {
    var v = m.value, u = m.unit || "";
    if (v == null) return "—";
    u = { "poss/48": "per 48 min", "/g": "per game", "/100": "per 100 poss", "/36": "per 36 min" }[u] || u;
    if (u === "%") return (Math.abs(v) <= 1.5 ? (v * 100).toFixed(1) : Number(v).toFixed(1)) + "%";
    var str = Math.abs(v) >= 10 ? Number(v).toFixed(1) : String(Math.round(v * 100) / 100);
    if (m.label && /increase|vs with/i.test(m.label) && v > 0) str = "+" + str;
    return u ? str + " " + u : str;
  }
  function selectedGameIds() {
    return state.games.filter(function (g) { return state.selected[g.game_id]; }).map(function (g) { return g.game_id; });
  }
  function selectedMarkets() {
    return MARKETS.filter(function (m) { return state.markets[m.key]; }).map(function (m) { return m.key; });
  }
  function currentMismatch() {
    for (var i = 0; i < state.mismatches.length; i++) if (state.mismatches[i].key === state.mismatch) return state.mismatches[i];
    return null;
  }
  function pickedMismatches() {
    return state.mismatches.filter(function (m) { return state.picked[m.key]; });
  }
  function mismatchByKey(k) {
    for (var i = 0; i < state.mismatches.length; i++) if (state.mismatches[i].key === k) return state.mismatches[i];
    return null;
  }
  function marketOverlap() {
    var picked = pickedMismatches();
    if (!picked.length) return null;
    var all = {};
    picked.forEach(function (m) { m.markets.forEach(function (k) { all[k] = true; }); });
    return Object.keys(all).filter(function (k) { return state.markets[k]; });
  }
  function buildRequest() {
    return {
      game_ids: selectedGameIds(),
      same_game_only: state.sameGame,
      include_alt: state.includeAlt,
      markets: selectedMarkets(),
      target_odds: state.targetOdds,
      target_legs: state.legs,
      target_hit: { l5: state.l5, l10: state.l10, l20: Math.round(state.l20) / 100 },
      mismatches: pickedMismatches().map(function (m) { return m.key; }),
      min_edge: state.minEdge,
      target_mode: state.mode,
      positions_only: state.mode === "targets" && state.positionsOnly,
      ignore_targets: state.mode === "targets" && state.ignoreTargets,
      date: state.date || state.slateDate
    };
  }

  // ------------------------------------------------------------------ edge helpers
  function minEdgeOpt(k) {
    for (var i = 0; i < MIN_EDGE.length; i++) if (MIN_EDGE[i].key === k) return MIN_EDGE[i];
    return MIN_EDGE[1];
  }
  function tierOf(x) {
    var t = x && (x.tier || x.edge_tier);
    return TIERS.indexOf(t) >= 0 ? t : "None";
  }
  function tierName(t) { return t === "None" ? "No edge" : t === "Lean" ? "Weak" : t; }
  function tierBadge(t, big) {
    var n = { Strong: 3, Solid: 2, Lean: 1, None: 0 }[t] || 0;
    return h("span", { class: "tier tier-" + t.toLowerCase() + (big ? " tier-big" : ""), title: "Signal strength: " + tierName(t) },
      h("span", { class: "tbars", "aria-hidden": "true" }, [0, 1, 2].map(function (i) { return h("i", { class: i < n ? "on" : "" }); })),
      tierName(t));
  }
  function signedPts(frac) {
    if (frac == null || isNaN(frac)) return "—";
    var n = Math.round(Number(frac) * 100);
    return (n > 0 ? "+" : n < 0 ? "−" : "") + Math.abs(n);
  }
  function edgeWords(e) {
    if (e && e.priced === false) return "No " + BK() + " price at this line · we say " + fmtPct(e.our_chance) +
      (e.est_odds != null ? ", " + BK() + " would likely be about " + fmtOdds(e.est_odds) : "");
    if (!e || e.edge_pts == null) return "Edge not available";
    return "Edge " + signedPts(e.edge_pts) + " pts · model " + fmtPct(e.our_chance) + ", market " + fmtPct(e.book_chance);
  }
  /** A word with a "?" button that reveals its plain definition inline (keyboard + touch friendly). */
  function explainBtn(term, def) {
    var d = h("span", { class: "term-def", hidden: true }, h("b", null, term + ": "), def);
    var b = h("button", {
      type: "button", class: "term-btn", "aria-expanded": "false", "aria-label": "What is " + term + "?",
      onclick: function (e) {
        e.stopPropagation();
        var open = b.getAttribute("aria-expanded") === "true";
        b.setAttribute("aria-expanded", String(!open));
        d.hidden = open;
      }
    }, "?");
    return [b, d];
  }
  function jargonFor(text) {
    var out = [];
    JARGON.forEach(function (j) { if (j.re.test(text || "") && out.length < 2) out.push(j); });
    return out;
  }
  function buildBlocker() {
    if (state.slateLoading) return "Loading tonight's slate…";
    if (!state.games.length) return "No games on tonight's slate.";
    if (!selectedGameIds().length) return "Pick at least one game.";
    if (!selectedMarkets().length) return "Pick at least one market.";
    if (state.mismatches.length && !pickedMismatches().length) return "Pick at least one signal type.";
    var ov = marketOverlap();
    if (ov && !ov.length) return pickedMismatches().length > 1 ? "None of these signal types cover your markets." : "This signal type doesn't cover any of your markets.";
    return null;
  }

  // ------------------------------------------------------------------ header: freshness + refresh
  function renderFreshness() {
    var box = clear($("freshness"));
    var f = state.freshness;
    if (!f) { box.textContent = "Data status unavailable"; return; }
    SOURCES.forEach(function (src) {
      var r = f[src.key] || { status: "never" };
      var t = fmtTime(r.last_ok), nm = srcName(src, r);
      if (r.status === "failed") {
        var label = nm + " failed";
        var btn = h("button", {
          type: "button", class: "fresh-item failed", title: (r.message || "failed") + (t ? " (last good pull " + t + ")" : ""),
          onclick: function () { showNotice([h("strong", null, label + ": "), r.message || "no details"], true); }
        }, h("b", null, label));
        box.appendChild(btn);
      } else if (!t) {
        box.appendChild(h("span", { class: "fresh-item never", title: r.message || "" }, nm + " — not pulled"));
      } else {
        box.appendChild(h("span", { class: "fresh-item", title: r.message || "" }, nm + " ", h("b", null, t)));
      }
    });
  }

  function showNotice(content, isError) {
    var n = $("notice");
    clear(n);
    n.className = "notice" + (isError ? " error" : "");
    n.appendChild(h("div", null, content));
    n.appendChild(h("button", { type: "button", class: "icon-btn", "aria-label": "Dismiss", onclick: function () { n.hidden = true; } }, "✕"));
    n.hidden = false;
  }

  function doRefresh() {
    if (state.refreshing) return;
    state.refreshing = true;
    var btn = $("refresh-btn");
    btn.classList.add("busy");
    btn.disabled = true;
    btn.querySelector(".label").textContent = "Refreshing…";
    showNotice((NHL ? "Pulling fresh NHL stats, injuries and lines for " : NFL ? "Pulling fresh NFL stats, the injury report and lines for " : "Pulling fresh stats, injuries, lineups and DK lines for ") + dateLabel() + ". This can take a minute…");
    api("/api/refresh" + dateQuery("?"), { method: "POST" }).then(function (res) {
      if (res.freshness) { state.freshness = res.freshness; renderFreshness(); }
      var items = SOURCES.map(function (src) {
        var r = (res.results || {})[src.key];
        if (!r) return null;
        return h("li", null, h("span", { class: r.ok ? "ok" : "fail" }, r.ok ? "✓ " : "✗ "),
          h("b", null, srcName(src, r) + ": "), r.message || (r.ok ? "ok" : "failed"));
      });
      var anyFail = Object.keys(res.results || {}).some(function (k) { return !res.results[k].ok; });
      showNotice([h("strong", null, anyFail ? "Refresh finished with problems" : "Refresh complete"), h("ul", null, items)], anyFail);
      loadDates();
      state.resultKey = null;
      return loadSlate(true);
    }).catch(function (err) {
      showNotice([h("strong", null, "Refresh failed: "), err.message], true);
      return loadHealth();
    }).then(function () {
      state.refreshing = false;
      btn.classList.remove("busy");
      btn.disabled = false;
      btn.querySelector(".label").textContent = "Refresh data";
    });
  }

  function loadHealth() {
    return api("/api/health").then(function (res) {
      state.freshness = res.sources; renderFreshness();
    }).catch(function () { /* header just keeps last state */ });
  }

  function loadSlate(keepSelection) {
    state.slateLoading = true;
    state.slateError = null;
    render();
    return api("/api/slate" + dateQuery("?")).then(function (res) {
      var prev = state.selected, prevIds = state.games.map(function (g) { return g.game_id; });
      state.games = res.games || [];
      state.slateDate = res.date || null;
      state.selected = {};
      state.games.forEach(function (g) {
        state.selected[g.game_id] = keepSelection && prevIds.indexOf(g.game_id) >= 0 ? !!prev[g.game_id] : true;
      });
      if (res.freshness) { state.freshness = res.freshness; renderFreshness(); }
    }).catch(function (err) {
      state.slateError = err.message;
      loadHealth();
    }).then(function () { state.slateLoading = false; loadSlips(); loadBoardToday(true); render(); });
  }

  function dateQuery(prefix) { return state.date ? prefix + "date=" + encodeURIComponent(state.date) : ""; }
  function dateLabel() {
    var d = state.dates.filter(function (x) { return x.date === (state.date || state.slateDate); })[0];
    return d ? (NFL ? d.label.toLowerCase() + "'s games" : d.label.toLowerCase() + "'s slate") : "this slate";
  }

  function loadDates() {
    return api("/api/dates").then(function (res) {
      state.dates = res.dates || [];
      renderDateSwitch();
    }).catch(function () { /* switch just stays hidden */ });
  }

  function renderDateSwitch() {
    var box = clear($("date-switch"));
    var cur = state.date || state.slateDate;
    state.dates.forEach(function (d) {
      var on = d.date === cur;
      var note = !d.games ? "not loaded" : (d.props ? d.games + " games" : d.games + " games · no " + (NFL || NHL ? "" : "DK ") + "lines yet");
      if (NFL && d.week) note = "Week " + d.week + " · " + note;
      box.appendChild(h("button", {
        type: "button", class: "date-chip" + (on ? " on" : ""), "aria-pressed": String(on),
        title: d.date + ": " + note,
        onclick: function () { if (!on) switchDate(d); }
      }, h("b", null, d.label), h("span", null, note)));
    });
  }

  function switchDate(d) {
    state.date = d.date;
    state.result = null;
    state.buildError = null;
    state.lineOverrides = {};
    legCache = {};
    renderDateSwitch();
    if (!d.games) {
      showNotice([h("strong", null, d.label + "'s slate isn't loaded yet. "),
        NFL ? "Hit Refresh to pull its games, injury report and lines." :
        "Hit Refresh to pull its games, injury report, lineups and DK lines (lines usually go up the morning of game day)."]);
    } else if (!d.props) {
      showNotice([h("strong", null, "No " + (NFL || NHL ? "" : "DK ") + "lines cached for " + d.label.toLowerCase() + " yet. "),
        NFL || NHL ? "Hit Refresh to check (Kalshi's public markets are free)." : "Hit Refresh to check; it costs nothing while DraftKings hasn't posted them."]);
    }
    return loadSlate(false);
  }

  function loadMismatches() {
    return api("/api/mismatches").then(function (list) {
      state.mismatches = list || [];
      if (state.mismatches.length && !currentMismatch()) state.mismatch = state.mismatches[0].key;
      if (!pickedMismatches().length) state.mismatches.forEach(function (m) { state.picked[m.key] = true; });
    }).catch(function (err) { state.mismatchError = err.message; }).then(render);
  }

  // ------------------------------------------------------------------ render root
  function render() {
    var ae = document.activeElement, caret = ae && ae.id === "prop-search" ? ae.selectionStart : null;   // keep typing in the search bar
    renderTabs();
    renderStep();
    if (caret != null) { var ps = $("prop-search"); if (ps) { ps.focus(); try { ps.setSelectionRange(caret, caret); } catch (e) { /* ignore */ } } }
    renderNav();
    renderSlip();
    var d = $("slate-date");
    d.textContent = state.slateDate ? longDate(state.slateDate) + (state.games.length ? " · " + state.games.length + " games on the slate" : "") : "";
    renderDateSwitch();
    renderTape();
  }

  // Stock-ticker tape in the top bar: tonight's signals as quotes, plus a slower board of bet-type "indexes" and games.
  // Hover a quote for the quick read; click it for the full report. (Shown by themes that style .tape.)
  function quickWhy(leg) {
    var e = leg.edge || {};
    var js = leg.mismatches && leg.mismatches.length ? leg.mismatches : (leg.mismatch ? [{ key: leg.mismatch, reason: leg.reason }] : []);
    var primary = js.filter(function (j) { return j.key === leg.mismatch; })[0] || js[0];
    if (e.matchup_diff != null && e.avg_other > 0 && YES_NO[leg.market])
      return "Got one " + Math.round(e.avg_similar * 100) + "% of the time " + String(e.similar_label || "in similar games").replace(/^games\s+/, "") + " vs " + Math.round(e.avg_other * 100) + "% otherwise";
    if (e.matchup_diff != null && e.avg_other > 0)
      return "Averages " + fmtNum(e.avg_similar, 1) + " " + String(e.similar_label || "in similar games").replace(/^games\s+/, "") + " vs " + fmtNum(e.avg_other, 1) + " otherwise";
    return primary && primary.reason ? String(primary.reason) : "";
  }
  function spark(leg) {
    var vals = (leg.last20 || []).slice(0, 12).reverse(), line = Number(leg.line);
    if (vals.length < 3) return null;
    var hi = Math.max.apply(null, vals.concat([line])) || 1, w = 46, hgt = 16, n = vals.length;
    var pts = vals.map(function (v, i) { return (i * w / (n - 1)).toFixed(1) + "," + (hgt - (v / hi) * hgt).toFixed(1); }).join(" ");
    var ly = (hgt - (line / hi) * hgt).toFixed(1), over = vals.filter(function (v) { return won(leg, v, line); }).length;
    return s("svg", { class: "tape-spark " + (over / n >= .5 ? "up" : "dn"), width: w, height: hgt, viewBox: "0 0 " + w + " " + hgt, "aria-hidden": "true" },
      s("line", { x1: 0, x2: w, y1: ly, y2: ly, class: "ts-line" }), s("polyline", { points: pts, class: "ts-path" }));
  }
  function tapePop(leg, anchor) {
    var pop = $("tape-pop");
    if (!pop) { pop = h("div", { id: "tape-pop", class: "tape-pop", role: "tooltip" }); document.body.appendChild(pop); }
    var e = leg.edge || {}, t = tierOf(e || leg), name = leg.player_name || leg.player_name_raw || "Player";
    var n20 = e.n20 || 0, l5 = (leg.last20 || []).slice(0, 5), o5 = l5.filter(function (v) { return v > Number(leg.line); }).length;
    clear(pop);
    pop.setAttribute("data-mk", leg.market);
    pop.appendChild(h("div", { class: "tp-top" },
      h("div", null, h("div", { class: "tp-name" }, name), h("div", { class: "tp-sub" }, leg.team_abbr + " v " + leg.opp_abbr + " · " + bet(leg, "Over ", marketShort) +
        (leg.over_odds != null ? " · " + fmtOdds(leg.over_odds) : ""))),
      e.edge_pts != null ? h("div", { class: "tp-edge " + (e.edge_pts > 0 ? "up" : "dn") }, signedPts(e.edge_pts), h("small", null, "edge")) : null));
    if (e.our_chance != null) pop.appendChild(h("div", { class: "tp-bars" },
      h("div", { class: "tp-bar" }, h("span", null, "Model"), h("i", null, h("b", { class: "m", style: { width: Math.round(e.our_chance * 100) + "%" } })), h("em", null, fmtPct(e.our_chance))),
      e.book_chance != null ? h("div", { class: "tp-bar" }, h("span", null, "Market"), h("i", null, h("b", { class: "k", style: { width: Math.round(e.book_chance * 100) + "%" } })), h("em", null, fmtPct(e.book_chance))) : null));
    var why = quickWhy(leg);
    if (why) pop.appendChild(h("p", { class: "tp-why" }, h("span", { class: "tp-tag" }, mmShort(leg.mismatch) || "Signal"), " " + why));
    pop.appendChild(h("div", { class: "tp-facts" },
      h("span", null, h("b", null, tierName(t)), " signal"),
      l5.length ? h("span", null, h("b", null, o5 + "/" + l5.length), " L5") : null,
      n20 ? h("span", null, isUnder(leg) ? "Under hit " : null, h("b", null, e.hits20 + "/" + n20), " L" + n20) : null,
      e.sim_line_n ? h("span", null, isUnder(leg) ? "Under hit " : null, h("b", null, e.sim_line_hits + "/" + e.sim_line_n), " like tonight") : null,
      e.fit_r != null ? h("span", null, "fit ", h("b", null, (e.fit_r < 0 ? "−" : "") + Math.abs(e.fit_r).toFixed(2).replace(/^0/, ""))) : null));
    pop.appendChild(h("div", { class: "tp-foot" }, "Click for the full report"));
    pop.hidden = false;
    var r = anchor.getBoundingClientRect(), pw = pop.offsetWidth;
    pop.style.top = Math.round(r.bottom + 8) + "px";
    pop.style.left = Math.round(Math.max(8, Math.min(innerWidth - pw - 8, r.left + r.width / 2 - pw / 2))) + "px";
  }
  function hideTapePop() { var p = $("tape-pop"); if (p) p.hidden = true; }

  function renderTape() {
    var tape = $("tape");
    if (!tape) {
      tape = h("div", { id: "tape", class: "tape" });
      document.querySelector(".topbar").appendChild(tape);   // rides along with the sticky top bar
      tape.addEventListener("mouseleave", hideTapePop);
    }
    var r = state.result, items = [];
    if (r) items = singlesData(r).all.map(effLeg).filter(function (l) { return l.edge && l.edge.edge_pts != null; })
      .sort(function (a, b) { return b.edge.edge_pts - a.edge.edge_pts; }).slice(0, 28);
    var key = SPORT + items.map(function (l) { return legKey(l) + l.line + l.edge.edge_pts; }).join("|") + state.games.length;
    if (tape.dataset.key === key) return;
    tape.dataset.key = key;
    clear(tape);
    hideTapePop();
    if (!items.length) { tape.hidden = true; return; }
    tape.hidden = false;
    var proven = singlesData(r).proven;

    function quote(l) {
      var up = l.edge.edge_pts > 0;
      return h("span", { class: "tape-q", "data-mk": l.market, tabindex: "-1",
        onmouseenter: function (ev) { tapePop(l, ev.currentTarget); },
        onclick: function () { hideTapePop(); openDrawer(l); } },
        h("b", { class: "tape-sym" }, lastName(l.player_name || l.player_name_raw || "").toUpperCase()),
        h("span", { class: "tape-mk" }, (YES_NO[l.market] ? marketShort(l.market) + (isUnder(l) ? " NO" : " YES") : marketShort(l.market).toUpperCase() + (isUnder(l) ? " u" : " o") + l.line)),
        spark(l),
        h("span", { class: "tape-px" }, fmtPct(l.edge.our_chance)),
        h("span", { class: "tape-ch " + (up ? "up" : "dn") }, (up ? "▲ " : "▼ ") + signedPts(l.edge.edge_pts)),
        proven[legKey(l)] ? h("span", { class: "tape-v", title: "Validated" }, "✓") : null);
    }
    function run(arr, fn) { return h("div", { class: "tape-run" }, arr.map(fn)); }
    var main = h("div", { class: "tape-row tape-main" },
      h("div", { class: "tape-badge" }, h("i", { class: "tape-dot" }), "SGNL", h("small", null, SPORT.toUpperCase())),
      h("div", { class: "tape-win" }, h("div", { class: "tape-track" }, run(items, quote), run(items, quote))));
    main.querySelector(".tape-track").style.animationDuration = Math.max(40, items.length * 5) + "s";

    tape.appendChild(main);
  }

  function setStep(i) {
    state.step = Math.max(0, Math.min(STEPS.length - 1, i));
    render();
    var tab = document.querySelector('.tab[aria-selected="true"]');
    if (tab && document.activeElement && document.activeElement.classList.contains("tab")) tab.focus();
    var panel = document.querySelector(".step-panel");
    if (panel && panel.getBoundingClientRect().top < 0) panel.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function renderTabs() {
    var nav = clear($("tabs"));
    STEPS.forEach(function (name, i) {
      nav.appendChild(h("button", {
        type: "button", class: "tab", role: "tab", "aria-selected": String(i === state.step),
        tabindex: i === state.step ? "0" : "-1",
        onclick: function () { setStep(i); },
        onkeydown: function (e) {
          if (e.key === "ArrowRight") { e.preventDefault(); setStep(i + 1); }
          else if (e.key === "ArrowLeft") { e.preventDefault(); setStep(i - 1); }
        }
      }, h("span", null, name)));
    });
  }

  function renderNav() {
    // No wizard any more: filters live on the Picks tab, so Back/Next aren't needed.
    $("back-btn").hidden = true;
    $("next-btn").hidden = true;
  }

  function renderStep() {
    var body = clear($("step-body"));
    var fns = [stepBrowse, positionsPage, livePage, trackPage, friendsPage];
    body.appendChild(fns[state.step]());
  }

  function chip(label, pressed, onclick, extra) {
    return h("button", Object.assign({ type: "button", class: "chip", "aria-pressed": String(!!pressed), onclick: onclick }, extra || {}), label);
  }

  function section(title, sub) {
    var kids = Array.prototype.slice.call(arguments, 2);
    return h("div", { class: "section" }, h("h3", { class: "section-title" }, title),
      sub ? h("p", { class: "section-sub" }, sub) : null, kids);
  }

  // ------------------------------------------------------------------ step 4: results (live test)
  // Every slate's singles are logged before tip with our chance and DK's (de-vigged) chance.
  // After the games, Refresh scores grades them and we see who was closer: lower Brier wins.
  var results = { view: "auto", period: "day", date: null, data: null, key: null, loading: false, error: null, refreshing: false, msg: null };

  function loadResults(force) {
    var key = results.period + "|" + (results.date || "");
    if (!force && (results.key === key || results.loading)) return;
    results.loading = true; results.error = null; results.key = key;
    var q = "/api/results?period=" + results.period + (results.period === "day" && results.date ? "&date=" + results.date : "");
    api(q).then(function (d) {
      results.data = d;
      if (results.period === "day" && !results.date) results.date = d.start;
      results.key = results.period + "|" + (results.date || "");
    }, function (e) { results.error = e.message; })
      .then(function () { results.loading = false; if (state.step === ST.track) renderStep(); });
  }

  function refreshScores() {
    results.refreshing = true; results.msg = null; renderStep();
    api("/api/results/refresh", { method: "POST" }).then(function (r) { results.msg = r.message; },
      function (e) { results.msg = "Couldn't pull scores: " + e.message; })
      .then(function () { results.refreshing = false; loadBoard(true); });
  }

  function brierCell(v) { return v == null ? "—" : v.toFixed(3); }
  function winnerTag(diff) {
    if (diff == null) return h("span", { class: "muted" }, "—");
    return h("span", { class: "rs-win " + (diff > 0 ? "us" : "book") }, diff > 0 ? "Model" : "Market");
  }

  // ------------------------------------------------------------------ Friends: positions shared through a private gist (app/friends.py)
  var fr = { data: null, loading: false, error: null, busy: {}, msg: null, syncing: false, at: 0, share: null };
  function loadFriends(force) {
    if (fr.loading) return;
    if (!force && fr.data && Date.now() - fr.at < 30000) return;
    fr.loading = true; fr.error = null;
    api("/api/friends" + (force ? "?force=true" : "")).then(function (d) { fr.data = d; fr.at = Date.now(); },
      function (e) { fr.error = e.message; })
      .then(function () { fr.loading = false; if (state.step === ST.friends) renderStep(); });
  }
  function syncFriends() {
    fr.syncing = true; fr.msg = null; renderStep();
    api("/api/friends/sync", { method: "POST", headers: { "X-Signals-Trade": "1" } })
      .then(function (d) { fr.data = d; fr.at = Date.now(); fr.msg = d.push && !d.push.ok ? { kind: "bad", text: d.push.message } : null; },
        function (e) { fr.msg = { kind: "bad", text: e.message }; })
      .then(function () { fr.syncing = false; if (state.step === ST.friends) renderStep(); });
  }
  function copyFriendEntry(e, k) {
    fr.busy[k] = true; fr.msg = null; renderStep();
    api("/api/friends/copy", { method: "POST", headers: { "X-Signals-Trade": "1" }, body: { entry: e } })
      .then(function (r) { fr.msg = { kind: r.ok ? "good" : "bad", text: r.message }; if (r.ok) boardChanged(); },
        function (err) { fr.msg = { kind: "bad", text: err.message }; })
      .then(function () { delete fr.busy[k]; if (state.step === ST.friends) renderStep(); });
  }
  // a position leg (his or yours) in the shape the parlay builder uses, at the price and chance locked in
  function friendSlipLeg(l) {
    var est = !!l.estimated;
    return { player_id: l.player_id, player_name: l.player_name, market: l.market, line: l.line, side: l.side || "over",
      over_odds: est ? null : l.over_odds, game_id: l.game_id, team_abbr: l.team_abbr, opp_abbr: l.opp_abbr,
      mismatch: l.mismatch, is_alt: l.is_alt, edge_tier: l.edge_tier,
      edge: { our_chance: l.our_chance, book_chance: est ? null : l.book_fair, est_book_chance: est ? l.book_fair : null,
              est_odds: est ? l.over_odds : null, tier: l.edge_tier } };
  }
  function friendLegResult(l) {
    if (l.result === "hit") return h("span", { class: "bd-res hit" }, "✓ " + fmtNum(l.actual));
    if (l.result === "miss") return h("span", { class: "bd-res miss" }, "✗ " + fmtNum(l.actual));
    if (l.result === "void") return h("span", { class: "bd-res void" }, "Void");
    return h("span", { class: "bd-res wait" }, W.beforeTip);
  }
  function friendEntry(who, e) {
    var k = who + "|" + e.sport + "|" + e.id, today = e.slate_date === todayISO();
    var res = e.result === "cashout" ? h("span", { class: "bd-res hit" }, "$ Cashed out") : e.result === "hit" ? h("span", { class: "bd-res hit" }, "✓ Hit") : e.result === "miss" ? h("span", { class: "bd-res miss" }, "✗ Miss")
      : e.result === "void" ? h("span", { class: "bd-res void" }, "Void") : h("span", { class: "bd-res wait" }, "Open");
    return h("div", { class: "bd-entry fr-entry" },
      h("div", { class: "bd-head" },
        h("div", { class: "bd-title" }, h("b", null, e.name), " ", h("span", { class: "muted small" }, e.kind === "parlay" ? e.legs.length + " legs" : "single")),
        res),
      h("div", { class: "bd-nums" },
        h("span", null, (e.estimated ? "est. " : "") + fmtOdds(e.american_odds)),
        h("span", { title: "His model chance when he added it" }, "model " + fmtPct(e.our_chance)),
        h("span", { class: "muted", title: "The market's no-vig chance when he added it" }, "market " + fmtPct(e.book_fair))),
      h("div", { class: "bd-legs" }, e.legs.map(function (l) {
        return h("div", { class: "bd-leg" },
          h("button", { type: "button", class: "bd-open fr-open", title: "Open the analysis", onclick: function () { openPosition(e, l); } },
            l.player_name + " ", h("b", null, (isUnder(l) ? "U " : "O ") + l.line + " " + marketShort(l.market)),
            h("span", { class: "muted small" }, " " + (l.team_abbr || "") + " v " + (l.opp_abbr || "") + " · " + fmtOdds(l.over_odds) + (l.edge_tier && l.edge_tier !== "None" ? " · " + l.edge_tier : ""))),
          h("span", { class: "fr-leg-r" }, friendLegResult(l),
            today && !l.result ? h("button", { type: "button", class: "link-btn", title: "Add this leg to a parlay you're building",
              onclick: function () { addToSlip(friendSlipLeg(l)); } }, "+ Parlay") : null));
      })),
      today && !e.result ? h("div", { class: "st-row fr-actions" },
        h("button", { type: "button", class: "btn btn-sm btn-primary", disabled: !!fr.busy[k],
          title: "Add it to your positions at the price and chance he locked in. Refused once a game has started.",
          onclick: function () { copyFriendEntry(e, k); } }, fr.busy[k] ? "Adding…" : "Add to my positions"),
        e.legs.length > 1 ? h("button", { type: "button", class: "btn btn-sm",
          onclick: function () { addLegsToSlip(e.legs.map(friendSlipLeg)); } }, "Copy into a parlay") : null) : null);
  }
  function todayISO() { return (state.dates && state.dates[0] && state.dates[0].date) || new Date().toISOString().slice(0, 10); }
  function friendsPage() {
    var wrap = h("div", { class: "page results friends" });
    loadFriends(false);
    var d = fr.data;
    wrap.appendChild(pageHead("Friends", d && d.configured ? "Shared with your code · you share as " + d.me : "See each other's positions",
      d && d.configured ? h("button", { type: "button", class: "btn btn-sm bd-push", disabled: fr.syncing, onclick: syncFriends }, fr.syncing ? "Syncing…" : "Sync now") : null));
    if (fr.msg) wrap.appendChild(h("div", { class: "kx-msg " + fr.msg.kind }, fr.msg.text));
    if (fr.error && !d) { wrap.appendChild(h("div", { class: "empty error" }, h("strong", null, "Friends isn't available here"), fr.error)); return wrap; }
    if (!d) { wrap.appendChild(h("div", { class: "drawer-loading" }, h("span", { class: "spinner" }), "Loading…")); return wrap; }
    if (!d.configured || !fr.share) {
      if (!fr.share) api("/api/settings").then(function (sd) { fr.share = sd.share; stg.data = sd; if (state.step === ST.friends) renderStep(); }, function () {});
      if (!d.configured) {
        wrap.appendChild(h("section", { class: "section share-setup" }, h("h3", { class: "section-title" }, "See each other's positions"),
          h("p", { class: "section-sub" }, "You both add positions as usual. His show up here, and you can add any of them to yours."),
          fr.share ? shareBox(fr.share, function () { fr.share = stg.data ? stg.data.share : fr.share; if (state.step === ST.friends) renderStep(); if (fr.share && fr.share.configured) loadFriends(true); }) : null));
        return wrap;
      }
    }
    if (d.error) wrap.appendChild(h("div", { class: "kx-msg bad" }, d.error));
    if (!d.friends.length) {
      wrap.appendChild(h("div", { class: "empty" }, h("strong", null, "Waiting for your friend"),
        "Send him your share code. His positions show up here once he joins and his app is open."));
      if (fr.share) wrap.appendChild(shareBox(fr.share, function () { fr.share = stg.data ? stg.data.share : fr.share; if (state.step === ST.friends) renderStep(); }));
      return wrap;
    }
    d.friends.forEach(function (f) {
      var es = f.entries.filter(function (e) { return e.sport === SPORT; });
      var days = {};
      es.forEach(function (e) { (days[e.slate_date] = days[e.slate_date] || []).push(e); });
      var keys = Object.keys(days).sort().reverse();
      var sec = h("section", { class: "section fr-friend" },
        h("h3", { class: "section-title" }, f.name + "'s positions"),
        h("p", { class: "section-sub" }, f.updated ? "Updated " + new Date(f.updated).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" }) : ""));
      if (!keys.length) sec.appendChild(h("div", { class: "empty" }, "No " + SPORT.toUpperCase() + " positions from " + f.name + " in the last few days."));
      keys.forEach(function (day) {
        sec.appendChild(h("h4", { class: "fr-day" }, day === todayISO() ? "Today" : new Date(day + "T12:00:00").toLocaleDateString([], { weekday: "long", month: "short", day: "numeric" })));
        sec.appendChild(h("div", { class: "bd-list" }, days[day].map(function (e) { return friendEntry(f.name, e); })));
      });
      wrap.appendChild(sec);
    });
    return wrap;
  }
  // One box for setting up sharing, used on the Friends tab and in Settings: your name, then make a code or paste his.
  var shf = { name: null, code: "", busy: false, msg: null, copied: false };
  function shareBox(sh, after) {
    var name = shf.name != null ? shf.name : (sh.named ? sh.name : "");
    function go(join) {
      if (!name.trim()) { shf.msg = { kind: "bad", text: "Add your name first (it's what your friend sees)." }; after(); return; }
      if (join && !shf.code.trim()) { shf.msg = { kind: "bad", text: "Paste the code your friend sent." }; after(); return; }
      shf.busy = true; shf.msg = null; after();
      api("/api/friends/setup", { method: "POST", headers: { "X-Signals-Trade": "1" }, body: { name: name.trim(), code: join ? shf.code : null } })
        .then(function (r) { stg.data = r.settings; shf.msg = { kind: "good", text: r.message }; shf.code = ""; fr.data = null; fr.at = 0; },
          function (e) { shf.msg = { kind: "bad", text: e.message }; })
        .then(function () { shf.busy = false; after(); });
    }
    var box = h("div", { class: "share-box" });
    if (shf.msg) box.appendChild(h("div", { class: "kx-msg " + shf.msg.kind }, shf.msg.text));
    if (sh.configured) {
      box.appendChild(h("div", { class: "st-status ok" }, h("span", { class: "st-dot" }), h("span", null, "Sharing as " + sh.name + (sh.error ? " · " + sh.error : ""))));
      box.appendChild(h("div", { class: "share-code" },
        h("code", null, sh.code),
        h("button", { type: "button", class: "btn btn-sm", onclick: function () {
          (navigator.clipboard ? navigator.clipboard.writeText(sh.code) : Promise.reject()).then(function () { shf.copied = true; after(); setTimeout(function () { shf.copied = false; after(); }, 1500); },
            function () { window.prompt("Copy your share code:", sh.code); });
        } }, shf.copied ? "Copied" : "Copy code")));
      box.appendChild(h("p", { class: "small muted" }, "Text this code to your friend. He pastes it on his Friends tab. Anyone with the code can see your recent positions, so only send it to him."));
      box.appendChild(h("button", { type: "button", class: "link-btn danger", disabled: shf.busy, onclick: function () {
        if (!window.confirm("Stop sharing on this computer? Your friend stops seeing your positions (within a few hours) and you stop seeing his.")) return;
        api("/api/friends/stop", { method: "POST", headers: { "X-Signals-Trade": "1" } }).then(function (r) { stg.data = r.settings; fr.data = null; fr.at = 0; after(); }, function () {});
      } }, "Stop sharing"));
      return box;
    }
    box.appendChild(h("label", { class: "st-field" }, h("span", null, "Your name (what your friend sees)"),
      h("input", { type: "text", maxlength: "30", value: name, placeholder: "e.g. Cole", oninput: function (ev) { shf.name = ev.target.value; name = ev.target.value; } })));
    box.appendChild(h("div", { class: "share-two" },
      h("div", { class: "share-opt" },
        h("b", null, "Starting it?"),
        h("p", { class: "small muted" }, "Make a code, then text it to your friend."),
        h("button", { type: "button", class: "btn btn-primary", disabled: shf.busy, onclick: function () { go(false); } }, shf.busy ? "…" : "Create share code")),
      h("div", { class: "share-opt" },
        h("b", null, "Got a code?"),
        h("input", { type: "text", autocomplete: "off", spellcheck: "false", value: shf.code, placeholder: "sgnl-…", oninput: function (ev) { shf.code = ev.target.value; } }),
        h("button", { type: "button", class: "btn", disabled: shf.busy, onclick: function () { go(true); } }, "Join"))));
    box.appendChild(h("p", { class: "small muted" }, "No accounts or keys. Your last few days of positions go to a free relay (ntfy.sh) under the code, and his come back the same way."));
    return box;
  }
  function shareSettings(d) {
    return h("section", { class: "st-sec" }, h("h3", null, "Share with friends"), shareBox(d.share || {}, renderSettings));
  }

  // Positions: place orders, watch them fill and settle. The scoring lives on Track record.
  function positionsPage() {
    var wrap = h("div", { class: "page results" });
    wrap.appendChild(pageHead("Positions", "Place orders on Kalshi · watch them live · graded at the final"));
    var bp = betPlanner();
    if (bp) wrap.appendChild(bp);
    wrap.appendChild(boardResults());
    return wrap;
  }

  // ------------------------------------------------------------------ bet planner
  // Take today's open single positions (your ranking first), a budget, and compare ways to bet them:
  // singles, a singles/2-leg mix, round robins, one big parlay. Every outcome of every leg is enumerated
  // (legs treated as independent), once with the model's chances and once with half the edge
  // (halfway between the model and the market).
  var plan = { budget: 60, pick: null, open: null, mixPct: 25, adding: false };
  function planPool() {
    var src = (board.today && board.today.length ? board.today : (board.data && board.data.entries) || []);
    var rank = posRank(), rp = {};
    rank.forEach(function (id, i) { rp[id] = i; });
    return src.filter(function (e) {
      var l = e.legs && e.legs[0];
      return e.kind !== "parlay" && l && e.result == null && e.american_odds != null && e.our_chance != null && e.book_fair != null;
    }).sort(function (a, b) {
      var ra = rp[a.id], rb = rp[b.id];
      if (ra != null || rb != null) return ra == null ? 1 : rb == null ? -1 : ra - rb;
      return (b.our_chance - b.book_fair) - (a.our_chance - a.book_fair);
    });
  }
  function combos(n, k) {
    var out = [], cur = [];
    (function go(start) {
      if (cur.length === k) { out.push(cur.slice()); return; }
      for (var i = start; i < n; i++) { cur.push(i); go(i + 1); cur.pop(); }
    })(0);
    return out;
  }
  function planStructures(n, budget, mixPct) {
    var S = [], all = []; for (var i = 0; i < n; i++) all.push(i);
    function tix(groups, stake) { return groups.map(function (g) { return { legs: g, stake: stake }; }); }
    S.push({ key: "singles", name: n + " singles", sub: "$" + (budget / n).toFixed(2) + " each", tickets: tix(all.map(function (i) { return [i]; }), budget / n) });
    if (n >= 2) {
      var two = combos(n, 2), mixP = budget * mixPct / 100, mixS = budget - mixP;
      S.push({ key: "mix", name: "Mix", sub: "$" + mixS.toFixed(0) + " singles + $" + mixP.toFixed(0) + " across all " + two.length + " 2-leg parlays",
        tickets: tix(all.map(function (i) { return [i]; }), mixS / n).concat(tix(two, mixP / two.length)) });
      S.push({ key: "rr2", name: "Round robin 2s", sub: two.length + " parlays, $" + (budget / two.length).toFixed(2) + " each", tickets: tix(two, budget / two.length) });
    }
    if (n >= 4) {
      var three = combos(n, 3);
      S.push({ key: "rr3", name: "Round robin 3s", sub: three.length + " parlays, $" + (budget / three.length).toFixed(2) + " each", tickets: tix(three, budget / three.length) });
    }
    if (n >= 2) S.push({ key: "all", name: "One " + n + "-leg parlay", sub: "$" + budget.toFixed(0) + " on everything", tickets: tix([all], budget) });
    return S;
  }
  // Profit chance, chance of losing everything, average and max profit, over all 2^n outcomes.
  function planStats(tickets, odds, probs, budget) {
    var n = odds.length, win = 0, zero = 0, ev = 0, max = 0;
    var tm = tickets.map(function (t) { var m = 0, pay = t.stake; t.legs.forEach(function (i) { m |= 1 << i; pay *= odds[i]; }); return { m: m, pay: pay }; });
    for (var mask = 0; mask < (1 << n); mask++) {
      var pr = 1;
      for (var i = 0; i < n; i++) pr *= (mask >> i) & 1 ? probs[i] : 1 - probs[i];
      var pay = 0;
      for (var k = 0; k < tm.length; k++) if ((tm[k].m & mask) === tm[k].m) pay += tm[k].pay;
      if (pay > budget + 1e-9) win += pr;
      if (pay < 1e-9) zero += pr;
      ev += pr * pay;
      if (mask === (1 << n) - 1) max = pay;
    }
    return { win: win, zero: zero, avg: ev - budget, max: max - budget };
  }
  function planShut() { try { return localStorage.getItem("plan-shut") === "1"; } catch (e) { return false; } }
  function betPlanner() {
    var pool = planPool();
    if (pool.length < 2) return null;
    if (!plan.pick) plan.pick = pool.slice(0, Math.min(6, pool.length)).map(function (e) { return e.id; });
    var chosen = pool.filter(function (e) { return plan.pick.indexOf(e.id) >= 0; }).slice(0, 12);
    var budget = Math.max(1, Number(plan.budget) || 60);
    var shut = planShut();
    var toggle = h("button", { type: "button", class: "pl-toggle", "aria-expanded": String(!shut), "aria-controls": "pl-body",
      title: shut ? "Show the bet planner" : "Hide the bet planner",
      onclick: function () { try { localStorage.setItem("plan-shut", shut ? "0" : "1"); } catch (e) { /* private mode */ } renderStep(); } },
      h("span", { class: "pl-chev", "aria-hidden": "true" }, shut ? "▸" : "▾"), h("h3", { class: "section-title" }, "Bet planner"),
      shut ? h("span", { class: "muted small" }, " " + chosen.length + " picked · $" + budget) : null);
    if (shut) return h("section", { class: "planner shut", "aria-label": "Bet planner" }, h("div", { class: "pl-head" }, toggle));
    var box = h("section", { class: "planner", id: "pl-body", "aria-label": "Bet planner" },
      h("div", { class: "pl-head" },
        h("div", null, toggle,
          h("p", { class: "muted small" }, "Pick today's positions and a budget; see how each way of betting them plays out. Your ranked positions come first.")),
        h("label", { class: "pl-budget" }, h("span", null, "Budget $"),
          h("input", { type: "number", min: "1", step: "1", value: String(budget), "aria-label": "Budget in dollars",
            onchange: function (ev) { plan.budget = Math.max(1, Number(ev.target.value) || 60); renderStep(); } }))));
    box.appendChild(h("div", { class: "pl-picks" }, pool.slice(0, 16).map(function (e) {
      var on = plan.pick.indexOf(e.id) >= 0, l = e.legs[0];
      return h("button", { type: "button", class: "pl-pick" + (on ? " on" : ""), "aria-pressed": String(on),
        title: "Model " + fmtPct(e.our_chance) + ", market " + fmtPct(e.book_fair),
        onclick: function () {
          plan.pick = on ? plan.pick.filter(function (x) { return x !== e.id; }) : plan.pick.concat([e.id]);
          plan.open = null; renderStep();
        } }, h("b", null, lastName(l.player_name)), " " + bet(l, "o", marketShort), h("span", { class: "muted" }, " " + fmtOdds(e.american_odds)));
    })));
    if (chosen.length < 2) { box.appendChild(h("p", { class: "muted small" }, "Pick at least 2 positions.")); return box; }
    if (pool.filter(function (e) { return plan.pick.indexOf(e.id) >= 0; }).length > 12) box.appendChild(h("p", { class: "muted small" }, "Using the first 12 picked."));
    var odds = chosen.map(function (e) { return dec(e.american_odds); });
    var pModel = chosen.map(function (e) { return e.our_chance; });
    var pHalf = chosen.map(function (e) { return (e.our_chance + e.book_fair) / 2; });
    var S = planStructures(chosen.length, budget, plan.mixPct);
    function pc(x) { return x < .001 && x > 0 ? "<0.1%" : (x * 100 < 10 && x > 0 ? (x * 100).toFixed(1) : Math.round(x * 100)) + "%"; }
    function usd(x) { return (x >= 0 ? "+$" : "−$") + Math.abs(x).toFixed(Math.abs(x) >= 100 ? 0 : 2); }
    var rows = S.map(function (st) {
      var a = planStats(st.tickets, odds, pModel, budget), b = planStats(st.tickets, odds, pHalf, budget), open = plan.open === st.key;
      return [h("tr", { class: "pl-row" + (open ? " open" : ""), tabindex: "0", title: "Show the tickets",
          onclick: function () { plan.open = open ? null : st.key; renderStep(); },
          onkeydown: function (ev) { if (ev.key === "Enter") { plan.open = open ? null : st.key; renderStep(); } } },
          h("td", null, h("b", null, st.name), h("div", { class: "muted small" }, st.sub)),
          h("td", { class: "num" }, pc(a.win)), h("td", { class: "num" }, pc(b.win)),
          h("td", { class: "num" + (b.zero > .5 ? " neg" : "") }, pc(b.zero)),
          h("td", { class: "num " + (b.avg >= 0 ? "pos" : "neg") }, usd(b.avg)),
          h("td", { class: "num" }, "$" + Math.round(a.max).toLocaleString())),
        open ? h("tr", { class: "pl-detail" }, h("td", { colspan: "6" }, planTickets(st, chosen, odds))) : null];
    });
    box.appendChild(h("div", { class: "pl-table-wrap" }, h("table", { class: "data pl-table" },
      h("thead", null, h("tr", null, ["Structure", "Profit chance: model right", "Profit chance: half the edge", "Lose all $" + budget.toFixed(0) + " (half edge)",
        "Avg profit (half edge)", "Max profit"].map(function (t) { return h("th", null, t); }))),
      h("tbody", null, rows))));
    var mix = S.filter(function (x) { return x.key === "mix"; })[0];
    box.appendChild(h("p", { class: "muted small pl-foot" },
      "Half the edge = halfway between our chance and the market's, a safer guess at the real odds. Legs are treated as independent; ",
      "two picks from the same game can move together. Click a row to see its tickets.",
      mix ? h("span", null, " Mix parlay share: ", h("select", { class: "sort-select pl-mix", onchange: function (ev) { plan.mixPct = Number(ev.target.value); renderStep(); } },
        [15, 25, 35, 50].map(function (v) { return h("option", { value: String(v), selected: v === plan.mixPct }, v + "%"); }))) : null));
    return box;
  }
  function planTickets(st, chosen, odds) {
    var parlays = st.tickets.filter(function (t) { return t.legs.length > 1; });
    var have = {};
    (board.today || []).forEach(function (e) { if (e.kind === "parlay") have[e.legs.map(function (l) { return l.player_id + l.market + l.line; }).sort().join("|")] = 1; });
    var missing = parlays.filter(function (t) { return !have[t.legs.map(function (i) { var l = chosen[i].legs[0]; return l.player_id + l.market + l.line; }).sort().join("|")]; });
    return h("div", { class: "pl-tix" },
      h("div", { class: "pl-tix-list" }, st.tickets.map(function (t) {
        var m = 1; t.legs.forEach(function (i) { m *= odds[i]; });
        return h("div", { class: "pl-tix-row" },
          h("span", { class: "pl-tix-legs" }, t.legs.map(function (i) { var l = chosen[i].legs[0]; return lastName(l.player_name) + " " + bet(l, "o", marketShort); }).join("  +  ")),
          h("span", { class: "muted" }, "$" + t.stake.toFixed(2) + " to win $" + (t.stake * m).toFixed(2)));
      })),
      parlays.length ? h("div", { class: "pl-actions" },
        missing.length ? h("button", { type: "button", class: "btn btn-primary btn-sm", disabled: plan.adding,
          onclick: function () { addPlanParlays(missing, chosen); } },
          plan.adding ? "Adding…" : "Add " + missing.length + " parlay" + (missing.length > 1 ? "s" : "") + " to Positions")
          : h("span", { class: "muted small" }, "These parlays are already in your positions."),
        h("span", { class: "muted small" }, " Positions track each pick at $1; your stakes stay yours to place.")) : null);
  }
  function addPlanParlays(tickets, chosen) {
    plan.adding = true; renderStep();
    var i = 0, ok = 0, fail = null;
    (function next() {
      if (i >= tickets.length) {
        plan.adding = false;
        showNotice(fail ? "Added " + ok + " of " + tickets.length + " parlays. " + fail : "Added " + ok + " parlay" + (ok > 1 ? "s" : "") + " to Positions.", !!fail);
        boardChanged(); renderStep();
        return;
      }
      var legs = tickets[i++].legs.map(function (k) { var l = chosen[k].legs[0];
        return { player_id: l.player_id, player_name: l.player_name, game_id: l.game_id, team_abbr: l.team_abbr, opp_abbr: l.opp_abbr,
          market: l.market, line: l.line, over_odds: l.estimated ? null : l.over_odds, est_odds: l.estimated ? l.over_odds : null,
          is_alt: !!l.is_alt, our_chance: l.our_chance, edge_tier: l.edge_tier, mismatch: l.mismatch, side: l.side || "over" }; });
      api("/api/board", { method: "POST", body: { kind: "parlay", date: chosen[0].slate_date || slateParam() || null, legs: legs } })
        .then(function (r) { if (r.ok) ok++; else fail = r.message; }, function (e) { fail = e.message; }).then(next);
    })();
  }

  // ------------------------------------------------------------------ Kalshi P&L (this computer only)
  var pnl = { data: null, err: null, busy: false, at: 0, period: "week" };
  function loadPnl(force) {
    if (pnl.busy || (!force && Date.now() - pnl.at < 30000)) return;
    pnl.busy = true;
    api("/api/kalshi/pnl").then(function (r) { pnl.data = r; pnl.err = null; }, function (e) { pnl.err = e.message; })
      .then(function () { pnl.busy = false; pnl.at = Date.now(); if (state.step === ST.track) safeRender(); });
  }
  function pnlMoney(v) { return (v > 0 ? "+$" : v < 0 ? "−$" : "$") + Math.abs(v).toFixed(2); }
  function pnlPanel() {
    loadPnl(false);
    var d = pnl.data;
    if (!d) return pnl.err ? h("div", { class: "pnl pnl-err muted small" }, "Kalshi P&L: " + pnl.err) : null;
    if (!d.connected) return null;
    var P = [["today", "Today"], ["week", "7 days"], ["month", "30 days"], ["all", "All time"]];
    var w = d[pnl.period] || d.all, up = w.pnl > 0, dn = w.pnl < 0;
    var code = String(d.env || "").toUpperCase() + "·" + (d.all.wins + d.all.losses) + "·" + Math.round(d.all.pnl * 100);
    return h("section", { class: "pnl", "aria-label": "Kalshi profit and loss" },
      h("div", { class: "pnl-head" },
        h("span", { class: "pnl-kicker" }, h("i", { class: "pnl-mark", "aria-hidden": "true" }), "Kalshi P&L"),
        h("div", { class: "pnl-seg", role: "group", "aria-label": "Period" }, P.map(function (p) {
          return h("button", { type: "button", "aria-pressed": String(pnl.period === p[0]), onclick: function () { pnl.period = p[0]; renderStep(); } }, p[1]);
        }))),
      pnlPortfolio(w, pnl.period),
      h("div", { class: "pnl-main pnl-wager" },
        h("div", { class: "pnl-num" }, h("span", null, "Wagered"), h("b", null, "$" + (w.cost + w.fees).toFixed(2))),
        h("div", { class: "pnl-num pay" }, h("span", null, "Paid back"), h("b", null, "$" + w.payout.toFixed(2))),
        h("div", { class: "pnl-num big " + (up ? "up" : dn ? "dn" : "") }, h("span", null, "Settled profit"), h("b", null, pnlMoney(w.pnl)),
          w.roi != null ? h("em", null, (w.roi > 0 ? "+" : "") + (w.roi * 100).toFixed(1) + "% on wagered") : null)),
      h("div", { class: "pnl-status" }, (w.wins + w.losses) ? w.wins + "W  " + w.losses + "L  SETTLED" : "NOTHING SETTLED"),
      h("div", { class: "pnl-strip", "aria-hidden": "true" }, h("div", { class: "pnl-strip-run" },
        [0, 1, 2, 3, 4, 5].map(function () { return h("span", null, h("b", null, "SGNL"), " " + code); }))),
      pnlCurve(d, pnl.period),
      h("div", { class: "pnl-facts" },
        h("span", null, "Cash ", h("b", null, "$" + d.cash.toFixed(2))),
        h("span", null, "Open ", h("b", null, d.open_count + " · $" + d.open_cost.toFixed(2) + " in")),
        h("span", null, "Fees ", h("b", null, "$" + w.fees.toFixed(2))),
        d.best && d.best.pnl > 0 ? h("span", null, "Best ", h("b", { class: "up" }, pnlMoney(d.best.pnl)), " on $" + (d.best.cost + d.best.fees).toFixed(2)) : null),
      d.recent && d.recent.length ? h("details", { class: "pnl-recent" }, h("summary", null, "Recent settlements"),
        d.recent.map(function (x) {
          return h("div", { class: "pnl-row" }, h("span", { class: "pnl-ok " + (x.pnl > 0 ? "up" : "dn"), "aria-hidden": "true" }, x.pnl > 0 ? "✓" : "✕"),
            h("span", { class: "pnl-what" }, x.combo ? "Parlay" : "Single", h("small", null, " " + x.date)),
            h("span", { class: "muted" }, "$" + (x.cost + x.fees).toFixed(2) + " → $" + x.payout.toFixed(2)),
            h("b", { class: x.pnl > 0 ? "up" : "dn" }, pnlMoney(x.pnl)));
        })) : null);
  }

  // Headline: what the account was worth at the start of the period vs now (cash + open positions), and the % change
  function pnlPortfolio(w, period) {
    if (w.value_now == null) return null;
    var g = w.growth, c = w.value_change || 0, cls = c > 0 ? "up" : c < 0 ? "dn" : "";
    var then = { today: "This morning", week: "7 days ago", month: "30 days ago", all: "Put in" }[period] || "Then";
    return h("div", { class: "pnl-port" },
      h("div", { class: "pnl-num" }, h("span", null, then), h("b", null, "$" + w.value_start.toFixed(2))),
      h("div", { class: "pnl-arrow", "aria-hidden": "true" }, "→"),
      h("div", { class: "pnl-num" }, h("span", null, "Portfolio now"), h("b", null, "$" + w.value_now.toFixed(2))),
      h("div", { class: "pnl-num big " + cls }, h("span", null, "Portfolio"),
        h("b", null, g != null ? (g > 0 ? "+" : g < 0 ? "−" : "") + Math.abs(g * 100).toFixed(1) + "%" : "—"),
        h("em", null, pnlMoney(c))));
  }

  // Portfolio line: settled profit running total, one step at every settlement, for the chosen window
  function pnlCurve(d, period) {
    var all = d.curve || [];
    if (!all.length) return h("div", { class: "pnl-curve empty-curve muted small" }, "Your portfolio line starts with your first settlement.");
    var days = { today: 1, week: 7, month: 30 }[period];
    var cut = days ? (function () { var t = new Date(); t.setHours(0, 0, 0, 0); t.setDate(t.getDate() - (days - 1)); return t.getTime(); })() : -Infinity;
    var before = 0, pts = [];
    all.forEach(function (x) { if (new Date(x.time).getTime() < cut) before = x.cum; else pts.push(x); });
    if (!pts.length) return h("div", { class: "pnl-curve empty-curve muted small" }, "Nothing settled in this window.");
    var W = 800, H = 210, padL = 46, padR = 14, padT = 14, padB = 26;
    var vals = [0].concat(pts.map(function (x) { return x.cum - before; }));
    var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
    if (hi - lo < 1) { hi += .5; lo -= .5; }
    var span = hi - lo; hi += span * .08; lo -= span * .08;
    var n = pts.length;
    function X(i) { return padL + (n === 0 ? 0 : i / n * (W - padL - padR)); }
    function Y(v) { return padT + (hi - v) / (hi - lo) * (H - padT - padB); }
    var path = "M" + X(0) + "," + Y(0), v0 = 0;
    pts.forEach(function (x, i) { var v = x.cum - before; path += " H" + X(i + 1) + " V" + Y(v); v0 = v; });
    var last = v0, up = last >= 0;
    var zero = Y(0);
    var area = path + " V" + zero + " H" + X(0) + " Z";
    var g = s("svg", { class: "pc-svg", viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": "Settled profit over time: " + pnlMoney(last) });
    var id = "pcg" + Math.random().toString(36).slice(2, 7);
    g.appendChild(s("defs", null,
      s("clipPath", { id: id + "a" }, s("rect", { x: 0, y: 0, width: W, height: zero })),
      s("clipPath", { id: id + "b" }, s("rect", { x: 0, y: zero, width: W, height: H - zero }))));
    // grid: zero line and the high/low labels
    [hi - span * .08, 0, lo + span * .08].forEach(function (v, k) {
      if (k !== 1 && Math.abs(v) < span * .12) return;
      g.appendChild(s("line", { x1: padL, x2: W - padR, y1: Y(v), y2: Y(v), class: k === 1 ? "pc-zero" : "pc-grid" }));
      g.appendChild(s("text", { x: padL - 6, y: Y(v) + 4, "text-anchor": "end", class: "pc-lab" }, pnlMoney(Math.round(v))));
    });
    g.appendChild(s("path", { d: area, class: "pc-area up", "clip-path": "url(#" + id + "a)" }));
    g.appendChild(s("path", { d: area, class: "pc-area dn", "clip-path": "url(#" + id + "b)" }));
    g.appendChild(s("path", { d: path, class: "pc-line up", "clip-path": "url(#" + id + "a)" }));
    g.appendChild(s("path", { d: path, class: "pc-line dn", "clip-path": "url(#" + id + "b)" }));
    // a tick at every settlement: hover for what it was
    pts.forEach(function (x, i) {
      var v = x.cum - before, t = new Date(x.time);
      var c = s("circle", { cx: X(i + 1), cy: Y(v), r: n > 120 ? 1.6 : n > 50 ? 2.4 : 3.4, class: "pc-dot " + (x.pnl > 0 ? "up" : "dn") });
      c.appendChild(s("title", null, (x.combo ? "Parlay" : "Single") + " · " + t.toLocaleDateString(undefined, { month: "short", day: "numeric" }) + " " +
        t.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }) + "\n$" + x.cost.toFixed(2) + " → $" + x.payout.toFixed(2) + "  " + pnlMoney(x.pnl) +
        "\nRunning: " + pnlMoney(v)));
      g.appendChild(c);
    });
    // date labels: first and last settlement
    var f = new Date(pts[0].time), l = new Date(pts[n - 1].time);
    function dl(t) { return t.toLocaleDateString(undefined, { month: "short", day: "numeric" }); }
    g.appendChild(s("text", { x: X(0), y: H - 6, class: "pc-lab" }, dl(f)));
    if (n > 1) g.appendChild(s("text", { x: W - padR, y: H - 6, "text-anchor": "end", class: "pc-lab" }, dl(l)));
    g.appendChild(s("circle", { cx: X(n), cy: Y(last), r: 5, class: "pc-now " + (up ? "up" : "dn") }));
    return h("div", { class: "pnl-curve" },
      h("div", { class: "pc-cap" }, h("span", null, "Portfolio · settled profit"), h("b", { class: up ? "up" : "dn" }, pnlMoney(last)),
        h("span", { class: "muted" }, " over " + n + " settlement" + (n > 1 ? "s" : ""))),
      g);
  }

  // ------------------------------------------------------------------ tonight: model vs market
  // Every unique pick you hold tonight (same player/stat/line on several tickets counts once).
  // Live: where they're tracking vs what the model and the market expected.
  // Finished games: who was closer (Brier) and what the edge was worth at DK's prices.
  function edgeStats() {
    var seen = {}, picks = [];
    (board.today || []).forEach(function (e) {
      e.legs.forEach(function (l) {
        var k = l.player_id + "|" + l.market + "|" + l.line + "|" + (isUnder(l) ? "u" : "o");   // Over and Under of one prop are two picks
        if (seen[k]) { seen[k].copies++; return; }
        if (l.our_chance == null || l.book_fair == null) return;
        var r = liveLeg(e, l) || {};
        if (l.result === "void" || r.state === "out" || r.state === "dnp") return;
        var hit = l.result === "hit" || r.state === "cleared" ? 1 : l.result === "miss" || r.state === "dead" ? 0 : null;
        var fin = l.result === "hit" || l.result === "miss" || r.status === "final" || r.state === "dead";
        var p = { l: l, r: r, hit: hit, fin: fin && hit != null, copies: 1,
          pace: hit === 1 || (hit == null && (isUnder(l)
            ? r.status === "live" && (r.proj != null ? r.proj < l.line : r.value != null && r.value < l.line)   // Under: still below
            : r.proj != null && r.proj > l.line)) };
        seen[k] = p;
        picks.push(p);
      });
    });
    if (!picks.length) return null;
    var picksAll = picks;
    function sum(a, f) { return a.reduce(function (t, x) { return t + f(x); }, 0); }
    var F = picks.filter(function (x) { return x.fin; });
    var st = { picks: picksAll, n: picks.length, model: sum(picks, function (x) { return x.l.our_chance; }), book: sum(picks, function (x) { return x.l.book_fair; }),
      cleared: sum(picks, function (x) { return x.hit === 1 ? 1 : 0; }), pace: sum(picks, function (x) { return x.pace ? 1 : 0; }),
      started: sum(picks, function (x) { return x.r.status === "live" || x.r.status === "final" || x.l.result ? 1 : 0; }),
      fn: F.length, fhits: sum(F, function (x) { return x.hit; }),
      fmodel: sum(F, function (x) { return x.l.our_chance; }), fbook: sum(F, function (x) { return x.l.book_fair; }) };
    if (F.length) {
      st.bm = sum(F, function (x) { return Math.pow(x.l.our_chance - x.hit, 2); }) / F.length;
      st.bb = sum(F, function (x) { return Math.pow(x.l.book_fair - x.hit, 2); }) / F.length;
      st.units = sum(F, function (x) { return x.hit ? dec(x.l.over_odds) - 1 : -1; });
    }
    return st;
  }

  // Dropdowns that survive the live refresh: Positions re-renders every few seconds, so remember which are open
  var OPEN_DROPS = {};
  function keepOpen(key, cls) {
    return { class: cls, open: !!OPEN_DROPS[key], ontoggle: function (e) {
      if (e.currentTarget.open) OPEN_DROPS[key] = 1; else delete OPEN_DROPS[key]; } };
  }
  // A plain list of unique picks: who, the bet, model vs market, and how it went
  function uniqueList(items, label) {
    var list = h("div", { class: "uq-list" }, items.map(function (x) {
        var l = x.l, mark = x.res === "hit" ? "✓" : x.res === "miss" ? "✗" : x.res === "void" ? "void" : "";
        return h("div", { class: "uq-row " + (x.res || "wait") },
          h("span", { class: "uq-mk" }, mark),
          h("span", { class: "uq-who" }, (l.player_name || "") + " ", h("b", null, bet(l, "O ", marketShort)),
            x.copies > 1 ? h("span", { class: "muted" }, " ×" + x.copies) : null),
          h("span", { class: "uq-num muted" }, "model " + fmtPct(l.our_chance) + " · mkt " + fmtPct(l.book_fair)),
          h("span", { class: "uq-res" }, x.actual != null ? fmtNum(x.actual) : x.now || ""));
      }));
    return label ? h("details", keepOpen("uq", "uq"), h("summary", null, label), list) : list;
  }
  // Every slate: how many of your unique picks hit vs how many the market (no-vig) and the model expected
  function uniqueHistory(days) {
    days = (days || []).filter(function (d) { return d.n; });
    if (!days.length) return null;
    var G = days.filter(function (d) { return d.graded; });
    var tot = G.reduce(function (t, d) { return { n: t.n + d.graded, h: t.h + d.hits, m: t.m + d.market, md: t.md + d.model }; }, { n: 0, h: 0, m: 0, md: 0 });
    return h("section", { class: "uqh" },
      h("h4", { class: "rs-h" }, "Unique picks vs market, by day",
        tot.n ? h("span", { class: "muted small" }, " · all days: " + tot.h + " of " + tot.n + " hit, market expected " + fmtNum(tot.m, 1) +
          " (" + (tot.h - tot.m >= 0 ? "+" : "−") + fmtNum(Math.abs(tot.h - tot.m), 1) + ")") : null),
      h("div", { class: "uqh-head" }, h("span", null, "Day"), h("span", null, "Hit"), h("span", null, "Market expected"),
        h("span", null, "Model expected"), h("span", null, "vs market")),
      days.map(function (d) {
        var diff = d.hits - d.market;
        return h("details", keepOpen("day:" + d.date, "uqh-day"),
          h("summary", null,
            h("span", null, fmtGameDate(d.date)),
            h("span", null, d.graded ? h("b", null, d.hits + " / " + d.graded) : h("span", { class: "muted" }, d.n + " waiting")),
            h("span", null, d.graded ? fmtNum(d.market, 1) : "—"),
            h("span", null, d.graded ? fmtNum(d.model, 1) : "—"),
            h("span", { class: d.graded ? (diff >= 0 ? "pos" : "neg") : "muted" }, d.graded ? (diff >= 0 ? "+" : "−") + fmtNum(Math.abs(diff), 1) : "")),
          uniqueList(d.picks.map(function (p) { return { l: p, res: p.result, actual: p.actual, copies: p.copies }; })));
      }));
  }

  // Tonight's parlays: how many the model and the market expected to hit (each parlay's chance = its legs'
  // chances multiplied; voided legs drop out), against how many have hit and how many are still alive.
  function parlayStats() {
    var ps = [];
    (board.today || []).forEach(function (e) {
      if ((e.legs || []).length < 2) return;
      var m = 1, b = 1, dead = false, done = true, ok = true;
      e.legs.forEach(function (l) {
        var r = liveLeg(e, l) || {};
        if (l.result === "void" || r.state === "out" || r.state === "dnp") return;
        if (l.our_chance == null || l.book_fair == null) { ok = false; return; }
        m *= l.our_chance; b *= l.book_fair;
        if (l.result === "miss" || r.state === "dead") dead = true;
        if (!(l.result === "hit" || r.state === "cleared")) done = false;
      });
      if (!ok || e.result === "void") return;
      if (e.result === "miss") dead = true;
      if (e.result === "hit") done = true;
      ps.push({ model: m, book: b, hit: done && !dead, dead: dead });
    });
    if (!ps.length) return null;
    function sum(f) { return ps.reduce(function (t, x) { return t + f(x); }, 0); }
    return { n: ps.length, model: sum(function (x) { return x.model; }), book: sum(function (x) { return x.book; }),
      hits: sum(function (x) { return x.hit ? 1 : 0; }), alive: sum(function (x) { return !x.hit && !x.dead ? 1 : 0; }) };
  }
  function parlayBar() {
    var ps = parlayStats();
    if (!ps) return null;
    var pos = function (v) { return Math.max(0, Math.min(100, v / ps.n * 100)) + "%"; };
    var up = ps.model >= ps.book;
    return h("div", { class: "es-pl" },
      h("div", { class: "es-pl-top" },
        h("span", { class: "es-k" }, "Parlays · " + ps.n + " tonight"),
        h("span", { class: "es-pl-nums" },
          h("b", { class: "es-pl-m" }, fmtNum(ps.model, 1)), " model · ",
          h("b", null, fmtNum(ps.book, 1)), " market · ",
          h("b", { class: up ? "pos" : "neg" }, (up ? "+" : "−") + fmtNum(Math.abs(ps.model - ps.book), 1)), " expected hits")),
      h("div", { class: "es-track es-track-sm", role: "img", "aria-label": ps.hits + " parlays hit, " + ps.alive + " still alive; model expects " +
          fmtNum(ps.model, 1) + ", market " + fmtNum(ps.book, 1) + " of " + ps.n },
        h("div", { class: "es-fill pace", style: { width: pos(ps.hits + ps.alive) } }),
        h("div", { class: "es-fill done", style: { width: pos(ps.hits) } }),
        h("div", { class: "es-mark m-book", style: { left: pos(ps.book) } }),
        h("div", { class: "es-mark m-model", style: { left: pos(ps.model) } })),
      h("div", { class: "es-legend" },
        h("span", null, h("i", { class: "sw done" }), ps.hits + " hit"),
        h("span", null, h("i", { class: "sw pace" }), ps.alive + " still alive"),
        h("span", null, h("i", { class: "sw mk-model" }), "model"),
        h("span", null, h("i", { class: "sw mk-book" }), "market"),
        h("span", { class: "muted" }, "of " + ps.n)));
  }

  function edgeScoreboard() {
    var st = edgeStats();
    if (!st) return null;
    var max = st.n, pos = function (v) { return Math.max(0, Math.min(100, v / max * 100)) + "%"; };
    function mark(cls, v, label) {
      return h("div", { class: "es-mark " + cls, style: { left: pos(v) } }, h("span", { class: "es-tag" }, label + " " + fmtNum(v, 1)));
    }
    var nowClose = Math.abs(st.pace - st.model) <= Math.abs(st.pace - st.book) ? "model" : "market";
    var live = st.started > 0;
    var box = h("section", { class: "edge-sb", "aria-label": "Tonight: model vs market" },
      h("div", { class: "es-top" },
        h("div", null, h("div", { class: "es-k" }, "Tonight · model vs market"),
          h("div", { class: "es-sub" }, st.n + " unique picks across your tickets")),
        live ? h("div", { class: "es-now " + (nowClose === "model" ? "up" : "dn") },
          h("b", null, String(st.pace)), h("span", null, "on pace to hit")) : null),
      h("div", { class: "es-trio" },
        h("div", { class: "es-n model" }, h("b", null, fmtNum(st.model, 1)), h("span", null, "model expected")),
        h("div", { class: "es-n book" }, h("b", null, fmtNum(st.book, 1)), h("span", null, "market expected")),
        h("div", { class: "es-n edge " + (st.model >= st.book ? "up" : "dn") },
          h("b", null, (st.model >= st.book ? "+" : "−") + fmtNum(Math.abs(st.model - st.book), 1)), h("span", null, "hits we think the market is missing"))),
      h("div", { class: "es-track", role: "img", "aria-label": "Cleared " + st.cleared + ", on pace " + st.pace + ", model " + fmtNum(st.model, 1) + ", market " + fmtNum(st.book, 1) + " of " + st.n },
        h("div", { class: "es-fill pace", style: { width: pos(st.pace) } }),
        h("div", { class: "es-fill done", style: { width: pos(st.cleared) } }),
        mark("m-book", st.book, "Mkt"), mark("m-model", st.model, "Model")),
      h("div", { class: "es-legend" },
        h("span", null, h("i", { class: "sw done" }), st.cleared + " cleared"),
        h("span", null, h("i", { class: "sw pace" }), (st.pace - st.cleared) + " more on pace"),
        h("span", { class: "muted" }, "of " + st.n)),
      live ? h("p", { class: "es-read" }, "Tracking for ", h("b", null, String(st.pace)), " hits: closer to the ",
        h("b", null, nowClose === "model" ? "model's " + fmtNum(st.model, 1) : "market's " + fmtNum(st.book, 1)),
        nowClose === "model" ? ", so the edge is showing up so far." : ", so the edge isn't showing up yet.",
        " Pace is a rough guess until the 4th quarter.") :
        h("p", { class: "es-read" }, "Nothing has tipped yet. If the model is right you'd expect about " + fmtNum(st.model, 1) +
          " of these to hit; the market says " + fmtNum(st.book, 1) + "."),
      parlayBar(),
      st.fn ? h("div", { class: "es-final" },
        h("div", { class: "es-k" }, "Finished games · " + st.fn + " pick" + (st.fn > 1 ? "s" : "")),
        h("div", { class: "es-frow" },
          h("span", null, h("b", null, st.fhits + " hit"), " · model said " + fmtNum(st.fmodel, 1) + ", market " + fmtNum(st.fbook, 1)),
          h("span", { class: "es-win " + (st.bm < st.bb ? "up" : "dn") }, st.bm < st.bb ? "Model closer" : "Market closer")),
        h("div", { class: "es-frow small muted" },
          h("span", null, "Brier model " + st.bm.toFixed(3) + " vs market " + st.bb.toFixed(3) + " (lower is closer)"),
          h("span", { class: st.units >= 0 ? "pos" : "neg" }, (st.units >= 0 ? "+" : "−") + Math.abs(st.units).toFixed(2) + "u at DK prices"))) : null,
      uniqueList(st.picks.map(function (x) {
        var r = x.r || {};
        var res = x.hit === 1 ? "hit" : x.hit === 0 ? "miss" : null;
        var now = res ? null : r.status === "live" && r.value != null ? fmtNum(r.value) + " now" : r.status === "pre" || !r.status ? "not started" : null;
        return { l: x.l, res: res, now: now, actual: x.l.actual, copies: x.copies };
      }), "See all " + st.n + " unique picks"));
    return box;
  }

  // Track record: Kalshi P&L with the portfolio line, then how your picks did against the market.
  function trackPage() {
    var wrap = h("div", { class: "page results" });
    wrap.appendChild(pageHead("Track record", "Kalshi P&L · your picks vs the no-vig market · Brier score"));
    var pl = pnlPanel();
    if (pl) wrap.appendChild(pl);
    wrap.appendChild(boardScore());
    return wrap;
  }

  // ------------------------------------------------------------------ My Board: picks and parlays you chose
  // Saved on the server (so the share link sees the same board), frozen at the price when added,
  // graded with the same box scores and scored the same way as the auto picks.
  // live alerts switch (the bell on the live feed)
  var notif = { on: (function () { try { return localStorage.getItem("live-notify") === "1"; } catch (e) { return false; } })(), stack: null };
  var board = { period: "today", date: null, days: (function () { try { var n = Number(localStorage.getItem("sgnl-board-days")); return n >= 1 ? n : 7; } catch (e) { return 7; } })(), data: null, key: null, loading: false, error: null,
    today: null, todayKey: null, busy: {}, live: null, liveAt: null, liveTimer: null };

  // Live: while My Board is on screen, pull in-game numbers every 30s. Finals get graded server-side.
  function boardVisible() { return (state.step === ST.pos || state.step === ST.live || state.step === ST.track) && !document.hidden; }
  // Re-render for live updates, but not while you're typing in a box or have a dropdown open on the page
  function safeRender() {
    var a = document.activeElement;
    if (a && /^(SELECT|INPUT|TEXTAREA)$/.test(a.tagName) && $("step-body") && $("step-body").contains(a)) return;
    renderStep();
  }
  function pollLive() {
    clearTimeout(board.liveTimer);
    var fast = false;   // keeps polling in the background too: anything on your positions should land right away
    api("/api/board/live").then(function (r) {
      detectFlashes(r);
      board.live = r; board.liveAt = new Date(); fast = !!r.any_live;
      renderTicker(false);
      if (r.settled) { boardChanged(); }
      if (boardVisible()) { if (state.step === ST.pos || state.step === ST.live) loadHoldings(); if (state.step === ST.live) loadLive(false); safeRender(); focusEntry(); focusLive(); }
    }, function () { /* keep the last numbers */ })
      .then(function () { board.liveTimer = setTimeout(pollLive, fast ? 15000 : 30000); });
  }

  // ------------------------------------------------------------------ score flashes
  // Each poll, compare every live leg's number with the last poll. When it goes up, flash a banner
  // with his bar, clock and pace, and a link straight to the position.
  // His plays in this game we haven't shown yet (ESPN play-by-play), newest last, at most 3.
  function newPlays(g, person) {
    if (!g || !g.plays || !person || person === "-1") return [];
    var mine = g.plays.filter(function (p) { return p.ath && p.ath.indexOf(person) >= 0 && !flash.used[p.id]; });
    mine.forEach(function (p) { flash.used[p.id] = 1; });
    return mine.slice(-3).map(function (p) { return { id: p.id, text: p.text, clock: p.clock, score: p.score }; });
  }
  function clockTime(t) { return new Date(t).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }); }
  // The last numbers are kept in localStorage, so what happened while SGNL was closed still lands when it opens.
  var flash = { prev: null, seen: {}, used: {} };
  function prevKey() { return "live-prev-" + SPORT; }
  function loadPrev() { try { var o = JSON.parse(localStorage.getItem(prevKey()) || "null"); return o && Date.now() - o.t < 12 * 3600e3 ? o.v : null; } catch (e) { return null; } }
  function savePrev(v) { try { localStorage.setItem(prevKey(), JSON.stringify({ t: Date.now(), v: v })); } catch (e) { /* private mode */ } }
  function detectFlashes(r) {
    var legs = (r && r.legs) || {}, now = {}, hits = {};
    var byId = {};
    (board.today || []).forEach(function (e) { byId[e.id] = e; });
    if (!flash.prev) flash.prev = loadPrev() || {};
    var first = !Object.keys(flash.prev).length;
    Object.keys(legs).forEach(function (k) {
      var x = legs[k];
      if (x.value == null) return;
      now[k] = { v: x.value, st: x.state, p: x.parts || null };
      if (first) return;              // nothing to compare with yet (first time ever on this computer)
      // no number last time = the game just started for him: count from 0, so his first basket shows too
      var before = flash.prev[k] || { v: 0, st: "alive", p: x.parts ? {} : null }, d = x.value - before.v, ups = null;
      if (x.parts && before.p) {          // double props: any of his five stats going up counts
        ups = DBL_STATS.map(function (s) { return { k: s, d: (Number(x.parts[s]) || 0) - (Number(before.p[s]) || 0) }; })
          .filter(function (u) { return u.d > 0; });
        d = ups.reduce(function (t, u) { return t + u.d; }, 0);
      }
      var clearedNow = x.state === "cleared" && before.st !== "cleared";
      if (d <= 0 && !clearedNow) return;
      var parts = k.split("|"), e = byId[parts[0]];
      var l = (e && e.legs.filter(function (g) { return String(g.idx) === parts[1]; })[0]) || x.leg;   // any slate, not just the one on screen
      if (!l) return;
      if (!e) e = { id: Number(parts[0]) };
      var key = l.player_id + "|" + l.market + "|" + (isUnder(l) ? "u" : "o");
      if (hits[key]) {
        var hk = hits[key]; hk.count++;
        if (hk.lines.indexOf(l.line) < 0) hk.lines.push(l.line);
        if (clearedNow) hk.cleared = true;
        return;
      }
      var g = r.games ? r.games[l.game_id] : null;
      hits[key] = { eid: e.id, leg: l, live: x, game: g, delta: d, cleared: clearedNow, count: 1, lines: [l.line], ups: ups,
        plays: newPlays(g, x.person) };
    });
    flash.prev = now;
    savePrev(now);
    Object.keys(hits).forEach(function (k) { showFlash(hits[k]); });
  }
  // ------------------------------------------------------------------ live feed box
  // Every time a player on your positions adds to his number, a line goes on top of the feed and pushes the
  // rest down. Tap a line to see where he's at right now and which of your tickets he's on.
  var feed = { items: null, itemsKey: null, open: null, collapsed: (function () { try { return localStorage.getItem("feed-collapsed") === "1"; } catch (e) { return false; } })() };
  function feedKey() { return "signals-feed-" + (SPORT !== "nba" ? SPORT + "-" : "") + (state.slateDate || "today"); }
  function feedItems() {
    if (feed.items && feed.itemsKey === feedKey()) return feed.items;
    feed.itemsKey = feedKey();
    try { feed.items = JSON.parse(localStorage.getItem(feedKey()) || "[]"); } catch (e) { feed.items = []; }
    feed.items = feed.items.filter(function (it) { return it && it.id && it.pid; });   // drop lines saved by the older version
    return feed.items;
  }
  function feedPush(f) {
    var l = f.leg, x = f.live, g = f.game;
    feedItems().unshift({ id: Date.now() + "-" + Math.random().toString(36).slice(2, 6), t: Date.now(), eid: f.eid,
      pid: l.player_id, gid: l.game_id, name: l.player_name, team: l.team_abbr, opp: l.opp_abbr, market: l.market,
      line: l.line, lines: (f.lines || [l.line]).slice().sort(function (a, b) { return a - b; }), delta: f.delta, cleared: !!f.cleared, value: x.value || 0, proj: x.proj, state: x.state,
      clock: g ? g.text : null, side: l.side || "over", parts: x.parts || null, ups: f.ups || null,
      person: x.person || null, plays: f.plays || [], score: g ? g.score : null });
    feed.items = feed.items.slice(0, 60);
    try { localStorage.setItem(feedKey(), JSON.stringify(feed.items)); } catch (e) { /* private mode: keep it in memory */ }
    renderTicker(true);
  }
  function feedAgo(t) {
    var m = Math.round((Date.now() - t) / 60000);
    return m < 1 ? "now" : m < 60 ? m + "m" : Math.floor(m / 60) + "h";
  }
  function feedLine(it, v) {
    var ls = it.lines || [it.line];
    for (var i = 0; i < ls.length; i++) if (ls[i] > v) return ls[i];
    return ls[ls.length - 1];
  }
  // Double-/triple-double: his five counting stats, how many are in double digits, and what's still missing.
  var DBL_NEED = { dd2: 2, td3: 3 }, DBL_STATS = ["pts", "reb", "ast", "stl", "blk"];
  function isDbl(m) { return !!DBL_NEED[m]; }
  function dblInfo(parts, market, under) {
    var need = DBL_NEED[market], p = parts || {};
    var vals = DBL_STATS.map(function (k) { return { k: k, v: Number(p[k]) || 0 }; }).sort(function (a, b) { return b.v - a.v; });
    var tens = vals.filter(function (x) { return x.v >= 10; }).length, got = tens >= need;
    var top = vals.slice(0, need), short = top.filter(function (x) { return x.v < 10; });
    var pct = Math.round(top.reduce(function (s, x) { return s + Math.min(x.v, 10); }, 0) / (need * 10) * 100);
    var name = market === "td3" ? "triple-double" : "double-double";
    var words = got ? (under ? "Got the " + name + ", the No is dead" : "Has the " + name)
      : tens + " of " + need + " in double digits · " + short.map(function (x) { return marketShort(x.k) + " " + (10 - x.v) + " to go"; }).join(", ");
    return { need: need, tens: tens, got: got, pct: got ? 100 : pct, words: words, vals: vals,
      line: DBL_STATS.filter(function (k) { return (Number(p[k]) || 0) > 0 || k === "pts" || k === "reb" || k === "ast"; })
        .map(function (k) { var v = Number(p[k]) || 0; return marketShort(k) + " " + fmtNum(v) + (v >= 10 ? "✓" : ""); }).join(" · ") };
  }
  function dblParts(d) { return d && d.length ? d.map(function (x) { return "+" + fmtNum(x.d) + " " + marketShort(x.k); }).join(" ") : ""; }

  // pace = on track to cash: Over projected past the line, Under projected to stay below it
  function onPace(proj, line, under) { return proj == null ? null : under ? proj < line : proj > line; }
  function paceCls(st, proj, line, under) {
    var p = onPace(proj, line, under);
    return st === "cleared" ? "good" : st === "dead" ? "bad" : p == null ? "" : p ? "pace" : "behind";
  }
  function paceWords(proj, line, under) {
    if (proj == null) return null;
    return "pace " + fmtNum(proj) + (under ? (proj < line ? ", stays under" : ", would go over") : (proj > line ? ", on track" : ", behind"));
  }

  // Your tickets with this player/stat/line, and his live numbers right now.
  function feedTickets(it) {
    var out = [];
    (board.today || []).forEach(function (e) {
      e.legs.forEach(function (l) {
        if (l.player_id === it.pid && l.market === it.market && isUnder(l) === isUnder(it)) out.push({ e: e, l: l, r: liveLeg(e, l) });
      });
    });
    return out;
  }
  function feedDetail(it) {
    var t = feedTickets(it), r = (t[0] && t[0].r) || null, g = board.live && board.live.games ? board.live.games[it.gid] : null;
    if (isDbl(it.market)) return dblDetail(it, t, r, g);
    var v = r && r.value != null ? r.value : it.value, proj = r ? r.proj : it.proj;
    var line = feedLine(it, v), st = r && r.state === "dead" ? "dead" : v > line ? "cleared" : (r ? r.state : it.state);
    if (st === "cleared" && v <= line) st = "alive";
    if (isUnder(it)) { line = it.line; st = v > line ? "dead" : (r ? r.state : it.state); }
    var u = isUnder(it), pct = Math.min(100, (v / Math.max(line, 0.5)) * 100), cls = paceCls(st, proj, line, u);
    var need = Math.max(0, Math.ceil(line - v + 1e-9));
    var lines = it.lines || [it.line];
    return h("div", { class: "fd-detail " + cls + (u ? " under" : "") },
      h("div", { class: "fdd-row" }, h("b", { class: "fdd-num" }, fmtNum(v) + " / " + (u ? "U " : "") + line + " " + marketShort(it.market)),
        h("span", { class: "fdd-need" }, st === "cleared" ? "✓ cleared" : st === "dead" ? "✗ dead" : u ? fmtNum(line - v) + " to spare" : need + " to go")),
      h("div", { class: "fdd-bar" }, h("span", { style: { width: pct + "%" } })),
      h("div", { class: "fdd-meta" }, [
        st === "cleared" ? (u ? "Stayed under" : "Over the line") : st === "dead" ? (u ? "Went over the line" : "Fell short")
          : proj != null ? paceWords(proj, line, u).replace(/^p/, "P") : (u ? "Under: needs to stay below " + line + ". " : "") + (NFL ? "Pace shows after 8 min of game time" : "Pace shows after 6 min"),
        lines.length > 1 ? "lines " + lines.join(", ") : null,
        g ? g.text : it.clock, r && r.minutes != null ? Math.round(r.minutes) + " min" : null,
        r && r.status === "live" ? (r.on_court ? "on the floor" : "on the bench") : null, g && g.score ? g.score : null
      ].filter(Boolean).join(" · ")),
      h("div", { class: "fdd-tk-h" }, t.length ? "On " + t.length + " ticket" + (t.length > 1 ? "s" : "") : "Not on any ticket today"),
      t.map(function (x) {
        var e = x.e;
        var label = (e.kind === "parlay" ? (e.name || e.n_legs + "-leg parlay") : "Single") + " · " + (isUnder(x.l) ? "U " : "O ") + x.l.line;
        return h("button", { type: "button", class: "fdd-tk", onclick: function (ev) { ev.stopPropagation(); goToEntry(e.id); } },
          h("span", { class: "fdd-tk-name" }, label, h("span", { class: "muted" }, " " + (e.american_odds != null ? fmtOdds(e.american_odds) : "") +
            (e.kind === "parlay" ? " · " + e.n_legs + " legs" : ""))),
          entryStatus(e), h("span", { class: "fdd-go", "aria-hidden": "true" }, "→"));
      }));
  }

  function dblDetail(it, t, r, g) {
    var u = isUnder(it), info = dblInfo((r && r.parts) || it.parts, it.market, u);
    var cls = info.got ? (u ? "bad" : "good") : "pace";
    return h("div", { class: "fd-detail " + cls + (u ? " under" : "") },
      h("div", { class: "fdd-row" }, h("b", { class: "fdd-num" }, info.tens + " of " + info.need + " in double digits"),
        h("span", { class: "fdd-need" }, info.got ? (u ? "✗ dead" : "✓ hit") : u ? "No: alive" : "not yet")),
      h("div", { class: "fdd-bar" }, h("span", { style: { width: info.pct + "%" } })),
      h("div", { class: "dbl-stats" }, info.vals.map(function (x) {
        return h("span", { class: "dbl-st" + (x.v >= 10 ? " on" : "") }, h("b", null, fmtNum(x.v)), " " + marketShort(x.k));
      })),
      h("div", { class: "fdd-meta" }, [info.got ? null : info.words.split(" · ")[1], g ? g.text : it.clock,
        r && r.minutes != null ? Math.round(r.minutes) + " min" : null,
        r && r.status === "live" ? (r.on_court ? "on the floor" : "on the bench") : null, g && g.score ? g.score : null].filter(Boolean).join(" · ")),
      h("div", { class: "fdd-tk-h" }, t.length ? "On " + t.length + " ticket" + (t.length > 1 ? "s" : "") : "Not on any ticket today"),
      t.map(function (x) {
        var e = x.e;
        return h("button", { type: "button", class: "fdd-tk", onclick: function (ev) { ev.stopPropagation(); goToEntry(e.id); } },
          h("span", { class: "fdd-tk-name" }, (e.kind === "parlay" ? (e.name || e.n_legs + "-leg parlay") : "Single") + " · " + (u ? "No " : "Yes ") + marketShort(it.market),
            h("span", { class: "muted" }, " " + (e.american_odds != null ? fmtOdds(e.american_odds) : ""))),
          entryStatus(e), h("span", { class: "fdd-go", "aria-hidden": "true" }, "→"));
      }));
  }

  function renderTicker(fresh) {
    var items = feedItems();
    var el = $("ticker");
    if (!el) { el = h("aside", { id: "ticker", class: "ticker", "aria-label": "Live feed" }); document.body.appendChild(el); }
    var list0 = el.querySelector(".tk-list"), keep = list0 ? list0.scrollTop : 0;
    clear(el);
    el.classList.toggle("collapsed", feed.collapsed);
    var live = board.live && board.live.any_live;
    var blocked = notif.on && notifSupported() && Notification.permission === "denied";
    var bell = h("button", { type: "button", class: "tk-bell" + (notif.on ? " on" : "") + (blocked ? " blocked" : ""), role: "switch", "aria-checked": String(notif.on),
      title: notif.on ? "Live alerts on: a card pops up every time your players move" + (blocked ? " (system pop-ups are blocked in your browser, so they only show in SGNL)" : ", and Windows pops them up when SGNL is in the background") + ". Click to turn off."
        : "Turn on live alerts: a pop-up every time a player on your positions moves",
      onclick: function () { setNotify(!notif.on); } },
      s("svg", { viewBox: "0 0 24 24", width: "15", height: "15", "aria-hidden": "true" },
        s("path", { d: "M12 3a5 5 0 0 0-5 5v3.2c0 .9-.3 1.8-.9 2.5L5 15h14l-1.1-1.3a3.8 3.8 0 0 1-.9-2.5V8a5 5 0 0 0-5-5Zm-2 14a2 2 0 0 0 4 0",
          fill: "none", stroke: "currentColor", "stroke-width": "1.8", "stroke-linecap": "round", "stroke-linejoin": "round" })),
      feed.collapsed ? null : h("span", { class: "tk-sw" }, h("i")));
    var hw = h("div", { class: "tk-hw" });
    el.appendChild(hw);
    hw.appendChild(h("button", { type: "button", class: "tk-head", "aria-expanded": String(!feed.collapsed),
      title: feed.collapsed ? "Open the live feed" : "Collapse", onclick: function () { feed.collapsed = !feed.collapsed; try { localStorage.setItem("feed-collapsed", feed.collapsed ? "1" : "0"); } catch (e) {} renderTicker(false); } },
      h("i", { class: "live-dot" + (live ? "" : " off") }), h("span", { class: "tk-title" }, feed.collapsed ? "Live" : "Live feed"),
      h("span", { class: "tk-count" }, items.length ? String(items.length) : ""),
      h("span", { class: "tk-caret", "aria-hidden": "true" }, feed.collapsed ? "▴" : "▾")));
    hw.appendChild(h("button", { type: "button", class: "tk-full", title: "Open the Live tab: every pick and the play-by-play",
      "aria-label": "Open the Live tab", onclick: function () { openLive(); } },
      s("svg", { viewBox: "0 0 24 24", width: "14", height: "14", "aria-hidden": "true" },
        s("path", { d: "M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7", fill: "none", stroke: "currentColor", "stroke-width": "1.9", "stroke-linecap": "round", "stroke-linejoin": "round" }))));
    hw.appendChild(bell);
    if (!feed.collapsed) {
      var list = h("div", { class: "tk-list" });
      if (!items.length) list.appendChild(h("p", { class: "tk-empty" }, live
        ? "Games are on. Every time a player on your positions scores, it lands here."
        : "When your players score, it lands here."));
      items.forEach(function (it, i) {
        var u = isUnder(it), cls = paceCls(it.cleared ? "cleared" : it.state, it.proj, it.line, u), open = feed.open != null && feed.open === it.id;
        var last = it.name.split(" ").slice(1).join(" ") || it.name;
        var ln = u ? it.line : feedLine(it, it.value), pct = Math.min(100, (it.value / Math.max(ln, 0.5)) * 100);
        var dbl = isDbl(it.market) && it.parts ? dblInfo(it.parts, it.market, u) : null;
        if (dbl) { pct = dbl.pct; cls = dbl.got ? (u ? "bad" : "good") : u ? "pace" : ""; }
        list.appendChild(h("div", { class: "tk-item" + (open ? " open" : "") + (fresh && i === 0 ? " new" : "") },
          h("button", { type: "button", class: "tk-row " + cls + (u ? " under" : ""), "aria-expanded": String(open),
            title: dbl ? dbl.line + "\n" + dbl.words : null,
            onclick: function () { feed.open = open ? null : it.id; renderTicker(false); } },
            h("b", { class: "tk-d" }, it.cleared || (dbl && dbl.got && !u) ? "✓" : dbl && dbl.got ? "✗" : "+" + fmtNum(it.delta)),
            h("span", { class: "tk-n" }, h("span", { class: "tk-name" }, last),
              h("span", { class: "tk-m" }, " " + (u ? (dbl ? "No " : "U ") : "") + marketShort(it.market) + (dbl && it.ups && it.ups.length ? " · " + dblParts(it.ups) : "")),
              h("span", { class: "tk-bar" }, h("span", { style: { width: pct + "%" } }))),
            h("span", { class: "tk-v" }, dbl ? dbl.tens + "/" + dbl.need : fmtNum(it.value) + "/" + (u ? "U" : "") + ln),
            h("span", { class: "tk-ago" }, feedAgo(it.t))),
          h("div", { class: "tk-sub" },
            h("span", { class: "tk-ts" }, [clockTime(it.t), it.clock, it.score].filter(Boolean).join(" · "))),
          open ? feedDetail(it) : null));
      });
      el.appendChild(list);
      list.scrollTop = fresh ? 0 : keep;
    }
    document.documentElement.style.setProperty("--feed-h", (el.offsetHeight + 16) + "px");
  }
  setInterval(function () { renderTicker(false); }, 60000);   // keep the "2m" ages fresh

  // Score events go to the feed, and to an alert card (plus a system notification when SGNL isn't in front) if alerts are on.
  function showFlash(f) { feedPush(f); notifyFlash(f); }

  // ------------------------------------------------------------------ live alerts
  function notifSupported() { return "Notification" in window && window.isSecureContext; }
  function setNotify(on) {
    if (on && notifSupported() && Notification.permission === "default") {
      Notification.requestPermission().then(function () { renderTicker(false); });
    }
    notif.on = on;
    try { localStorage.setItem("live-notify", on ? "1" : "0"); } catch (e) {}
    renderTicker(false);
    if (on) {
      showAlert({ demo: true, tone: "pace", delta: "🔔", name: "Live alerts on", bet: "", num: "", bar: 100,
        foot: "You'll get a card every time a player on your positions moves." +
          (notifSupported() && Notification.permission === "denied" ? " System pop-ups are blocked for this site in your browser, so alerts only show here." : notifSupported() ? " When SGNL is in the background, Windows pops them up too." : "") });
    }
  }
  // What one score event means for the bet: tone, numbers, and the words under them
  function flashInfo(f) {
    var l = f.leg, x = f.live, g = f.game, u = isUnder(l), v = x.value || 0;
    var lines = (f.lines || [l.line]).slice().sort(function (a, b) { return a - b; });
    var line = u ? l.line : feedLine({ lines: lines, line: l.line }, v);
    var dead = u ? v > line : x.state === "dead", cleared = !u && (f.cleared || v > line);
    var tone = cleared ? "good" : dead ? "bad" : paceCls(x.state, x.proj, line, u) || "pace";
    var last = (l.player_name || "").split(" ").slice(1).join(" ") || l.player_name;
    var tk = feedTickets({ pid: l.player_id, market: l.market, side: l.side }).length;
    var foot = cleared ? "Over the line" + (lines.length > 1 ? " (" + lines.filter(function (n) { return n < v; }).length + " of " + lines.length + " lines)" : "")
      : dead ? "Went over the line, the Under is dead"
      : u ? fmtNum(line - v) + " to spare" + (x.proj != null ? " · " + paceWords(x.proj, line, u) : "")
      : Math.max(0, Math.ceil(line - v + 1e-9)) + " to go" + (x.proj != null ? " · " + paceWords(x.proj, line, u) : "");
    if (isDbl(l.market) && x.parts) {
      var di = dblInfo(x.parts, l.market, u);
      return { eid: f.eid, tone: di.got ? (u ? "bad" : "good") : "pace", cleared: di.got && !u, dead: di.got && u,
        delta: dblParts(f.ups) || "+" + fmtNum(f.delta), name: l.player_name, last: last,
        bet: (u ? "No " : "Yes ") + marketName(l.market) + " · " + (l.team_abbr || "") + (l.opp_abbr ? " vs " + l.opp_abbr : ""),
        what: marketShort(l.market), num: String(di.tens), line: String(di.need), bar: di.pct, clock: g ? g.text : null,
        foot: di.line + " · " + di.words + (tk ? " · on " + tk + " ticket" + (tk > 1 ? "s" : "") : ""),
        key: l.player_id + "|" + l.market + "|" + (u ? "u" : "o") };
    }
    var playTxt = (f.plays || []).map(function (p) { return p.text; }).join(" · ");
    if (playTxt) foot = playTxt + " · " + foot;
    return { eid: f.eid, tone: tone, cleared: cleared, dead: dead, delta: "+" + fmtNum(f.delta),
      name: l.player_name, last: last, bet: (u ? "U " : "O ") + line + " " + marketShort(l.market) + " · " + (l.team_abbr || "") + (l.opp_abbr ? " vs " + l.opp_abbr : ""),
      num: fmtNum(v), line: (u ? "U " : "") + line, bar: Math.min(100, (v / Math.max(line, 0.5)) * 100),
      clock: g ? g.text : null, foot: foot + (tk ? " · on " + tk + " ticket" + (tk > 1 ? "s" : "") : ""),
      key: l.player_id + "|" + l.market + "|" + (u ? "u" : "o") };
  }
  function notifyFlash(f) {
    if (!notif.on) return;
    var a = flashInfo(f);
    var away = document.hidden || !document.hasFocus();
    if (!away || !notifSupported() || Notification.permission !== "granted") { if (!document.hidden) showAlert(a); }
    if (away && notifSupported() && Notification.permission === "granted") systemAlert(a);
  }
  // In-app alert: a small note at the bottom right, just above the live feed. Gone after 5s (hover holds it).
  function showAlert(a) {
    if (!notif.stack || !notif.stack.isConnected) { notif.stack = h("div", { class: "nt-stack", "aria-live": "polite" }); document.body.appendChild(notif.stack); }
    var old = a.key && notif.stack.querySelector('[data-key="' + a.key + '"]');
    if (old) old.remove();
    var mark = a.cleared ? "✓" : a.dead ? "✗" : a.delta;
    var card = h("div", { class: "nt " + a.tone, "data-key": a.key || "demo", role: "status", title: a.demo ? a.foot : [a.name, a.bet, a.foot, a.clock].filter(Boolean).join("\n"),
        onclick: function () { if (a.eid != null) openLive(a.key); close(); } },
      h("b", { class: "nt-d" }, mark),
      h("span", { class: "nt-t" }, a.demo ? a.name : h("span", null, h("b", null, a.last || a.name), " " + a.num + "/" + a.line + " " + (a.what != null ? a.what : a.bet.split(" · ")[0].split(" ").slice(2).join(" "))),
        h("span", { class: "nt-s" }, a.demo ? "You'll get a note here each time your players move" : a.what != null ? a.delta + " · " + a.foot.split(" · ").slice(-2, -1)[0]
          : a.cleared ? "cleared" : a.dead ? "went over" : a.foot.split(" · ").slice(0, 2).join(" · "))));
    notif.stack.appendChild(card);
    while (notif.stack.children.length > 3) notif.stack.firstChild.remove();
    var timer = setTimeout(close, 5000);
    card.addEventListener("mouseenter", function () { clearTimeout(timer); });
    card.addEventListener("mouseleave", function () { timer = setTimeout(close, 2000); });
    function close() { clearTimeout(timer); card.classList.add("out"); setTimeout(function () { card.remove(); }, 250); }
  }
  // System notification (Windows pop-up) with a drawn card as the picture
  function systemAlert(a) {
    try {
      var n = new Notification((a.cleared ? "✓ " : a.dead ? "✗ " : a.delta + "  ") + a.name + "  " + a.num + " / " + a.line, {
        body: a.bet + "\n" + a.foot + (a.clock ? "\n" + a.clock : ""), tag: a.key, renotify: true,
        icon: alertArt(a, 192, 192), silent: true });
      n.onclick = function () { window.focus(); if (a.eid != null) openLive(a.key); n.close(); };
    } catch (e) { /* some browsers only allow notifications from a service worker */ }
  }
  function alertArt(a, w, hgt) {
    var cs = getComputedStyle(document.documentElement);
    function v(n, d) { return (cs.getPropertyValue(n) || "").trim() || d; }
    var bg = "#0D0F12", ink = "#E7EAEE", muted = "#7E8794";
    var col = a.tone === "good" ? v("--up", "#2BB596") : a.tone === "bad" || a.tone === "behind" ? v("--dn", "#EF6A5E") : v("--accent", "#F0A13A");
    var c = document.createElement("canvas"); c.width = w; c.height = hgt;
    var x = c.getContext("2d"), font = "IBM Plex Sans, Segoe UI, sans-serif";
    x.fillStyle = bg; x.fillRect(0, 0, w, hgt);
    var gr = x.createRadialGradient(w * .15, hgt * .2, 0, w * .15, hgt * .2, Math.max(w, hgt) * .9);
    gr.addColorStop(0, col); gr.addColorStop(1, "transparent"); x.globalAlpha = .33; x.fillStyle = gr; x.fillRect(0, 0, w, hgt); x.globalAlpha = 1;
    x.strokeStyle = col; x.lineWidth = Math.max(4, w / 90); x.strokeRect(x.lineWidth / 2, x.lineWidth / 2, w - x.lineWidth, hgt - x.lineWidth);
    if (w === hgt) {   // square badge: just the move
      x.fillStyle = col; x.textAlign = "center"; x.textBaseline = "middle";
      x.font = "800 " + Math.round(w * (a.cleared || a.dead ? .5 : .36)) + "px " + font;
      x.fillText(a.cleared ? "✓" : a.dead ? "✗" : a.delta, w / 2, hgt / 2 + 4);
      return c.toDataURL();
    }
    var p = w * .055;
    x.textBaseline = "alphabetic"; x.textAlign = "left";
    x.fillStyle = col; x.font = "700 " + Math.round(hgt * .075) + "px " + font;
    x.fillText(("LIVE" + (a.clock ? " · " + a.clock : "")).toUpperCase(), p, p + hgt * .06);
    x.fillStyle = ink; x.font = "800 " + Math.round(hgt * .15) + "px " + font; x.fillText(a.name, p, hgt * .4);
    x.fillStyle = muted; x.font = "600 " + Math.round(hgt * .075) + "px " + font; x.fillText(a.bet, p, hgt * .52);
    x.textAlign = "right"; x.fillStyle = col; x.font = "800 " + Math.round(hgt * .26) + "px " + font;
    x.fillText(a.cleared ? "✓" : a.dead ? "✗" : a.delta, w - p, hgt * .45);
    x.textAlign = "left"; x.fillStyle = ink; x.font = "800 " + Math.round(hgt * .12) + "px " + font;
    x.fillText(a.num, p, hgt * .72); var nw = x.measureText(a.num).width;
    x.fillStyle = muted; x.font = "600 " + Math.round(hgt * .07) + "px " + font; x.fillText(" / " + a.line, p + nw, hgt * .72);
    var by = hgt * .8, bh = hgt * .045, bw = w - 2 * p;
    x.fillStyle = "rgba(255,255,255,.1)"; x.fillRect(p, by, bw, bh);
    x.fillStyle = col; x.fillRect(p, by, bw * a.bar / 100, bh);
    x.fillStyle = ink; x.font = "500 " + Math.round(hgt * .06) + "px " + font; x.fillText(a.foot.split(" · ")[0], p, hgt * .94);
    return c.toDataURL();
  }
  window.__signalsAlert = function (f, art) { var a = f.leg ? flashInfo(f) : f; return art ? alertArt(a, 720, 360) : showAlert(a); };   // for testing from the console
  window.__signalsFlash = showFlash;   // for testing from the console

  // ------------------------------------------------------------------ Live tab
  // Every leg on tonight's positions, grouped by game: the picks with their live bars on one side and the game's
  // play-by-play on the other. Click a pick for what you have riding on it and the analysis.
  var lv = { data: null, at: 0, loading: false, err: null, open: null, focus: null, game: null, gtab: "pbp" };
  function loadLive(force) {
    if (lv.loading || (!force && lv.data && Date.now() - lv.at < 60000)) return;
    lv.loading = true;
    api("/api/board?period=today").then(function (d) { lv.data = d; lv.err = null; lv.at = Date.now(); },
      function (e) { lv.err = e.message; })
      .then(function () { lv.loading = false; if (state.step === ST.live) { safeRender(); focusLive(); } });
  }
  function pickKey(l) { return l.player_id + "|" + l.market + "|" + (isUnder(l) ? "u" : "o"); }
  function openLive(key) {
    if (key) {
      lv.open = key; lv.focus = key;
      var hit = liveGroups().games.filter(function (g) { return g.picks[key]; })[0];
      if (hit) { lv.game = hit.gid; lv.gtab = "picks"; }
    } else lv.game = null;
    setStep(ST.live); focusLive();
  }
  function focusLive(tries) {
    if (!lv.focus) return;
    var el = document.querySelector('[data-pick="' + lv.focus + '"]');
    if (!el) { if ((tries || 0) < 30) setTimeout(function () { focusLive((tries || 0) + 1); }, 150); return; }
    lv.focus = null;
    setTimeout(function () {
      var cur = document.querySelector('[data-pick="' + el.getAttribute("data-pick") + '"]'); if (!cur) return;
      var r = cur.getBoundingClientRect();
      window.scrollTo({ top: window.scrollY + r.top - Math.max(80, window.innerHeight / 3), behavior: "smooth" });
      cur.classList.remove("hl"); void cur.offsetWidth; cur.classList.add("hl");
    }, 250);
  }
  // A position's units: settled = what it won or lost at 1u, open = what it would win.
  function entryUnits(e) {
    if (e.american_odds == null) return null;
    var win = dec(e.american_odds) - 1;
    if (e.result === "cashout" && e.cashout != null) { var cu = e.cashout - 1; return { cls: cu >= 0 ? "pos" : "neg", big: fmtU(cu), sub: "cashed out" }; }
    if (e.result === "hit") return { cls: "pos", big: "+" + win.toFixed(2) + "u", sub: "won" };
    if (e.result === "miss") return { cls: "neg", big: "−1.00u", sub: "lost" };
    if (e.result === "void") return { cls: "", big: "0.00u", sub: "void" };
    return { cls: "open", big: "+" + win.toFixed(2) + "u", sub: "to win · risk 1u" };
  }
  function liveGroups() {
    var entries = (lv.data && lv.data.entries) || board.today || [];
    var games = {}, order = [];
    entries.forEach(function (e) {
      e.legs.forEach(function (l) {
        if (!l.game_id) return;
        var g = games[l.game_id];
        if (!g) { g = games[l.game_id] = { gid: l.game_id, picks: {}, list: [], teams: [l.team_abbr, l.opp_abbr] }; order.push(g); }
        var k = pickKey(l), p = g.picks[k];
        if (!p) { p = g.picks[k] = { key: k, l: l, tix: [], lines: [] }; g.list.push(p); }
        p.tix.push({ e: e, l: l });
        if (p.lines.indexOf(l.line) < 0) p.lines.push(l.line);
      });
    });
    order.forEach(function (g) {
      g.live = liveGame({ game_id: g.gid });
      g.list.forEach(function (p) { p.r = liveLeg(p.tix[0].e, p.tix[0].l); });
      g.list.sort(function (a, b) { return (a.l.player_name || "").localeCompare(b.l.player_name || ""); });
    });
    var rankSt = { 2: 0, 1: 1, 3: 2 };
    order.sort(function (a, b) { var sa = a.live ? rankSt[a.live.status] : 1, sb = b.live ? rankSt[b.live.status] : 1; return (sa == null ? 1 : sa) - (sb == null ? 1 : sb); });
    return { games: order, entries: entries };
  }
  // ---- live units: every position's expected units now (pace-based leg chances), and what each game has moved
  var MK_STATS = { pts: ["pts"], reb: ["reb"], ast: ["ast"], "3pm": ["3pm"], pra: ["pts", "reb", "ast"], stl: ["stl"], blk: ["blk"],
    dd2: ["pts", "reb", "ast", "stl", "blk"], td3: ["pts", "reb", "ast", "stl", "blk"] };
  var STAT_LBL = { pts: "PTS", reb: "REB", ast: "AST", "3pm": "3PM", stl: "STL", blk: "BLK" };
  // A leg's chance: settled 1/0, live from pace, pregame the model. pre = this leg counts at its pregame chance.
  function legChance(e, l, pre) {
    var r = liveLeg(e, l) || {};
    if (l.result === "void" || r.state === "out" || r.state === "dnp") return null;      // drops out of the ticket
    if (pre) return l.our_chance;
    if (l.result === "hit" || r.state === "cleared") return 1;
    if (l.result === "miss" || r.state === "dead") return 0;
    return r.p_live != null ? r.p_live : l.our_chance;
  }
  // Expected units at 1u: chance x decimal odds - 1. gid: that game's legs at their pregame chances ("*" = all of them).
  function entryEV(e, gid) {
    if (e.american_odds == null) return null;
    var d = dec(e.american_odds);
    if (e.result === "cashout" && e.cashout != null) return e.cashout - 1;   // sold: fixed at the sale, whatever the legs do
    if (gid == null && e.result) return e.result === "hit" ? d - 1 : e.result === "miss" ? -1 : 0;
    var p = 1, ok = true;
    e.legs.forEach(function (l) {
      var c = legChance(e, l, gid === "*" || (gid != null && l.game_id === gid));
      if (c === null) return;
      if (c === undefined) { ok = false; return; }
      p *= c;
    });
    return ok ? p * d - 1 : null;
  }
  // What a game has done to your units so far: expected units now minus with that game's legs back at pregame.
  function gameImpact(gid, entries) {
    var t = 0, n = 0;
    entries.forEach(function (e) {
      if (!e.legs.some(function (l) { return l.game_id === gid; })) return;
      var now = entryEV(e), was = entryEV(e, gid);
      n++;
      if (now != null && was != null) t += now - was;
    });
    return { u: t, n: n };
  }
  function fmtU(v, d) { return (v >= 0.005 ? "+" : v <= -0.005 ? "−" : "±") + Math.abs(v).toFixed(d == null ? 2 : d) + "u"; }
  function uCls(v) { return v >= 0.005 ? "pos" : v <= -0.005 ? "neg" : ""; }
  function teamCol(gl, side) {
    var t = gl && gl.teams && gl.teams[side];
    return t && t.color ? "#" + t.color : side === "away" ? "#3a4250" : "#59606c";
  }
  function teamLogo(gl, side, abbr, cls) {
    var t = gl && gl.teams && gl.teams[side];
    if (t && t.logo) return h("img", { class: cls || "lv-logo", src: t.logo, alt: "", loading: "lazy", referrerpolicy: "no-referrer" });
    return h("span", { class: (cls || "lv-logo") + " lv-logo-txt", style: { background: teamCol(gl, side) } }, (abbr || "").slice(0, 3));
  }
  function headshot(person, name, cls, nbaId) {
    var lg = NFL ? "nfl" : NHL ? null : "nba";
    var ini = (name || "").split(" ").map(function (w) { return w[0]; }).slice(0, 2).join("");
    var box = h("span", { class: cls || "lv-hs" }, h("span", { class: "lv-hs-i" }, ini));
    var src = lg && person && person !== "-1" ? "https://a.espncdn.com/i/headshots/" + lg + "/players/full/" + person + ".png"
      : lg === "nba" && nbaId ? "https://cdn.nba.com/headshots/nba/latest/260x190/" + nbaId + ".png" : null;   // before tip-off we only have his NBA id
    if (src) {
      var img = h("img", { src: src, alt: "", loading: "lazy", referrerpolicy: "no-referrer" });
      img.onerror = function () { img.remove(); };
      box.appendChild(img);
    }
    return box;
  }
  // ---- watching: NBA.com won't play inside another page (it forbids framing, and League Pass is copy-protected),
  // so a game opens in its own Chrome window docked to the right of the screen. You sign in to NBA.com in
  // Chrome yourself, once; Chrome remembers it. SGNL never sees the login.
  var WATCH_KEY = "watch-nba";
  function watchLinked() { try { return localStorage.getItem(WATCH_KEY) === "1"; } catch (e) { return false; } }
  function watchUrl(g) {
    var gl = g.live || {};
    if (NFL || NHL || !gl.away || !gl.home || !/^\d{10}$/.test(String(g.gid))) return null;
    return "https://www.nba.com/game/" + gl.away.toLowerCase() + "-vs-" + gl.home.toLowerCase() + "-" + g.gid;
  }
  // Opens in Google Chrome (where NBA TV is signed in) through the app on this computer; falls back to a window
  // in this browser when Chrome isn't installed or SGNL is open through a share link.
  function openWatch(url) {
    var sw = window.screen.availWidth || 1600, sh = window.screen.availHeight || 900;
    var w = Math.round(Math.min(1280, Math.max(720, sw * 0.5))), hh = Math.round(Math.min(sh, w * 9 / 16 + 140));
    var left = (window.screen.availLeft || 0) + sw - w, top = window.screen.availTop || 0;
    function here() {
      var win = window.open(url, "sgnl-watch", "popup=yes,width=" + w + ",height=" + hh + ",left=" + left + ",top=" + top);
      if (win) win.focus();
    }
    if (!/^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname)) return here();
    api("/api/watch", { method: "POST", headers: { "X-Signals-Trade": "1" }, body: { url: url, w: w, h: hh, x: left, y: top } })
      .then(function (r) { if (!r || !r.ok) here(); }, here);
  }
  function linkWatch() {
    openWatch("https://www.nba.com/watch/league-pass-stream");
    try { localStorage.setItem(WATCH_KEY, "1"); } catch (e) {}
    renderStep();
  }
  function unlinkWatch() { try { localStorage.removeItem(WATCH_KEY); } catch (e) {} renderStep(); }
  // The SGNL Chrome extension makes NBA.com's fullscreen button fill the Chrome window, not the monitor.
  // It's only for the computer running SGNL (the folder lives there), so not shown on a share link.
  var EXT_KEY = "watch-ext";
  function extDone() { try { return localStorage.getItem(EXT_KEY) === "1"; } catch (e) { return false; } }
  function isLocalPage() { return /^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname); }
  function showExtension() {
    lv.ext = { open: true, msg: null };
    renderStep();
    api("/api/watch/extension", { method: "POST", headers: { "X-Signals-Trade": "1" } })
      .then(function (r) { lv.ext.path = r.path; if (!r.ok) lv.ext.msg = r.message; },
        function (e) { lv.ext.msg = e.message; })
      .then(renderStep);
  }
  function extPanel() {
    if (!lv.ext || !lv.ext.open) return null;
    function copy(text) { return function () { try { navigator.clipboard.writeText(text); } catch (e) {} }; }
    return h("div", { class: "lv-ext" },
      h("b", null, "Make NBA.com fullscreen fit the Chrome window"),
      h("ol", null,
        h("li", null, "In Chrome, go to ", h("code", null, "chrome://extensions"), " ",
          h("button", { type: "button", class: "link-btn", onclick: copy("chrome://extensions") }, "copy")),
        h("li", null, "Turn on ", h("b", null, "Developer mode"), " (top right)."),
        h("li", null, "Click ", h("b", null, "Load unpacked"), " and pick the folder that just opened",
          lv.ext.path ? h("span", null, ": ", h("code", null, lv.ext.path), " ",
            h("button", { type: "button", class: "link-btn", onclick: copy(lv.ext.path) }, "copy")) : null, ".")),
      h("p", { class: "muted small" }, "Then NBA.com's fullscreen button fills the window; Esc or the button again brings it back. " +
        "It only runs on NBA.com, and it reads and sends nothing."),
      lv.ext.msg ? h("p", { class: "muted small" }, lv.ext.msg) : null,
      h("div", null,
        h("button", { type: "button", class: "lv-link on", onclick: function () { try { localStorage.setItem(EXT_KEY, "1"); } catch (e) {} lv.ext.open = false; renderStep(); } }, "Done"),
        " ", h("button", { type: "button", class: "link-btn", onclick: function () { lv.ext.open = false; renderStep(); } }, "close")));
  }
  function tvLine(gl) {
    var tv = gl && gl.tv; if (!tv) return null;
    var lp = /league pass/i, all = [].concat(tv.national || [], tv.away || [], tv.home || []);
    function local(xs) { return (xs || []).filter(function (x) { return !lp.test(x); })[0]; }
    var n = (tv.national || []).filter(function (x) { return !lp.test(x); }).concat([local(tv.away), local(tv.home)].filter(Boolean));
    if (all.some(function (x) { return lp.test(x); })) n.push("League Pass");
    n = n.filter(function (x, i) { return n.indexOf(x) === i; });
    return n.length ? n.join(" · ") : null;
  }
  function watchBtn(g, big) {
    var url = watchUrl(g); if (!url) return null;
    var st = g.live ? g.live.status : 1;
    return h("button", { type: "button", class: "lv-watch" + (big ? " big" : "") + (st === 2 ? " on" : ""),
      title: watchLinked() ? "Watch on NBA.com in a window beside SGNL" : "Open the game on NBA.com in a window beside SGNL (sign in there with your League Pass / NBA TV account)",
      onclick: function (ev) { ev.stopPropagation(); openWatch(url); lv.game = g.gid; renderStep(); } },
      h("span", { class: "lv-watch-i", "aria-hidden": "true" }, "▶"), st === 3 ? "Replay" : "Watch");
  }
  function lastName(n) { return (n || "").split(" ").slice(1).join(" ") || n || ""; }

  function livePage() {
    loadLive(false);
    if (!board.liveTimer) pollLive();
    if (!board.hold && !board.holdBusy) loadHoldings();
    var wrap = h("div", { class: "page live-page" });
    var L = board.live;
    if (lv.err && !lv.data) { wrap.appendChild(h("div", { class: "empty" }, lv.err)); return wrap; }
    if (!lv.data && !board.today) { wrap.appendChild(h("div", { class: "empty" }, "Loading your positions…")); return wrap; }
    var G = liveGroups();
    var g0 = lv.game && G.games.filter(function (g) { return g.gid === lv.game; })[0];
    if (lv.game && !g0) lv.game = null;
    // units: expected now vs pregame, and what's already settled
    var tot = { now: 0, pre: 0, won: 0, open: 0, settled: 0 };
    G.entries.forEach(function (e) {
      var now = entryEV(e), pre = entryEV(e, "*");
      if (now != null) tot.now += now;
      if (pre != null) tot.pre += pre;
      if (e.result === "cashout" && e.cashout != null) { tot.won += e.cashout - 1; tot.settled++; }
      else if (e.result === "hit" || e.result === "miss") { tot.won += e.result === "hit" ? dec(e.american_odds) - 1 : -1; tot.settled++; }
      else if (e.result == null) tot.open++;
    });
    var nLive = G.games.filter(function (g) { return g.live && g.live.status === 2; }).length;
    var nFinal = G.games.filter(function (g) { return g.live && g.live.status === 3; }).length;
    var chg = tot.now - tot.pre;
    wrap.appendChild(h("section", { class: "lv-hero" },
      courtArt(),
      h("div", { class: "lv-hero-l" },
        h("div", { class: "lv-hero-k" }, h("i", { class: "live-dot" + (nLive ? "" : " off") }), nLive ? nLive + " live" : "Game night", " · ", (NFL ? "NFL" : NHL ? "NHL" : "NBA")),
        h("h1", { class: "lv-hero-t" }, "Live"),
        h("div", { class: "lv-hero-s" }, G.games.length + " game" + (G.games.length > 1 ? "s" : "") + " with your picks" +
          (nFinal ? " · " + nFinal + " final" : "") + " · updates every 15 s")),
      h("div", { class: "lv-hero-r" },
        h("div", { class: "lv-big " + uCls(tot.now), title: "Expected units across tonight's positions at 1u each: settled ones at what they paid, open ones from each leg's live chance (its pace so far blended with the model)" },
          h("b", null, fmtU(tot.now)), h("span", null, "live estimate")),
        h("div", { class: "lv-mini" },
          h("span", null, "Pregame ", h("b", null, fmtU(tot.pre))),
          h("span", { class: uCls(chg) }, "Since tip ", h("b", null, fmtU(chg))),
          h("span", null, "Settled ", h("b", { class: uCls(tot.won) }, fmtU(tot.won)), h("span", { class: "muted" }, " · " + tot.settled + " done, " + tot.open + " open"))),
        NFL || NHL ? null : watchLinked()
          ? h("span", { class: "lv-link on" }, "▶ NBA League Pass linked", h("button", { type: "button", class: "link-btn", title: "Forget it on this computer (sign out on NBA.com itself)", onclick: unlinkWatch }, "unlink"))
          : h("button", { type: "button", class: "lv-link", title: "Opens NBA.com in a window beside SGNL. Sign in there with your League Pass / NBA TV account; your browser remembers it. SGNL never sees your login.",
              onclick: linkWatch }, "▶ Link NBA League Pass / NBA TV"),
        NFL || NHL || !isLocalPage() ? null : h("button", { type: "button", class: "lv-link" + (extDone() ? " on" : ""),
          title: "NBA.com's fullscreen button fills the Chrome window instead of the whole screen", onclick: showExtension },
          extDone() ? "⤢ Windowed fullscreen on · setup" : "⤢ Make fullscreen fit the window"))));
    wrap.appendChild(extPanel() || document.createTextNode(""));
    if (L && L.error) wrap.appendChild(h("p", { class: "muted small" }, L.error));
    if (L && L.note) wrap.appendChild(h("p", { class: "muted small" }, L.note));
    if (!G.games.length) { wrap.appendChild(h("div", { class: "empty" }, h("strong", null, "No positions tonight"), "Take a position on the Signal sheet and it shows up here once the game starts.")); return wrap; }
    if (g0) { wrap.appendChild(liveGameView(g0, G.entries)); return wrap; }
    var grid = h("div", { class: "lv-tiles" });
    G.games.forEach(function (g) { grid.appendChild(liveTile(g, G.entries)); });
    wrap.appendChild(grid);
    wrap.appendChild(h("div", { class: "lv-tix" }, G.entries.map(function (e) {
      var u = entryUnits(e), ev = entryEV(e);
      return h("button", { type: "button", class: "lv-tk", title: "Go to this position", onclick: function () { goToEntry(e.id); } },
        h("span", { class: "lv-tk-n" }, e.kind === "parlay" ? (e.name || e.n_legs + "-leg parlay") : (e.legs[0].player_name + " " + bet(e.legs[0], "O ", marketShort))),
        entryStatus(e),
        e.result == null && ev != null ? h("span", { class: "lv-tk-u " + uCls(ev), title: "Live estimate at 1u" }, "est " + fmtU(ev)) : u ? h("span", { class: "lv-tk-u " + u.cls }, u.big) : null);
    })));
    return wrap;
  }
  function courtArt() {
    return s("svg", { class: "lv-court", viewBox: "0 0 600 200", preserveAspectRatio: "xMidYMid slice", "aria-hidden": "true" },
      s("g", { fill: "none", stroke: "currentColor", "stroke-width": "2" },
        s("line", { x1: 300, y1: 0, x2: 300, y2: 200 }),
        s("circle", { cx: 300, cy: 100, r: 44 }), s("circle", { cx: 300, cy: 100, r: 14 }),
        s("rect", { x: 0, y: 62, width: 112, height: 76 }), s("rect", { x: 488, y: 62, width: 112, height: 76 }),
        s("path", { d: "M112 62 A38 38 0 0 1 112 138" }), s("path", { d: "M488 62 A38 38 0 0 0 488 138" }),
        s("path", { d: "M0 12 L64 12 A150 150 0 0 1 64 188 L0 188" }), s("path", { d: "M600 12 L536 12 A150 150 0 0 0 536 188 L600 188" })));
  }
  function gameClock(g) {
    if (!g.live) return "Not started";
    return g.live.status === 1 ? String(g.live.text || "").replace(/^\d+\/\d+\s*-\s*/, "").replace(/\s*E[SD]T$/, " ET") : g.live.text;
  }
  function gameSides(g) {
    var gl = g.live || {};
    return { gl: gl, st: g.live ? gl.status : 1, away: gl.away || g.teams[1] || "", home: gl.home || g.teams[0] || "" };
  }
  // Players on your picks in this game: one chip each, with how he's doing on his pick(s) and whether he's on the floor
  function gamePlayers(g) {
    var by = {}, out = [];
    g.list.forEach(function (p) {
      var pid = p.l.player_id, x = by[pid];
      if (!x) { x = by[pid] = { pid: pid, name: p.l.player_name, person: p.r && p.r.person, picks: [], r: p.r }; out.push(x); }
      x.picks.push(p);
      if (!x.person && p.r && p.r.person) x.person = p.r.person;
    });
    return out;
  }
  function pickTally(p) {
    var l = p.l, r = p.r || {}, u = isUnder(l);
    var v = r.value != null ? r.value : l.actual;
    var lines = p.lines.slice().sort(function (a, b) { return a - b; });
    var st = l.result === "hit" || r.state === "cleared" ? "good" : l.result === "miss" || r.state === "dead" ? "bad" :
      r.status === "live" ? (paceCls(r.state, r.proj, u ? l.line : lines[lines.length - 1], u) || "pace") : "";
    var txt = YES_NO[l.market] ? (u ? "No " : "") + marketShort(l.market) + (r.parts ? " " + dblInfo(r.parts, l.market, u).tens + "/" + (l.market === "td3" ? 3 : 2) : "")
      : (v != null ? fmtNum(v) + "/" : "") + (u ? "U" : "") + lines.join("·") + " " + marketShort(l.market);
    return { cls: st, txt: txt };
  }
  function liveTile(g, entries) {
    var S = gameSides(g), gl = S.gl, st = S.st, imp = gameImpact(g.gid, entries);
    var aw = gl.away_score, hm = gl.home_score;
    var lead = st >= 2 && aw != null && hm != null ? (aw > hm ? "away" : hm > aw ? "home" : null) : null;
    function team(side, abbr, score) {
      var t = gl.teams && gl.teams[side];
      return h("div", { class: "lv-tm" + (lead === side ? " lead" : "") },
        teamLogo(gl, side, abbr),
        h("span", { class: "lv-tm-n" }, h("b", null, abbr), t && t.record ? h("small", null, t.record) : null),
        h("span", { class: "lv-tm-s" }, st >= 2 && score != null ? String(score) : ""));
    }
    var players = gamePlayers(g);
    function go() { lv.game = g.gid; lv.gtab = lv.gtab || "pbp"; window.scrollTo({ top: 0 }); renderStep(); }
    return h("div", { role: "button", tabindex: "0", class: "lv-tile" + (st === 2 ? " live" : st === 3 ? " final" : " pre"),
        "aria-label": S.away + " at " + S.home + ": open play-by-play and box score",
        style: { "--ta": teamCol(gl, "away"), "--th": teamCol(gl, "home") },
        onclick: go, onkeydown: function (ev) { if ((ev.key === "Enter" || ev.key === " ") && ev.target === ev.currentTarget) { ev.preventDefault(); go(); } } },
      h("span", { class: "lv-tile-band", "aria-hidden": "true" }),
      h("div", { class: "lv-tile-top" },
        h("span", { class: "lv-st" + (st === 2 ? " on" : "") }, st === 2 ? h("i", { class: "live-dot" }) : null, gameClock(g)),
        h("span", { class: "lv-imp " + uCls(imp.u), title: "What this game has done to your expected units since tip-off, across the " + imp.n + " ticket" + (imp.n > 1 ? "s" : "") + " it's on" },
          st === 1 ? h("span", { class: "muted" }, imp.n + " ticket" + (imp.n > 1 ? "s" : "")) : fmtU(imp.u))),
      team("away", S.away, aw), team("home", S.home, hm),
      h("div", { class: "lv-ppl" }, players.map(function (x) {
        var on = x.r && x.r.status === "live" ? x.r.on_court : null;
        return h("span", { class: "lv-pp" },
          headshot(x.person, x.name, null, x.pid),
          on != null ? h("i", { class: "lv-on " + (on ? "in" : "out"), title: on ? "On the floor" : "On the bench" }, on ? "IN" : "BENCH") : null,
          h("span", { class: "lv-pp-t" }, h("b", null, lastName(x.name)),
            x.picks.map(function (p) { var t = pickTally(p); return h("span", { class: "lv-pp-v " + t.cls }, t.txt); })));
      })),
      h("div", { class: "lv-tile-foot" },
        watchBtn(g),
        tvLine(gl) ? h("span", { class: "lv-tv", title: "Where it's on TV" }, tvLine(gl)) : null,
        h("span", { class: "lv-tile-go", "aria-hidden": "true" }, "Play-by-play & box score ›")));
  }
  function liveGameView(g, entries) {
    var S = gameSides(g), gl = S.gl, st = S.st, imp = gameImpact(g.gid, entries);
    var players = gamePlayers(g), mine = {};
    players.forEach(function (x) {
      if (!x.person) return;
      var stats = {};
      x.picks.forEach(function (p) { (MK_STATS[p.l.market] || []).forEach(function (k) { stats[k] = 1; }); });
      mine[x.person] = { name: lastName(x.name), stats: stats };
    });
    var tab = lv.gtab || "pbp";
    var box = h("div", { class: "lv-gv" + (st === 2 ? " live" : ""), style: { "--ta": teamCol(gl, "away"), "--th": teamCol(gl, "home") } },
      h("div", { class: "lv-gv-nav" },
        h("button", { type: "button", class: "btn btn-sm", onclick: function () { lv.game = null; renderStep(); } }, "‹ All games"),
        watchBtn(g, true),
        tvLine(gl) ? h("span", { class: "lv-tv" }, "TV: " + tvLine(gl)) : null,
        h("span", { class: "spacer" }),
        h("span", { class: "lv-imp big " + uCls(imp.u), title: "What this game has done to your expected units since tip-off" },
          st === 1 ? "Not started" : fmtU(imp.u) + " from this game"),
        h("span", { class: "muted small" }, " · on " + imp.n + " ticket" + (imp.n > 1 ? "s" : ""))),
      h("div", { class: "lv-sb" },
        h("div", { class: "lv-sb-t away" }, teamLogo(gl, "away", S.away, "lv-logo-xl"),
          h("div", null, h("b", null, (gl.teams && gl.teams.away && gl.teams.away.name) || S.away), h("small", null, (gl.teams && gl.teams.away && gl.teams.away.record) || ""))),
        h("div", { class: "lv-sb-m" },
          h("div", { class: "lv-sb-s" }, st >= 2 ? String(gl.away_score != null ? gl.away_score : "") : "", h("span", null, st >= 2 ? "–" : "vs"), st >= 2 ? String(gl.home_score != null ? gl.home_score : "") : ""),
          h("div", { class: "lv-st" + (st === 2 ? " on" : "") }, st === 2 ? h("i", { class: "live-dot" }) : null, gameClock(g))),
        h("div", { class: "lv-sb-t home" },
          h("div", null, h("b", null, (gl.teams && gl.teams.home && gl.teams.home.name) || S.home), h("small", null, (gl.teams && gl.teams.home && gl.teams.home.record) || "")),
          teamLogo(gl, "home", S.home, "lv-logo-xl"))),
      h("div", { class: "lv-ppl lv-ppl-row" }, players.map(function (x) {
        var on = x.r && x.r.status === "live" ? x.r.on_court : null;
        return h("span", { class: "lv-pp" }, headshot(x.person, x.name, null, x.pid),
          on != null ? h("i", { class: "lv-on " + (on ? "in" : "out") }, on ? "IN" : "BENCH") : null,
          h("span", { class: "lv-pp-t" }, h("b", null, lastName(x.name)),
            x.picks.map(function (p) { var t = pickTally(p); return h("span", { class: "lv-pp-v " + t.cls }, t.txt); })));
      })),
      h("div", { class: "lv-tabs", role: "tablist" }, [["pbp", "Play-by-play"], ["box", "Box score"], ["picks", "My picks"]].map(function (t) {
        return h("button", { type: "button", role: "tab", class: "lv-tab" + (tab === t[0] ? " on" : ""), "aria-selected": String(tab === t[0]),
          onclick: function () { lv.gtab = t[0]; renderStep(); } }, t[1]);
      })));
    if (tab === "box") box.appendChild(liveBox(gl, S, mine));
    else if (tab === "picks") box.appendChild(h("div", { class: "lv-picks" }, g.list.map(function (p) { return livePickRow(p, gl); })));
    else box.appendChild(livePbp(gl, st, mine));
    return box;
  }
  function livePbp(gl, st, mine) {
    var plays = gl && gl.plays ? gl.plays.slice().reverse() : [];
    if (!plays.length) return h("p", { class: "muted lv-pad" }, st === 2 ? "Play-by-play is loading…" : st === 3 ? "Final." : "Starts when the game tips.");
    var side = {};
    ["away", "home"].forEach(function (k) { ((gl.box || {})[k] || []).forEach(function (p) { side[p.id] = k; }); });
    return h("div", { class: "lv-feed" }, plays.map(function (pl) {
      var chg = pl.chg || [];
      var hit = chg.some(function (c) { return mine[c.a] && mine[c.a].stats[c.s]; });
      var his = !hit && (pl.ath || []).some(function (a) { return mine[a]; });
      var sd = (pl.ath && side[pl.ath[0]]) || null;
      return h("div", { class: "lv-fr" + (hit ? " mine" : his ? " his" : "") + (pl.scoring ? " score" : ""), style: sd ? { "--tc": "var(--t" + (sd === "away" ? "a" : "h") + ")" } : null },
        h("span", { class: "lv-fr-c" }, pl.clock || ""),
        h("span", { class: "lv-fr-t" }, pl.text),
        chg.length ? h("span", { class: "lv-fr-x" }, chg.map(function (c) {
          var m = mine[c.a] && mine[c.a].stats[c.s];
          return h("span", { class: "lv-chip" + (m ? " mine" : "") }, (c.n || "") + " ", h("b", null, c.t + " " + (STAT_LBL[c.s] || c.s)),
            h("span", { class: "lv-chip-d" }, " +" + c.d));
        })) : null,
        pl.scoring && pl.score ? h("span", { class: "lv-fr-s" }, pl.score) : null);
    }));
  }
  function liveBox(gl, S, mine) {
    var bx = gl && gl.box;
    if (!bx || (!(bx.away || []).length && !(bx.home || []).length)) return h("p", { class: "muted lv-pad" }, S.st === 1 ? "The box score shows once the game tips." : "Box score is loading…");
    var cols = [["min", "MIN"], ["pts", "PTS"], ["reb", "REB"], ["ast", "AST"], ["tp", "3PT"], ["fg", "FG"], ["ft", "FT"], ["stl", "STL"], ["blk", "BLK"], ["to", "TO"], ["pf", "PF"], ["pm", "+/-"]];
    var tpk = { tp: "3pm" };
    function table(side, abbr) {
      var rows = bx[side] || [];
      var t = gl.teams && gl.teams[side];
      return h("div", { class: "lv-bx", style: { "--tc": teamCol(gl, side) } },
        h("div", { class: "lv-bx-h" }, teamLogo(gl, side, abbr, "lv-logo-sm"), h("b", null, (t && t.name) || abbr),
          h("span", { class: "muted" }, " " + (side === "away" ? gl.away_score : gl.home_score))),
        h("div", { class: "lv-bx-w" }, h("table", { class: "lv-bt" },
          h("thead", null, h("tr", null, h("th", null, "Player"), cols.map(function (c) { return h("th", null, c[1]); }))),
          h("tbody", null, rows.map(function (p, i) {
            var m = mine[p.id];
            return h("tr", { class: (m ? "mine" : "") + (p.dnp ? " dnp" : "") + (i === 5 ? " bench1" : "") },
              h("td", { class: "lv-bt-n" }, p.on && S.st === 2 ? h("i", { class: "lv-dot-on", title: "On the floor" }) : null,
                h("span", null, p.short || p.name), p.pos ? h("small", null, " " + p.pos) : null),
              p.dnp ? h("td", { class: "muted", colspan: cols.length }, "DNP") :
                cols.map(function (c) {
                  var k = tpk[c[0]] || c[0];
                  return h("td", { class: m && m.stats[k] ? "hot" : "" }, p[c[0]] == null ? "" : String(p[c[0]]));
                }));
          })))));
    }
    return h("div", { class: "lv-bxs" }, table("away", S.away), table("home", S.home));
  }
  function livePickRow(p, gl) {
    var l = p.l, e0 = p.tix[0].e, open = lv.open === p.key;
    var row = h("div", { class: "lv-pick" + (open ? " open" : ""), "data-pick": p.key },
      h("button", { type: "button", class: "lv-pick-b", "aria-expanded": String(open), onclick: function () { lv.open = open ? null : p.key; renderStep(); } },
        h("span", { class: "lv-pick-n" }, h("strong", null, l.player_name), " ",
          h("span", { class: "muted" }, YES_NO[l.market] ? bet(l, "O ", marketShort) : (isUnder(l) ? "U " : "O ") + p.lines.slice().sort(function (a, b) { return a - b; }).join(" / ") + " " + marketShort(l.market))),
        h("span", { class: "lv-pick-t muted small" }, p.tix.length + " ticket" + (p.tix.length > 1 ? "s" : "") + " ▾")),
      liveCell(e0, l),
      open ? livePickDetail(p, gl) : null);
    return row;
  }
  function livePickDetail(p, gl) {
    var l = p.l, r = p.r || {};
    var single = p.tix.filter(function (t) { return t.e.kind !== "parlay"; })[0];
    var mkt = single && single.e.book_fair != null ? single.e.book_fair : l.over_odds != null ? 1 / dec(l.over_odds) : null;
    var edge = l.our_chance != null && mkt != null ? l.our_chance - mkt : null;
    var his = gl && gl.plays && r.person ? gl.plays.filter(function (pl) { return pl.ath && pl.ath.indexOf(r.person) >= 0; }).slice(-5).reverse() : [];
    return h("div", { class: "lv-det" },
      h("div", { class: "lv-det-a" },
        h("span", null, "Model ", h("b", null, fmtPct(l.our_chance))), h("span", null, "Market ", h("b", null, fmtPct(mkt))),
        edge != null ? h("span", { class: edge > 0 ? "pos" : "neg" }, (edge > 0 ? "+" : "−") + Math.abs(edge * 100).toFixed(1) + " pts edge") : null,
        l.over_odds != null ? h("span", { class: "muted" }, (l.estimated ? "est. " : "") + fmtOdds(l.over_odds)) : null,
        h("span", { class: "spacer" }),
        h("button", { type: "button", class: "btn btn-sm", onclick: function (ev) { ev.stopPropagation(); openPosition(p.tix[0].e, l); } }, "Full analysis ›")),
      h("div", { class: "lv-det-h" }, "What you have on it"),
      p.tix.map(function (t) {
        var e = t.e, u = entryUnits(e), hd = e.kind === "parlay" ? parlayHold(e) : holdFor(e, t.l, t.l.idx);
        return h("div", { class: "lv-tkd" },
          h("button", { type: "button", class: "link-btn lv-tkd-n", title: "Go to this position", onclick: function () { goToEntry(e.id); } },
            e.kind === "parlay" ? (e.name || e.n_legs + "-leg parlay") + " · " + e.n_legs + " legs" : "Single",
            h("span", { class: "muted" }, " " + (e.american_odds != null ? fmtOdds(e.american_odds) : "") + " · model " + fmtPct(e.our_chance))),
          entryStatus(e),
          u ? h("span", { class: "lv-tk-u " + u.cls, title: u.sub }, u.big, h("span", { class: "muted small" }, " " + u.sub)) : null,
          hd ? holdingStrip(hd) : null);
      }),
      his.length ? h("div", { class: "lv-det-h" }, "His last plays") : null,
      his.map(function (pl) { return h("div", { class: "lv-pl his" }, h("span", { class: "lv-pl-c" }, pl.clock || ""), h("span", { class: "lv-pl-t" }, pl.text)); }));
  }

  // Jump to one position on the Positions page and highlight it.
  function goToEntry(eid) {
    board.target = eid;
    if (board.period !== "today") { board.period = "today"; board.data = null; board.key = null; }
    setStep(ST.pos);
    focusEntry();
  }
  function focusEntry(tries) {
    if (board.target == null) return;
    var el = document.getElementById("pos-" + board.target);
    if (!el) { if ((tries || 0) < 40) setTimeout(function () { focusEntry((tries || 0) + 1); }, 150); return; }
    board.target = null;
    // let the page settle (tab switch + data load) before scrolling, or the scroll gets cut short
    var id = el.id;
    function center(hl) {
      var cur = document.getElementById(id); if (!cur) return;
      var r = cur.getBoundingClientRect();
      if (!hl && r.top > 60 && r.bottom < window.innerHeight) return;   // already in view
      window.scrollTo({ top: window.scrollY + r.top - Math.max(80, (window.innerHeight - r.height) / 2), behavior: hl ? "smooth" : "auto" });
      if (hl) { cur.classList.remove("hl"); void cur.offsetWidth; cur.classList.add("hl"); }
    }
    setTimeout(function () { center(true); }, 350);
    setTimeout(function () { center(false); }, 1300);   // a live re-render can knock the first scroll off
  }
  function liveLeg(e, l) { return board.live && board.live.legs ? board.live.legs[e.id + "|" + l.idx] : null; }
  function liveGame(l) { return board.live && board.live.games ? board.live.games[l.game_id] : null; }

  function slateParam() { return state.date || state.slateDate || ""; }
  function loadBoardToday(force) {
    var k = slateParam();
    if (!force && board.todayKey === k) return;
    board.todayKey = k;
    api("/api/board?period=day" + (k ? "&date=" + k : "")).then(function (d) {
      board.today = d.entries || [];
      render();
    }, function () { board.today = board.today || []; });
  }
  // Your Kalshi holdings behind each board leg (this computer only; quietly empty otherwise).
  function loadHoldings() {
    if (board.holdBusy) return;
    board.holdBusy = true;
    api("/api/kalshi/holdings?" + boardQuery()).then(function (r) { board.hold = r; board.holdErr = null; },
      function (e) { board.holdErr = e.message; })
      .then(function () { board.holdBusy = false; if ((state.step === ST.pos || state.step === ST.live) && !document.hidden) { safeRender(); focusEntry(); } });
  }
  function holdFor(e, l, i) {
    var hs = board.hold && board.hold.holdings;
    return hs ? hs[e.id + ":" + (l.idx != null ? l.idx : i)] : null;
  }
  function parlayHold(e) { var hs = board.hold && board.hold.holdings; return hs && e.kind === "parlay" ? hs[e.id + ":parlay"] : null; }
  function money(v) { return (v < 0 ? "−$" : "$") + Math.abs(v).toFixed(2); }
  // One quiet line per holding: what you hold, what you paid, where it is now, P&L. The rest is in the hover.
  function holdingStrip(hd) {
    var pnl = hd.pnl, pct = hd.cost > 0 && pnl != null ? pnl / hd.cost : null;
    var cls = pnl == null ? "" : pnl > 0.004 ? "pos" : pnl < -0.004 ? "neg" : "";
    var pays = money(hd.contracts) + " if it " + (hd.side === "NO" ? "misses" : "hits");
    var tip = "Kalshi: " + fmtNum(hd.contracts, 0) + " " + hd.side + ", cost " + money(hd.cost) +
      (hd.avg_price != null ? ", bought at " + cents(hd.avg_price) + " (" + centsOdds(hd.avg_price) + ")" : "") +
      (hd.parlay ? ". Parlays have no live price; settles after the games" :
        (hd.now != null ? ". Bid now " + cents(hd.now) : "") + (hd.last != null ? ", last " + cents(hd.last) : "") +
        (hd.value != null ? ". Worth " + money(hd.value) + " now" : "")) + ". Pays " + pays + ".";
    return h("div", { class: "kh", title: tip },
      h("span", { class: "kh-tag" }, "K"),
      h("span", { class: "kh-v" }, fmtNum(hd.contracts, 0) + " " + hd.side),
      hd.avg_price != null ? h("span", { class: "kh-s" }, "@ " + cents(hd.avg_price) + (!hd.parlay && hd.now != null ? " → " + cents(hd.now) : "")) : null,
      hd.parlay ? h("span", { class: "kh-s" }, "pays " + money(hd.contracts))
        : h("span", { class: "kh-pl " + cls }, pnl != null ? (pnl > 0 ? "+" : "") + money(pnl) + (pct != null ? " (" + (pct > 0 ? "+" : pct < 0 ? "−" : "") + Math.abs(Math.round(pct * 100)) + "%)" : "") : "—"));
  }

  function boardQuery() {
    return "period=" + board.period + (board.period === "day" && board.date ? "&date=" + board.date : "") +
      (board.period === "last" ? "&days=" + board.days : "");
  }
  function loadBoard(force) {
    var key = boardQuery();
    if (!force && (board.key === key || board.loading)) return;
    board.loading = true; board.error = null; board.key = key;
    api("/api/board?" + boardQuery()).then(function (d) {
      board.data = d;
      loadHoldings();
    }, function (e) { board.error = e.message; })
      .then(function () { board.loading = false; if (state.step === ST.pos || state.step === ST.track) { renderStep(); focusEntry(); } });
  }
  function boardChanged() { board.key = null; lv.at = 0; loadBoardToday(true); if (state.step === ST.pos || state.step === ST.track) loadBoard(true); }

  function boardLeg(l) {
    var e = l.edge || {};
    return { player_id: l.player_id, player_name: l.player_name || l.player_name_raw, game_id: l.game_id,
      team_abbr: l.team_abbr, opp_abbr: l.opp_abbr, market: l.market, line: l.line, over_odds: l.over_odds,
      est_odds: e.est_odds, is_alt: !!l.is_alt, our_chance: e.our_chance, edge_tier: l.edge_tier, mismatch: l.mismatch,
      side: isUnder(l) ? "under" : "over" };
  }
  function boardSingle(l) {
    return (board.today || []).filter(function (x) {
      var g = x.legs[0];
      return x.kind === "single" && g && g.player_id === l.player_id && g.market === l.market && g.line === l.line && isUnder(g) === isUnder(l);
    })[0] || null;
  }
  function addToBoard(kind, legs, name, busyKey) {
    board.busy[busyKey] = true; render();
    api("/api/board", { method: "POST", body: { kind: kind, name: name || null, date: slateParam() || null, legs: legs.map(boardLeg) } })
      .then(function (r) { showNotice(r.ok ? [h("strong", null, "Added to positions: "), r.message.replace(/^Added /, "").replace(/ to your board\.$/, "")] : r.message, !r.ok); },
        function (e) { showNotice("Couldn't take that position: " + e.message, true); })
      .then(function () { delete board.busy[busyKey]; boardChanged(); render(); });
  }
  function removeFromBoard(id) {
    board.busy["rm" + id] = true; render();
    api("/api/board/" + id, { method: "DELETE" }).then(function (r) { if (!r.ok) showNotice(r.message, true); },
      function (e) { showNotice("Couldn't remove it: " + e.message, true); })
      .then(function () { delete board.busy["rm" + id]; boardChanged(); render(); });
  }

  function boardButton(leg) {
    var on = boardSingle(leg), k = "s|" + legKey(leg) + "|" + leg.line;
    return h("button", { type: "button", class: "btn btn-sm board-btn" + (on ? " added" : ""), disabled: !!board.busy[k] || !!(on && on.locked),
      title: on ? (on.locked ? "Game has started; it stays on the record" : "You hold this position. Click to close it.") : "Take a position: freeze this signal at tonight's price and track it",
      onclick: function (e) { e.stopPropagation(); if (on) removeFromBoard(on.id); else addToBoard("single", [leg], null, k); } },
      board.busy[k] ? "…" : on ? "✓ Pos" : "+ Pos");
  }
  function boardParlayButton(legs, name, cls) {
    var k = "p|" + legs.map(function (l) { return legKey(l) + "|" + l.line; }).join(",");
    var sig = legs.map(function (l) { return l.player_id + "|" + l.market + "|" + l.line; }).sort().join(",");
    var on = (board.today || []).some(function (x) {
      return x.kind === "parlay" && x.legs.map(function (g) { return g.player_id + "|" + g.market + "|" + g.line; }).sort().join(",") === sig;
    });
    return h("button", { type: "button", class: "btn btn-sm " + (cls || "") + (on ? " added" : ""), disabled: !!board.busy[k] || on || legs.length < 2,
      title: on ? "You already hold this exact parlay" : "Take a position on this parlay: frozen at tonight's price and tracked",
      onclick: function () { addToBoard("parlay", legs, name, k); } },
      board.busy[k] ? "…" : on ? "✓ In positions" : "Add to positions");
  }

  function entryStatus(e) {
    if (e.result === "cashout") return h("span", { class: "bd-res hit" }, "$ Cashed out");
    if (e.result === "hit") return h("span", { class: "bd-res hit" }, "✓ Hit");
    if (e.result === "miss") return h("span", { class: "bd-res miss" }, "✗ Miss");
    if (e.result === "void") return h("span", { class: "bd-res void" }, "Void");
    var kept = e.legs.filter(function (l) { return l.result !== "void"; });
    var rows = kept.map(function (l) { return liveLeg(e, l) || {}; });
    var live = rows.filter(function (r) { return r.state && r.state !== "waiting"; });
    if (rows.some(function (r) { return r.state === "dead"; })) return h("span", { class: "bd-res miss" }, "✗ Dead");
    if (rows.length && rows.every(function (r) { return r.state === "cleared"; })) return h("span", { class: "bd-res hit" }, "✓ Cashed");
    if (live.length) {
      var c = rows.filter(function (r) { return r.state === "cleared"; }).length;
      // Unders can't clear until the final: count the ones still below their line separately
      var ua = kept.filter(function (l, i) { return isUnder(l) && rows[i].state === "alive"; }).length;
      return h("span", { class: "bd-res live", title: ua ? ua + " Under" + (ua > 1 ? "s" : "") + " still below the line; they clear at the final" : null },
        h("i", { class: "live-dot" }), e.kind === "parlay" ? c + "/" + rows.length + " cleared" + (ua ? " · " + ua + " U holding" : "") : "Live");
    }
    return h("span", { class: "bd-res wait" }, e.locked ? "Live" : W.beforeTip);
  }

  // One leg's live line: current number vs the line, a progress bar, clock and pace.
  function liveCell(e, l) {
    var r = liveLeg(e, l), g = liveGame(l);
    if (!r || (l.result && r.status !== "live")) return legResult(l);   // settled early: keep the live bar until the final
    if (r.state === "out" || r.state === "dnp") return h("span", { class: "muted" }, r.state === "out" ? "Out" : "DNP");
    if (r.status === "pre") return h("span", { class: "muted small" }, g ? g.text : "waiting");
    var u = isUnder(l), v = r.value || 0, pct = Math.min(100, (v / Math.max(l.line, 0.5)) * 100);
    var cls = paceCls(r.state, r.proj, l.line, u);
    if (isDbl(l.market) && r.parts) {
      var di = dblInfo(r.parts, l.market, u);
      return h("span", { class: "lv " + (di.got ? (u ? "bad" : "good") : "pace") + (u ? " under" : ""), title: di.words + (g && g.score ? "\n" + g.score : "") },
        h("span", { class: "lv-num" }, (di.got ? (u ? "✗ " : "✓ ") : "") + di.tens + " / " + di.need + " in double digits"),
        h("span", { class: "lv-bar" }, h("span", { style: { width: di.pct + "%" } })),
        h("span", { class: "lv-meta muted small" }, di.line + (di.got ? "" : " · " + di.words.split(" · ")[1]) +
          " · " + (r.status === "live" && r.on_court ? "● " : "") + (g ? g.text : "")));
    }
    return h("span", { class: "lv " + cls + (u ? " under" : ""), title: (u ? "Under " + l.line + ": the bar is how much of the line he's used up. " : "") + (g && g.score ? g.score : "") },
      h("span", { class: "lv-num" }, (r.state === "cleared" ? "✓ " : r.state === "dead" ? "✗ " : "") + fmtNum(v) + " / " + (u ? "U " : "") + l.line),
      h("span", { class: "lv-bar" }, h("span", { style: { width: pct + "%" } })),
      h("span", { class: "lv-meta muted small" },
        (r.status === "live" && r.on_court ? "● " : "") + (g ? g.text : "") +
        (r.status === "live" && r.minutes != null ? " · " + Math.round(r.minutes) + " min" : "") +
        (u && r.state === "alive" ? " · " + fmtNum(l.line - v) + " to spare" : "") +
        (r.proj != null && r.state === "alive" ? " · " + paceWords(r.proj, l.line, u) : "")));
  }
  function legResult(l) {
    return l.result === "hit" ? h("span", { class: "rs-hit" }, "✓ " + fmtNum(l.actual))
      : l.result === "miss" ? h("span", { class: "rs-miss" }, "✗ " + fmtNum(l.actual))
      : l.result === "void" ? h("span", { class: "muted" }, "DNP") : h("span", { class: "muted" }, "waiting");
  }

  function boardCard(title, s, what, note) {
    if (!s.logged) return h("div", { class: "rs-card" }, h("div", { class: "rs-k" }, title), h("div", { class: "rs-v muted" }, "—"),
      h("div", { class: "rs-s" }, "None added yet."));
    if (!s.n) return h("div", { class: "rs-card" }, h("div", { class: "rs-k" }, title), h("div", { class: "rs-v" }, s.logged + " added"),
      h("div", { class: "rs-s" }, s.ungraded + " waiting on games" + (s.voids ? " · " + s.voids + " void" : "")));
    var usWin = s.diff > 0;
    return h("div", { class: "rs-card" },
      h("div", { class: "rs-k" }, title),
      h("div", { class: "rs-v" }, s.hits + " of " + s.n + " ",
        h("span", { class: "bd-units " + (s.units >= 0 ? "pos" : "neg") }, (s.units >= 0 ? "+" : "−") + Math.abs(s.units).toFixed(2) + "u")),
      h("div", { class: "rs-s" }, "Expected hits: model " + fmtNum(s.our_expected, 1) + ", market " + fmtNum(s.book_expected, 1) + ". " +
        (s.ungraded ? s.ungraded + " waiting. " : "") + (s.voids ? s.voids + " void. " : "")),
      h("div", { class: "rs-s" }, "Brier ", h("span", { class: "rs-us" + (usWin ? " best" : "") }, "model " + brierCell(s.our_brier)), " · ",
        h("span", { class: "rs-book" + (usWin ? "" : " best") }, "market " + brierCell(s.book_brier)),
        " · ", "$1 each: " + (s.roi >= 0 ? "+" : "") + fmtPct(s.roi, 1) + " " + what),
      note ? h("div", { class: "rs-s muted" }, note) : null);
  }

  // Positions open their analysis: the pick as of the slate it was taken on (NFL: that week's sheet)
  function openPosition(e, l) {
    openDrawer(Object.assign({}, l, { slate_date: e.slate_date }), l.mismatch || null);
  }

  // ------------------------------------------------------------------ Kalshi: order book + order ticket for a position
  var kx = { timer: null, leg: null, data: null, err: null, form: null, confirm: false, busy: false, msg: null, move: null };
  function cents(p) { return p == null ? "—" : Math.round(Number(p) * 100) + "¢"; }
  function centsOdds(p) { p = Number(p); return p > 0 && p < 1 ? fmtOdds(p >= .5 ? Math.round(-100 * p / (1 - p)) : Math.round(100 * (1 - p) / p)) : ""; }
  function openKalshi(e, l) {
    if (kx.timer) clearInterval(kx.timer);
    lastFocus = document.activeElement;
    kx.mode = "single"; kx.rfq = null;
    kx.leg = Object.assign({}, l, { slate_date: e.slate_date });
    kx.data = null; kx.err = null; kx.confirm = false; kx.msg = null; kx.busy = false; kx.move = null;
    kx.form = { action: "buy", count: 1, price: null, tif: "good_till_canceled", dollars: betDollars() };
    $("drawer").hidden = false; $("drawer-backdrop").hidden = false; document.body.style.overflow = "hidden";
    drawerToken++;
    var wrap = clear($("drawer-title-wrap"));
    wrap.appendChild(h("h2", { id: "drawer-title" }, l.player_name));
    wrap.appendChild(h("div", { class: "drawer-sub" }, l.team_abbr + " v " + l.opp_abbr + " · Kalshi"));
    wrap.appendChild(h("div", { class: "drawer-line" }, h("span", { class: "big" }, bet(l, "Over ", marketName)),
      h("span", { class: "muted small" }, (isUnder(l) ? "= NO on “" : "= YES on “") + (YES_NO[l.market] ? marketName(l.market) : Math.round(l.line + .5) + "+") + "”")));
    renderKalshi();
    loadKalshi();
    kx.timer = setInterval(function () { if (!document.hidden && !kx.busy && !kx.confirm && !(kx.move && kx.move.confirm)) loadKalshi(); }, 5000);
    $("drawer-close").focus();
  }
  // ---- Kalshi parlays: combo market + request-for-quote
  function openKalshiParlay(e) {
    if (kx.timer) clearInterval(kx.timer);
    lastFocus = document.activeElement;
    kx.mode = "parlay"; kx.entry = e; kx.leg = null;
    kx.data = null; kx.err = null; kx.confirm = false; kx.msg = null; kx.busy = false; kx.move = null;
    kx.rfq = null; kx.quotes = null; kx.fills = null; kx.pick = null; kx.accepted = false; kx.acceptedAt = null; kx.gaveUp = false; kx.bought = null; kx.pollErr = null;
    kx.form = { count: 1, dollars: betDollars() };
    $("drawer").hidden = false; $("drawer-backdrop").hidden = false; document.body.style.overflow = "hidden";
    drawerToken++;
    var wrap = clear($("drawer-title-wrap"));
    wrap.appendChild(h("h2", { id: "drawer-title" }, e.name || (e.n_legs + "-leg parlay")));
    wrap.appendChild(h("div", { class: "drawer-sub" }, fmtGameDate(e.slate_date) + " · " + e.n_legs + " legs · Kalshi parlay"));
    wrap.appendChild(h("div", { class: "drawer-line" }, h("span", { class: "big" }, "Every leg hits"),
      h("span", { class: "muted small" }, (e.american_odds != null ? fmtOdds(e.american_odds) + " at the sheet's price · " : "") + "model " + fmtPct(e.our_chance))));
    renderKalshi();
    refreshParlay();
    $("drawer-close").focus();
  }
  function refreshParlay() {
    var e = kx.entry, token = drawerToken;
    api("/api/kalshi/parlay", { method: "POST", headers: { "X-Signals-Trade": "1" }, body: { date: e.slate_date,
      legs: e.legs.map(function (l) { return { market: l.market, line: l.line, player_name: l.player_name, team: l.team_abbr, opp: l.opp_abbr, date: e.slate_date,
        side: isUnder(l) ? "no" : "yes" }; }) } })
      .then(function (d) { if (token === drawerToken) { kx.data = d; kx.err = null; renderKalshi(); } })
      .catch(function (err) { if (token === drawerToken) { kx.err = err.message; renderKalshi(); } });
  }
  // Parlay buying, one step at a time: 1 size → 2 live price → 3 confirm → 4 done (fill read back from Kalshi).
  function kpStep() {
    if (kx.accepted) return 4;
    if (kx.confirm && kx.pick) return 3;
    if (kx.rfq) return 2;
    return 1;
  }
  function pollParlay(full) {
    var d = kx.data, token = drawerToken;
    if (!d || (!kx.rfq && !full)) return;
    var q = { ticker: d.ticker, shard: d.exchange_index == null ? "" : d.exchange_index };
    if (kx.rfq) q.rfq_id = kx.rfq;
    if (full || kx.accepted) q.full = "true";
    api("/api/kalshi/parlay/quotes?" + new URLSearchParams(q).toString())
      .then(function (r) {
        if (token !== drawerToken) return;
        kx.pollErr = null;
        if (kx.rfq && !kx.accepted) kx.quotes = r.quotes || [];
        if (r.fills) kx.fills = r.fills;
        if (r.account) d.account = r.account;
        if (kx.pick && !kx.accepted && !(kx.quotes || []).some(function (x) { return x.id === kx.pick.id; })) {
          kx.pick = null; kx.confirm = false;
          kx.msg = { kind: "warn", text: "That quote expired before you confirmed. Here's the latest price." };
        }
        if (kx.accepted && kpNewFills().length && kx.timer) { clearInterval(kx.timer); kx.timer = null; }
        var ae = document.activeElement;
        if (ae && /INPUT|SELECT/.test(ae.tagName) && $("drawer-body").contains(ae)) return;
        renderKalshi();
      }).catch(function (err) {
        if (token !== drawerToken) return;
        // a busy moment at Kalshi shouldn't look like a failure; just note it and keep polling
        kx.pollErr = /too many/i.test(err.message) ? "Kalshi is busy; retrying…" : err.message;
        renderKalshi();
      });
  }
  function kpStartTimer(ms, maxTries) {
    if (kx.timer) clearInterval(kx.timer);
    var tries = 0;
    kx.timer = setInterval(function () {
      if (document.hidden || kx.busy || kx.confirm) return;
      tries++; pollParlay();
      if (maxTries && tries >= maxTries) { clearInterval(kx.timer); kx.timer = null; kx.gaveUp = true; renderKalshi(); }
    }, ms);
  }
  function askQuotes() {
    var d = kx.data, n = Math.max(1, Math.min(500, Math.floor(Number(kx.form.count) || 1)));
    kx.form.count = n; kx.busy = true; kx.msg = null; kx.quotes = []; kx.pick = null; kx.confirm = false; kx.pollErr = null;
    renderKalshi();
    api("/api/kalshi/parlay/rfq", { method: "POST", headers: { "X-Signals-Trade": "1" }, body: { ticker: d.ticker, contracts: n } })
      .then(function (r) { kx.rfq = r.rfq_id; kx.askedAt = Date.now(); kpStartTimer(3000); pollParlay(); })
      .catch(function (err) { kx.msg = { kind: "bad", text: err.message }; })
      .then(function () { kx.busy = false; renderKalshi(); });
  }
  function stopQuotes(silent) {
    var id = kx.rfq;
    if (kx.timer) { clearInterval(kx.timer); kx.timer = null; }
    kx.rfq = null; kx.quotes = null; kx.pick = null; kx.confirm = false; kx.pollErr = null;
    if (id && !kx.accepted) api("/api/kalshi/parlay/rfq/" + encodeURIComponent(id), { method: "DELETE", headers: { "X-Signals-Trade": "1" } }).catch(function () {});
    if (!silent) renderKalshi();
  }
  function kpReset() {   // after a buy, start over for another one
    stopQuotes(true);
    kx.accepted = false; kx.acceptedAt = null; kx.gaveUp = false; kx.msg = null; kx.bought = null;
    renderKalshi(); pollParlay(true);
  }
  function acceptQuote() {
    var q = kx.pick;
    kx.busy = true; kx.msg = null; renderKalshi();
    api("/api/kalshi/parlay/accept", { method: "POST", headers: { "X-Signals-Trade": "1" }, body: { rfq_id: kx.rfq, quote_id: q.id } })
      .then(function () {
        kx.accepted = true; kx.acceptedAt = Date.now(); kx.gaveUp = false;
        kx.bought = { count: kx.form.count, price: q.yes };
        kpStartTimer(4000, 10); pollParlay(true);
      })
      .catch(function (err) {
        var t = err.message;
        if (/insufficient/i.test(t)) t += " Parlays trade from pot " + kx.data.exchange_index + "; move cash there first.";
        if (/not found|expired|closed/i.test(t)) t = "That quote expired before Kalshi got your accept. Nothing was bought. Pick the latest price below.";
        kx.msg = { kind: "bad", text: t };
      })
      .then(function () { kx.busy = false; kx.confirm = false; renderKalshi(); });
  }
  function kpNewFills() {
    var since = (kx.acceptedAt || 0) - 120000;
    return (kx.fills || []).filter(function (f) { return f.time && Date.parse(f.time) >= since; });
  }
  function kpSteps(cur) {
    var names = ["Size", "Live price", "Confirm", "Done"];
    return h("ol", { class: "kp-steps", "aria-label": "Steps" }, names.map(function (n, i) {
      var s = i + 1;
      return h("li", { class: s < cur ? "done" : s === cur ? "on" : "", "aria-current": s === cur ? "step" : null },
        h("span", { class: "kp-n" }, s < cur ? "✓" : String(s)), n);
    }));
  }
  function renderKalshiParlay(body) {
    var e = kx.entry, d = kx.data;
    if (kx.err && !d) { body.appendChild(h("div", { class: "empty error" }, h("strong", null, "Couldn't set up this parlay on Kalshi"), kx.err)); return; }
    if (!d) { body.appendChild(h("div", { class: "drawer-loading" }, h("span", { class: "spinner" }), "Finding each leg on Kalshi and building the parlay…")); return; }
    var live = d.env === "prod", step = kpStep(), n = Number(kx.form.count) || 1;
    var avail = d.account ? Number(d.account.available) : null;

    body.appendChild(h("ul", { class: "kp-legs" }, (d.legs || []).map(function (l) {
      return h("li", null, h("span", { class: "kp-ok" }, "✓"), h("strong", null, l.player_name), " " + bet(l, "over ", marketShort),
        h("span", { class: "muted small" }, " · Kalshi " + Math.round(l.line + .5) + "+ · " + cents(l.yes_ask)));
    })));
    if (!d.ok) { body.appendChild(h("div", { class: "kx-msg bad" }, d.problem || "Kalshi can't price this parlay.")); return; }

    body.appendChild(kpSteps(step));
    body.appendChild(h("div", { class: "kp-cash" },
      h("span", { class: "badge " + (live ? "kx-live" : "") }, live ? "LIVE" : "DEMO"),
      h("span", null, "Parlay cash ", h("b", null, avail != null ? "$" + avail.toFixed(2) : "…")),
      d.account && (d.account.positions || [])[0] ? h("span", { class: "muted" }, " · you hold " + (function (p) { var x = Number(p.position_fp); return x > 0 ? fmtNum(x, 0) + " YES" : fmtNum(-x, 0) + " NO"; })(d.account.positions[0])) : null));
    if (kx.msg) body.appendChild(h("div", { class: "kx-msg " + kx.msg.kind }, kx.msg.text));

    var t = h("section", { class: "kx-ticket kp-ticket" });
    var ref = d.legs_ask_product;

    if (step === 1) {
      t.appendChild(h("div", { class: "kp-q" }, "How much do you want to bet?"));
      t.appendChild(h("p", { class: "small muted" }, "Each contract pays $1 if every leg hits (Overs go over, Unders stay under). We buy as many as your amount covers."));
      if (kx.form.dollars > 0 && ref) { kx.form.count = contractsFor(kx.form.dollars, ref); n = kx.form.count; }
      t.appendChild(dollarsRow(kx.form, ref, function (full) {
        if (full) renderKalshi(); else { var c = $("kp-n"); if (c) c.textContent = String(kx.form.count); var est = $("kp-est"); if (est) est.textContent = kpEst(kx.form.count); }
      }));
      t.appendChild(h("div", { class: "kp-stepper" },
        h("button", { type: "button", class: "btn btn-sm", "aria-label": "One fewer contract", onclick: function () { kx.form.count = Math.max(1, n - 1); kx.form.dollars = 0; renderKalshi(); } }, "−"),
        h("span", { class: "kp-count-v" }, h("b", { id: "kp-n" }, String(n)), " contracts"),
        h("button", { type: "button", class: "btn btn-sm", "aria-label": "One more contract", onclick: function () { kx.form.count = Math.min(500, n + 1); kx.form.dollars = 0; renderKalshi(); } }, "+")));
      function kpEst(v) {
        var c = Math.max(1, Math.floor(Number(v) || 1));
        return ref ? "About $" + (ref * c + kxFee(c, ref)).toFixed(2) + " with fees at today's leg prices (" + cents(ref) + " a contract). Pays $" + c + " if it hits. The live price comes next."
          : "Pays $" + c + " if it hits.";
      }
      t.appendChild(h("p", { class: "small kp-est", id: "kp-est" }, kpEst(n)));
      t.appendChild(h("button", { type: "button", class: "btn btn-primary kx-go", disabled: kx.busy, onclick: askQuotes }, kx.busy ? "Asking…" : "Get live price"));
      t.appendChild(h("p", { class: "small muted" }, "Getting a price is free and isn't an order. Nothing is bought until you confirm."));
    }

    if (step === 2) {
      var qs = (kx.quotes || []).filter(function (q) { return q.yes != null; }), best = qs[0];
      var waited = kx.askedAt ? Math.round((Date.now() - kx.askedAt) / 1000) : 0;
      if (!best) {
        t.appendChild(h("div", { class: "kp-wait" }, h("span", { class: "spinner" }),
          h("div", null, h("b", null, "Asking Kalshi's market makers for a price on " + n + " contract" + (n > 1 ? "s" : "") + "…"),
            h("div", { class: "small muted" }, waited < 25 ? "Usually a few seconds." : "Nobody has priced this combo yet (" + waited + "s). Makers may be skipping it; you can keep waiting or stop."))));
      } else {
        var cost = best.yes * n, short = avail != null && cost > avail + 1e-9, edge = e.our_chance != null ? e.our_chance - best.yes : null;
        t.appendChild(h("div", { class: "kp-best" },
          h("div", { class: "kp-best-l" }, h("div", { class: "kp-big" }, cents(best.yes)), h("div", { class: "small muted" }, "per contract · " + centsOdds(best.yes))),
          h("div", { class: "kp-best-r" },
            h("div", null, "Total ", h("b", null, "$" + cost.toFixed(2)), " → pays ", h("b", null, "$" + n), " if all " + e.n_legs + " hit"),
            h("div", { class: "small" }, "Price implies " + fmtPct(best.yes) + " · model " + fmtPct(e.our_chance) + " · ",
              edge != null ? h("b", { class: edge >= 0 ? "pos" : "neg" }, (edge >= 0 ? "+" : "−") + Math.abs(Math.round(edge * 100)) + " pts " + (edge >= 0 ? "in your favor" : "against you")) : null),
            ref ? h("div", { class: "small muted" }, "Legs bought separately: " + cents(ref)) : null)));
        t.appendChild(h("button", { type: "button", class: "btn btn-primary kx-go", disabled: kx.busy || short,
          onclick: function () { kx.pick = best; kx.confirm = true; kx.msg = null; renderKalshi(); } },
          short ? "Not enough parlay cash ($" + cost.toFixed(2) + " needed)" : "Buy " + n + " YES for $" + cost.toFixed(2) + "…"));
        if (qs.length > 1) t.appendChild(h("div", { class: "small muted kp-others" }, "Other makers: " + qs.slice(1, 5).map(function (q) { return cents(q.yes); }).join(", ") + " · the price refreshes every 3s"));
        else t.appendChild(h("div", { class: "small muted kp-others" }, "The price refreshes every 3s while you look."));
      }
      if (kx.pollErr) t.appendChild(h("div", { class: "small muted" }, kx.pollErr));
      t.appendChild(h("div", { class: "kp-row" },
        h("button", { type: "button", class: "link-btn", onclick: function () { stopQuotes(); } }, "← Change size"),
        h("span", { class: "spacer" }),
        h("button", { type: "button", class: "link-btn danger", onclick: function () { stopQuotes(); } }, "Stop")));
    }

    if (step === 3) {
      var p = kx.pick, c3 = p.yes * n;
      t.appendChild(h("div", { class: "kx-confirm" + (live ? " live" : "") },
        h("div", { class: "kp-q" }, "Confirm your parlay"),
        h("div", { class: "kp-confirm-grid" },
          h("span", null, "You buy"), h("b", null, n + " YES (all " + e.n_legs + " legs hit)"),
          h("span", null, "Price"), h("b", null, cents(p.yes) + " each · " + centsOdds(p.yes)),
          h("span", null, "You pay"), h("b", null, "$" + c3.toFixed(2)),
          h("span", null, "If it hits"), h("b", { class: "pos" }, "$" + n.toFixed(2) + " back (+$" + (n - c3).toFixed(2) + ")"),
          h("span", null, "If any leg misses"), h("b", { class: "neg" }, "$0 (−$" + c3.toFixed(2) + ")")),
        h("div", { class: "kx-env" }, live ? "Real money · your live Kalshi account" : "Demo account (play money)"),
        h("div", { class: "kx-confirm-btns" },
          h("button", { type: "button", class: "btn", onclick: function () { kx.confirm = false; kx.pick = null; renderKalshi(); } }, "Back"),
          h("button", { type: "button", class: "btn btn-primary", disabled: kx.busy, onclick: acceptQuote }, kx.busy ? "Sending…" : "Confirm buy · $" + c3.toFixed(2)))));
    }

    if (step === 4) {
      var nf = kpNewFills();
      var yesN = 0, noN = 0, spent = 0;
      nf.forEach(function (f) { var c = Number(f.count) || 0; if (f.side === "yes" && f.action === "buy") { yesN += c; spent += c * (f.yes_price || 0); } else if (f.side === "no" && f.action === "buy") noN += c; });
      if (yesN) {
        t.appendChild(h("div", { class: "kp-result good" }, h("div", { class: "kp-big" }, "✓ Bought"),
          h("div", null, h("b", null, fmtNum(yesN, 0) + " YES at " + cents(spent / yesN)), " · $" + spent.toFixed(2) + " paid · pays $" + fmtNum(yesN, 0) + " if every leg hits"),
          h("div", { class: "small muted" }, "Confirmed from your Kalshi fills. It settles on its own after the games.")));
      } else if (noN) {
        t.appendChild(h("div", { class: "kp-result bad" }, h("div", { class: "kp-big" }, "⚠ Filled as NO"),
          h("div", null, "Kalshi filled " + fmtNum(noN, 0) + " NO, not YES. Something is wrong with the buy side; don't buy again until it's fixed.")));
      } else if (kx.gaveUp) {
        t.appendChild(h("div", { class: "kp-result" }, h("b", null, "No fill showed up yet"),
          h("div", { class: "small" }, "The maker may have declined to confirm, which happens. Check Positions, or start over for a fresh price."),
          h("button", { type: "button", class: "btn btn-sm", onclick: function () { kx.gaveUp = false; kpStartTimer(4000, 6); pollParlay(true); renderKalshi(); } }, "Check again")));
      } else {
        t.appendChild(h("div", { class: "kp-wait" }, h("span", { class: "spinner" }),
          h("div", null, h("b", null, "Placing " + kx.bought.count + " YES at " + cents(kx.bought.price) + "…"),
            h("div", { class: "small muted" }, "Kalshi gives the market maker a few seconds to confirm. Your fill appears here."))));
      }
      if (kx.pollErr) t.appendChild(h("div", { class: "small muted" }, kx.pollErr));
      if (yesN || noN || kx.gaveUp) t.appendChild(h("button", { type: "button", class: "btn kx-go", onclick: kpReset }, "Buy more of this parlay"));
    }
    body.appendChild(t);
    if (d.account) { var acct = kalshiAccount(d.account); acct.classList.add("kp-acct"); body.appendChild(h("details", { class: "kp-more", open: avail != null && avail < 1 ? "" : null }, h("summary", null, avail != null && avail < 1 ? "Move cash into the parlay pot" : "Account details"), acct)); }
  }

  function loadKalshi() {
    if (kx.mode === "parlay") return kx.rfq ? pollParlay() : refreshParlay();
    var l = kx.leg, token = drawerToken;
    var q = { date: l.slate_date, market: l.market, line: l.line, player_name: l.player_name, team: l.team_abbr || "", opp: l.opp_abbr || "" };
    if (isUnder(l)) q.side = "no";
    api("/api/kalshi/market?" + new URLSearchParams(q).toString()).then(function (d) {
      if (token !== drawerToken) return;
      kx.data = d; kx.err = null;
      if (kx.form.price == null && d.book) {
        var best = kx.form.action === "buy" ? d.book.asks[0] : d.book.bids[0];
        kx.form.price = best ? Math.round(best.price * 100) : 50;
      }
      var ae = document.activeElement;
      if (ae && /INPUT|SELECT/.test(ae.tagName) && $("drawer-body").contains(ae)) return;   // don't yank the field you're typing in
      renderKalshi();
    }).catch(function (err) { if (token === drawerToken) { kx.err = err.message; renderKalshi(); } });
  }
  function kalshiBook(book) {
    function side(rows, cls, label, act) {
      return h("div", { class: "kx-side " + cls },
        h("div", { class: "kx-side-h" }, label),
        rows.length ? rows.map(function (r) {
          return h("button", { type: "button", class: "kx-lvl", title: "Use this price",
            onclick: function () { kx.form.action = act; kx.form.price = Math.round(r.price * 100); kx.confirm = false; renderKalshi(); } },
            h("span", { class: "kx-p" }, cents(r.price)), h("span", { class: "kx-o muted" }, centsOdds(r.price)),
            h("span", { class: "kx-q" }, fmtNum(r.size, 0)));
        }) : h("div", { class: "muted small kx-empty" }, "No orders"));
    }
    return h("div", { class: "kx-book" },
      side(book.asks, "ask", "Sellers · you buy here", "buy"),
      side(book.bids, "bid", "Buyers · you sell here", "sell"));
  }
  function kalshiAccount(a) {
    var pos = (a.positions || [])[0], orders = a.orders || [];
    var held = pos ? Number(pos.position_fp) : 0, avail = Number(a.available), total = Number(a.balance);
    var split = a.shard != null && Math.abs(avail - total) >= 0.01;
    return h("section", { class: "kx-acct" },
      h("div", { class: "kx-row" }, h("span", null, "Cash you can use on this market"), h("b", { class: avail < 1 ? "neg" : "" }, "$" + avail.toFixed(2))),
      split ? h("div", { class: "kx-row muted small" }, h("span", null, "Total Kalshi cash"), h("span", null, "$" + total.toFixed(2))) : null,
      split && avail < total ? kalshiMove(a) : null,
      h("div", { class: "kx-row" }, h("span", null, "Your position in this market"),
        h("b", null, held ? (held > 0 ? fmtNum(held, 0) + " YES" : fmtNum(-held, 0) + " NO") + " · cost $" + Number(pos.market_exposure_dollars || 0).toFixed(2) : "Nothing")),
      orders.length ? h("div", { class: "kx-orders" }, h("div", { class: "kx-side-h" }, "Your resting orders"), orders.map(function (o) {
        var buy = (o.book_side || o.action || "").indexOf("bid") >= 0 || o.action === "buy";
        return h("div", { class: "kx-row" },
          h("span", null, (buy ? "Buy YES " : "Sell YES ") + fmtNum(Number(o.remaining_count_fp || 0), 0) + " @ " + cents(o.yes_price_dollars) +
          (buy ? "" : " (= NO @ " + cents(1 - Number(o.yes_price_dollars)) + ")")),
          h("button", { type: "button", class: "link-btn danger", disabled: kx.busy, onclick: function () { cancelKalshi(o); } }, "Cancel"));
      })) : null);
  }
  // Move your own cash from your fullest other pot into the pot this market trades in.
  function kalshiMove(a) {
    var pots = a.pots || {}, src = null;
    Object.keys(pots).forEach(function (k) { if (Number(k) !== a.shard && (src == null || pots[k] > pots[src])) src = k; });
    if (src == null || pots[src] < 0.01) return null;
    var have = Math.floor(pots[src] * 100) / 100;
    if (!kx.move) kx.move = { amount: Math.min(have, 25), confirm: false };
    var mv = kx.move, amt = Math.round(Math.min(have, Math.max(0, Number(mv.amount) || 0)) * 100) / 100;
    var box = h("div", { class: "kx-move" },
      h("div", { class: "small" }, "Kalshi keeps cash in separate pots, and an order can only use the pot its market trades in. " +
        (kx.mode === "parlay" ? "Parlays trade in " : "This " + SPORT.toUpperCase() + " market trades in "),
        h("b", null, "pot " + a.shard), "; $" + have.toFixed(2) + " of your cash is in pot " + src + "."));
    if (!mv.confirm) {
      box.appendChild(h("div", { class: "kx-move-row" },
        h("span", null, "Move $"),
        h("input", { type: "number", min: "1", max: String(have), step: "1", value: String(amt), "aria-label": "Amount to move",
          oninput: function (ev) { mv.amount = ev.target.value; }, onchange: function () { renderKalshi(); } }),
        h("span", { class: "muted small" }, "pot " + src + " → pot " + a.shard),
        h("button", { type: "button", class: "link-btn", onclick: function () { mv.amount = have; renderKalshi(); } }, "All"),
        h("span", { class: "spacer" }),
        h("button", { type: "button", class: "btn btn-sm", disabled: kx.busy || amt < 0.01,
          onclick: function () { mv.amount = amt; mv.confirm = true; renderKalshi(); } }, "Move cash")));
    } else {
      box.appendChild(h("div", { class: "kx-confirm" + (a.env === "prod" ? " live" : "") },
        h("b", null, "Move $" + amt.toFixed(2) + " from pot " + src + " to pot " + a.shard),
        h("div", null, "Stays in your Kalshi account; you can move it back the same way or on Kalshi under Account → Exchange indexes."),
        h("div", { class: "kx-env" }, a.env === "prod" ? "Your live Kalshi account" : "Demo account (play money)"),
        h("div", { class: "kx-confirm-btns" },
          h("button", { type: "button", class: "btn", onclick: function () { mv.confirm = false; renderKalshi(); } }, "Back"),
          h("button", { type: "button", class: "btn btn-primary", disabled: kx.busy, onclick: function () { moveKalshi(amt, Number(src), a.shard); } },
            kx.busy ? "Moving…" : "Confirm move"))));
    }
    return box;
  }
  function moveKalshi(amount, from, to) {
    kx.busy = true; renderKalshi();
    api("/api/kalshi/move", { method: "POST", headers: { "X-Signals-Trade": "1" }, body: { amount: amount, from_shard: from, to_shard: to } })
      .then(function () { kx.msg = { kind: "good", text: "Moved $" + amount.toFixed(2) + " to pot " + to + ". Kalshi can take a few seconds to show it." }; kx.move = null; })
      .catch(function (err) {
        var t = err.message;
        if (/scope|permission|forbidden|unauthori/i.test(t)) t += " Your API key may not be allowed to move cash; on Kalshi, give the key transfer permission or move it under Account → Exchange indexes.";
        kx.msg = { kind: "bad", text: t }; if (kx.move) kx.move.confirm = false;
      })
      .then(function () { kx.busy = false; renderKalshi(); loadKalshi(); setTimeout(loadKalshi, 4000); });
  }

  // Bet in dollars: how many contracts $X buys at price p (0-1), with Kalshi's taker fee (7% x p x (1-p) a contract,
  // rounded up to the cent) inside the amount. Your last amount is remembered.
  function betDollars() { try { var v = Number(localStorage.getItem("kx-dollars")); return v > 0 ? v : 10; } catch (e) { return 10; } }
  function saveDollars(v) { try { if (v > 0) localStorage.setItem("kx-dollars", String(v)); } catch (e) { /* private mode */ } }
  function kxFee(n, p) { return Math.ceil(0.07 * n * p * (1 - p) * 100 - 1e-9) / 100; }
  function contractsFor(dollars, p) {
    if (!(p > 0) || !(dollars > 0)) return 1;
    var n = Math.floor(dollars / p);
    while (n > 1 && n * p + kxFee(n, p) > dollars + 1e-9) n--;
    return Math.max(1, Math.min(500, n));
  }
  function dollarsRow(f, p, onChange) {    // "$ [10]  $5 $10 $25 $50"  -> sets f.dollars and f.count
    return h("div", { class: "kx-dollars" },
      h("label", null, h("span", null, "Amount"), h("span", { class: "kx-dollar-in" }, "$",
        h("input", { type: "number", min: "1", max: "5000", step: "1", value: String(f.dollars || ""), "aria-label": "Dollars to bet",
          oninput: function (ev) { f.dollars = Number(ev.target.value) || 0; f.count = contractsFor(f.dollars, p); onChange(false); },
          onchange: function () { saveDollars(f.dollars); onChange(true); } }))),
      h("span", { class: "chips chips-sm" }, [5, 10, 25, 50].map(function (v) {
        return h("button", { type: "button", class: "chip" + (Number(f.dollars) === v ? " on" : ""), "aria-pressed": String(Number(f.dollars) === v),
          onclick: function () { f.dollars = v; f.count = contractsFor(v, p); saveDollars(v); onChange(true); } }, "$" + v);
      })));
  }

  function kalshiTicket(d) {
    var f = kx.form, live = d.env === "prod";
    var price = Math.min(99, Math.max(1, Math.round(Number(f.price) || 50)));
    if (f.action === "buy" && f.dollars > 0) f.count = contractsFor(f.dollars, price / 100);
    var count = Math.max(1, Math.floor(Number(f.count) || 1));
    var cost = count * price / 100, win = count * (100 - price) / 100;
    var avail = d.account ? Number(d.account.available) : null, short = f.action === "buy" && avail != null && cost > avail + 1e-9;
    function set(k, v) { f[k] = v; kx.confirm = false; renderKalshi(); }
    var form = h("section", { class: "kx-ticket" },
      h("div", { class: "seg kx-seg" }, (isUnder(kx.leg) ? [["buy", "Buy NO (under)"], ["sell", "Sell NO"]] : [["buy", "Buy YES (over)"], ["sell", "Sell YES"]]).map(function (o) {
        return h("button", { type: "button", class: "seg-btn", "aria-selected": String(f.action === o[0]), onclick: function () { set("action", o[0]); } }, o[1]);
      })),
      f.action === "buy" ? dollarsRow(f, price / 100, function (full) { kx.confirm = false; if (full) renderKalshi(); else { var c = $("kx-count"); if (c) c.value = String(f.count); var e2 = $("kx-cost"); if (e2) e2.textContent = kxCostLine(); } }) : null,
      h("div", { class: "kx-fields" },
        h("label", null, h("span", null, "Contracts"), h("input", { id: "kx-count", type: "number", min: "1", max: "500", step: "1", value: String(count),
          oninput: function (ev) { f.count = ev.target.value; f.dollars = 0; kx.confirm = false; } , onchange: function () { renderKalshi(); } })),
        h("label", null, h("span", null, "Limit price (¢)"), h("input", { type: "number", min: "1", max: "99", step: "1", value: String(price),
          oninput: function (ev) { f.price = ev.target.value; kx.confirm = false; }, onchange: function () { renderKalshi(); } })),
        h("label", null, h("span", null, "If not filled"), h("select", { onchange: function (ev) { set("tif", ev.target.value); } },
          h("option", { value: "good_till_canceled", selected: f.tif === "good_till_canceled" ? "" : null }, "Rest on the book"),
          h("option", { value: "immediate_or_cancel", selected: f.tif === "immediate_or_cancel" ? "" : null }, "Cancel the rest")))),
      h("p", { class: "small muted", id: "kx-cost" }, kxCostLine()));
    function kxCostLine() {
      var c = Math.max(1, Math.floor(Number(f.count) || 1)), co = c * price / 100, fee = kxFee(c, price / 100);
      return f.action === "buy"
        ? c + " contract" + (c > 1 ? "s" : "") + " · costs up to $" + co.toFixed(2) + " + about $" + fee.toFixed(2) + " fee · pays $" + c + " if he " + (isUnder(kx.leg) ? "stays under" : "goes over") + " (profit $" + (c - co).toFixed(2) + ") · " + centsOdds(price / 100)
        : "Sells up to " + c + (isUnder(kx.leg) ? " NO" : " YES") + " you hold at " + price + "¢ or better · brings in up to $" + co.toFixed(2);
    }
    if (!kx.confirm) {
      if (short) form.appendChild(h("p", { class: "small neg" }, "This costs $" + cost.toFixed(2) + " but only $" + avail.toFixed(2) +
        " is in the pot this market uses. Move cash above first, or lower the size."));
      form.appendChild(h("button", { type: "button", class: "btn btn-primary kx-go", disabled: kx.busy || short,
        onclick: function () { f.count = count; f.price = price; kx.confirm = true; renderKalshi(); } }, "Review order"));
    } else {
      form.appendChild(h("div", { class: "kx-confirm" + (live ? " live" : "") },
        h("b", null, (f.action === "buy" ? "Buy " : "Sell ") + count + (isUnder(kx.leg) ? " NO" : " YES") + " at " + price + "¢"),
        h("div", null, (f.action === "buy" ? "Max cost $" + cost.toFixed(2) : "Up to $" + cost.toFixed(2) + " back") + " · " +
          (f.tif === "good_till_canceled" ? "rests until filled or canceled" : "anything not filled now is canceled")),
        h("div", { class: "kx-env" }, live ? "Real money: your live Kalshi account" : "Demo account (play money)"),
        h("div", { class: "kx-confirm-btns" },
          h("button", { type: "button", class: "btn", onclick: function () { kx.confirm = false; renderKalshi(); } }, "Back"),
          h("button", { type: "button", class: "btn btn-primary", disabled: kx.busy, onclick: placeKalshi }, kx.busy ? "Sending…" : "Place order"))));
    }
    return form;
  }
  function renderKalshi() {
    if ($("drawer").hidden || !(kx.leg || kx.mode === "parlay")) return;
    var body = $("drawer-body"), keep = body.scrollTop;
    clear(body);
    if (kx.mode === "parlay") { renderKalshiParlay(body); body.scrollTop = keep; return; }
    var d = kx.data;
    if (kx.err && !d) { body.appendChild(h("div", { class: "empty error" }, h("strong", null, "Couldn't reach Kalshi"), kx.err)); return; }
    if (!d) { body.appendChild(h("div", { class: "drawer-loading" }, h("span", { class: "spinner" }), "Finding this market on Kalshi…")); return; }
    if (!d.market) {
      body.appendChild(h("div", { class: "empty" }, h("strong", null, "Kalshi has no open market for this"),
        "Kalshi lists " + marketName(kx.leg.market).toLowerCase() + " as N+ ladders; there's no open “" + Math.round(kx.leg.line + .5) +
        "+” market for " + kx.leg.player_name + (NFL ? " this week" : " on " + fmtGameDate(kx.leg.slate_date)) + ". It may have closed or settled" +
        (NFL ? ", or Kalshi doesn't list that rung." : ".")));
      return;
    }
    var m = d.market;
    body.appendChild(h("div", { class: "kx-head" },
      h("span", { class: "badge " + (d.env === "prod" ? "kx-live" : "") }, d.connected ? (d.env === "prod" ? "LIVE account" : "DEMO account") : "Order book only"),
      h("span", { class: "muted small" }, m.ticker), h("span", { class: "spacer" }),
      h("span", { class: "muted small" }, "Bid " + cents(m.yes_bid) + " · Ask " + cents(m.yes_ask) + " · updates every 5s")));
    if (kx.msg) body.appendChild(h("div", { class: "kx-msg " + kx.msg.kind }, kx.msg.text));
    body.appendChild(kalshiBook(d.book || { bids: [], asks: [] }));
    if (d.account) body.appendChild(kalshiAccount(d.account));
    if (d.account_error) body.appendChild(h("div", { class: "kx-msg bad" }, d.account_error));
    if (d.connected && !d.account_error) body.appendChild(kalshiTicket(d));
    else if (d.problem) body.appendChild(h("div", { class: "kx-msg" }, d.problem));
    body.scrollTop = keep;
  }
  function placeKalshi() {
    var f = kx.form, m = kx.data.market;
    kx.busy = true; renderKalshi();
    api("/api/kalshi/order", { method: "POST", headers: { "X-Signals-Trade": "1" },
      body: { ticker: m.ticker, action: f.action, count: Number(f.count), price: Number(f.price) / 100, tif: f.tif,
        side: isUnder(kx.leg) ? "no" : "yes" } }).then(function (r) {
      var filled = Number(r.fill_count || 0), rest = Number(r.remaining_count || 0);
      kx.msg = { kind: "good", text: "Order sent. Filled " + fmtNum(filled, 0) + (rest ? ", " + fmtNum(rest, 0) + " resting" : "") +
        (r.average_fill_price ? " at avg " + cents(r.average_fill_price) : "") + "." };
    }).catch(function (err) {
      var t = err.message;
      if (/insufficient/i.test(t)) t += " Kalshi only lets an order use the cash in its market's pot (pot " + m.exchange_index +
        " for this market). Move money there under Account → Exchange indexes on kalshi.com.";
      kx.msg = { kind: "bad", text: t };
    }).then(function () { kx.busy = false; kx.confirm = false; renderKalshi(); loadKalshi(); });
  }
  function cancelKalshi(o) {
    kx.busy = true; renderKalshi();
    api("/api/kalshi/order/" + encodeURIComponent(o.order_id) + "?ticker=" + encodeURIComponent(kx.data.market.ticker),
      { method: "DELETE", headers: { "X-Signals-Trade": "1" } }).then(function () { kx.msg = { kind: "good", text: "Order canceled." }; })
      .catch(function (err) { kx.msg = { kind: "bad", text: err.message }; })
      .then(function () { kx.busy = false; renderKalshi(); loadKalshi(); });
  }

  // Your own ranking of positions (drag to reorder; the top one is your favorite). Saved in this browser, per sport.
  function posRankKey() { return "sgnl-pos-rank-" + SPORT; }
  function posRank() { try { return JSON.parse(localStorage.getItem(posRankKey()) || "[]"); } catch (e) { return []; } }
  function savePosRank(ids) { try { localStorage.setItem(posRankKey(), JSON.stringify(ids)); } catch (e) { /* private mode */ } }
  // Put `id` just before `beforeId` (null = at the end) in the order shown. Everything from the top down to the
  // lowest ranked position counts as ranked; ranks of positions not shown (other periods) are kept after them.
  function movePos(ordered, id, beforeId) {
    if (id === beforeId) return;
    var ids = ordered.map(function (e) { return e.id; }).filter(function (x) { return x !== id; });
    var at = beforeId == null ? ids.length : ids.indexOf(beforeId);
    ids.splice(at < 0 ? ids.length : at, 0, id);
    var old = posRank(), known = {}, shown = {};
    old.forEach(function (x) { known[x] = 1; }); known[id] = 1;
    ids.forEach(function (x) { shown[x] = 1; });
    var cut = 0;
    ids.forEach(function (x, i) { if (known[x]) cut = i + 1; });
    savePosRank(ids.slice(0, cut).concat(old.filter(function (x) { return !shown[x]; })));
    renderStep();
  }
  var dragPos = null;
  function posDrag(card, ordered) {
    var id = Number(card.getAttribute("data-id"));
    card.addEventListener("dragstart", function (ev) {
      dragPos = id; card.classList.add("dragging");
      try { ev.dataTransfer.effectAllowed = "move"; ev.dataTransfer.setData("text/plain", String(id)); } catch (e) { /* old browsers */ }
    });
    card.addEventListener("dragend", function () {
      dragPos = null; card.classList.remove("dragging");
      document.querySelectorAll(".bd-entry.drop-before, .bd-entry.drop-after").forEach(function (x) { x.classList.remove("drop-before", "drop-after"); });
    });
    card.addEventListener("dragover", function (ev) {
      if (dragPos == null || dragPos === id) return;
      ev.preventDefault();
      var r = card.getBoundingClientRect(), after = ev.clientY > r.top + r.height / 2;
      card.classList.toggle("drop-after", after); card.classList.toggle("drop-before", !after);
    });
    card.addEventListener("dragleave", function () { card.classList.remove("drop-before", "drop-after"); });
    card.addEventListener("drop", function (ev) {
      if (dragPos == null || dragPos === id) return;
      ev.preventDefault();
      var after = card.classList.contains("drop-after"), i = ordered.map(function (e) { return e.id; }).indexOf(id);
      var before = after ? (ordered[i + 1] && ordered[i + 1].id !== dragPos ? ordered[i + 1].id : (ordered[i + 2] ? ordered[i + 2].id : null)) : id;
      movePos(ordered, dragPos, before);
    });
  }

  // The period bar both pages share: big buttons, plus a dropdown to pick any one day you have positions on
  function boardPeriodBar() {
    var d = board.data;
    function setPeriod(p, date) { board.period = p; board.date = date || null; board.data = null; loadBoard(false); renderStep(); }
    var yest = d && d.today ? (function () { var t = new Date(d.today + "T12:00:00"); t.setDate(t.getDate() - 1);
      return t.getFullYear() + "-" + String(t.getMonth() + 1).padStart(2, "0") + "-" + String(t.getDate()).padStart(2, "0"); })() : null;
    var picked = board.period === "day" && board.date && board.date !== yest ? board.date : null;
    var dates = (d && d.dates) || board.dates || [];
    if (d && d.dates) board.dates = d.dates;
    // How many days back the slider can reach: to your first position (at least two weeks)
    var first = dates.length ? dates[dates.length - 1] : null, today0 = d && d.today;
    var span = first && today0 && !NFL ? Math.round((new Date(today0 + "T12:00:00") - new Date(first + "T12:00:00")) / 864e5) + 1 : 0;
    var maxDays = Math.min(3650, Math.max(14, span)), nDays = Math.min(board.days, maxDays);
    function daysText(n) { return n <= 1 ? "Today" : "Last " + n + " days"; }
    var slider = NFL ? null : h("div", { class: "rs-days" + (board.period === "last" ? " on" : "") },
      h("span", { class: "rs-days-l" }, daysText(nDays)),
      h("input", { type: "range", min: "1", max: String(maxDays), step: "1", value: String(nDays), "aria-label": "Days of history to include",
        oninput: function (e) { e.target.previousSibling.textContent = daysText(Number(e.target.value)); },
        onchange: function (e) {
          board.days = Number(e.target.value);
          try { localStorage.setItem("sgnl-board-days", String(board.days)); } catch (x) { /* private mode */ }
          setPeriod("last");
        } }));
    return h("div", { class: "rs-bar" },
      h("div", { class: "seg" }, (NFL ? [["today", "This week"], ["month", "This month"], ["all", "All time"]]
        : [["today", "Today"], ["day", "Yesterday"], ["week", "This week"], ["month", "This month"], ["all", "All time"]]).map(function (o) {
        var on = board.period === o[0] && (o[0] !== "day" || !picked);
        return h("button", { type: "button", class: "seg-btn", "aria-selected": String(on), onclick: function () { setPeriod(o[0], o[0] === "day" ? yest : null); } }, o[1]);
      })),
      dates.length ? h("select", { class: "rs-day" + (picked ? " on" : ""), "aria-label": NFL ? "Pick a week" : "Pick a day",
        onchange: function (e) { if (e.target.value) setPeriod("day", e.target.value); } },
        [h("option", { value: "" }, NFL ? "Pick a week…" : "Pick a day…")].concat(dates.map(function (x) {
          return h("option", { value: x, selected: picked === x }, fmtGameDate(x));
        }))) : null,
      slider,
      h("button", { type: "button", class: "btn btn-primary rs-refresh", disabled: results.refreshing, onclick: refreshScores },
        results.refreshing ? "Pulling scores…" : "Refresh scores"));
  }
  function boardTitle(d) {
    return d.period === "day" || d.period === "today" ? fmtGameDate(d.start) : d.label;
  }

  function boardResults() {
    loadBoard(false);
    if (!board.liveTimer) pollLive();
    var d = board.data;
    var wrap = h("div", { class: "board" });
    wrap.appendChild(boardPeriodBar());
    if (results.msg) wrap.appendChild(h("p", { class: "muted small" }, results.msg));
    if (board.live && board.live.error) wrap.appendChild(h("p", { class: "muted small" }, board.live.error));
    if (board.live && board.live.note) wrap.appendChild(h("p", { class: "muted small" }, board.live.note));
    else if (board.liveAt && Object.keys(board.live.legs || {}).length) wrap.appendChild(h("p", { class: "muted small live-note" },
      h("i", { class: "live-dot" + (board.live.any_live ? "" : " off") }), "Live stats from " + (board.live.source || "NBA.com") + ", updated " + fmtTime(board.liveAt.toISOString()) +
      " · refreshes every 30 seconds. Legs settle the moment their game goes final."));
    if (board.error) { wrap.appendChild(h("div", { class: "empty" }, board.error)); return wrap; }
    if (!d || board.loading) { wrap.appendChild(h("div", { class: "empty" }, "Loading positions…")); return wrap; }

    var A = d.all || {};
    wrap.appendChild(h("h3", { class: "section-title" }, boardTitle(d),
      d.entries.length ? h("span", { class: "muted small bd-tally" }, " · " + d.entries.length + " position" + (d.entries.length > 1 ? "s" : "") +
        (A.n ? " · " + A.hits + " hit, " + (A.n - A.hits) + " missed" : "") + (A.ungraded ? " · " + A.ungraded + " open" : "")) : null));
    if (!d.entries.length) {
      wrap.appendChild(h("div", { class: "empty" }, h("strong", null, "No positions here yet"),
        "Use + Pos on a signal, or Add to positions on a parlay. " +
        "Each is frozen at the current price and graded after the game."));
      return wrap;
    }
    wrap.appendChild(h("p", { class: "muted small rank-hint" }, "Drag ⠿ to rank them; the top one is your favorite. Kalshi buttons open the order ticket. How you're doing against the market is on Track record."));
    var rank = posRank(), rpos = {};
    rank.forEach(function (id, i) { rpos[id] = i; });
    var ordered = d.entries.slice().sort(function (a, b) {
      var ra = rpos[a.id], rb = rpos[b.id];
      if (ra != null || rb != null) return ra == null ? 1 : rb == null ? -1 : ra - rb;
      return 0;
    });
    var list = h("div", { class: "bd-list" });
    wrap.appendChild(list);
    ordered.forEach(function (e, idx) {
      var single = e.kind !== "parlay" && e.legs[0], ranked = rpos[e.id] != null;
      var card = h("article", { class: "bd-entry " + (e.result || "wait") + (single ? " clickable" : "") + (ranked && idx === 0 ? " fav" : ""), id: "pos-" + e.id,
          "data-id": e.id, draggable: "true",
          title: single ? "Click for the full analysis · drag to rank" : "Drag to rank",
          onclick: single ? function (ev) { if (!ev.target.closest("button, a")) openPosition(e, e.legs[0]); } : null },
        h("div", { class: "bd-rank" },
          h("span", { class: "bd-grip", "aria-hidden": "true", title: "Drag to rank" }, "⠿"),
          ranked && idx === 0 ? h("span", { class: "bd-fav" }, "★ Favorite") : ranked ? h("span", { class: "bd-rn" }, "#" + (idx + 1)) : null,
          h("button", { type: "button", class: "bd-star" + (ranked && idx === 0 ? " on" : ""), title: idx === 0 && ranked ? "Your favorite" : "Make this your favorite (move to top)",
            "aria-label": "Make favorite", onclick: function (ev) { ev.stopPropagation(); movePos(ordered, e.id, ordered[0].id); } }, ranked && idx === 0 ? "★" : "☆"),
          ranked ? h("button", { type: "button", class: "link-btn bd-unrank", title: "Take this out of your ranking",
            onclick: function (ev) { ev.stopPropagation(); savePosRank(posRank().filter(function (x) { return x !== e.id; })); renderStep(); } }, "unrank") : null),
        h("div", { class: "bd-head" },
          h("div", { class: "bd-title" }, e.kind !== "parlay" && e.legs[0]
              ? h("button", { type: "button", class: "bd-open", title: "Open the analysis", onclick: function () { openPosition(e, e.legs[0]); } },
                  h("strong", null, e.legs[0].player_name), h("span", { class: "bd-open-ico", "aria-hidden": "true" }, " ›"))
              : h("strong", null, e.name),
            h("span", { class: "muted small" }, " " + fmtGameDate(e.slate_date) + (e.kind === "parlay" ? " · " + e.n_legs + " legs" : ""))),
          entryUnits(e) ? h("span", { class: "bd-u " + entryUnits(e).cls, title: "At 1 unit per position" }, h("b", null, entryUnits(e).big), h("span", null, entryUnits(e).sub)) : null,
          entryStatus(e)),
        h("div", { class: "bd-nums small" },
          h("span", null, (e.estimated ? "≈" : "") + (e.american_odds != null ? fmtOdds(e.american_odds) : "—")),
          h("span", null, "Model " + fmtPct(e.our_chance)), h("span", { class: "muted" }, "Market " + fmtPct(e.book_fair)),
          h("span", { class: "spacer" }),
          e.kind === "parlay" && e.result == null && e.slate_date === todayISO() ? h("button", { type: "button", class: "link-btn", title: "Put all these legs in the parlay you're building",
            onclick: function (ev) { ev.stopPropagation(); addLegsToSlip(e.legs.filter(function (l) { return l.result == null; }).map(friendSlipLeg)); } }, "Copy into a parlay") : null,
          e.kind === "parlay" && e.result == null && !NFL ? h("button", { type: "button", class: "kx-btn kx-btn-parlay", title: "Get Kalshi quotes on this parlay and buy it",
            onclick: function (ev) { ev.stopPropagation(); openKalshiParlay(e); } }, "Kalshi parlay") : null,
          !e.locked && e.result == null ? h("button", { type: "button", class: "link-btn danger", disabled: !!board.busy["rm" + e.id],
            onclick: function () { removeFromBoard(e.id); } }, "Remove") : null,
          isLocalPage() && e.result == null && !(board.co && board.co[e.id]) ? h("button", { type: "button", class: "link-btn",
            title: "You sold this early: log what it cost and what you got back", onclick: function (ev) { ev.stopPropagation(); openCashOut(e); } }, "Cash out") : null,
          isLocalPage() && e.result === "cashout" ? h("button", { type: "button", class: "link-btn",
            title: "Remove the cash out and grade this on its legs again", onclick: function (ev) { ev.stopPropagation(); undoCashOut(e); } }, "undo cash out") : null),
        cashOutForm(e),
        h("div", { class: "bd-legs" }, e.legs.map(function (l, i) {
          return h("div", { class: "bd-leg clickable" + (l.result === "void" ? " void" : ""),
              onclick: function (ev) { if (!ev.target.closest("button, a")) { ev.stopPropagation(); openPosition(e, l); } } },
            h("button", { type: "button", class: "bd-leg-name bd-open", title: "Open the analysis", onclick: function () { openPosition(e, l); } },
              e.kind === "parlay" ? h("strong", null, l.player_name + " ") : null,
              bet(l, "O ", marketShort), h("span", { class: "muted small" }, " " + l.team_abbr + " v " + l.opp_abbr +
                " · " + (l.estimated ? "est. " : "") + fmtOdds(l.over_odds) + " · model " + fmtPct(l.our_chance)),
              h("span", { class: "bd-open-ico", "aria-hidden": "true" }, " See analysis ›")),
            l.market && l.result == null ? h("button", { type: "button", class: "kx-btn", title: "Kalshi order book and order ticket",
              onclick: function (ev) { ev.stopPropagation(); openKalshi(e, l); } }, "Kalshi") : null,
            l.market && l.result == null && e.slate_date === todayISO() ? h("button", { type: "button", class: "link-btn bd-slip", title: "Add this leg to the parlay you're building",
              onclick: function (ev) { ev.stopPropagation(); addToSlip(friendSlipLeg(l)); } }, "+ Parlay") : null,
            liveCell(e, l),
            holdFor(e, l, i) ? holdingStrip(holdFor(e, l, i)) : null);
        })),
        parlayHold(e) ? h("div", { class: "kh-parlay" }, h("span", { class: "kh-ph" }, "Parlay"), holdingStrip(parlayHold(e))) : null);
      posDrag(card, ordered);
      list.appendChild(card);
    });
    var others = (board.hold && board.hold.other) || [];
    if (others.length) wrap.appendChild(h("section", { class: "kh-others" },
      h("div", { class: "sec-head" }, h("h3", null, "Also on your Kalshi account"), h("span", { class: "muted small" }, " · held, but not one of the positions above")),
      board.importMsg ? h("div", { class: "kx-msg " + board.importMsg.kind }, board.importMsg.text) : null,
      others.map(function (o) {
        var busy = board.importing === o.ticker;
        return h("div", { class: "kh-other" }, h("div", { class: "kh-ot" }, o.parlay ? h("span", { class: "badge" }, "Parlay") : null, " " + (o.title || o.ticker),
            h("span", { class: "spacer" }),
            h("button", { type: "button", class: "btn btn-sm", disabled: !!board.importing,
              title: "Track this on Positions at the price you paid. Reads Kalshi only; nothing is bought or sold.",
              onclick: function () { importKalshi(o.ticker); } }, busy ? "Adding…" : "Add to Positions")),
          holdingStrip(o));
      })));
    return wrap;
  }

  // ---- cash out: you sold a position early. Log what it cost and what came back (dollars, after fees); it's scored
  // at that from then on. Only on the computer running SGNL.
  function cashOutHold(e) { return e.kind === "parlay" ? parlayHold(e) : holdFor(e, e.legs[0], 0); }
  function openCashOut(e) {
    var hd = cashOutHold(e);
    board.co = board.co || {};
    board.co[e.id] = { staked: hd && hd.cost > 0 ? (hd.cost + (hd.fees || 0)).toFixed(2) : "", returned: "", msg: null };
    renderStep();
  }
  function saveCashOut(e) {
    var f = board.co[e.id], st = parseFloat(f.staked), rt = parseFloat(f.returned);
    if (!(st > 0) || !(rt >= 0)) { f.msg = "Enter what it cost and what you got back, in dollars."; renderStep(); return; }
    f.busy = true; f.msg = null; renderStep();
    api("/api/board/" + e.id + "/cashout", { method: "POST", headers: { "X-Signals-Trade": "1" }, body: { staked: st, returned: rt } })
      .then(function (r) { if (r.ok) { delete board.co[e.id]; boardChanged(); } else { f.busy = false; f.msg = r.message; renderStep(); } },
        function (err) { f.busy = false; f.msg = err.message; renderStep(); });
  }
  function undoCashOut(e) {
    api("/api/board/" + e.id + "/cashout", { method: "DELETE", headers: { "X-Signals-Trade": "1" } })
      .then(function () { boardChanged(); }, function (err) { alert(err.message); });
  }
  function cashOutForm(e) {
    var f = board.co && board.co[e.id];
    if (!f) return null;
    var st = parseFloat(f.staked), rt = parseFloat(f.returned), u = st > 0 && rt >= 0 ? rt / st - 1 : null;
    function field(k, label) {
      return h("label", { class: "co-f" }, h("span", null, label), h("span", { class: "co-in" }, "$",
        h("input", { type: "number", min: "0", step: "0.01", inputmode: "decimal", value: f[k], placeholder: "0.00",
          oninput: function (ev) { f[k] = ev.target.value; var p = ev.target.closest(".co-form"); var o = p && p.querySelector(".co-u");
            var s2 = parseFloat(f.staked), r2 = parseFloat(f.returned);
            if (o) { var v = s2 > 0 && r2 >= 0 ? r2 / s2 - 1 : null; o.textContent = v == null ? "" : "= " + fmtU(v); o.className = "co-u " + (v == null ? "" : uCls(v)); } } })));
    }
    return h("div", { class: "co-form", onclick: function (ev) { ev.stopPropagation(); } },
      h("b", null, "Cash out"),
      field("staked", "It cost"), field("returned", "Got back"),
      h("span", { class: "co-u " + (u == null ? "" : uCls(u)) }, u == null ? "" : "= " + fmtU(u)),
      h("button", { type: "button", class: "btn btn-sm", disabled: !!f.busy, onclick: function () { saveCashOut(e); } }, f.busy ? "Saving…" : "Save"),
      h("button", { type: "button", class: "link-btn", onclick: function () { delete board.co[e.id]; renderStep(); } }, "cancel"),
      h("span", { class: "muted small co-hint" }, "After fees. Kalshi shows both in your fills."),
      f.msg ? h("span", { class: "co-msg" }, f.msg) : null);
  }

  function importKalshi(ticker) {
    board.importing = ticker; board.importMsg = null; renderStep();
    api("/api/kalshi/import", { method: "POST", headers: { "X-Signals-Trade": "1" }, body: { ticker: ticker } })
      .then(function (r) { board.importMsg = { kind: r.ok ? "good" : "bad", text: r.ok ? "Added to Positions at the price you paid." : r.message }; if (r.ok) boardChanged(); },
        function (err) { board.importMsg = { kind: "bad", text: err.message }; })
      .then(function () { board.importing = null; renderStep(); });
  }

  // Track record: tonight's unique picks, then Unique / Singles / Parlays / Every leg for the period, then day by day
  function boardScore() {
    loadBoard(false);
    if (!board.liveTimer) pollLive();
    var d = board.data;
    var wrap = h("div", { class: "board" });
    wrap.appendChild(boardPeriodBar());
    if (results.msg) wrap.appendChild(h("p", { class: "muted small" }, results.msg));
    var sc = edgeScoreboard();
    if (sc) wrap.appendChild(sc);
    if (board.error) { wrap.appendChild(h("div", { class: "empty" }, board.error)); return wrap; }
    if (!d || board.loading) { wrap.appendChild(h("div", { class: "empty" }, "Loading the record…")); return wrap; }
    wrap.appendChild(h("h3", { class: "section-title" }, boardTitle(d)));
    if (!d.entries.length) { wrap.appendChild(h("div", { class: "empty" }, "No positions in this period.")); return wrap; }
    var L = d.legs;
    if (L.n) wrap.appendChild(h("div", { class: "rs-verdict " + (L.diff > 0 ? "us" : "book") },
      "Every leg you took (" + L.n + " graded): " + L.verdict.replace(/ over \d+ picks/, "")));
    var U = d.unique;
    wrap.appendChild(h("div", { class: "rs-cards rs-cards-4" },
      U ? boardCard("Unique picks", U, "if each were bet once", U.copies > U.logged ? U.logged + " unique across " + U.copies + " legs (repeats count once)." : null) : null,
      boardCard("Singles", d.singles, "at DK's price"),
      boardCard("Parlays", d.parlays, "at the combined price"),
      boardCard("Every leg (singles + parlay legs)", d.legs, "if each leg were bet alone")));
    var uh = uniqueHistory(d.unique_days);
    if (uh) wrap.appendChild(uh);
    wrap.appendChild(h("details", { class: "rs-how" }, h("summary", null, "How this is scored"),
      h("p", null, "Each pick or parlay is frozen when you add it: the line, DraftKings' price, our chance and the book's chance with DK's cut taken out. " +
        "You can remove it until its game tips; after that it stays on the record."),
      h("p", null, "A parlay hits only if every leg hits (an Over goes over, an Under stays under). If a player doesn't play, that leg is void and dropped, like DK does, and the parlay is graded on the legs left. " +
        "Parlay chances multiply the legs as if they were independent, so they're rough."),
      h("p", null, "u = units: +1.50u means you'd be up $1.50 betting $1 on each. Brier works as on the Track record page: lower is closer; a coin flip scores 0.250. " +
        "'Every leg' scores each leg on its own, so you can tell whether a parlay lost on the signals or just on the long odds.")));
    return wrap;
  }

  // ------------------------------------------------------------------ filters (games, bet types, mismatches, lines, edge)
  var MM_SHORT = { pnr: "PnR handler", roll: "Roll man", rim: "Rim attacker", three: "Volume shooter", reb: "Rebounder",
    defout: "Key defender out", usage: "Usage bump", pace: "Pace-up", playmaker: "Playmaker", iso: "Isolation",
    transition: "Transition", post: "Post-up",
    pass_d: "Soft pass D", run_d: "Soft run D", mate_out: "Teammate out", qb_out: "QB out", big_fav: "Big favorite", script_high: "High team total",
    shots_d: "Gives up shots", leaky_d: "Gives up goals", weak_goalie: "Weak goalie", backup_goalie: "Backup goalie",
    pp_chance: "PP chance", pp1: "PP1", high_xgf: "High-scoring night", opp_b2b: "Opp back-to-back", toi_up: "Ice time up",
    home: "Home ice", rink_high: "Generous rink", opp_shoots: "Opp shoots a lot", opp_shoots_sog: "Opp shots on goal",
    own_leaky: "Team allows shots" };
  function mmShort(k) { var m = mismatchByKey(k); return MM_SHORT[k] || (m && m.label) || k; }

  function stepper(label, valueNode, dec, inc, canDec, canInc, aria) {
    return h("div", { class: "stepper" },
      h("div", { class: "stepper-label" }, label),
      h("div", { class: "stepper-row" },
        h("button", { type: "button", class: "stepper-btn", "aria-label": "Decrease " + aria, disabled: !canDec, onclick: dec }, "−"),
        h("div", { class: "stepper-value", "aria-live": "polite" }, valueNode),
        h("button", { type: "button", class: "stepper-btn", "aria-label": "Increase " + aria, disabled: !canInc, onclick: inc }, "+")));
  }

  function filterRow(label, kids, extra) {
    return h("div", { class: "f-row" }, h("div", { class: "f-label" }, label),
      h("div", { class: "f-body" }, h("div", { class: "chips chips-sm" }, kids), extra || null));
  }
  function allNone(onAll, onNone) {
    return h("div", { class: "f-links" },
      h("button", { type: "button", class: "link-btn", onclick: onAll }, "All"),
      h("button", { type: "button", class: "link-btn", onclick: onNone }, "None"));
  }

  function filtersPanel() {
    var box = h("div", { class: "filters", id: "filters" });
    if (state.slateError) box.appendChild(h("div", { class: "empty error" }, h("strong", null, "Couldn't load the slate"), state.slateError));
    box.appendChild(filterRow("Games", state.games.map(function (g) {
      var on = !!state.selected[g.game_id], tip = fmtTime(g.tip_utc);
      return chip([g.away + " @ " + g.home, tip ? h("small", null, " " + tip) : null], on,
        function () { state.selected[g.game_id] = !on; render(); },
        { title: g.has_props ? g.n_props + " " + BK() + " props" + (g.n_alt ? ", " + g.n_alt + " alt lines" : "") : (NFL || NHL ? "No lines yet" : "No DraftKings props yet") });
    }), allNone(function () { state.games.forEach(function (g) { state.selected[g.game_id] = true; }); render(); },
      function () { state.selected = {}; render(); })));
    box.appendChild(filterRow("Markets", MARKETS.map(function (m) {
      return chip(m.short, state.markets[m.key], function () { state.markets[m.key] = !state.markets[m.key]; render(); }, { title: m.name });
    })));
    box.appendChild(filterRow("Signal types", state.mismatches.map(function (m) {
      var on = !!state.picked[m.key];
      return chip(mmShort(m.key), on, function () { if (on) delete state.picked[m.key]; else state.picked[m.key] = true; render(); },
        { title: m.label + (m.plain ? ". " + m.plain : "") });
    }), allNone(function () { state.mismatches.forEach(function (m) { state.picked[m.key] = true; }); render(); },
      function () { state.picked = {}; render(); })));
    box.appendChild(filterRow("Lines", [
      chip("Main only", !state.includeAlt, function () { state.includeAlt = false; render(); }),
      chip("Main + alt", state.includeAlt, function () { state.includeAlt = true; render(); },
        { title: "DraftKings' alternate ladders: lower lines at shorter odds, higher ones at longer odds" })]));
    box.appendChild(filterRow("Minimum edge", MIN_EDGE.map(function (o) {
      return chip(o.name, state.minEdge === o.key, function () { state.minEdge = o.key; render(); }, { title: o.help });
    })));
    return box;
  }

  // ------------------------------------------------------------------ step 4: review
  function elapsedNode(r, inline) {
    if (r.elapsed_s == null) return null;
    return h("span", { class: "muted small tabular", style: inline ? null : { display: "block", marginTop: "6px" } },
      (inline ? " · " : "") + "searched in " + fmtNum(r.elapsed_s, 2) + "s");
  }

  function requestKey() { return JSON.stringify(buildRequest()); }
  function doBuild() {
    if (state.building || buildBlocker()) return;
    var key = requestKey();
    state.building = true;
    state.buildError = null;
    render();
    api("/api/build", { method: "POST", body: buildRequest() }).then(function (r) {
      state.result = r;
      state.resultKey = key;
      state.errorKey = null;
      if (r.freshness) { state.freshness = r.freshness; renderFreshness(); }
    }).catch(function (err) {
      state.buildError = err.message;
      state.errorKey = key;
    }).then(function () { state.building = false; render(); });
  }

  function ring(score) {
    var v = Math.max(0, Math.min(100, Number(score) || 0));
    var r = 22, c = 2 * Math.PI * r;
    var color = v >= 75 ? "var(--up)" : v >= 50 ? "var(--accent)" : "var(--dn)";
    return s("svg", { class: "ring", width: 58, height: 58, viewBox: "0 0 58 58", role: "img", "aria-label": "Closeness " + v + " of 100" },
      s("circle", { cx: 29, cy: 29, r: r, fill: "none", "stroke-width": 6, style: { stroke: "var(--rule-soft)" } }),
      s("circle", { cx: 29, cy: 29, r: r, fill: "none", style: { stroke: color }, "stroke-width": 6, "stroke-linecap": "round",
        "stroke-dasharray": (c * v / 100).toFixed(2) + " " + c.toFixed(2), transform: "rotate(-90 29 29)" }),
      s("text", { x: 29, y: 34, "text-anchor": "middle", "font-size": 16, style: { fill: "var(--ink)" } }, String(v)));
  }

  function parlayCard(p, idx) {
    var m = p.misses || {};
    var odds = m.odds || { actual: p.american_odds, target: state.targetOdds };
    var legs = m.legs || { actual: p.n_legs, target: state.legs };
    var hit = m.hit || {};
    var hk = ["l5", "l10", "l20"].filter(function (k) { return hit[k]; });
    var hitAct = hk.length ? hk.reduce(function (a, k) { return a + hit[k].actual; }, 0) / hk.length : null;
    var hitTgt = hk.length ? hk.reduce(function (a, k) { return a + hit[k].target; }, 0) / hk.length : null;
    var oddsClose = odds.target ? Math.abs(Math.log((dec(odds.actual)) / dec(odds.target))) < 0.1 : false;

    function tile(label, value, target, ok, extra) {
      return h("div", { class: "tile" },
        h("div", { class: "tile-label" }, label, extra),
        h("div", { class: "tile-value " + (ok ? "hit" : "off") }, value),
        h("div", { class: "tile-target" }, "target " + target));
    }
    var hitTitle = hk.map(function (k) { return k.toUpperCase() + " " + fmtPct(hit[k].actual) + " vs " + fmtPct(hit[k].target); }).join(" · ");

    return h("article", { class: "parlay" },
      h("div", { class: "parlay-head" },
        h("span", { class: "parlay-rank" }, "#" + (idx + 1)),
        h("h3", null, p.n_legs + " legs · " + fmtOdds(p.american_odds),
          p.decimal_odds ? h("span", { class: "parlay-u", title: "Profit if it hits, at 1 unit" }, " +" + (p.decimal_odds - 1).toFixed(2) + "u") : null),
        h("div", { class: "parlay-edge" },
          p.avg_edge_pts != null ? h("span", { class: "avg-edge", title: "Average of each leg's edge: our chance minus the price's chance" },
            "avg edge " + signedPts(p.avg_edge_pts) + " pts") : null)),
      chanceHeadline(p),
      p.closeness == null ? null : h("div", { class: "tiles" },
        tile("Odds", fmtOdds(odds.actual), fmtOdds(odds.target), oddsClose,
          h("span", { class: "approx", title: p.odds_note || "Product of single-leg prices; DK's same-game price can differ" }, "approx.")),
        tile("Legs", String(legs.actual), String(legs.target), legs.actual === legs.target),
        h("div", { class: "tile", title: hitTitle },
          h("div", { class: "tile-label" }, "Hit rate"),
          h("div", { class: "tile-value " + (hitAct != null && hitAct >= hitTgt - 1e-9 ? "hit" : "off") }, fmtPct(hitAct)),
          h("div", { class: "tile-target" }, "target " + fmtPct(hitTgt))),
        h("div", { class: "ring-wrap", title: "Closeness to your targets: 100 = perfect" },
          ring(p.closeness), h("div", { class: "tile-label" }, "Closeness"))),
      h("div", { class: "legs" }, (p.legs || []).map(function (l) {
        var row = legRow(l);
        row.appendChild(h("div", { class: "leg-actions", onclick: stopEv, onkeydown: stopEv }, h("span", { class: "spacer" }), addButton(l)));
        makeDraggable(row, l);
        return row;
      })),
      h("div", { class: "parlay-actions" },
        h("button", { type: "button", class: "btn btn-primary btn-sm", onclick: function () { addLegsToSlip(p.legs, null); } }, "Save as parlay"),
        activeSlip() ? h("button", { type: "button", class: "btn btn-sm", onclick: function () { addLegsToSlip(p.legs, state.activeSlip); } },
          "Add all legs to " + activeSlip().name) : null,
        boardParlayButton(p.legs || [], null, "bd-push")));
  }

  // The headline number on every parlay: our estimated chance that every leg hits.
  function chanceHeadline(p) {
    var our = p.parlay_our_chance, book = p.parlay_book_chance, roi = p.parlay_expected_roi;
    if (our == null) return null;
    var good = book != null && our > book;
    return h("div", { class: "chance-head" + (good ? " good" : "") },
      h("div", { class: "chance-big" }, fmtPct(our)),
      h("div", { class: "chance-words" },
        h("strong", null, "Model: all " + p.n_legs + " hit"),
        h("span", { class: "muted small", title: "Legs are treated as independent, so this is a rough number" },
          (book != null ? "Market implies " + fmtPct(book) : "") +
          (roi != null ? " · expected " + (roi >= 0 ? "+" : "−") + Math.abs(Math.round(roi * 100)) + "¢ per $1" : ""))));
  }

  function dec(a) { a = Number(a); return a > 0 ? 1 + a / 100 : 1 + 100 / Math.abs(a); }

  function injuryBadge(status) {
    if (!status) return null;
    var cls = /out/i.test(status) ? "bad" : /questionable|doubtful|probable|gtd/i.test(status) ? "warn" : "";
    return h("span", { class: "badge " + cls, title: "Official injury report" }, status);
  }

  // A pick, in four short lines: who/what/price, the matchup proof, the numbers, then actions.
  // NFL lesson carried from the NBA: a gap that comes from a bigger role (more snaps in the similar
  // games) says more about his role than the matchup. Flag it when the similar games had 10+ points more snap share.
  var ROLE_GAP_MIN = 10;
  function roleBadge(leg) {
    var g = ((leg && leg.edge) || {}).role_gap;
    if (!NFL || g == null || g < ROLE_GAP_MIN) return null;
    return h("span", { class: "badge warn", title: "He played " + Math.round(g) + " more points of snap share in the similar games than in his other games, so part of that gap is a bigger role, not the matchup." }, "bigger role");
  }

  // NFL usage in and out (app/nfl/lineup.py) and this week's cautions (app/nfl/cautions.py)
  function lastName(n) {
    var p = String(n || "").split(" ").filter(function (w) { return !/^(jr\.?|sr\.?|ii|iii|iv|v)$/i.test(w); });
    return p[p.length - 1] || n;
  }
  // What changed around him (app/nfl/lineup.py). The server sends only room members whose coming or going moved
  // his numbers a lot (25%+), so anything here is worth reading; anything smaller isn't shown at all.
  function roomMates(lu) { return ((lu && lu.room) || []).filter(function (m) { return m.matters; }); }
  function mateHead(m) {
    if (m.role === "qb") return m.status === "in" ? "QB " + lastName(m.name) + " starting" : "Backup QB (" + lastName(m.name) + " out)";
    return lastName(m.name) + (m.status === "in" ? (m.injury === "Questionable" ? " playing (Q)" : " playing") : " out");
  }
  function mateNums(m, mk) {
    // lead with the side that matches this week
    var now = m.status === "in" ? [m.avg_with, m.n_with, "with him"] : [m.avg_without, m.n_without, "without him"];
    var then = m.status === "in" ? [m.avg_without, m.n_without, "without"] : [m.avg_with, m.n_with, "with"];
    if (!now[1]) return "no games " + now[2] + " this season";
    return fmtNum(now[0], 1) + " " + mk + " " + now[2] + " (" + now[1] + "g) vs " + fmtNum(then[0], 1) + " " + then[2] + " (" + then[1] + "g)";
  }
  function roomTail(lu) {
    if (!lu) return null;
    var leans = roomMates(lu).some(function (m) { return m.role !== "qb"; });     // app/edge.py: only then is the chance pulled
    if (lu.mode === "unclear" && !leans) return null;            // the QB line already says "no games without him"
    if (lu.mode === "unclear") return (lu.n_match ? "only " + lu.n_match + " of " + lu.n_all + " games match" : "no games match") + ", so we lean on the market";
    if (lu.mode === "matched") return "using the " + lu.n_match + " games that match";
    return null;
  }
  function liveCautions(e, mates) {
    var qb = mates.some(function (m) { return m.role === "qb" && m.status !== "in"; });
    return (e.cautions || []).filter(function (c) { return !(qb && c.key === "qb_change"); });
  }
  function lineupBadges(leg) {             // table rows: one badge when something big changed, plus cautions
    if (!NFL && !NHL) return null;
    var e = (leg && leg.edge) || {}, lu = e.lineup, mates = roomMates(lu), mk = marketShort(leg.market), out = [];
    if (mates.length) out.push(h("span", { class: "badge " + (lu.mode === "unclear" ? "bad" : "warn"),
      title: mates.map(function (m) { return mateHead(m) + ": " + mateNums(m, mk); }).join("; ") + (roomTail(lu) ? "; " + roomTail(lu) : "") },
      mates.slice(0, 2).map(mateHead).join(", ") + (mates.length > 2 ? " +" + (mates.length - 2) : "")));
    liveCautions(e, mates).forEach(function (c) {
      out.push(h("span", { class: "badge bad", title: c.detail + ". " + c.why + " (Measured on " + (c.measured || "2023-2025") + "; lowers our chance.)" }, c.label));
    });
    return out.length ? out : null;
  }
  function roomLine(leg) {                 // cards: one alert line, only when something big changed or a caution applies
    if (!NFL && !NHL) return null;
    var e = (leg && leg.edge) || {}, lu = e.lineup, mk = marketShort(leg.market);
    var mates = roomMates(lu).slice(0, 2), cautions = liveCautions(e, mates), tail = roomTail(lu);
    if (!mates.length && !cautions.length) return null;
    return h("div", { class: "room-line" + (lu && lu.mode === "unclear" ? " unclear" : "") },
      h("span", { class: "room-k", "aria-hidden": "true" }, "!"),
      mates.map(function (m, i) {
        return h("span", { class: "room-m" }, i ? " · " : null, h("b", null, mateHead(m)), " " + mateNums(m, mk));
      }),
      mates.length && tail ? h("span", { class: "room-t" }, " · " + tail) : null,
      cautions.map(function (c) {
        return h("span", { class: "badge bad", title: c.detail + ". " + c.why + " (Measured on " + (c.measured || "2023-2025") + "; lowers our chance.)" }, c.label);
      }));
  }
  // The game in one line: his side of the spread, the points his team is expected to score, extreme weather
  function gameLine(leg) {
    var g = ((leg && leg.edge) || {}).game;
    if (!g) return null;
    var parts = [], script = leg.mismatch === "script_high" || leg.mismatch === "big_fav";   // those already say the line
    if (g.spread != null && !script) parts.push(g.spread === 0 ? "Pick'em" : g.spread > 0 ? "Favored by " + g.spread : Math.abs(g.spread) + "-pt underdog");
    if (g.implied != null && !script) parts.push(fmtNum(g.implied, 1) + " pts expected");
    if (leg.mismatch === "pass_d" || leg.mismatch === "run_d") {
      var dm = (leg.defense_metrics || [])[0];
      if (dm && dm.rank) parts.push(leg.opp_abbr + " " + ordinal(dm.rank) + "-softest " + (leg.mismatch === "pass_d" ? "through the air" : "on the ground") + " to his position");
    }
    if (g.weather) parts.push(g.weather);
    return parts.length ? h("div", { class: "matchup game-line", title: "The game: closing spread, his team's expected points (total + margin) / 2, and the forecast if it's extreme" },
      parts.map(function (t, i) { return h("span", { class: "mu-part" + (i === parts.length - 1 && g.weather && t === g.weather ? " wx" : "") }, t); })) : null;
  }

  function legRow(leg, opts) {
    opts = opts || {};
    var name = leg.player_name || leg.player_name_raw || "Player " + leg.player_id;
    var open = function () { openDrawer(leg); };
    var e = leg.edge || null;
    var t = tierOf(e || leg);
    var js = leg.mismatches && leg.mismatches.length ? leg.mismatches : (leg.mismatch ? [{ key: leg.mismatch, reason: leg.reason }] : []);
    var primary = js.filter(function (j) { return j.key === leg.mismatch; })[0] || js[0];
    var why = null, worse = false;
    if (e && e.matchup_diff != null) {
      var pct = e.avg_other > 0 ? Math.round((e.avg_similar / e.avg_other - 1) * 100) : null;
      worse = isUnder(leg) ? e.matchup_diff >= 0 : e.matchup_diff <= 0;
      why = YES_NO[leg.market] ? ["Got one ", h("b", null, Math.round(e.avg_similar * 100) + "%"), " of the time " +
        String(e.similar_label || "in similar games").replace(/^games\s+/, "") + " vs ", h("b", null, Math.round(e.avg_other * 100) + "%"), " otherwise"]
        : ["Averages ", h("b", null, fmtNum(e.avg_similar, 1)), " " + String(e.similar_label || "in similar games").replace(/^games\s+/, "") +
        " vs ", h("b", null, fmtNum(e.avg_other, 1)), " otherwise" + (pct != null ? " (" + (pct > 0 ? "+" : "") + pct + "%)" : "")];
    } else if (primary && primary.reason) {
      why = primary.reason;
    }
    var facts = [];
    if (e && e.priced === false) facts.push("No " + BK() + " price" + (e.est_odds != null ? ", est. " + fmtOdds(e.est_odds) : ""));

    var strip = formStrip(leg);
    if (!strip && e && e.n20) facts.push((isUnder(leg) ? "Under hit in " : "Over in ") + e.hits20 + " of last " + e.n20);
    if (e && e.sim_line_n) facts.push((isUnder(leg) ? "Under hit in similar games: " : "This line in similar games: ") + e.sim_line_hits + "/" + e.sim_line_n +
      (e.oth_line_n ? " (" + Math.round(e.sim_line_rate * 100) + "% vs " + Math.round(e.oth_line_rate * 100) + "% otherwise)" : ""));
    var others = js.filter(function (j) { return j !== primary; });
    return h("div", {
      class: "leg", role: "button", tabindex: "0", "data-mk": leg.market, "data-tier": t,
      "aria-label": name + ", " + bet(leg, "over ", marketName) + ", " + fmtOdds(leg.over_odds) + (leg.is_alt ? ", alt line" : "") +
        ". " + tierName(t) + ". " + edgeWords(e) + ". Open details",
      onclick: open,
      onkeydown: function (ev) { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); open(); } }
    },
      h("div", { class: "leg-top" },
        h("div", { class: "leg-main" },
          h("div", { class: "leg-player" }, opts.rank ? h("span", { class: "rank" }, rank2(opts.rank)) : null, h("span", { class: "leg-name" }, name),
            h("span", { class: "leg-team" }, leg.team_abbr + " v " + leg.opp_abbr),
            injuryBadge(leg.injury_status),
            leg.stale ? h("span", { class: "badge warn", title: "Hit rates come from before this absence" }, "out " + leg.days_since_last + "d") : null, roleBadge(leg)),
          h("div", { class: "leg-line" }, h("strong", null, bet(leg, "Over ", marketShort)),
            h("span", { class: "leg-odds" + (leg.over_odds == null ? " none" : "") }, leg.over_odds != null ? fmtOdds(leg.over_odds) : "no " + BK() + " line"),
            leg.is_alt ? h("span", { class: "badge alt", title: "DraftKings alternate line" }, "Alt") : null)),
        h("div", { class: "leg-side" },
          e && e.our_chance != null ? h("span", { class: "leg-chance", title: "Model probability he goes over" }, fmtPct(e.our_chance), h("small", null, "model")) : null,
          e && e.book_chance != null ? h("span", { class: "leg-book", title: "The probability DraftKings' price implies, margin removed" }, fmtPct(e.book_chance) + " market") : null,
          e && e.edge_pts != null ? h("span", { class: "edge-pill " + (e.edge_pts > 0 ? "up" : "dn"), title: "Model minus market, in percentage points" }, signedPts(e.edge_pts) + " edge") : null)),
      roomLine(leg),
      why ? h("div", { class: "leg-why" + (worse ? " worse" : "") },
        primary ? h("span", { class: "badge mm-tag", title: "Signal: " + ((mismatchByKey(primary.key) || {}).label || "") }, mmShort(primary.key)) : null,
        others.length ? h("span", { class: "badge mm-more", title: "Also: " + others.map(function (j) { return mmShort(j.key); }).join(", ") }, "+" + others.length) : null,
        " ", why) : null,
      NFL ? gameLine(leg) : matchupLine(leg),
      strip,
      h("div", { class: "leg-facts" }, tierBadge(t),
        opts.proven ? h("span", { class: "badge proven", title: PROVEN_HELP }, "✓ Validated") : null,
        fitBadge(e, leg),
        e && e.small_sample ? h("span", { class: "badge warn", title: "Only a few past games behind this" }, "small sample") : null,
        h("span", null, facts.join(" · "))));
  }

  // Last 20 games as little bars (oldest left, newest right): green = over tonight's line, red = under.
  // The last 5 sit apart on the right so L5 and L20 read at a glance.
  function cap(t) { t = String(t || ""); return t.charAt(0).toUpperCase() + t.slice(1); }
  function metricShort(m) { return m.unit === "%" ? fmtMetricValue({ value: m.value, unit: "%" }) : fmtNum(m.value, 1); }
  // The matchup, in the signal's own words: his side of it x the opponent's side of it = the score.
  // [what he does, what the opponent gives up (ranked friendliest first)]
  var MU_WORDS = {
    pnr: ["his pick-and-roll ball handling", "faces the %s-most PnR handler plays"],
    roll: ["his roll-man volume", "faces the %s-most roll-man plays"],
    rim: ["his rim attacks", "allows the %s-most shots at the rim"],
    three: ["his 3-point volume", "allows the %s-most 3-point attempts"],
    reb: ["his rebound chances", "is the %s-worst rebounding team"],
    playmaker: ["his assists", "allows the %s-most assists"],
    iso: ["his isolation volume", "faces the %s-most isolation plays"],
    transition: ["his transition volume", "allows the %s-most transition plays"],
    post: ["his post-ups", "faces the %s-most post-ups"],
    pace: ["his usage and minutes", "plays at the %s-fastest pace"],
    defout: ["his usage", "is without its top perimeter defender"],
    usage: ["his jump without the teammate", null],
    pass_d: ["his passing volume", "allows the %s-most through the air to his position"],
    run_d: ["his carries", "allows the %s-most rushing yards to his position"]
  };
  function showable(m) { return !!m && m.value != null && (m.unit === "%" || Math.abs(m.value) >= 1); }   // hide bare ratios like 0.3
  function nth(n) { return n === 1 ? "" : ordinal(n); }
  function matchupLine(leg) {
    var pp = leg.player_pct, dp = leg.defense_pct, sc = leg.mismatch_score;
    if (NFL && pp == null && leg.reason) {
      // NFL situations with no "his side x their side" score: say the situation itself
      var dm0 = (leg.defense_metrics || [])[0];
      return h("div", { class: "matchup", title: "The situation behind this signal (" + mmShort(leg.mismatch) + ")" },
        h("span", { class: "mu-part" }, leg.reason),
        dm0 && dm0.rank ? h("span", { class: "mu-part muted" }, ordinal(dm0.rank) + " of " + (dm0.of || 32) + " this week") : null);
    }
    if (pp == null || dp == null || sc == null) return null;
    var pm = (leg.player_metrics || [])[0], dm = (leg.defense_metrics || [])[0];
    if (dm && /league average/i.test(dm.label || "")) dm = null;      // personnel signals: no defense side, scored as neutral (0.5)
    var w = MU_WORDS[leg.mismatch] || ["his side of it", "ranks %s of " + W.teams + " for it"];
    var of = dm && dm.of ? dm.of : W.teams;
    var rank = dm && dm.rank ? dm.rank : Math.round((1 - dp) * (of - 1)) + 1;
    var him = h("span", { class: "mu-part" }, cap(w[0]) + " ", h("b", null, ordinal(Math.round(pp * 100)) + " pct"),
      pm && leg.mismatch === "usage" ? h("small", null, " +" + fmtNum(pm.value, 1) + " PRA per 36 min") : showable(pm) ? h("small", null, " " + metricShort(pm)) : null);
    var opp = w[1] && dm && w[1].indexOf("%s") < 0
      ? h("span", { class: "mu-part" }, leg.opp_abbr + " " + w[1])
      : w[1] && dm
      ? h("span", { class: "mu-part" }, leg.opp_abbr + " " + w[1].split("%s")[0], h("b", null, nth(rank) ? nth(rank) : ""),
          w[1].split("%s")[1].replace(/^-/, rank === 1 ? "" : "-"), showable(dm) ? h("small", null, " " + metricShort(dm)) : null)
      : h("span", { class: "mu-part muted" }, "no defense side (counted as average)");
    return h("div", { class: "matchup", title: "Matchup score = √(his percentile × the opponent's percentile). Both have to be high. " +
        "Here: √(" + fmtNum(pp, 2) + " × " + fmtNum(dp, 2) + ") = " + fmtNum(sc, 2) },
      him, h("span", { class: "mu-op" }, "×"), opp, h("span", { class: "mu-op" }, "="),
      h("span", { class: "mu-score" }, fmtNum(sc, 2)));
  }

  function formCounts(leg) {
    var vals = leg.last20 || [], ids = leg.last20_ids || [], line = Number(leg.line);
    if (!vals.length) return null;
    var sim = {};
    ((leg.edge || {}).similar_game_ids || []).forEach(function (g) { sim[String(g)] = true; });
    var out = { n: vals.length, o: 0, n5: Math.min(5, vals.length), o5: 0, ns: 0, os: 0 };
    vals.forEach(function (v, i) {
      var over = won(leg, v, line);
      if (over) out.o++;
      if (i < 5 && over) out.o5++;
      if (sim[String(ids[i])]) { out.ns++; if (over) out.os++; }
    });
    return out;
  }

  // NFL marks on past games (app/nfl/gameflags.py): QB out, a starter at his position out, extreme weather
  var MARKS = [
    { key: "qb", name: "QB out", color: "var(--mk-qb)" },
    { key: "pos", name: "A regular at his position out", short: "Position mate out", color: "var(--mk-pos)" },
    { key: "wx", name: "Extreme weather", color: "var(--mk-wx)" }];
  function markKeys(flags) { var o = {}; (flags || []).forEach(function (f) { o[f.key] = f.label; }); return o; }
  function markLegend(flagsList, cls) {
    var counts = {};
    (flagsList || []).forEach(function (fl) { (fl || []).forEach(function (f) { counts[f.key] = (counts[f.key] || 0) + 1; }); });
    var parts = MARKS.filter(function (m) { return counts[m.key]; }).map(function (m) {
      return h("span", { class: "mk-key" }, h("i", { class: "mk-sw", style: { background: m.color } }), (m.short || m.name) + " " + counts[m.key]);
    });
    return parts.length ? h("div", { class: cls || "mk-legend" }, parts) : null;
  }

  function formStrip(leg, compact) {
    var vals = (leg.last20 || []).slice().reverse();
    var ids = (leg.last20_ids || []).slice().reverse();
    // NFL: no ticks or similar-game shading on the sheet. The only highlight is which games match this week's
    // room (when a teammate's coming or going moved his numbers a lot); the drawer keeps the marks.
    var flags = NFL ? [] : (leg.last20_flags || []).slice().reverse();
    var anyMark = flags.some(function (f) { return f && f.length; });
    var simSet = {}, outSet = {}, lu = (leg.edge || {}).lineup || {};
    var roomed = NFL && (lu.other_ids || []).length > 0;
    if (!NFL) ((leg.edge || {}).similar_game_ids || []).forEach(function (g) { simSet[String(g)] = true; });
    (NFL ? lu.other_ids || [] : []).forEach(function (g) { outSet[String(g)] = true; });
    if (!vals.length) return null;
    var line = Number(leg.line);
    var n = vals.length, n5 = Math.min(5, n);
    var top = Math.max(line * 1.6, Math.max.apply(null, vals), 1);
    var bw = compact ? 4 : 10, gap = compact ? 1 : 3, split = compact ? 5 : 12, H0 = compact ? 20 : 38;
    var row = compact ? 2.5 : 3.5, TZ = anyMark ? row * 3 + 2 : 0, H = H0 + TZ;
    var W = n * (bw + gap) + split;
    var y = function (v) { return H - Math.max(1.5, (v / top) * H0); };
    var svg = s("svg", { class: "form-svg", width: W, height: H, viewBox: "0 0 " + W + " " + H, "aria-hidden": "true" });
    var overs = 0, overs5 = 0, nSim = 0, simOver = 0, nRoom = 0, roomOver = 0;
    vals.forEach(function (v, i) {
      var over = won(leg, v, line), inL5 = i >= n - n5, hit = over;   // counts = times this bet cashed
      if (hit) { overs++; if (inL5) overs5++; }
      var x = i * (bw + gap) + (inL5 ? split : 0);
      var sim = !!simSet[ids[i]], away = !!outSet[String(ids[i])];
      if (roomed && !away) { nRoom++; if (hit) roomOver++;
        svg.appendChild(s("rect", { x: x - 1, y: TZ, width: bw + 2, height: H0, rx: 1, style: { fill: "var(--sig-bg)" } })); }
      if (sim) { nSim++; if (hit) simOver++;
        svg.appendChild(s("rect", { x: x - 1, y: TZ, width: bw + 2, height: H0, rx: 1, style: { fill: "var(--sig-bg)" } })); }
      var mk = markKeys(flags[i]);
      MARKS.forEach(function (m, r) {
        if (mk[m.key]) svg.appendChild(s("rect", { x: x, y: (r * row).toFixed(1), width: bw, height: (row - 1).toFixed(1), rx: 0.5,
          style: { fill: m.color } }, s("title", null, mk[m.key])));
      });
      svg.appendChild(s("rect", { x: x, y: y(v).toFixed(1), width: bw, height: (H - y(v)).toFixed(1), rx: 1.5,
        opacity: NFL ? (away ? 0.2 : 1) : inL5 || sim ? 1 : 0.5, "stroke-width": sim && !compact ? 1.5 : 0,
        style: { fill: over ? "var(--up, var(--pos))" : "var(--dn, var(--neg))", stroke: sim && !compact ? "var(--sig)" : "none" } }));
    });
    var ly = y(line).toFixed(1);
    svg.appendChild(s("line", { x1: 0, x2: W, y1: ly, y2: ly, "stroke-width": 1, style: { stroke: "var(--ink)" }, opacity: 0.55 }));
    var markHelp = anyMark ? " Ticks above a bar: purple = his QB was out, orange = a regular at his position was out, teal = extreme weather." : "";
    var hl = NFL ? (roomed ? " Shaded = his games with this week's lineup around him; faded = a different lineup." : "") : " Blue = a game like tonight.";
    if (compact) return h("span", { class: "form-mini", title: "Last " + n + " games, oldest to newest. " + (isUnder(leg) ? "Green = stayed under " + line + ", red = hit it." : "Green = cleared " + line + ", red = fell short.") + hl + markHelp }, svg);
    var uh = isUnder(leg), green = uh ? "Green = stayed under " + line + ", red = hit it." : "Green = cleared " + line + ", red = fell short.";
    var strip = h("div", { class: "form-strip" + (uh ? " under-ct" : ""), title: "Last " + n + " games, oldest to newest. " + green + hl + " Dashed line = tonight's line." +
      (uh ? " The counts are times the Under hit." : "") + markHelp },
      svg, uh ? h("span", { class: "form-n" }, "Under hit") : null,
      h("span", { class: "form-n" }, h("b", null, overs5 + "/" + n5), " L5"),
      h("span", { class: "form-n" }, h("b", null, overs + "/" + n), " L" + n),
      nSim ? h("span", { class: "form-n sim" }, h("b", null, simOver + "/" + nSim), " like tonight") : null,
      roomed ? h("span", { class: "form-n sim" }, h("b", null, roomOver + "/" + nRoom), " this lineup") : null);
    return anyMark ? h("div", { class: "form-wrap" }, strip, markLegend(flags)) : strip;
  }

  var PROVEN_HELP = "Validated: the signal shows up in his past games. He averages 8%+ more in games like tonight (4+ games), " +
    "cleared a line this far above his average in 60%+ of them, and the edge is still Solid or better.";

  // ------------------------------------------------------------------ summary panel
  // ------------------------------------------------------------------ step 3: browse
  var BROWSE_TABS = [
    { key: "singles", name: "Singles" },
    { key: "parlays", name: "Parlays" },
    { key: "maker", name: "Parlay maker" }
  ];
  var GOALS = [
    { key: "recommended", name: "Best", help: "Solid-or-better edges at everyday prices (−400 to +150) that keep clearing tonight's line." },
    { key: "safest", name: "Safest", help: "Only picks that beat their price, stacked likeliest-first. Shorter odds, smaller payouts." },
    { key: "best_value", name: "Best value", help: "The biggest edges over the price, best first. Often longer odds." },
    { key: "targets", name: "Hit my targets", help: "Set the odds, legs and hit rates you want; we find the parlays that come closest." }
  ];
  var SINGLES_SORTS = [
    { key: "edge", name: "Largest edge", val: function (p) { return (p.edge || {}).edge_pts || 0; } },
    { key: "fit", name: "Best signal fit", val: function (p) { var r = fitOf(effLeg(p)); return r == null ? -2 : r; } },
    { key: "chance", name: "Highest probability", val: function (p) { return (p.edge || {}).our_chance || 0; } },
    { key: "roi", name: "Expected return", val: function (p) { return p.expected_roi || 0; } },
    { key: "proof", name: "Widest signal gap", val: function (p) { return (p.edge || {}).matchup_diff_pct || 0; } },
    { key: "simline", name: "Line hit in similar games", val: function (p) {
      var e = p.edge || {}; return e.sim_line_n ? e.sim_line_rate + (e.sim_line_rate - (e.oth_line_rate || 0)) / 100 : -1; } }
  ];

  function stopEv(e) { e.stopPropagation(); }

  function requestSummaryText() {
    var ids = selectedGameIds(), mk = selectedMarkets(), mm = pickedMismatches();
    return [
      ids.length === state.games.length ? "All games" : ids.length + " of " + state.games.length + " games",
      mm.length === state.mismatches.length ? "all signal types" : mm.length + " signal type" + (mm.length === 1 ? "" : "s"),
      mk.length === MARKETS.length ? "all markets" : mk.map(marketShort).join(", "),
      state.includeAlt ? "alt lines on" : "main lines",
      minEdgeOpt(state.minEdge).name.toLowerCase()
    ].join(" · ");
  }

  // Singles = every pick, with the proven-matchup ones flagged (they used to be a separate tab).
  function singlesData(r) {
    var proven = {}, seen = {}, all = [];
    (r.best_mismatches || []).forEach(function (l) { proven[legKey(l)] = true; });
    (r.singles || []).forEach(function (l) { seen[legKey(l)] = true; all.push(l); });
    (r.best_mismatches || []).forEach(function (l) { if (!seen[legKey(l)]) all.push(l); });
    return { all: all, proven: proven, provenList: r.best_mismatches || [] };
  }

  function stepBrowse() {
    var wrap = h("div", { class: "browse" });
    var blocker = buildBlocker();
    var stale = !state.result || state.resultKey !== requestKey();
    if (!blocker && stale && !state.building && state.errorKey !== requestKey()) setTimeout(doBuild, 0);

    var r0 = state.result, sd0 = r0 ? singlesData(r0) : null;
    wrap.appendChild(missionBanner(sd0));
    wrap.appendChild(h("div", { class: "browse-head" },
      h("button", {
        type: "button", class: "filter-toggle", "aria-expanded": String(!!state.filtersOpen), "aria-controls": "filters",
        onclick: function () { state.filtersOpen = !state.filtersOpen; render(); }
      }, h("span", { class: "ft-label" }, "Filters"), h("span", { class: "ft-sum" }, requestSummaryText()),
        h("span", { class: "ft-caret", "aria-hidden": "true" }, state.filtersOpen ? "▴" : "▾")),
      propSearchBox(),
      state.building ? h("span", { class: "muted small", "aria-live": "polite" }, "Updating…") : null));
    if (state.filtersOpen) wrap.appendChild(filtersPanel());
    if (blocker) { wrap.appendChild(h("div", { class: "empty" }, h("strong", null, blocker))); return wrap; }

    var r = state.result;
    var counts = r ? { singles: singlesData(r).all.length, parlays: (r.parlays || []).length } : {};
    wrap.appendChild(h("div", { class: "seg", role: "tablist", "aria-label": "What to browse" }, BROWSE_TABS.map(function (t) {
      var n = counts[t.key];
      return h("button", {
        type: "button", role: "tab", class: "seg-btn", "aria-selected": String(state.browseTab === t.key),
        onclick: function () { state.browseTab = t.key; render(); }
      }, t.name, n != null ? h("span", { class: "seg-n" }, String(n)) : null);
    })));

    if (state.buildError) wrap.appendChild(h("div", { class: "empty error" }, h("strong", null, "Couldn't run the screen"), state.buildError));
    if (!r) {
      if (state.building) { wrap.appendChild(h("div", { class: "skeleton" })); wrap.appendChild(h("div", { class: "skeleton" })); }
      return wrap;
    }
    var body = h("div", { class: "browse-body" + (state.building ? " updating" : "") });
    wrap.appendChild(body);
    body.appendChild(state.browseTab === "parlays" ? parlaysTab(r) : state.browseTab === "maker" ? makerTab(r) : singlesTab(r));
    return wrap;
  }

  function sideFilter(list) {
    var nu = list.filter(isUnder).length, no = list.length - nu;
    if (!nu) { state.browseSide = "all"; return null; }
    return h("div", { class: "chips chips-sm", role: "group", "aria-label": "Over or under" },
      chip("Overs · YES (" + no + ")", state.browseSide === "over", function () { state.browseSide = state.browseSide === "over" ? "all" : "over"; render(); },
        { title: "Only Over picks (Kalshi YES)" }),
      chip("Unders · NO (" + nu + ")", state.browseSide === "under", function () { state.browseSide = state.browseSide === "under" ? "all" : "under"; render(); },
        { title: "Only Under picks (Kalshi NO): a strong player in one of tonight's toughest matchups for his game" }));
  }
  function marketFilter(list) {
    var present = {};
    list.forEach(function (l) { present[l.market] = (present[l.market] || 0) + 1; });
    var keys = MARKETS.filter(function (m) { return present[m.key]; });
    if (state.browseMarket !== "all" && !present[state.browseMarket]) state.browseMarket = "all";
    return h("div", { class: "chips chips-sm", role: "group", "aria-label": "Bet type" },
      chip("All (" + list.length + ")", state.browseMarket === "all", function () { state.browseMarket = "all"; render(); }),
      keys.map(function (m) {
        return chip(m.short + " (" + present[m.key] + ")", state.browseMarket === m.key, function () { state.browseMarket = m.key; render(); });
      }));
  }

  // ------------------------------------------------------------------ prop search
  function propText(l) {
    return [l.player_name || l.player_name_raw || "", l.team_abbr || "", l.opp_abbr || "", marketName(l.market), marketShort(l.market)].join(" ").toLowerCase();
  }
  function propMatch(l) {
    var q = state.propQuery.trim().toLowerCase();
    if (q.length < 2) return true;
    var t = propText(effLeg(l));
    return q.split(/\s+/).every(function (w) { return t.indexOf(w) >= 0; });
  }
  var propTimer = null, propToken = 0;
  function fetchProps() {
    var q = state.propQuery.trim(), tok = ++propToken;
    if (q.length < 2) { state.propHits = null; return; }
    var words0 = q.split(/\s+/), first = words0[0];
    var qs = new URLSearchParams({ q: first });
    if (state.date || state.slateDate) qs.set("date", state.date || state.slateDate);
    api("/api/props?" + qs.toString()).then(function (r) {
      if (tok !== propToken) return;
      var rest = words0.slice(1).map(function (w) { return w.toLowerCase(); });
      state.propHits = (r.props || []).filter(function (p) { var t = propText(p); return rest.every(function (w) { return t.indexOf(w) >= 0; }); });
      render();
    }).catch(function () { if (tok === propToken) { state.propHits = []; render(); } });
  }
  function propSearchBox() {
    return h("label", { class: "prop-search" + (state.propQuery ? " has-q" : "") },
      h("span", { class: "ps-icon", "aria-hidden": "true" }, "⌕"),
      h("input", { id: "prop-search", type: "search", placeholder: "Search props: player, team or bet (e.g. castle ast)", value: state.propQuery,
        "aria-label": "Search props", autocomplete: "off",
        oninput: function (ev) {
          var v = ev.target.value, pos = ev.target.selectionStart;
          state.propQuery = v;
          if (state.browseTab !== "singles") state.browseTab = "singles";
          clearTimeout(propTimer); propTimer = setTimeout(fetchProps, 220);
          render();
          var el = $("prop-search"); if (el) { el.focus(); try { el.setSelectionRange(pos, pos); } catch (e) { /* type=search */ } }
        },
        onkeydown: function (ev) { if (ev.key === "Escape") { state.propQuery = ""; state.propHits = null; render(); } } }),
      state.propQuery ? h("button", { type: "button", class: "ps-x", "aria-label": "Clear search",
        onclick: function (ev) { ev.preventDefault(); state.propQuery = ""; state.propHits = null; render(); } }, "✕") : null);
  }
  // Props on the slate that match the search but aren't on the signal sheet: open any of them for the full report.
  function otherProps(all) {
    var hits = state.propHits;
    if (!hits || !hits.length) return null;
    var have = {};
    all.forEach(function (l) { have[legKey(l)] = true; });
    var rest = hits.filter(function (p) { return !have[legKey(p)]; });
    if (!rest.length) return null;
    return h("div", { class: "other-props" },
      h("div", { class: "op-head" }, "Other props on the slate", h("span", { class: "muted" }, " · no signal, open for the full report")),
      h("div", { class: "op-list" }, rest.slice(0, 30).map(function (p) {
        var leg = { player_id: p.player_id, player_name: p.player_name_raw, team_abbr: p.team_abbr, opp_abbr: p.opp_abbr,
          market: p.market, line: p.line, over_odds: p.over_odds, mismatch: state.mismatch };
        return h("button", { type: "button", class: "op-row", "data-mk": p.market, onclick: function () { openDrawer(leg); } },
          h("span", { class: "op-name" }, p.player_name_raw), h("span", { class: "op-team muted" }, p.team_abbr + " v " + p.opp_abbr),
          h("span", { class: "op-line" }, bet(p, "Over ", marketShort)),
          h("span", { class: "op-odds" }, p.over_odds != null ? fmtOdds(p.over_odds) : "—"));
      })));
  }

  function singlesTab(r) {
    var box = h("div");
    var d = singlesData(r);
    var base = state.provenOnly ? d.provenList : d.all;
    if (!d.all.length) {
      if (state.propQuery.trim().length >= 2) { var more0 = otherProps([]); if (more0) { box.appendChild(more0); return box; } }
      box.appendChild(h("div", { class: "empty" }, h("strong", null, "No signals passed the screen"), r.message || "Open the screen to add games or signal types, or lower the minimum edge."));
      return box;
    }
    var sort = SINGLES_SORTS.filter(function (o) { return o.key === state.singlesSort; })[0] || SINGLES_SORTS[0];
    box.appendChild(h("div", { class: "list-tools" },
      sideFilter(base),
      marketFilter(base),
      h("div", { class: "list-tools-right" },
        chip("Validated only", state.provenOnly, function () { state.provenOnly = !state.provenOnly; render(); }, { title: PROVEN_HELP }),
        chip("Similar 85%+", state.simLineOnly, function () { state.simLineOnly = !state.simLineOnly; render(); },
          { title: "Only picks that cleared tonight's exact line in 85% or more of his similar games this season (Unders: stayed under in 85%+)" }),
        chip("Fit .30+", state.fitOnly, function () { state.fitOnly = !state.fitOnly; render(); },
          { title: "Only picks where his games this season follow the signal: fit r of 0.30 or more, or −0.30 or less for Unders (the line in See the fit)" }),
        chip("Last 20 65%+", state.l20Only, function () { state.l20Only = !state.l20Only; render(); },
          { title: NFL ? "Only picks he's gone over in 65%+ of his games this season" : "Only picks he's gone over in 13 or more of his last 20 games (65%+); Unders: stayed under in 13+" }),
        h("div", { class: "view-toggle", role: "group", "aria-label": "Layout" },
          [["cards", "Cards"], ["table", "Table"]].map(function (o) {
            return h("button", { type: "button", "aria-pressed": String(state.singlesView === o[0]), onclick: function () { state.singlesView = o[0]; render(); } }, o[1]);
          })),
        h("label", { class: "sort-wrap" }, h("span", { class: "muted small" }, "Sort"),
          h("select", { class: "sort-select", onchange: function (ev) { state.singlesSort = ev.target.value; render(); } },
            SINGLES_SORTS.map(function (o) { return h("option", { value: o.key, selected: o.key === sort.key }, o.name); }))))));
    if (!base.length) {
      box.appendChild(h("div", { class: "empty" }, h("strong", null, "No validated signals tonight"), "Turn off Validated only to see the full sheet."));
      return box;
    }
    var list = base.filter(function (l) { return (state.browseSide === "all" || (state.browseSide === "under") === isUnder(l)) && (state.browseMarket === "all" || l.market === state.browseMarket) && (!state.simLineOnly || simLineOk(l)) && (!state.l20Only || l20Ok(l)) && (!state.fitOnly || fitOk(l)) && propMatch(l); });
    if (state.propQuery.trim().length >= 2) {
      var more = otherProps(d.all);
      box.appendChild(h("div", { class: "search-sum muted small" }, list.length + " signal" + (list.length === 1 ? "" : "s") + " match “" + state.propQuery.trim() + "”" +
        (more ? " · plus other props below" : "")));
      if (more) box.appendChild(more);
      if (!list.length) return box;
    }
    list = list.slice().sort(function (a, b) { return sort.val(b) - sort.val(a); });   // base line: rows don't jump while you step
    if (state.singlesView === "table") {
      box.appendChild(h("div", { class: "sig-table", role: "table", "aria-label": "Signals" },
        sigHeader(sort.key),
        list.map(function (l, i) { return sigRow(l, i, !!d.proven[legKey(l)]); })));
    } else {
      box.appendChild(h("div", { class: "legs cards" }, list.map(function (l, i) { return browseRow(l, i, !!d.proven[legKey(l)]); })));
    }
    box.appendChild(h("p", { class: "muted small list-foot" }, "Tap a signal for the full report. Model = our chance the pick cashes (he goes over, or stays under on a NO pick); market = DraftKings' chance with its margin removed. " +
      "Edge is the gap in points. Validated = the signal held up in his past games like tonight."));
    box.appendChild(aboutSignals());
    return box;
  }

  function missionBanner(sd) {
    function stat(v, label, cls) { return h("div", { class: "m-stat " + (cls || "") }, h("b", null, v), h("span", null, label)); }
    return h("section", { class: "mission", "aria-label": "What this is" },
      h("div", { class: "m-text" },
        h("div", { class: "m-label" }, "The signal sheet" + (state.slateDate ? " · " + longDate(state.slateDate) : "")),
        h("p", { class: "m-thesis" }, "No game, spread, prop, or stock can ever be fully modeled, so we don't try. " +
          "Instead, we hand you a morning ", h("em", null, "signal sheet"), " for your discretion to refine. ",
          h("span", { class: "m-tag" }, "Just like Wall Street."))),
      h("div", { class: "m-stats" },
        stat(sd ? String(sd.all.length) : "…", "signals tonight"),
        stat(sd ? String(sd.provenList.length) : "…", "validated", "m-val"),
        stat(String(state.games.length || "…"), "games")));
  }

  function aboutSignals() {
    return h("details", { class: "about" }, h("summary", null, "How signals work"),
      h("p", null, "A basketball game has too many moving parts to model completely, so this doesn't try. It looks for signals instead: " +
        "situations where a player's numbers reliably move, like a high-usage teammate being out, an opponent that is soft against his play type, or a fast pace."),
      h("p", null, "Each signal is checked against his own games this season (the games like tonight vs the rest), turned into a probability, " +
        "and compared with DraftKings' price after its margin is taken out. The idea comes from quant trading: you don't need the full model " +
        "of a complex system to find a relationship that holds up."),
      h("p", null, "Every day before the first game the top signals are logged, and after the games they are graded. That record is on the Track record tab."));
  }

  // One signal as a table row: who, the bet, the signal and its evidence, recent form, then the numbers.
  var SIG_COLS = [
    { key: null, label: "#", cls: "c-rank" }, { key: null, label: "Player", cls: "c-player" }, { key: null, label: "Bet", cls: "c-bet" },
    { key: "proof", label: "Signal", cls: "c-sig" }, { key: null, label: "Last 20", cls: "c-form" },
    { key: "chance", label: "Model %", cls: "c-num" }, { key: null, label: "Mkt %", cls: "c-num" },
    { key: "edge", label: "Edge", cls: "c-num" }, { key: null, label: "", cls: "c-act" }];
  // Tonight's exact line in the similar games vs his other games (whole season). 85%+ in similar games = the filter.
  var SIM_LINE_MIN = 0.85;
  function simLine(e, leg) {
    if (!e || !e.sim_line_n) return null;
    var good = e.sim_line_rate >= SIM_LINE_MIN;
    if (isUnder(leg)) return h("div", { class: "sub num sim-line" + (good ? " good" : ""),
      title: "Stayed under tonight's line in " + e.sim_line_hits + " of " + e.sim_line_n + " similar games" +
        (e.oth_line_n ? ", vs " + e.oth_line_hits + " of " + e.oth_line_n + " in his other games" : "") },
      "Under hit " + e.sim_line_hits + "/" + e.sim_line_n + " (" + Math.round(e.sim_line_rate * 100) + "%)" +
      (e.oth_line_n ? " vs " + Math.round(e.oth_line_rate * 100) + "%" : ""));
    return h("div", { class: "sub num sim-line" + (good ? " good" : ""),
      title: "Cleared tonight's line in " + e.sim_line_hits + " of " + e.sim_line_n + " similar games" +
        (e.oth_line_n ? ", vs " + e.oth_line_hits + " of " + e.oth_line_n + " in his other games" : "") },
      "Line " + e.sim_line_hits + "/" + e.sim_line_n + " (" + Math.round(e.sim_line_rate * 100) + "%)" +
      (e.oth_line_n ? " vs " + Math.round(e.oth_line_rate * 100) + "%" : ""));
  }
  function simLineOk(l) { var e = effLeg(l).edge || {}; return e.sim_line_n > 0 && e.sim_line_rate >= SIM_LINE_MIN; }
  var L20_MIN = 0.65;
  var FIT_MIN = 0.30;
  function fitOk(l) { var r = fitOf(effLeg(l)); return r != null && r >= FIT_MIN; }   // Unders: raw r <= -FIT_MIN
  function fitBadge(e, leg) {
    if (e && e.fit_r == null && e.fit_few != null)
      return h("span", { class: "badge fit-badge fit-none", title: "Only " + e.fit_few + " games like tonight this season; a fit needs 8+ to count" },
        "fit · " + e.fit_few + " games");
    if (!e || e.fit_r == null) return null;
    var r = e.fit_r, a = Math.abs(r), u = isUnder(leg), g = u ? -r : r;   // g > 0 = fits the bet
    var cls = g >= .5 ? "fit-strong" : g >= .3 ? "fit-good" : g >= .1 ? "fit-weak" : "fit-none";
    var word = g < 0 && a >= .1 ? "wrong way" : a < .1 ? "no fit" : a < .3 ? "weak fit" : a < .5 ? "good fit" : "strong fit";
    return h("span", { class: "badge fit-badge " + cls, title: "How closely his " + (e.fit_n || "") + " games this season follow this signal (r from −1 to 1; the fit line in See the fit)" +
      (u ? ". For an Under, negative is good: −.30 or lower is a good fit." : "") },
      "r " + (r < 0 ? "−" : "") + a.toFixed(2).replace(/^0/, "") + " · " + word);
  }
  function l20Ok(l) { var e = effLeg(l).edge || {}; return e.n20 > 0 && e.hits20 / e.n20 >= L20_MIN; }

  function sigHeader(cur) {
    return h("div", { class: "sr sr-head", role: "row" }, SIG_COLS.map(function (c) {
      if (!c.key) return h("div", { class: "c " + c.cls, role: "columnheader" }, c.label);
      return h("button", { type: "button", role: "columnheader", class: "c " + c.cls + " sortable" + (cur === c.key ? " on" : ""),
        "aria-sort": cur === c.key ? "descending" : "none",
        onclick: function () { state.singlesSort = c.key; render(); } }, c.label, cur === c.key ? " ▾" : "");
    }));
  }
  function sigRow(base, i, proven) {
    var leg = effLeg(base), k = legKey(base), e = leg.edge || {};
    var name = leg.player_name || leg.player_name_raw || "Player " + leg.player_id;
    var t = tierOf(e.tier ? e : leg);
    var js = leg.mismatches && leg.mismatches.length ? leg.mismatches : (leg.mismatch ? [{ key: leg.mismatch, reason: leg.reason }] : []);
    var primary = js.filter(function (j) { return j.key === leg.mismatch; })[0] || js[0];
    var ev = null, worse = false;
    if (e.matchup_diff != null) {
      var pct = e.avg_other > 0 ? Math.round((e.avg_similar / e.avg_other - 1) * 100) : null;
      worse = isUnder(leg) ? e.matchup_diff >= 0 : e.matchup_diff <= 0;
      ev = fmtNum(e.avg_similar, 1) + " vs " + fmtNum(e.avg_other, 1) + (pct != null ? " (" + (pct > 0 ? "+" : "") + pct + "%)" : "");
    }
    var fc = formCounts(leg);
    var edge = e.edge_pts;
    var open = function () { openDrawer(leg); };
    var row = h("div", {
      class: "sr" + (state.lineLoading[k] ? " loading" : ""), role: "row", tabindex: "0",
      "aria-label": name + ", " + bet(leg, "over ", marketName) + ". " + edgeWords(e) + ". Open report",
      onclick: open, onkeydown: function (ev2) { if (ev2.target === row && (ev2.key === "Enter" || ev2.key === " ")) { ev2.preventDefault(); open(); } }
    },
      h("div", { class: "c c-rank" }, String(i + 1)),
      h("div", { class: "c c-player" },
        h("div", { class: "p-name" }, name, proven ? h("span", { class: "val", title: PROVEN_HELP }, "V") : null),
        h("div", { class: "sub" }, leg.team_abbr + " v " + leg.opp_abbr, injuryBadge(leg.injury_status),
          leg.stale ? h("span", { class: "badge warn", title: "Hit rates come from before this absence" }, "out " + leg.days_since_last + "d") : null, roleBadge(leg), lineupBadges(leg))),
      h("div", { class: "c c-bet", onclick: stopEv },
        h("div", { class: "bet-line" }, lineStepper(leg, function (d) { stepBrowseLine(base, d); }, state.lineLoading[k]),
          h("span", { class: "mk" }, marketShort(leg.market))),
        h("div", { class: "sub" }, h("span", { class: "num" }, leg.over_odds != null ? fmtOdds(leg.over_odds) : "no line"),
          leg.is_alt ? h("span", { class: "tag" }, "alt") : null,
          leg !== base ? h("button", { type: "button", class: "link-btn", onclick: function () { delete state.lineOverrides[k]; render(); } }, "reset") : null)),
      h("div", { class: "c c-sig" },
        h("div", { class: "sig-name" }, primary ? mmShort(primary.key) : "—",
          js.length > 1 ? h("span", { class: "muted", title: "Also: " + js.filter(function (j) { return j !== primary; }).map(function (j) { return mmShort(j.key); }).join(", ") }, " +" + (js.length - 1)) : null),
        h("div", { class: "sub num" + (worse ? " dn" : "") }, ev || (primary && primary.reason ? "" : "")),
        simLine(e, leg)),
      h("div", { class: "c c-form" }, formStrip(leg, true),
        h("div", { class: "sub num" + (isUnder(leg) ? " under-ct" : ""), title: isUnder(leg) ? "Times the Under hit (last 5 · last 20 · similar games)" : null },
          fc && isUnder(leg) ? "Under hit " : "", fc ? fc.o5 + "/" + fc.n5 + " · " + fc.o + "/" + fc.n + (fc.ns ? " · " : "") : "", fc && fc.ns ? h("span", { class: "simc" }, fc.os + "/" + fc.ns) : null)),
      h("div", { class: "c c-num" }, pct1(e.our_chance)),
      h("div", { class: "c c-num muted" }, e.book_chance != null ? pct1(e.book_chance) : (e.est_book_chance != null ? "~" + pct1(e.est_book_chance) : "—")),
      h("div", { class: "c c-num c-edge " + (edge > 0 ? "up" : edge < 0 ? "dn" : "") }, pts1(edge), h("span", { class: "meter m" + ({ Strong: 3, Solid: 2, Lean: 1 }[t] || 0), title: tierName(t) })),
      h("div", { class: "c c-act", onclick: stopEv }, boardButton(leg), addButton(leg)));
    makeDraggable(row, leg);
    return row;
  }

  // ------------------------------------------------------------------ parlay maker
  // A balanced set of 1u parlays over the picks you check: every pick in exactly the same number of parlays,
  // so every pick has the same units at risk, as if you bet them all as singles at one size. The engine is
  // web/maker.js; this is the screen around it.
  var mk = (function () {
    var d = { r: 4, kmin: 2, kmax: 4, target: 0.5 };
    try { Object.assign(d, JSON.parse(localStorage.getItem("sgnl-maker") || "{}")); } catch (e) { /* private mode */ }
    return { r: d.r, kmin: d.kmin, kmax: d.kmax, target: d.target, pick: {}, seed: 1, res: null, key: null, adding: false };
  })();
  function mkSave() {
    try { localStorage.setItem("sgnl-maker", JSON.stringify({ r: mk.r, kmin: mk.kmin, kmax: mk.kmax, target: mk.target })); } catch (e) { /* private mode */ }
  }
  function mkLegKey(l) { return l.player_id + "|" + l.market + "|" + l.line + "|" + (isUnder(l) ? "u" : "o"); }
  function mkPool(r) {
    var out = [], seen = {};
    (board.today || []).forEach(function (e) {
      var l = e.legs && e.legs[0];
      if (e.kind !== "single" || !l || e.result != null || e.american_odds == null || e.our_chance == null || e.book_fair == null) return;
      var k = mkLegKey(l);
      if (seen[k]) return; seen[k] = 1;
      out.push({ key: k, src: "pos", l: l, gameLabel: l.team_abbr + " v " + l.opp_abbr, p: e.our_chance, q: e.book_fair, d: dec(e.american_odds), odds: e.american_odds, game: l.game_id,
        leg: { player_id: l.player_id, player_name: l.player_name, game_id: l.game_id, team_abbr: l.team_abbr, opp_abbr: l.opp_abbr,
          market: l.market, line: l.line, over_odds: l.over_odds, est_odds: l.est_odds, is_alt: !!l.is_alt, our_chance: l.our_chance,
          edge_tier: l.edge_tier, mismatch: l.mismatch, side: l.side || "over" } });
    });
    var sheet = [];
    singlesData(r).all.forEach(function (base) {
      var l = effLeg(base), e = l.edge || {}, q = e.book_chance != null ? e.book_chance : e.est_book_chance;
      if (l.over_odds == null || e.our_chance == null || q == null) return;
      var k = mkLegKey(l);
      if (seen[k]) return; seen[k] = 1;
      sheet.push({ key: k, src: "sheet", l: l, gameLabel: l.team_abbr + " v " + l.opp_abbr, p: e.our_chance, q: q, d: dec(l.over_odds), odds: l.over_odds, game: l.game_id, leg: boardLeg(l) });
    });
    sheet.sort(function (a, b) { return (b.p - b.q) - (a.p - a.q); });
    return out.concat(sheet.slice(0, 40));
  }
  function mkOn(x) { return mk.pick[x.key] != null ? mk.pick[x.key] : x.src === "pos"; }
  function mkPickChip(x) {
    var on = mkOn(x), edge = x.p - x.q;
    return h("button", { type: "button", class: "pl-pick" + (on ? " on" : ""), "aria-pressed": String(on),
      title: "Model " + fmtPct(x.p) + ", market " + fmtPct(x.q) + " · " + x.l.team_abbr + " v " + x.l.opp_abbr,
      onclick: function () { mk.pick[x.key] = !on; render(); } },
      h("b", null, lastName(x.l.player_name)), " " + bet(x.l, "o", marketShort),
      h("span", { class: "muted" }, " " + fmtOdds(x.odds) + " · " + (edge >= 0 ? "+" : "") + (edge * 100).toFixed(1)));
  }
  function mkPctS(x) { return (x >= 0 ? "+" : "−") + Math.abs(Math.round(x * 100)) + "%"; }
  function mkChance(x) { return x < .005 && x > 0 ? "<1%" : Math.round(x * 100) + "%"; }
  function mkU(x) { return (x >= 0 ? "+" : "−") + Math.abs(x).toFixed(1) + "u"; }

  function makerTab(r) {
    loadBoardToday(false);
    if (!window.SGNLMaker) return h("div", { class: "empty" }, "The parlay maker didn't load. Reload the page.");
    var box = h("div", { class: "maker" });
    box.appendChild(h("p", { class: "muted small goal-help" },
      "Check the picks you like. Every pick goes into the same number of 1u parlays, so each one has the same units at risk, " +
      "just like betting them all as singles at one size, and the set averages the return you aim for. No two legs from one game."));
    var pool = mkPool(r), pos = pool.filter(function (x) { return x.src === "pos"; }), sheet = pool.filter(function (x) { return x.src === "sheet"; });
    if (pos.length) box.appendChild(h("div", { class: "mk-group" }, h("div", { class: "mk-gl" }, "Your positions today"),
      h("div", { class: "pl-picks" }, pos.map(mkPickChip))));
    if (sheet.length) box.appendChild(h("div", { class: "mk-group" }, h("div", { class: "mk-gl" }, "Signals on the sheet ",
      h("small", { class: "muted" }, "· best edges first (the number is model minus market, in points)")),
      h("div", { class: "pl-picks" }, sheet.map(mkPickChip))));
    var chosen = pool.filter(mkOn);

    function set(k, v) { mk[k] = v; mkSave(); render(); }
    var rch = window.SGNLMaker.reach(chosen, mk.kmin, mk.kmax);
    box.appendChild(h("div", { class: "stepper-grid" },
      stepper("Each pick in", [String(mk.r), h("small", null, mk.r === 1 ? " parlay" : " parlays")],
        function () { set("r", Math.max(1, mk.r - 1)); }, function () { set("r", Math.min(20, mk.r + 1)); }, mk.r > 1, mk.r < 20, "parlays per pick"),
      stepper("Fewest legs", String(mk.kmin), function () { set("kmin", Math.max(2, mk.kmin - 1)); },
        function () { set("kmin", Math.min(mk.kmax, mk.kmin + 1)); }, mk.kmin > 2, mk.kmin < mk.kmax, "fewest legs"),
      stepper("Most legs", String(mk.kmax), function () { set("kmax", Math.max(mk.kmin, mk.kmax - 1)); },
        function () { set("kmax", Math.min(6, mk.kmax + 1)); }, mk.kmax > mk.kmin, mk.kmax < 6, "most legs"),
      stepper("Average return", mkPctS(mk.target), function () { set("target", Math.max(0, Math.round((mk.target - 0.1) * 10) / 10)); },
        function () { set("target", Math.min(5, Math.round((mk.target + 0.1) * 10) / 10)); }, mk.target > 0, mk.target < 5, "target average return")));
    if (rch) box.appendChild(h("p", { class: "muted small" }, "With " + mk.kmin + (mk.kmin === mk.kmax ? "" : " to " + mk.kmax) +
      "-leg parlays from these picks, the average return can land around " + mkPctS(rch.lo) + (mk.kmin === mk.kmax ? "" : " to " + mkPctS(rch.hi)) +
      " (model). Expected return = what $1 brings back on average if our chances are right, minus the $1."));

    if (chosen.length < 2) { box.appendChild(h("div", { class: "empty" }, "Check at least 2 picks.")); return box; }
    var key = JSON.stringify([chosen.map(function (x) { return x.key + x.odds; }), mk.r, mk.kmin, mk.kmax, mk.target, mk.seed]);
    if (mk.key !== key) { mk.key = key; mk.res = window.SGNLMaker.build(chosen, { r: mk.r, kmin: mk.kmin, kmax: mk.kmax, target: mk.target, seed: mk.seed }); }
    var res = mk.res;
    if (res.error) { box.appendChild(h("div", { class: "empty" }, h("strong", null, "Can't build this set"), res.error)); return box; }
    var st = res.stats;

    if (!res.reached) box.appendChild(h("p", { class: "small tgt-note" }, "A " + mkPctS(mk.target) + " average isn't reachable with " +
      mk.kmin + (mk.kmin === mk.kmax ? "" : "–" + mk.kmax) + "-leg parlays from these picks; this is the closest. " +
      (mk.target > st.avgEV ? "Allow more legs for more." : "Allow fewer legs for less.")));
    function tile(label, big, sub) { return h("div", { class: "mk-tile" }, h("div", { class: "mk-tl" }, label), h("div", { class: "mk-tb" }, big), sub ? h("div", { class: "muted small" }, sub) : null); }
    box.appendChild(h("div", { class: "mk-tiles" },
      tile("Parlays", String(st.parlays), st.stake + "u staked at 1u each · " + st.avgLegs.toFixed(1) + " legs on average"),
      tile("At risk per pick", mk.r + "u", st.even ? "Every pick in exactly " + mk.r + " parlay" + (mk.r > 1 ? "s" : "") + ", the same as " + mk.r + "u singles" : "Not even, rebuild"),
      tile("Average return", mkPctS(st.avgEV), "model · " + mkPctS(st.avgEVHalf) + " at half the edge · average odds " + fmtOdds(decToAmerican(st.avgDec))),
      tile("Set finishes up", mkChance(st.model.profit), mkChance(st.half.profit) + " at half the edge · loses half or more " + mkChance(st.half.loseHalf)),
      tile("Expected profit", mkU(st.expProfit), mkU(st.expProfitHalf) + " at half the edge. As " + mk.r + "u singles (" + st.singles.stake + "u staked): " +
        mkU(st.singles.exp) + " / " + mkU(st.singles.expHalf))));
    box.appendChild(h("p", { class: "muted small" }, "No two picks share more than " + st.maxPair + " parlay" + (st.maxPair === 1 ? "" : "s") +
      ". Half the edge = halfway between our chance and the market's, a safer guess at the real odds. ",
      h("button", { type: "button", class: "link-btn", onclick: function () { mk.seed++; render(); } }, "Shuffle the arrangement")));

    // Exposure check: what each pick carries
    box.appendChild(h("div", { class: "pl-table-wrap" }, h("table", { class: "data mk-exp" },
      h("thead", null, h("tr", null, ["Pick", "Odds", "Model", "Market", "In parlays", "At risk"].map(function (t) { return h("th", null, t); }))),
      h("tbody", null, chosen.map(function (x, i) {
        return h("tr", null, h("td", null, h("b", null, x.l.player_name), " " + bet(x.l, "o", marketShort), h("span", { class: "muted small" }, " · " + x.l.team_abbr + " v " + x.l.opp_abbr)),
          h("td", { class: "num" }, fmtOdds(x.odds)), h("td", { class: "num" }, fmtPct(x.p)), h("td", { class: "num muted" }, fmtPct(x.q)),
          h("td", { class: "num" }, String(st.uses[i])), h("td", { class: "num" }, st.uses[i] + "u"));
      })))));

    // The parlays
    var have = {};
    (board.today || []).forEach(function (e) { if (e.kind === "parlay") have[e.legs.map(mkLegKey).sort().join("~")] = 1; });
    var missing = res.parlays.filter(function (pl) { return !have[pl.legs.map(function (i) { return chosen[i].key; }).sort().join("~")]; });
    box.appendChild(h("h3", { class: "section-title tgt-sec" }, st.parlays + " parlays",
      h("small", { class: "muted" }, " · 1u each")));
    box.appendChild(h("div", { class: "pl-tix-list mk-list" }, res.parlays.map(function (pl, n) {
      return h("div", { class: "pl-tix-row" },
        h("span", { class: "muted" }, String(n + 1) + "."),
        h("span", { class: "pl-tix-legs" }, pl.legs.map(function (i) { var l = chosen[i].l; return lastName(l.player_name) + " " + bet(l, "o", marketShort); }).join("  +  ")),
        h("span", { class: "num" }, fmtOdds(decToAmerican(pl.dec))),
        h("span", { class: "muted small" }, "hits " + mkChance(pl.p) + " · " + mkPctS(pl.ev) + " (" + mkPctS(pl.evHalf) + " half)"));
    })));
    box.appendChild(h("div", { class: "pl-actions" },
      missing.length ? h("button", { type: "button", class: "btn btn-primary btn-sm", disabled: mk.adding, onclick: function () { mkAdd(missing, chosen); } },
        mk.adding ? "Adding…" : "Add " + missing.length + " parlay" + (missing.length > 1 ? "s" : "") + " to Positions")
        : h("span", { class: "muted small" }, "These parlays are already in your positions."),
      h("span", { class: "muted small" }, " Payouts multiply each leg's price; Kalshi and DK price combos their own way, so the real payout can differ.")));
    return box;
  }
  function mkAdd(list, chosen) {
    mk.adding = true; render();
    var i = 0, ok = 0, fail = null;
    (function next() {
      if (i >= list.length) {
        mk.adding = false;
        showNotice(fail ? "Added " + ok + " of " + list.length + " parlays. " + fail : "Added " + ok + " parlay" + (ok > 1 ? "s" : "") + " to Positions.", !!fail);
        boardChanged(); render();
        return;
      }
      var legs = list[i++].legs.map(function (k) { return chosen[k].leg; });
      api("/api/board", { method: "POST", body: { kind: "parlay", date: slateParam() || null, legs: legs } })
        .then(function (r) { if (r.ok) ok++; else fail = r.message; }, function (e) { fail = e.message; }).then(next);
    })();
  }

  // In "Hit my targets" the controls edit a draft; nothing rebuilds until you press Build.
  function tv(k) { return state.mode === "targets" && state.draft && k in state.draft ? state.draft[k] : state[k]; }
  function setT(k, v) {
    if (state.mode !== "targets") state[k] = v;
    else { state.draft = state.draft || {}; state.draft[k] = v; }
    render();
  }
  function draftDirty() {
    return !!state.draft && Object.keys(state.draft).some(function (k) { return state.draft[k] !== state[k]; });
  }
  function applyDraft() { if (state.draft) Object.assign(state, state.draft); state.draft = null; render(); }

  function parlaysTab(r) {
    var box = h("div");
    var goal = GOALS.filter(function (g) { return g.key === state.mode; })[0] || GOALS[0];
    var tgt = state.mode === "targets";
    var ignV = tgt && tv("ignoreTargets");
    box.appendChild(h("div", { class: "chips", role: "group", "aria-label": "Parlay style" },
      GOALS.map(function (g) { return chip(g.name, state.mode === g.key, function () { state.mode = g.key; state.draft = null; render(); }); })));
    box.appendChild(h("p", { class: "muted small goal-help" }, goal.help));
    var legsV = tv("legs"), oddsV = tv("targetOdds"), l10V = tv("l10"), sameV = tv("sameGame");
    var grid = h("div", { class: "stepper-grid" },
      ignV ? null : stepper("Legs", [String(legsV), h("small", null, " legs")],
        function () { setT("legs", Math.max(2, legsV - 1)); },
        function () { setT("legs", Math.min(6, legsV + 1)); },
        legsV > 2, legsV < 6, "legs"));
    if (tgt && !ignV) {
      grid.appendChild(stepper("Target odds", fmtOdds(oddsV),
        function () { setT("targetOdds", Math.max(100, oddsV - 50)); },
        function () { setT("targetOdds", Math.min(10000, oddsV + 50)); },
        oddsV > 100, oddsV < 10000, "target odds"));
      grid.appendChild(stepper("Hit rate · last 10", [String(l10V), h("small", null, " / 10")],
        function () { setT("l10", Math.max(0, l10V - 1)); },
        function () { setT("l10", Math.min(10, l10V + 1)); },
        l10V > 0, l10V < 10, "last 10 hit target"));
    }
    grid.appendChild(h("div", { class: "stepper" }, h("div", { class: "stepper-label" }, "Games"),
      h("div", { class: "chips chips-sm" },
        chip("Any", !sameV, function () { setT("sameGame", false); }),
        chip("Same game", sameV, function () { setT("sameGame", true); }))));
    box.appendChild(grid);
    if (tgt) {
      if (!ignV) box.appendChild(h("div", { class: "chips chips-sm" }, ODDS_PICKS.map(function (o) {
        return chip(fmtOdds(o), oddsV === o, function () { setT("targetOdds", o); });
      })));
      var posV = tv("positionsOnly"), dirty = draftDirty();
      box.appendChild(h("div", { class: "tgt-build" + (dirty ? " dirty" : "") },
        h("label", { class: "tgt-pos" }, h("input", { type: "checkbox", checked: posV ? "" : null,
            onchange: function (ev) { setT("positionsOnly", ev.target.checked); } }),
          h("span", null, h("b", null, "Use only today's positions"), h("small", { class: "muted" }, " · parlays built from picks already on your Positions tab"))),
        h("label", { class: "tgt-pos" }, h("input", { type: "checkbox", checked: ignV ? "" : null,
            onchange: function (ev) { setT("ignoreTargets", ev.target.checked); } }),
          h("span", null, h("b", null, "Ignore my targets"), h("small", { class: "muted" }, " · 10 parlays (2, 3 and 4 legs) aimed at +500, so a hit ≈ +5u · each pick in at most 2"))),
        h("span", { class: "spacer" }),
        dirty ? h("span", { class: "small tgt-note" }, "Targets changed") : null,
        dirty ? h("button", { type: "button", class: "link-btn", onclick: function () { state.draft = null; render(); } }, "Undo") : null,
        h("button", { type: "button", class: "btn " + (dirty ? "btn-primary" : ""), disabled: state.building || !dirty, onclick: applyDraft },
          state.building ? "Building…" : "Build parlays")));
      if (state.positionsOnly && r.positions_only && r.n_positions != null)
        box.appendChild(h("p", { class: "muted small" }, "Built from your " + r.n_positions + " position leg" + (r.n_positions === 1 ? "" : "s") + " on this slate."));
    }
    var ps = r.parlays || [];
    if (!ps.length) {
      box.appendChild(h("div", { class: "empty" }, h("strong", null, r.message || "No parlays found."), "Try another style, fewer legs, or more games."));
      if (tgt && (r.leftover || []).length) r.leftover.forEach(function (l, i) { box.appendChild(browseRow(l, i)); });
      return box;
    }
    if (tgt && state.ignoreTargets && r.ignore_targets) {
      // Sections by size, each aimed at +500; the average payout across all of them is the headline.
      var avgDec = ps.reduce(function (a, p) { return a + p.decimal_odds; }, 0) / ps.length;
      box.appendChild(h("p", { class: "muted small tgt-sum" }, ps.length + " parlay" + (ps.length === 1 ? "" : "s") +
        " · average " + fmtOdds(decToAmerican(avgDec)) + " (a hit ≈ +" + (avgDec - 1).toFixed(1) + "u on 1u) · aimed at " + fmtOdds(r.aim_odds || 500) +
        " · each pick in at most " + (r.max_uses || 2) + " parlays"));
      var n = 0;
      [2, 3, 4, 5, 6].forEach(function (k) {
        var grp = ps.filter(function (p) { return p.n_legs === k; });
        if (!grp.length) return;
        var gd = grp.reduce(function (a, p) { return a + p.decimal_odds; }, 0) / grp.length;
        box.appendChild(h("h3", { class: "section-title tgt-sec" }, k + "-leg parlays",
          h("small", { class: "muted" }, " · " + grp.length + " · average " + fmtOdds(decToAmerican(gd)))));
        grp.forEach(function (p) { box.appendChild(parlayCard(p, n++)); });
      });
    }
    else if (tgt) box.appendChild(h("p", { class: "muted small tgt-sum" }, ps.length + " parlay" + (ps.length === 1 ? "" : "s") +
      " with value near " + fmtOdds(oddsV) + ", best first · each pick in at most " + (r.max_uses || 2) + " parlays · no two share more than " + (r.max_shared || 1) + " pick"));
    if (!(tgt && state.ignoreTargets && r.ignore_targets)) ps.forEach(function (p, i) { box.appendChild(parlayCard(p, i)); });
    if (tgt && (r.leftover || []).length) {
      box.appendChild(h("h3", { class: "section-title tgt-left" }, "Singles for the rest"));
      box.appendChild(h("p", { class: "muted small" }, "Picks with an edge that didn't make a parlay. Best value first."));
      r.leftover.forEach(function (l, i) { box.appendChild(browseRow(l, i)); });
    }
    return box;
  }

  // ------------------------------------------------------------------ singles rows with a line stepper
  function legKey(l) { return l.player_id + "|" + l.market + (isUnder(l) ? "|u" : ""); }
  function effLeg(base) { return state.lineOverrides[legKey(base)] || base; }

  function browseRow(base, i, proven) {
    var leg = effLeg(base);
    var k = legKey(base);
    var row = legRow(leg, { rank: i + 1, proven: proven });
    row.classList.add("browse-row");
    if (state.lineLoading[k]) row.classList.add("loading");
    row.appendChild(h("div", { class: "leg-actions", onclick: stopEv, onkeydown: stopEv },
      lineStepper(leg, function (d) { stepBrowseLine(base, d); }, state.lineLoading[k]),
      leg !== base ? h("button", { type: "button", class: "link-btn", onclick: function () { delete state.lineOverrides[k]; render(); } },
        "Back to " + base.line) : null,
      h("span", { class: "spacer" }),
      boardButton(leg),
      addButton(leg)));
    makeDraggable(row, leg);
    return row;
  }

  function lineStepper(leg, onStep, loading) {
    if (YES_NO[leg.market] || isUnder(leg)) return h("span", { class: "spacer" });   // Yes/No bet or an Under: no line to move
    return h("div", { class: "line-step", role: "group", "aria-label": "Line for " + (leg.player_name || "this pick") },
      h("button", { type: "button", class: "ls-btn", "aria-label": "Lower the line", disabled: !!loading || leg.line <= 0.5,
        onclick: function (e) { e.stopPropagation(); onStep(-1); } }, "−"),
      h("span", { class: "ls-val", "aria-live": "polite" }, "O " + leg.line),
      h("button", { type: "button", class: "ls-btn", "aria-label": "Raise the line", disabled: !!loading,
        onclick: function (e) { e.stopPropagation(); onStep(1); } }, "+"));
  }

  /** Reprice a leg at a new line via /api/line. Resolves to the updated leg, or null on error. */
  function repriceLine(leg, line, loadKey) {
    line = Math.max(0.5, Math.round(line * 2) / 2);
    state.lineLoading[loadKey] = true;
    render();
    var q = { player_id: leg.player_id, market: leg.market, line: line, mismatch: leg.mismatch };
    if (state.date || state.slateDate) q.date = state.date || state.slateDate;
    return api("/api/line?" + new URLSearchParams(q).toString()).then(function (res) {
      var out = Object.assign({}, leg, res);
      delete out.ladder;
      out.mismatches = (leg.mismatches || []).map(function (j) {
        return j.key === leg.mismatch ? Object.assign({}, j, { edge_tier: res.edge_tier }) : Object.assign({}, j, { edge_tier: null });
      });
      return out;
    }).catch(function (err) {
      showNotice([h("strong", null, "Couldn't reprice that line: "), err.message], true);
      return null;
    }).then(function (x) { delete state.lineLoading[loadKey]; return x; });
  }

  function stepBrowseLine(base, d) {
    var k = legKey(base), cur = effLeg(base);
    repriceLine(cur, cur.line + d, k).then(function (nl) {
      if (nl) {
        if (Math.abs(nl.line - base.line) < 1e-9) delete state.lineOverrides[k];
        else state.lineOverrides[k] = nl;
      }
      render();
    });
  }

  // ------------------------------------------------------------------ my parlays (the slip)
  var dragLeg = null;

  function slipStoreKey() { return "laybuilder.slips." + (SPORT !== "nba" ? SPORT + "." : "") + (state.date || state.slateDate || "today"); }
  function loadSlips() {
    try {
      var d = JSON.parse(localStorage.getItem(slipStoreKey()) || "null");
      state.slips = (d && d.slips) || [];
      state.activeSlip = (d && d.active) || (state.slips[0] && state.slips[0].id) || null;
    } catch (e) { state.slips = []; state.activeSlip = null; }
  }
  function saveSlips() {
    try { localStorage.setItem(slipStoreKey(), JSON.stringify({ slips: state.slips, active: state.activeSlip })); } catch (e) { /* private window: keep in memory */ }
  }
  function slimLeg(l) {
    var o = Object.assign({}, l);
    ["player_metrics", "defense_metrics", "ladder", "notes"].forEach(function (k) { delete o[k]; });
    return o;
  }
  function slipById(id) { return state.slips.filter(function (x) { return x.id === id; })[0] || null; }
  function activeSlip() { return slipById(state.activeSlip); }
  function createSlip() {
    var n = 0;
    state.slips.forEach(function (x) { var m = /^Parlay (\d+)$/.exec(x.name); if (m) n = Math.max(n, Number(m[1])); });
    var sl = { id: "p" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6), name: "Parlay " + (n + 1), legs: [] };
    state.slips.push(sl);
    state.activeSlip = sl.id;
    return sl;
  }
  function findInSlip(sl, l) {
    for (var i = 0; i < sl.legs.length; i++) if (sl.legs[i].player_id === l.player_id && sl.legs[i].market === l.market) return i;
    return -1;
  }
  function putLeg(sl, leg) {
    var i = findInSlip(sl, leg);
    if (i >= 0) sl.legs[i] = slimLeg(leg); else sl.legs.push(slimLeg(leg));
  }
  function addToSlip(leg, slipId) {   // no slipId: the parlay you have open; null: a new one
    var sl = slipById(slipId === undefined ? state.activeSlip : slipId) || createSlip();
    putLeg(sl, leg);
    state.activeSlip = sl.id;
    saveSlips();
    flashSlip();
    render();
  }
  function addLegsToSlip(legs, slipId) {   // no slipId: the parlay you have open; null: a new one
    var sl = slipById(slipId === undefined ? state.activeSlip : slipId) || createSlip();
    (legs || []).forEach(function (l) { putLeg(sl, l); });
    state.activeSlip = sl.id;
    saveSlips();
    flashSlip();
    render();
  }
  function removeFromSlip(slipId, idx) {
    var sl = slipById(slipId);
    if (!sl) return;
    sl.legs.splice(idx, 1);
    saveSlips();
    render();
  }
  function deleteSlip(id) {
    state.slips = state.slips.filter(function (x) { return x.id !== id; });
    if (state.activeSlip === id) state.activeSlip = state.slips.length ? state.slips[state.slips.length - 1].id : null;
    saveSlips();
    render();
  }
  function flashSlip() {
    [$("slip-panel"), $("slip-bar")].forEach(function (el) {
      if (!el) return;
      el.classList.remove("pulse");
      void el.offsetWidth;
      el.classList.add("pulse");
    });
  }

  function addButton(leg) {
    var act = activeSlip();
    var i = act ? findInSlip(act, leg) : -1;
    var same = i >= 0 && act.legs[i].line === leg.line;
    var k = "add|" + legKey(leg);
    var label = same ? "✓ " + act.name.replace(/^Parlay /, "P") : i >= 0 ? "Use line" : "+ Parlay";
    return h("div", { class: "add-wrap" },
      h("button", {
        type: "button", class: "btn btn-sm " + (same ? "added" : "btn-primary"),
        title: same ? "In " + act.name + ". Click to remove it" : "Add to " + (act ? act.name : "a new parlay"),
        onclick: function (e) { e.stopPropagation(); if (same) removeFromSlip(act.id, i); else addToSlip(leg, act ? act.id : null); }
      }, label),
      h("button", {
        type: "button", class: "btn btn-sm add-more", "aria-label": "Choose which parlay", "aria-haspopup": "menu",
        "aria-expanded": String(state.addMenu === k),
        onclick: function (e) { e.stopPropagation(); state.addMenu = state.addMenu === k ? null : k; render(); }
      }, "▾"),
      state.addMenu === k ? h("div", { class: "add-menu", role: "menu" },
        state.slips.map(function (sl) {
          return h("button", { type: "button", role: "menuitem", onclick: function (e) { e.stopPropagation(); state.addMenu = null; addToSlip(leg, sl.id); } },
            "Add to " + sl.name + " (" + sl.legs.length + " leg" + (sl.legs.length === 1 ? "" : "s") + ")");
        }),
        h("button", { type: "button", role: "menuitem", onclick: function (e) { e.stopPropagation(); state.addMenu = null; addToSlip(leg, null); } },
          "+ Start a new parlay")) : null);
  }

  function makeDraggable(row, leg) {
    row.setAttribute("draggable", "true");
    row.addEventListener("dragstart", function (e) {
      dragLeg = leg;
      try { e.dataTransfer.effectAllowed = "copy"; e.dataTransfer.setData("text/plain", leg.player_name || ""); } catch (x) { /* older browsers */ }
      document.body.classList.add("dragging");
    });
    row.addEventListener("dragend", function () { dragLeg = null; document.body.classList.remove("dragging"); });
  }
  /** el accepts dropped picks; slipIdFn() says which parlay (null = start a new one). */
  function dropTarget(el, slipIdFn) {
    el.addEventListener("dragover", function (e) { if (dragLeg) { e.preventDefault(); el.classList.add("drop-over"); } });
    el.addEventListener("dragleave", function () { el.classList.remove("drop-over"); });
    el.addEventListener("drop", function (e) {
      el.classList.remove("drop-over");
      if (!dragLeg) return;
      e.preventDefault();
      e.stopPropagation();
      var leg = dragLeg;
      dragLeg = null;
      document.body.classList.remove("dragging");
      addToSlip(leg, slipIdFn());
    });
  }

  function decToAmerican(d) { return d >= 2 ? Math.round((d - 1) * 100) : Math.round(-100 / (d - 1)); }
  function slipTotals(sl) {
    var d = 1, our = 1, book = 1, est = false, players = {}, dupe = false, games = {};
    sl.legs.forEach(function (l) {
      var e = l.edge || {};
      var o = l.over_odds;
      if (o == null) { o = e.est_odds; est = true; }
      if (o != null) d *= dec(o);
      our *= e.our_chance || 0;
      book *= e.book_chance != null ? e.book_chance : (e.est_book_chance || 0);
      if (players[l.player_id]) dupe = true;
      players[l.player_id] = true;
      games[l.game_id] = true;
    });
    return { dec: d, american: decToAmerican(d), our: our, book: book, roi: our * d - 1, est: est, dupe: dupe,
      oneGame: sl.legs.length > 1 && Object.keys(games).length === 1 };
  }

  function stepSlipLine(slipId, idx, d) {
    var sl = slipById(slipId);
    if (!sl || !sl.legs[idx]) return;
    var l = sl.legs[idx];
    repriceLine(l, l.line + d, "slip|" + slipId + "|" + idx).then(function (nl) {
      if (nl && slipById(slipId) && sl.legs[idx] === l) { sl.legs[idx] = slimLeg(nl); saveSlips(); }
      render();
    });
  }

  function slipLegRow(sl, l, i) {
    var e = l.edge || {};
    var k = "slip|" + sl.id + "|" + i;
    var open = function () { openDrawer(l); };
    var row = h("div", { class: "slip-leg" + (state.lineLoading[k] ? " loading" : "") },
      h("div", {
        class: "slip-leg-main", role: "button", tabindex: "0", "aria-label": (l.player_name || "Leg") + " details", onclick: open,
        onkeydown: function (ev) { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); open(); } }
      },
        h("div", { class: "slip-leg-name" }, l.player_name || l.player_name_raw),
        h("div", { class: "muted small" }, marketName(l.market) + " · " + l.team_abbr + " v " + l.opp_abbr)),
      h("button", { type: "button", class: "icon-btn slip-x", "aria-label": "Remove " + (l.player_name || "leg"),
        onclick: function () { removeFromSlip(sl.id, i); } }, "✕"),
      h("div", { class: "slip-leg-ctrl" },
        lineStepper(l, function (d) { stepSlipLine(sl.id, i, d); }, state.lineLoading[k]),
        h("span", { class: "slip-odds" + (l.over_odds == null ? " est" : "") },
          l.over_odds != null ? fmtOdds(l.over_odds) : "est. " + fmtOdds(e.est_odds)),
        h("span", { class: "leg-chance sm", title: "Model probability he goes over" }, fmtPct(e.our_chance))));
    return row;
  }

  function renderSlip() {
    var box = clear($("slip"));
    var act = activeSlip();
    box.appendChild(h("div", { class: "slip-head" },
      h("h2", null, "Parlays"),
      h("button", { type: "button", class: "btn btn-sm", onclick: function () { createSlip(); saveSlips(); render(); } }, "+ New parlay")));
    if (state.slips.length) {
      box.appendChild(h("div", { class: "slip-tabs", role: "tablist", "aria-label": "My parlays" }, state.slips.map(function (sl) {
        var b = h("button", {
          type: "button", role: "tab", class: "slip-tab", "aria-selected": String(sl.id === state.activeSlip),
          onclick: function () { state.activeSlip = sl.id; saveSlips(); render(); }
        }, sl.name, h("span", { class: "seg-n" }, String(sl.legs.length)));
        dropTarget(b, function () { return sl.id; });
        return b;
      })));
    }
    if (!act) {
      box.appendChild(h("div", { class: "slip-empty" }, h("strong", null, "No parlays yet"),
        "Use + Parlay on a signal, drag a row here, or save a suggested parlay."));
      renderSlipBar(null);
      return;
    }
    if (!act.legs.length) {
      box.appendChild(h("div", { class: "slip-empty" }, "No signals yet. Tap + Parlay on a row or drag one here."));
    } else {
      box.appendChild(h("div", { class: "slip-legs" }, act.legs.map(function (l, i) { return slipLegRow(act, l, i); })));
      var t = slipTotals(act);
      var good = t.our > t.book;
      box.appendChild(h("div", { class: "slip-total" + (good ? " good" : "") },
        h("div", { class: "chance-big" }, fmtPct(t.our)),
        h("div", { class: "chance-words" },
          h("strong", null, "Model: all " + act.legs.length + " hit"),
          h("span", { class: "muted small" }, (t.est ? "≈" : "") + fmtOdds(t.american) + " payout · market implies " + fmtPct(t.book)),
          h("span", { class: "small " + (t.roi >= 0 ? "pos" : "neg") },
            "Expected " + (t.roi >= 0 ? "+" : "−") + Math.abs(Math.round(t.roi * 100)) + "¢ per $1"))));
      var warns = [];
      if (t.est) warns.push("Some legs use lines DK doesn't offer, so the payout is our estimate.");
      if (t.dupe) warns.push("Same player twice: those legs move together, so the real chance differs from this number.");
      else if (t.oneGame) warns.push("All legs are from one game; DK's same-game price will differ.");
      warns.push("Legs are treated as independent, so the chance is rough.");
      box.appendChild(h("ul", { class: "slip-notes" }, warns.map(function (w) { return h("li", null, w); })));
    }
    if (act.legs.length) box.appendChild(h("div", { class: "slip-board" },
      act.legs.length === 1 ? boardButton(act.legs[0]) : boardParlayButton(act.legs, act.name)));
    box.appendChild(h("div", { class: "slip-foot" },
      act.legs.length ? h("button", { type: "button", class: "link-btn", onclick: function () { act.legs = []; saveSlips(); render(); } }, "Clear legs") : null,
      h("button", { type: "button", class: "link-btn danger", onclick: function () { deleteSlip(act.id); } }, "Delete " + act.name)));
    renderSlipBar(act);
  }

  function renderSlipBar(act) {
    var bar = $("slip-bar");
    if (!bar) return;
    var show = !!(act && act.legs.length);
    document.body.classList.toggle("has-slipbar", show);
    if (!show) { bar.hidden = true; return; }
    var t = slipTotals(act);
    bar.hidden = false;
    clear(bar);
    append(bar, [h("span", null, h("b", null, act.name), " · " + act.legs.length + " leg" + (act.legs.length === 1 ? "" : "s") + " · " + (t.est ? "≈" : "") + fmtOdds(t.american)),
      h("span", null, h("b", null, fmtPct(t.our)), " to hit ›")]);
  }

  // ------------------------------------------------------------------ drill-down drawer
  function openDrawer(leg, mmKey) {
    lastFocus = document.activeElement;
    var drawer = $("drawer"), back = $("drawer-backdrop");
    drawer.hidden = false;
    back.hidden = false;
    document.body.style.overflow = "hidden";
    var mismatch = mmKey || leg.mismatch || state.mismatch;
    renderDrawerHead(leg, null, mismatch);
    var body = clear($("drawer-body"));
    body.scrollTop = 0;
    body.appendChild(h("div", { class: "drawer-loading" }, h("span", { class: "spinner" }), "Pulling the evidence, the record and the price…"));
    $("drawer-close").focus();

    var key = [leg.player_id, leg.market, leg.line, leg.over_odds, mismatch, leg.slate_date || state.date || state.slateDate || "", leg.side || ""].join("|");
    var token = ++drawerToken;
    var q = { player_id: leg.player_id, market: leg.market, line: leg.line, mismatch: mismatch };
    if (isUnder(leg)) q.side = "under";
    if (leg.over_odds != null) q.odds = leg.over_odds;
    else if (leg.edge && leg.edge.est_odds != null) q.odds = leg.edge.est_odds;
    if (leg.slate_date || state.date || state.slateDate) q.date = leg.slate_date || state.date || state.slateDate;
    var p = legCache[key] ? Promise.resolve(legCache[key]) : api("/api/leg?" + new URLSearchParams(q).toString());
    p.then(function (data) {
      legCache[key] = data;
      if (token !== drawerToken || drawer.hidden) return;
      renderDrawerHead(leg, data, mismatch);
      renderDrawerBody(leg, data);
    }).catch(function (err) {
      if (token !== drawerToken || drawer.hidden) return;
      clear(body).appendChild(h("div", { class: "empty error" }, h("strong", null, "Couldn't load this leg"), err.message,
        h("div", { style: { marginTop: "12px" } }, h("button", { type: "button", class: "btn", onclick: function () { openDrawer(leg, mismatch); } }, "Try again"))));
    });
  }

  function closeDrawer() {
    if ($("drawer").hidden) return;
    if (kx.timer) { clearInterval(kx.timer); kx.timer = null; }
    if (kx.mode === "parlay" && kx.rfq && !kx.accepted) stopQuotes(true);
    kx.mode = null;
    drawerToken++;
    $("drawer").hidden = true;
    $("drawer-backdrop").hidden = true;
    document.body.style.overflow = "";
    if (lastFocus && document.body.contains(lastFocus)) lastFocus.focus();
  }

  function renderDrawerHead(leg, data, mmKey) {
    var wrap = clear($("drawer-title-wrap"));
    var name = leg.player_name || leg.player_name_raw || "Player";
    var mmLabel = (data && data.mismatch_label) || (mismatchByKey(mmKey) || {}).label || "";
    var js = leg.mismatches || [];
    wrap.appendChild(h("h2", { id: "drawer-title" }, name));
    wrap.appendChild(h("div", { class: "drawer-sub" }, ((data && data.team) || leg.team_abbr) + " v " + ((data && data.opp) || leg.opp_abbr)));
    wrap.appendChild(h("div", { class: "drawer-line" },
      h("span", { class: "big" }, bet(leg, "Over ", marketName)),
      h("span", { class: "badge" }, fmtOdds(leg.over_odds)),
      leg.is_alt ? h("span", { class: "badge alt" }, "Alt line") : null,
      injuryBadge(leg.injury_status),
      js.length > 1 ? null : (mmLabel ? h("span", { class: "badge warn" }, mmLabel) : null)));
    if (js.length > 1) {
      wrap.appendChild(h("div", { class: "mm-switch", role: "group", "aria-label": "Mismatches that justify this leg" },
        h("span", { class: "muted small" }, js.length + " signals behind this line:"),
        js.map(function (j) {
          var on = j.key === mmKey;
          var m = mismatchByKey(j.key);
          return h("button", {
            type: "button", class: "chip" + (on ? " on" : ""), "aria-pressed": String(on),
            onclick: function () { if (!on) openDrawer(leg, j.key); }
          }, ((m && m.label) || j.label || j.key) + (j.edge_tier ? " · " + tierName(tierOf(j)) : " · " + fmtNum(j.score, 2)));
        })));
    }
  }

  // NFL: what changed this week around him, only when it moved his numbers a lot, and what the game will force
  function lineupSection(d) {
    if (!NFL && !NHL) return null;
    var e = d.edge || {}, lu = d.lineup || e.lineup || {}, items = [], mk = marketShort(d.market);
    var mates = roomMates(lu);
    mates.forEach(function (m) {
      items.push(h("li", null, h("b", null, mateHead(m) + ". "), cap(mateNums(m, mk)) + "."));
    });
    if (mates.length && lu.mode === "unclear") items.push(h("li", null, roomMates(lu).some(function (m) { return m.role !== "qb"; })
      ? (lu.n_match ? "Only " + lu.n_match + " of his " + lu.n_all : "None of his " + lu.n_all) + " games match this week, too few to know how the work splits, so our chance leans halfway to the market."
      : "He has no games with a backup QB this season, so all his games stay in."));
    if (mates.length && lu.mode === "matched") items.push(h("li", null, "Only the " + lu.n_match + " games that match this week count (" +
      fmtNum(lu.avg_match, 1) + " " + mk + " a game, vs " + fmtNum(lu.avg_all, 1) + " in all " + lu.n_all + "). The rest are greyed out below."));
    liveCautions(e, mates).forEach(function (c) {
      items.push(h("li", null, h("b", null, c.label + ": "), c.detail + ". " + c.why + " Lowers our chance (measured on " + (c.measured || "2023-2025") + ")."));
    });
    if (!items.length) return null;
    return h("section", { class: "d-section" }, secHead("", NHL ? "Tonight's cautions" : "What changed this week", null), h("ul", { class: "plain-list" }, items));
  }

  function renderDrawerBody(leg, d) {
    var body = clear($("drawer-body"));
    body.appendChild(heroSection(leg, d));
    var lc = lineupSection(d);
    if (lc) body.appendChild(lc);
    body.appendChild(whySection(d));
    body.appendChild(plotSection(d));
    body.appendChild(sidesSection(d));
    body.appendChild(defenseSection(d));
    body.appendChild(stepsSection(d));
    body.appendChild(splitsSection(d));
    body.appendChild(gameLogSection(leg, d));
    body.appendChild(glossarySection());
    if (d.disclaimer) body.appendChild(h("div", { class: "disclaimer" }, d.disclaimer));
  }

  // --- 1. hero: tier, verdict, price vs our estimate
  function heroSection(leg, d) {
    var e = d.edge || leg.edge;
    var sec = h("section", { class: "d-section hero", "aria-label": "Summary" }, secHead("", "Model vs market", null));
    if (!e || e.edge_pts == null || e.our_chance == null) {
      sec.appendChild(h("div", { class: "hero-top" }, tierBadge("None", true)));
      sec.appendChild(h("p", { class: "hero-verdict" },
        (e && e.verdict) || "We couldn't work out an edge for this one."));
      return sec;
    }
    var t = tierOf(e);
    var sum = e.summary || [];
    var odds = d.over_odds != null ? d.over_odds : leg.over_odds;
    sec.className += " hero-" + t.toLowerCase();
    sec.appendChild(h("div", { class: "hero-top" }, tierBadge(t, true),
      h("span", { class: "hero-edge-num", style: { color: TIER_COLOR[t] } }, signedPts(e.edge_pts) + " pts"),
      e.small_sample ? h("span", { class: "badge warn", title: "Only a few past games to go on" }, "small sample") : null));
    sec.appendChild(h("p", { class: "hero-verdict" }, e.verdict || tierName(t)));
    sec.appendChild(h("div", { class: "chance-bars" },
      chanceBar("Market", "(" + fmtOdds(odds) + ", margin removed)", e.book_chance, "var(--muted)"),
      chanceBar("Model", "", e.our_chance, TIER_COLOR[t])));
    return sec;
  }

  function secHead(num, title, aside) {
    return h("h3", { class: "sec-head" }, h("span", null, h("span", { class: "sec-num" }, num), title),
      aside ? h("span", { class: "muted" }, aside) : null);
  }

  function chanceBar(label, sub, frac, color) {
    var w = frac == null ? 0 : Math.max(1, Math.min(100, frac * 100));
    return h("div", { class: "chance-row" },
      h("span", { class: "chance-label" }, label, h("small", null, " " + sub)),
      h("div", { class: "chance-bar", role: "img", "aria-label": label + " " + fmtPct(frac) },
        h("i", { style: { width: w + "%", background: color } }),
        h("span", { class: "chance-mid", "aria-hidden": "true" })),
      h("span", { class: "chance-val" }, fmtPct(frac)));
  }

  // --- 2. why it's a good bet: three short lines from the server, plus one line on the method
  function stepsSection(d) {
    var e = d.edge || {};
    var sum = e.summary || [];
    var sec = h("section", { class: "d-section" }, secHead("", e.edge_pts > 0 ? "Why it rates" : "Why it doesn't rate"));
    if (d.mismatch_plain) sec.appendChild(h("p", { class: "plain-big" }, d.mismatch_plain));
    if (!sum.length) {
      sec.appendChild(h("p", { class: "muted" }, "Not enough games to judge this one."));
      return sec;
    }
    var lines = e.priced === false ? sum : sum.filter(function (line) { return !/^We give him/.test(line); });
    sec.appendChild(h("ul", { class: "why-bet" }, lines.map(function (line) { return h("li", null, line); })));
    return sec;
  }

  // --- 3. why this matchup
  function whySection(d) {
    var sc = d.score, ex = d.explain || {};
    var sec = h("section", { class: "d-section matchup-sec" }, secHead("", "The matchup", d.mismatch_label || null));
    if (!sc) {
      sec.appendChild(h("div", { class: "empty" }, "No matchup numbers for this player tonight."));
      if (ex.data_source) sec.appendChild(h("div", { class: "source-line" }, "Where the data comes from: " + ex.data_source));
      return sec;
    }
    if (sc.reason) sec.appendChild(h("div", { class: "reason-box" }, h("span", { class: "reason-kicker" }, "The numbers"), sc.reason));
    var pp = sc.player_pct, dp = sc.defense_pct != null ? sc.defense_pct : d.tonight_def_pct;
    sec.appendChild(h("div", { class: "sides" },
      sideBox("What he does well", ex.player_side, sc.player_metrics, pp, false),
      sideBox("What " + (d.opp || "the opponent") + " allows", ex.defense_side, sc.defense_metrics, dp, true)));
    sec.appendChild(h("div", { class: "formula" },
      h("div", { class: "formula-top" }, h("span", null, "Signal score"),
        h("span", { class: "eq" }, h("b", null, fmtNum(sc.score, 2)), h("small", null, " out of 1"))),
      h("p", { class: "small", style: { margin: "4px 0 0" } },
        (pp != null && dp != null
          ? "He's better at this than " + fmtPct(pp) + " of players, and " + (d.opp || "the opponent") + " is friendlier to it than " +
            fmtPct(dp) + " of teams. We combine the two so both have to be high for a high score."
          : "Combines how good he is at this with how open the opponent is to it; both have to be high.") +
        (sc.boost ? " Includes a +" + fmtNum(sc.boost, 2) + " boost." : "") +
        (sc.qualifies === false ? " Not high enough to count as a mismatch on its own." : "")),
      h("div", { class: "muted small tabular" }, "Math: √(" + fmtNum(pp, 2) + " × " + fmtNum(dp, 2) + ") = " + fmtNum(sc.score, 2))));
    if (sc.notes && sc.notes.length) sec.appendChild(h("ul", { class: "notes" }, sc.notes.map(function (n) { return h("li", null, n); })));
    if (ex.data_source) sec.appendChild(h("div", { class: "source-line" }, "Where the data comes from: " + ex.data_source));
    return sec;
  }

  function sideBox(title, explain, metrics, pct, isTeam) {
    return h("div", { class: "side" },
      h("h4", null, title),
      pct != null ? h("div", { class: "side-pct" }, isTeam
        ? "Better for him than about " + Math.round(pct * NTEAMS) + " of " + NTEAMS + " teams"
        : "Better than " + fmtPct(pct) + " of players") : null,
      (metrics && metrics.length) ? metrics.map(function (m) { return metricRow(m, isTeam); }) : h("div", { class: "muted small" }, "No metrics."),
      explain ? h("p", { class: "explain" }, h("b", null, "How we measure it: "), explain) : null);
  }

  function metricRow(m, isTeam) {
    var meta = [];
    if (m.pct != null) {
      if (isTeam) meta.push(h("span", null, "Better for him than about " + Math.round(m.pct * (m.of && m.of <= NTEAMS ? m.of : NTEAMS)) + " of " + (m.of && m.of <= NTEAMS ? m.of : NTEAMS) + " teams"));
      else meta.push(h("span", null, "Better than " + fmtPct(m.pct) + " of players"));
    }
    if (m.rank != null && m.of != null) meta.push(h("span", null, "Ranked " + ordinal(m.rank) + " of " + m.of + (isTeam ? "" : " players")));
    if (m.league_avg != null) meta.push(h("span", null, "League average: " + fmtMetricValue({ value: m.league_avg, unit: m.unit })));
    var btns = [], defs = [];
    jargonFor(m.label).forEach(function (j) { var x = explainBtn(j.term, j.def); btns.push(x[0]); defs.push(x[1]); });
    return h("div", { class: "metric" },
      h("div", { class: "metric-top" }, h("span", null, m.label, btns.length ? " " : null, btns), h("span", { class: "metric-val" }, fmtMetricValue(m))),
      defs,
      m.pct != null ? h("div", { class: "pbar", role: "img", "aria-label": Math.round(m.pct * 100) + "th percentile" },
        h("i", { style: { width: Math.max(2, Math.min(100, m.pct * 100)) + "%" } })) : null,
      meta.length ? h("div", { class: "metric-meta" }, meta) : null);
  }

  function ordinal(n) {
    var v = n % 100;
    if (v >= 11 && v <= 13) return n + "th";
    return n + ({ 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th");
  }

  // --- 4. last 20 games
  function gameLogSection(leg, d) {
    var games = (d.game_log || []).slice().sort(function (a, b) { return String(a.game_date).localeCompare(String(b.game_date)); }).slice(-20);
    var line = Number(d.line != null ? d.line : leg.line);
    var stat = d.stat_name || marketName(d.market || leg.market).toLowerCase();
    var sec = h("section", { class: "d-section" });
    var overs = games.filter(function (g) { return g.value != null && won(leg, g.value, line); }).length;
    var sims = games.filter(function (g) { return g.similar; });
    var simOver = sims.filter(function (g) { return g.value != null && won(leg, g.value, line); }).length;
    sec.appendChild(secHead("", "Last " + (games.length || 20) + " games",
      games.length ? (isUnder(leg) ? "Under " + line + " hit in " + overs + " of " + games.length : "Cleared " + line + " in " + overs + " of " + games.length) : null));
    if (!games.length) {
      sec.appendChild(h("div", { class: "empty" }, "No games yet this season."));
      return sec;
    }
    sec.appendChild(h("div", { class: "chart-box" }, barChart(games, line, d.market || leg.market, isUnder(leg)),
      h("div", { class: "chart-legend" },
        h("span", null, h("i", { class: "swatch", style: { background: "var(--up)" } }), isUnder(leg) ? "Under hit" : "Cleared"),
        h("span", null, h("i", { class: "swatch", style: { background: "var(--dn)" } }), isUnder(leg) ? "Under missed" : "Fell short"),
        h("span", null, h("i", { class: "swatch sim" }), "Game like tonight"),
        h("span", null, h("i", { class: "swatch", style: { background: "var(--ink)", height: "2px", verticalAlign: "3px" } }), "Tonight's line (" + line + ")"),
        h("span", null, h("i", { class: "swatch", style: { background: "var(--accent)", height: "2px", width: "8px", verticalAlign: "3px" } }), "His usual going in")),
      markLegend(games.map(function (g) { return g.flags; }), "mk-legend chart-legend")));
    sec.appendChild(h("p", { class: "caption" },
      "Each bar is his " + stat + " in one game, oldest on the left. Highlighted bars are " + String((d.edge && d.edge.similar_label) || "similar games").replace(/^games/, "games") +
      (sims.length ? ": he " + (isUnder(leg) ? "stayed under " + line + " in " + simOver : "went over " + line + " in " + simOver) + " of those " + sims.length + "." : " (none in this stretch).") +
      " The small bronze tick is what he'd been averaging going into that game. @ = road game."));
    var rows = games.slice().reverse().map(function (g) {
      var over = g.value != null && won(leg, g.value, line);
      return h("tr", { class: g.similar ? "sim-row" : g.left_out ? "muted" : null, title: g.left_out ? "Left out of the model: the lineup was different from this week's" : null },
        h("td", null, fmtGameDate(g.game_date), g.left_out ? h("small", null, " (left out)") : null),
        h("td", null, (g.home ? "v " : "@ ") + g.opp, g.similar ? h("span", { class: "sim-dot", title: "Similar game", "aria-label": "similar game" }, "●") : null),
        h("td", { class: "r" }, fmtNum(g.min, 0)),
        h("td", { class: "r" }, fmtNum(g.value)),
        h("td", { class: "r muted" }, fmtNum(g.usual, 1)),
        h("td", { class: "r" }, h("span", { class: over ? "yes" : "no", "aria-label": over ? "over" : "under" }, over ? "✓" : "✗")),
        NFL ? h("td", { class: "mk-notes" }, (g.flags || []).map(function (f) {
          var m = MARKS.filter(function (x) { return x.key === f.key; })[0];
          return h("span", { class: "mk-key" }, h("i", { class: "mk-sw", style: { background: m ? m.color : "var(--muted)" } }), f.label);
        })) : null);
    });
    sec.appendChild(h("details", { class: "fold-inline" }, h("summary", null, "Game-by-game table"), h("div", { class: "table-wrap" },
      h("table", { class: "data" },
        h("thead", null, h("tr", null, h("th", null, "Date"), h("th", null, "Opponent"), h("th", { class: "r" }, "Min"),
          h("th", { class: "r" }, marketShort(d.market || leg.market)), h("th", { class: "r" }, "His usual"), h("th", { class: "r" }, isUnder(leg) ? "Stayed under?" : "Over?"),
          NFL ? h("th", null, "Notes") : null)),
        h("tbody", null, rows)))));
    return sec;
  }

  function barChart(games, line, market, under) {
    var anyMark = games.some(function (g) { return g.flags && g.flags.length; });
    var W = 600, H = 240 + (anyMark ? 16 : 0), padL = 30, padR = 8, padT = anyMark ? 34 : 18, padB = 44;
    var iw = W - padL - padR, ih = H - padT - padB;
    var maxV = Math.max(line, Math.max.apply(null, games.map(function (g) { return Math.max(Number(g.value) || 0, Number(g.usual) || 0); })));
    var top = niceMax(maxV * 1.1);
    var y = function (v) { return padT + ih - (v / top) * ih; };
    var slot = iw / games.length, bw = Math.max(6, slot * 0.68);
    var anySim = games.some(function (g) { return g.similar; });
    var nSim = games.filter(function (g) { return g.similar; }).length;
    var svg = s("svg", { viewBox: "0 0 " + W + " " + H, role: "img",
      "aria-label": "Bar chart of " + marketName(market) + " over the last " + games.length + " games against a line of " + line +
        (anySim ? "; " + nSim + " highlighted similar games" : "") });
    var ticks = 4;
    for (var t = 0; t <= ticks; t++) {
      var v = top * t / ticks, yy = y(v);
      svg.appendChild(s("line", { x1: padL, x2: W - padR, y1: yy, y2: yy, "stroke-width": 1, style: { stroke: "var(--rule-soft)" } }));
      svg.appendChild(s("text", { x: padL - 6, y: yy + 4, "text-anchor": "end", "font-size": 11, class: "ax", style: { fill: "var(--muted)" } }, fmtNum(v, top < 8 ? 1 : 0)));
    }
    games.forEach(function (g, i) {
      var val = Number(g.value) || 0;
      var over = g.value != null && (under ? val < line : val > line);
      var cx = padL + slot * i + slot / 2;
      var y0 = y(val), hgt = Math.max(1.5, padT + ih - y0);
      var opp = (g.home ? "" : "@") + g.opp;
      var dim = anySim && !g.similar;
      var grp = s("g", { opacity: g.left_out ? 0.22 : dim ? 0.5 : 1 },
        s("title", null, fmtGameDate(g.game_date) + " · " + (g.home ? "vs " : "@ ") + g.opp + " · " + fmtNum(g.min, 0) + (NFL ? "% of snaps · " : " min · ") +
          fmtNum(g.value) + " " + marketShort(market) + (over ? " (over)" : " (under)") +
          (g.usual != null ? " · usual " + fmtNum(g.usual, 1) : "") + (g.similar ? " · similar game" : "") +
          (g.left_out ? " · left out: the lineup was different from this week's" : "")));
      if (g.similar) {
        grp.appendChild(s("rect", { x: (cx - slot / 2 + 1).toFixed(1), y: padT, width: (slot - 2).toFixed(1), height: ih, rx: 1,
          style: { fill: "var(--sig-bg)" } }));
      }
      grp.appendChild(s("rect", { x: (cx - bw / 2).toFixed(1), y: (padT + ih - hgt).toFixed(1), width: bw.toFixed(1), height: hgt.toFixed(1), rx: 2,
        "stroke-width": g.similar ? 2 : 0, style: { fill: over ? "var(--up)" : "var(--dn)", stroke: g.similar ? "var(--sig)" : "none" } }));
      if (g.usual != null) {
        var uy = y(Number(g.usual));
        grp.appendChild(s("line", { x1: (cx - bw / 2 - 2).toFixed(1), x2: (cx + bw / 2 + 2).toFixed(1), y1: uy.toFixed(1), y2: uy.toFixed(1),
          "stroke-width": 2, style: { stroke: "var(--accent)" } }));
      }
      grp.appendChild(s("text", { x: cx.toFixed(1), y: (padT + ih - hgt - 4).toFixed(1), "text-anchor": "middle", class: "ax",
        "font-size": 10, style: { fill: over ? "var(--ink)" : "var(--muted)" } }, fmtNum(g.value)));
      grp.appendChild(s("text", { x: 0, y: 0, "text-anchor": "end", "font-size": 10, class: "ax",
        "font-weight": g.similar ? 600 : 400, style: { fill: g.similar ? "var(--sig)" : "var(--muted)" },
        transform: "translate(" + (cx + 3).toFixed(1) + "," + (padT + ih + 12) + ") rotate(-50)" }, opp));
      svg.appendChild(grp);
      var mk = markKeys(g.flags);
      MARKS.forEach(function (m, r) {
        if (mk[m.key]) svg.appendChild(s("rect", { x: (cx - bw / 2).toFixed(1), y: 2 + r * 6, width: bw.toFixed(1), height: 4, rx: 1,
          style: { fill: m.color } }, s("title", null, mk[m.key])));
      });
    });
    var ly = y(line);
    svg.appendChild(s("line", { x1: padL, x2: W - padR, y1: ly, y2: ly, "stroke-width": 1.5, "stroke-dasharray": "6 4", style: { stroke: "var(--ink)" } }));
    svg.appendChild(s("text", { x: 2, y: ly - 4, "text-anchor": "start", "font-size": 10, "font-weight": 600, class: "ax",
      style: { fill: "var(--ink)" } }, String(line)));
    return svg;
  }

  function niceMax(v) {
    if (!(v > 0)) return 1;
    var steps = [1, 2, 2.5, 4, 5, 10];
    var mag = Math.pow(10, Math.floor(Math.log10(v)));
    for (var i = 0; i < steps.length; i++) if (steps[i] * mag >= v) return steps[i] * mag;
    return 10 * mag;
  }

  // --- 5. splits
  function splitsSection(d) {
    var line = Number(d.line);
    var sec = h("section", { class: "d-section" }, secHead("", "Splits", "vs tonight's line of " + d.line));
    var splits = d.splits || [];
    if (!splits.length) {
      sec.appendChild(h("div", { class: "empty" }, "No split data available."));
      return sec;
    }
    sec.appendChild(h("div", { class: "table-wrap" }, h("table", { class: "data splits" },
      h("thead", null, h("tr", null, h("th", null, "Situation"), h("th", { class: "r" }, "Games"), h("th", { class: "r" }, "Average"),
        h("th", { class: "r" }, "Minutes"), h("th", { class: "r" }, d.side === "under" ? "Under hit" : "Beat tonight's line"))),
      h("tbody", null, splits.map(function (sp) {
        if (!sp.n) return h("tr", null, h("td", null, sp.label), h("td", { class: "r" }, "0"),
          h("td", { class: "r muted", colspan: 3 }, "No games yet"));
        var hr = sp.hit_rate;   // Unders: how often the Under hit
        var beat = hr == null ? "—" : fmtPct(hr) + " (" + Math.round(hr * sp.n) + " of " + sp.n + ")";
        return h("tr", { class: (sp.similar || /like tonight/i.test(sp.label)) ? "sim-row" : null },
          h("td", null, sp.label, sp.small_sample ? [" ", h("span", { class: "badge warn" }, "small sample")] : null),
          h("td", { class: "r" }, String(sp.n)),
          h("td", { class: "r" }, fmtNum(sp.avg, 1)),
          h("td", { class: "r" }, fmtNum(sp.avg_min, 1)),
          h("td", { class: "r" }, beat));
      })))));
    return sec;
  }

  // --- the defense: what tonight's opponent gives up in this stat
  function defenseSection(d) {
    var df = d.defense, stat = d.stat_name || "this stat";
    var sec = h("section", { class: "d-section def-sec" }, secHead("", "The defense", df ? df.opp + " · " + stat + " allowed" : null));
    if (!df) { sec.appendChild(h("div", { class: "empty" }, "No defense numbers for tonight's opponent yet.")); return sec; }
    function rankTxt(r, n) {
      if (r == null) return "";
      var soft = r <= Math.round(n / 3), tough = r > n - Math.round(n / 3);
      return h("span", { class: "def-rank " + (soft ? "soft" : tough ? "tough" : "mid") },
        ordinal(r) + "-most of " + n + (soft ? " · gives it up" : tough ? " · stingy" : ""));
    }
    var vs = df.vs_avg_pct;
    var cards = [
      h("div", { class: "def-card" }, h("div", { class: "def-k" }, "Per game, whole team"),
        h("div", { class: "def-v" }, fmtNum(df.allowed, 1)),
        h("div", { class: "def-s" }, "League avg " + fmtNum(df.league_avg, 1) + (vs != null ? " (" + (vs >= 0 ? "+" : "") + Math.round(vs * 100) + "%)" : "")),
        rankTxt(df.rank, df.teams))
    ];
    if (df.pos) cards.push(h("div", { class: "def-card" }, h("div", { class: "def-k" }, "Per game, to " + df.pos),
      h("div", { class: "def-v" }, fmtNum(df.pos_allowed, 1)),
      h("div", { class: "def-s" }, "League avg " + fmtNum(df.pos_league_avg, 1)),
      rankTxt(df.pos_rank, df.teams)));
    if (df.last10 != null) cards.push(h("div", { class: "def-card" }, h("div", { class: "def-k" }, "Last 10 games"),
      h("div", { class: "def-v" }, fmtNum(df.last10, 1)),
      h("div", { class: "def-s" }, df.last10 > df.allowed ? "giving up more lately" : df.last10 < df.allowed ? "tightening up lately" : "same as season")));
    sec.appendChild(h("div", { class: "def-grid" }, cards));
    if (df.beat_rate != null) {
      var diff = Math.round((df.beat_rate - df.beat_league) * 100);
      sec.appendChild(h("p", { class: "def-line" }, "Players who face " + df.opp + " beat their own season average in " + stat + " ",
        h("strong", null, fmtPct(df.beat_rate)), " of the time (" + df.beat_n + " player-games), vs " + fmtPct(df.beat_league) + " against everyone",
        diff ? h("span", { class: diff > 0 ? "def-good" : "def-bad" }, " · " + (diff > 0 ? "+" : "") + diff + " pts") : null, "."));
    }
    return sec;
  }

  // --- the plot behind each signal: his games vs how soft that defense was, with the fit line
  var plotPick = {};
  function plotSection(d) {
    var plots = d.plots || [];
    var sec = h("section", { class: "d-section plot-sec" }, secHead("", "See the fit", plots.length ? (plots.length + " signal" + (plots.length > 1 ? "s" : "")) : null));
    if (!plots.length) { sec.appendChild(h("div", { class: "empty" }, "No signal has enough games to plot for this stat.")); return sec; }
    var id = d.player_id + ":" + d.market;
    var cur = plots.filter(function (p) { return p.key === plotPick[id]; })[0] || plots[0];
    var box = h("div", { class: "plot-box" });
    function draw() {
      clear(box);
      box.appendChild(cur.kind === "binary" ? binaryPlot(cur, d) : scatterPlot(cur, d));
    }
    if (plots.length > 1) sec.appendChild(h("div", { class: "plot-pills", role: "tablist" }, plots.map(function (p) {
      return h("button", { type: "button", role: "tab", class: "plot-pill " + p.side + (p === cur ? " on" : ""), "aria-selected": String(p === cur),
        onclick: function (ev) {
          plotPick[id] = p.key; cur = p;
          ev.currentTarget.parentNode.querySelectorAll(".plot-pill").forEach(function (b) { b.classList.remove("on"); b.setAttribute("aria-selected", "false"); });
          ev.currentTarget.classList.add("on"); ev.currentTarget.setAttribute("aria-selected", "true");
          draw();
        } }, h("span", { class: "pp-mark" }, p.side === "against" ? "−" : "+"), p.label + (p.lead ? " · this pick" : ""));
    })));
    sec.appendChild(box);
    draw();
    return sec;
  }
  // Hover on a game in a fit plot: the date, then his box score with the stats behind this bet first
  var BOX_FIRST = { "3pm": ["3pt", "fga", "pts"], pts: ["pts", "fga", "3pt", "fta"], reb: ["reb", "pts", "ast"], ast: ["ast", "tov", "pts"],
    pra: ["pts", "reb", "ast"], stl: ["stl", "blk", "tov"], blk: ["blk", "reb", "stl"], dd2: ["pts", "reb", "ast", "stl", "blk"], td3: ["pts", "reb", "ast", "stl", "blk"] };
  function boxLine(b, market) {
    if (!b) return "";
    var f = {
      pts: b.pts != null ? b.pts + " pts" : null, reb: b.reb != null ? b.reb + " reb" : null, ast: b.ast != null ? b.ast + " ast" : null,
      "3pt": b.fg3m != null ? b.fg3m + "-for-" + (b.fg3a != null ? b.fg3a : "?") + " from three" : null,
      fga: b.fga != null ? b.fga + " FGA" : null, fta: b.fta != null ? b.fta + " FTA" : null,
      stl: b.stl != null ? b.stl + " stl" : null, blk: b.blk != null ? b.blk + " blk" : null, tov: b.tov != null ? b.tov + " TO" : null };
    var first = BOX_FIRST[market] || ["pts", "reb", "ast"], rest = ["pts", "reb", "ast", "3pt", "fga", "fta", "stl", "blk", "tov"];
    var lead = first.map(function (k) { return f[k]; }).filter(Boolean);
    var more = rest.filter(function (k) { return first.indexOf(k) < 0; }).map(function (k) { return f[k]; }).filter(Boolean);
    return "\n" + lead.join(" · ") + (more.length ? "\n" + more.join(" · ") : "");
  }
  function dotTip(q, stat, market) {
    return fmtGameDate(q.date) + " vs " + q.opp + ": " + q.y + " " + stat + " in " + q.min + " min" + (q.min < 15 ? " (short night)" : "") + boxLine(q.box, market);
  }
  function plotScale(v) { var m = Math.max(1, v); var step = m <= 6 ? 1 : m <= 15 ? 3 : m <= 30 ? 5 : 10; return { max: Math.ceil(m / step) * step, step: step }; }
  function fitWords(r) { var a = Math.abs(r); return a < .1 ? "no real" : a < .3 ? "a weak" : a < .5 ? "a moderate" : "a strong"; }
  function scatterPlot(p, d) {
    var W = 600, H = 290, L = 42, R = 16, T = 16, B = 44, iw = W - L - R, ih = H - T - B;
    var stat = d.stat_name || "stat", line = p.line;
    var ys = p.points.map(function (q) { return q.y; });
    var ym = plotScale(Math.max.apply(null, ys.concat([line || 0, p.tonight_fit || 0])) * 1.08);
    function X(v) { return L + v * iw; } function Y(v) { return T + ih - (v / ym.max) * ih; }
    var g = s("svg", { viewBox: "0 0 " + W + " " + H, class: "plot-svg", role: "img",
      "aria-label": p.label + ": his " + stat + " in each game against how soft that defense was" });
    g.appendChild(s("rect", { x: X(0), y: T, width: iw / 3, height: ih, class: "pz-tough" }));
    g.appendChild(s("rect", { x: X(2 / 3), y: T, width: iw / 3, height: ih, class: "pz-soft" }));
    for (var t = 0; t <= ym.max; t += ym.step) {
      g.appendChild(s("line", { x1: L, x2: W - R, y1: Y(t), y2: Y(t), class: "p-grid" }));
      g.appendChild(s("text", { x: L - 8, y: Y(t) + 4, class: "p-tick", "text-anchor": "end" }, String(t)));
    }
    [["Toughest 10", 1 / 6], ["Middle 10", .5], ["Softest 10", 5 / 6]].forEach(function (a) {
      g.appendChild(s("text", { x: X(a[1]), y: H - 22, class: "p-tick", "text-anchor": "middle" }, a[0]));
    });
    g.appendChild(s("text", { x: L + iw / 2, y: H - 5, class: "p-axis", "text-anchor": "middle" }, "Opponent's defense at this  →  easier for him"));
    if (line != null) {
      g.appendChild(s("line", { x1: L, x2: W - R, y1: Y(line), y2: Y(line), class: "p-line" }));
      g.appendChild(s("text", { x: W - R - 4, y: Y(line) - 5, class: "p-line-t", "text-anchor": "end" }, "Line " + line));
    }
    if (p.tonight_x != null) {
      g.appendChild(s("line", { x1: X(p.tonight_x), x2: X(p.tonight_x), y1: T, y2: T + ih, class: "p-tonight" }));
      g.appendChild(s("text", { x: X(p.tonight_x) + (p.tonight_x > .8 ? -5 : 5), y: T + 12, class: "p-tonight-t", "text-anchor": p.tonight_x > .8 ? "end" : "start" }, "Tonight · " + (p.opp || "")));
    }
    var f = p.fit, x0 = 0, x1 = 1;
    g.appendChild(s("line", { x1: X(x0), x2: X(x1), y1: Y(Math.max(0, f.intercept)), y2: Y(Math.max(0, f.intercept + f.slope)), class: "p-fit" + (f.slope < 0 ? " neg" : "") }));
    p.points.forEach(function (q) {
      var hit = line != null && q.y > line;
      var c = s("circle", { cx: X(q.x), cy: Y(q.y), r: 4.5, class: "p-dot " + (line == null ? "" : hit ? "hit" : "miss") + (q.min < 15 ? " low" : "") + (q.opp === p.opp ? " same" : "") });
      c.appendChild(s("title", null, dotTip(q, stat, d.market)));
      g.appendChild(c);
    });
    if (p.tonight_x != null && p.tonight_fit != null) {
      var tx = X(p.tonight_x), ty = Y(p.tonight_fit);
      g.appendChild(s("path", { d: "M" + tx + " " + (ty - 7) + " L" + (tx + 7) + " " + ty + " L" + tx + " " + (ty + 7) + " L" + (tx - 7) + " " + ty + " Z", class: "p-pred" },
        s("title", null, "The fit's estimate vs " + p.opp + ": " + p.tonight_fit)));
    }
    var wrap = h("div", null, g);
    var dir = f.slope >= 0;
    var per = Math.abs(f.slope / 3);
    var read = [
      h("b", null, fitWords(f.r).replace(/^./, function (c) { return c.toUpperCase(); }) + " " + (dir ? "upward" : "downward") + " fit"),
      " (r = " + (d.side === "under" ? (-f.r).toFixed(2) + " for the Under" : f.r.toFixed(2)) + ", " + p.n + " games): going from the toughest 10 to the next 10 to the softest 10 " + (dir ? "adds" : "takes away") + " about ",
      h("b", null, fmtNum(per, 1) + " " + stat), " per step."
    ];
    if (p.tonight_fit != null && line != null) read.push(" Against " + p.opp + " (" + ordinal(Math.round(p.tonight_x * 100)) + " pct) the fit says ",
      h("b", { class: p.tonight_fit > line ? "pos" : "neg" }, fmtNum(p.tonight_fit, 1)), " vs the line of " + line + ".");
    if (d.side === "under") {
      if (Math.abs(f.r) >= .1) read.push(" ", h("span", { class: dir ? "pos" : "neg" }, dir
        ? "Tough matchups drag his numbers down, which is what an Under wants (negative r is good here; −.30 or lower is a good fit)."
        : "His games go the wrong way for an Under: he doesn't drop off against tough defenses."));
    } else if (p.side !== "against" && !dir && Math.abs(f.r) >= .1) read.push(" ", h("span", { class: "neg" }, "His games go the wrong way for this signal."));
    wrap.appendChild(h("p", { class: "plot-read" }, read));
    wrap.appendChild(h("div", { class: "plot-legend" },
      h("span", null, h("i", { class: "lg hit" }), "over the line"), h("span", null, h("i", { class: "lg miss" }), "under"),
      h("span", null, h("i", { class: "lg low" }), "under 15 min"), h("span", null, h("i", { class: "lg fit" }), "fit line"),
      h("span", null, h("i", { class: "lg pred" }), "fit at tonight's opponent")));
    return wrap;
  }
  function binaryPlot(p, d) {
    var W = 600, H = 270, L = 42, R = 16, T = 16, B = 40, iw = W - L - R, ih = H - T - B;
    var stat = d.stat_name || "stat", line = p.line, gs = p.groups;
    var all = []; gs.forEach(function (g0) { g0.points.forEach(function (q) { all.push(q.y); }); });
    var ym = plotScale(Math.max.apply(null, all.concat([line || 0])) * 1.08);
    function Y(v) { return T + ih - (v / ym.max) * ih; }
    var g = s("svg", { viewBox: "0 0 " + W + " " + H, class: "plot-svg", role: "img", "aria-label": p.label + ": his " + stat + " in each group of games" });
    for (var t = 0; t <= ym.max; t += ym.step) {
      g.appendChild(s("line", { x1: L, x2: W - R, y1: Y(t), y2: Y(t), class: "p-grid" }));
      g.appendChild(s("text", { x: L - 8, y: Y(t) + 4, class: "p-tick", "text-anchor": "end" }, String(t)));
    }
    if (line != null) {
      g.appendChild(s("line", { x1: L, x2: W - R, y1: Y(line), y2: Y(line), class: "p-line" }));
      g.appendChild(s("text", { x: W - R - 4, y: Y(line) - 5, class: "p-line-t", "text-anchor": "end" }, "Line " + line));
    }
    gs.forEach(function (g0, i) {
      var cx = L + iw * (i === 0 ? .3 : .72), bw = iw * .3;
      if (g0.tonight) g.appendChild(s("rect", { x: cx - bw / 2, y: T, width: bw, height: ih, class: "pz-soft" }));
      g0.points.forEach(function (q, j) {
        var jit = (((j * 37) % 17) / 16 - .5) * bw * .7;
        var hit = line != null && q.y > line;
        var c = s("circle", { cx: cx + jit, cy: Y(q.y), r: 4.5, class: "p-dot " + (line == null ? "" : hit ? "hit" : "miss") + (q.min < 15 ? " low" : "") });
        c.appendChild(s("title", null, dotTip(q, stat, d.market)));
        g.appendChild(c);
      });
      if (g0.avg != null) {
        g.appendChild(s("line", { x1: cx - bw / 2, x2: cx + bw / 2, y1: Y(g0.avg), y2: Y(g0.avg), class: "p-fit" }));
        g.appendChild(s("text", { x: cx + bw / 2 + 4, y: Y(g0.avg) + 4, class: "p-avg-t" }, fmtNum(g0.avg, 1)));
      }
      g.appendChild(s("text", { x: cx, y: H - 20, class: "p-axis" + (g0.tonight ? " on" : ""), "text-anchor": "middle" }, (g0.tonight ? "Like tonight: " : "") + g0.name));
      g.appendChild(s("text", { x: cx, y: H - 5, class: "p-tick", "text-anchor": "middle" },
        g0.n + " games" + (g0.hit != null ? " · over " + fmtPct(g0.hit) : "")));
    });
    var a = gs[0], b = gs[1];
    var wrap = h("div", null, g);
    if (a.avg != null && b.avg != null) wrap.appendChild(h("p", { class: "plot-read" },
      h("b", null, a.name), ": " + fmtNum(a.avg, 1) + " " + stat + " a game" + (a.hit != null ? ", over " + line + " in " + fmtPct(a.hit) : "") + ". ",
      h("b", null, b.name), ": " + fmtNum(b.avg, 1) + (b.hit != null ? ", over in " + fmtPct(b.hit) : "") + ". ",
      a.n < 8 ? h("span", { class: "muted" }, "Only " + a.n + " games like tonight, so read it loosely.") : null));
    wrap.appendChild(h("div", { class: "plot-legend" },
      h("span", null, h("i", { class: "lg hit" }), "over the line"), h("span", null, h("i", { class: "lg miss" }), "under"),
      h("span", null, h("i", { class: "lg low" }), "under 15 min"), h("span", null, h("i", { class: "lg fit" }), "group average")));
    return wrap;
  }

  // --- both sides: every signal for him tonight, and any working against him
  function sidesSection(d) {
    var s = d.sides, stat = d.stat_name || "this stat";
    var sec = h("section", { class: "d-section sides-sec" }, secHead("", "Signals for and against", null));
    if (!s) { sec.appendChild(h("div", { class: "empty" }, "Couldn't check the other signals for this one.")); return sec; }
    function item(i, against) {
      var sp = i.split;
      var splitTxt = sp && sp.tough_avg != null && sp.friendly_avg != null
        ? "He averages " + fmtNum(sp.friendly_avg, 1) + " " + stat + " vs the 10 weakest defenses at this (" + sp.friendly_n + " games) and "
          + fmtNum(sp.tough_avg, 1) + " vs the 10 toughest (" + sp.tough_n + ")." : null;
      return h("li", { class: "side-item " + (against ? "con" : "pro") },
        h("div", { class: "side-top" }, h("span", { class: "side-mark", "aria-hidden": "true" }, against ? "−" : "+"),
          h("strong", null, i.label),
          h("span", { class: "muted small" }, " · him " + ordinal(Math.round(i.player_pct * 100)) + " pct · " + (d.opp || "defense") + " "
            + (i.defense_pct != null ? ordinal(Math.round(i.defense_pct * 100)) + " pct" : "n/a"))),
        against ? h("div", { class: "side-why" }, "He's good at this, but " + (d.opp || "this defense") + " is one of the best at stopping it.") :
          (i.plain ? h("div", { class: "side-why" }, i.plain) : null),
        splitTxt ? h("div", { class: "side-split" }, splitTxt) : null);
    }
    sec.appendChild(h("div", { class: "sides-cols" },
      h("div", null, h("div", { class: "sides-h pro" }, "Working for him (" + s["for"].length + ")"),
        s["for"].length ? h("ul", { class: "side-list" }, s["for"].map(function (i) { return item(i, false); }))
          : h("p", { class: "muted small" }, "No signal qualifies for this stat.")),
      h("div", null, h("div", { class: "sides-h con" }, "Working against him (" + s.against.length + ")"),
        s.against.length ? h("ul", { class: "side-list" }, s.against.map(function (i) { return item(i, true); }))
          : h("p", { class: "muted small" }, "Nothing he's good at runs into one of the league's tougher defenses tonight."))));
    return sec;
  }

  function glossarySection() {
    var items = [];
    Object.keys(GLOSSARY).forEach(function (k) { items.push(GLOSSARY[k]); });
    JARGON.forEach(function (j) { items.push([j.term, j.def]); });
    return h("details", { class: "d-section glossary" },
      h("summary", null, "Terms"),
      h("dl", null, items.map(function (it) { return [h("dt", null, it[0]), h("dd", null, it[1])]; })));
  }

  // ------------------------------------------------------------------ Settings: connect your own Kalshi account (this computer only)
  var stg = { data: null, err: null, busy: false, msg: null, test: null, form: { env: null, pem: "", keyId: "", odds: "", lines: null } };
  function openSettings() {
    if (kx.timer) { clearInterval(kx.timer); kx.timer = null; }
    lastFocus = document.activeElement;
    kx.mode = "settings";
    stg.msg = null; stg.test = null; stg.form = { env: null, pem: "", keyId: "", odds: "", lines: null };
    $("drawer").hidden = false; $("drawer-backdrop").hidden = false; document.body.style.overflow = "hidden";
    drawerToken++;
    var wrap = clear($("drawer-title-wrap"));
    wrap.appendChild(h("h2", { id: "drawer-title" }, "Settings"));
    wrap.appendChild(h("div", { class: "drawer-sub" }, "Saved on this computer only. Updates never touch them."));
    renderSettings();
    api("/api/settings").then(function (d) { stg.data = d; stg.err = null; renderSettings(); },
      function (e) { stg.err = e.message; renderSettings(); });
    $("drawer-close").focus();
  }
  function saveSettings(body, okText) {
    stg.busy = true; stg.msg = null; renderSettings();
    return api("/api/settings", { method: "POST", headers: { "X-Signals-Trade": "1" }, body: body })
      .then(function (d) { stg.data = d; stg.msg = { kind: "good", text: okText }; stg.form.pem = ""; stg.form.keyId = ""; stg.form.odds = ""; checkSetup(); return d; },
        function (e) { stg.msg = { kind: "bad", text: e.message }; throw e; })
      .finally(function () { stg.busy = false; renderSettings(); });
  }
  function testKalshi() {
    stg.busy = true; stg.test = null; renderSettings();
    api("/api/settings/test", { method: "POST", headers: { "X-Signals-Trade": "1" } })
      .then(function (r) { stg.test = { ok: true, text: "Connected to your " + (r.env === "prod" ? "live" : "demo") + " account · cash $" + Number(r.balance || 0).toFixed(2) + " · " + r.positions + " open position" + (r.positions === 1 ? "" : "s") }; },
        function (e) { stg.test = { ok: false, text: e.message }; })
      .finally(function () { stg.busy = false; renderSettings(); });
  }
  function renderSettings() {
    if (kx.mode !== "settings") return;
    var body = clear($("drawer-body")), d = stg.data, f = stg.form;
    if (stg.err && !d) { body.appendChild(h("div", { class: "empty error" }, h("strong", null, "Settings aren't available here"), stg.err)); return; }
    if (!d) { body.appendChild(h("div", { class: "drawer-loading" }, h("span", { class: "spinner" }), "Loading…")); return; }
    if (stg.msg) body.appendChild(h("div", { class: "kx-msg " + stg.msg.kind }, stg.msg.text));
    var k = d.kalshi, env = f.env || k.env;

    // --- Kalshi
    var ks = h("section", { class: "st-sec" }, h("h3", null, "Kalshi account"),
      h("div", { class: "st-status " + (k.configured ? "ok" : "off") }, h("span", { class: "st-dot" }),
        k.configured ? h("span", null, "Connected · key " + (k.key_id || "") + " · ", h("b", null, k.env === "prod" ? "LIVE (real money)" : "DEMO (play money)"))
          : h("span", null, "Not connected")));
    if (k.configured) {
      ks.appendChild(h("div", { class: "st-row" },
        h("button", { type: "button", class: "btn btn-sm", disabled: stg.busy, onclick: testKalshi }, "Test connection"),
        k.source === "app" ? h("button", { type: "button", class: "link-btn danger", disabled: stg.busy,
          onclick: function () { if (window.confirm("Disconnect Kalshi on this computer? The saved key is deleted here; your Kalshi account isn't touched.")) saveSettings({ disconnect_kalshi: true }, "Disconnected."); } }, "Disconnect") : null));
      if (stg.test) ks.appendChild(h("div", { class: "kx-msg " + (stg.test.ok ? "good" : "bad") }, stg.test.text));
      if (k.source === "dotenv" || k.source === "env") ks.appendChild(h("p", { class: "small muted" }, "This key comes from your " + (k.source === "env" ? "environment" : ".env file") + ". Saving a new key here takes priority over it."));
    }
    ks.appendChild(h("details", { class: "st-how", open: !k.configured ? "" : null },
      h("summary", null, k.configured ? "Use a different key" : "How to connect (2 minutes)"),
      h("ol", { class: "small" },
        h("li", null, "On kalshi.com, open Account & security → API keys → Create key."),
        h("li", null, "Kalshi shows a Key ID and downloads a private key file (.txt or .pem). Keep that file private."),
        h("li", null, "Paste the Key ID below, then choose that file (or paste its text).")),
      h("label", { class: "st-field" }, h("span", null, "Key ID"),
        h("input", { type: "text", autocomplete: "off", spellcheck: "false", placeholder: "e.g. 1a2b3c4d-…", value: f.keyId, oninput: function (ev) { f.keyId = ev.target.value; } })),
      h("label", { class: "st-field" }, h("span", null, "Private key file"),
        h("input", { type: "file", accept: ".pem,.txt,.key", onchange: function (ev) {
          var file = ev.target.files && ev.target.files[0]; if (!file) return;
          var r = new FileReader(); r.onload = function () { f.pem = String(r.result || ""); var ta = $("st-pem"); if (ta) ta.value = f.pem ? "(key file loaded: " + file.name + ")" : ""; }; r.readAsText(file);
        } })),
      h("label", { class: "st-field" }, h("span", null, "…or paste the key text"),
        h("textarea", { id: "st-pem", rows: "3", spellcheck: "false", placeholder: "-----BEGIN RSA PRIVATE KEY-----", oninput: function (ev) { if (!/^\(key file loaded/.test(ev.target.value)) f.pem = ev.target.value; } })),
      h("div", { class: "st-field" }, h("span", null, "Account"),
        h("div", { class: "seg" }, [["demo", "Demo (play money)"], ["prod", "Live (real money)"]].map(function (o) {
          return h("button", { type: "button", class: "seg-btn", "aria-selected": String(env === o[0]), onclick: function () { f.env = o[0]; renderSettings(); } }, o[1]);
        }))),
      h("p", { class: "small muted" }, "Demo keys come from demo.kalshi.co and only work with Demo; live keys from kalshi.com only with Live."),
      h("button", { type: "button", class: "btn btn-primary", disabled: stg.busy, onclick: function () {
        var b = { kalshi_env: env };
        if (f.keyId.trim()) b.kalshi_key_id = f.keyId.trim();
        if (f.pem.trim()) b.kalshi_private_key = f.pem;
        if (!k.configured && (!b.kalshi_key_id || !b.kalshi_private_key)) { stg.msg = { kind: "bad", text: "Add both the Key ID and the private key." }; renderSettings(); return; }
        saveSettings(b, "Saved.").then(function (dd) { if (dd.kalshi.configured) testKalshi(); }, function () {});
      } }, stg.busy ? "Saving…" : "Save and test")));
    body.appendChild(ks);

    // --- Lines
    var o = d.odds, lines = f.lines || d.lines_source;
    body.appendChild(h("section", { class: "st-sec" }, h("h3", null, "Prop lines"),
      h("p", { class: "small muted" }, "Kalshi's lines are free and work with no setup. DraftKings lines need your own key from the-odds-api.com."),
      h("div", { class: "seg" }, [["auto", "Auto"], ["kalshi", "Kalshi only"], ["draftkings", "DraftKings"]].map(function (x) {
        return h("button", { type: "button", class: "seg-btn", "aria-selected": String(lines === x[0]),
          onclick: function () { f.lines = x[0]; saveSettings({ lines_source: x[0] }, "Lines source saved. It applies at the next refresh."); } }, x[1]);
      })),
      h("p", { class: "small muted" }, "Auto uses DraftKings when your Odds API key has enough credits, otherwise Kalshi."),
      h("label", { class: "st-field" }, h("span", null, "Odds API key " + (o.set ? "(saved " + (o.hint || "") + ")" : "(optional)")),
        h("input", { type: "password", autocomplete: "off", value: f.odds, placeholder: o.set ? "Enter a new key to replace it" : "Paste your key", oninput: function (ev) { f.odds = ev.target.value; } })),
      h("div", { class: "st-row" },
        h("button", { type: "button", class: "btn btn-sm", disabled: stg.busy, onclick: function () { if (f.odds.trim()) saveSettings({ odds_api_key: f.odds }, "Odds API key saved."); } }, "Save key"),
        o.set && o.source === "app" ? h("button", { type: "button", class: "link-btn danger", disabled: stg.busy, onclick: function () { saveSettings({ clear_odds_key: true }, "Odds API key removed."); } }, "Remove") : null)));

    body.appendChild(shareSettings(d));

    body.appendChild(h("section", { class: "st-sec st-about" }, h("h3", null, "About"),
      h("div", { class: "small muted" }, "Version " + d.version + " · your data lives in " + d.data_dir),
      d.version !== "dev" ? h("div", { class: "small muted" }, "Updates install automatically each time you open SGNL.") : null));
  }
  // First run: nudge to connect Kalshi (only on the computer running the app; the share link gets 403 and shows nothing).
  function checkSetup() {
    api("/api/settings").then(function (d) {
      var bar = $("setup-bar");
      if (d.kalshi.configured || sessionStorage.getItem("sgnl-setup-later")) { if (bar) bar.remove(); return; }
      if (bar) return;
      bar = h("div", { id: "setup-bar", class: "setup-bar", role: "status" },
        h("span", null, "Connect your Kalshi account to trade and track holdings from the app."),
        h("button", { type: "button", class: "btn btn-sm btn-primary", onclick: openSettings }, "Connect Kalshi"),
        h("button", { type: "button", class: "link-btn", onclick: function () { sessionStorage.setItem("sgnl-setup-later", "1"); bar.remove(); } }, "Later"));
      document.querySelector(".topbar").after(bar);
    }, function () { /* share link or server down: no nudge */ });
  }

  // ------------------------------------------------------------------ wiring
  function sportSwitch() {
    var wrap = h("div", { class: "sport-switch", role: "group", "aria-label": "Sport" },
      ["nba", "nfl", "nhl"].map(function (sp) {
        var on = sp === SPORT;
        return h("button", { type: "button", class: "sport-btn" + (on ? " on" : ""), "aria-pressed": String(on),
          title: on ? "Showing the " + sp.toUpperCase() : "Switch to the " + sp.toUpperCase(),
          onclick: function () { if (!on) switchSport(sp); } }, sp.toUpperCase());
      }));
    var wm = document.querySelector(".wordmark");
    if (wm && wm.parentNode) wm.parentNode.insertBefore(wrap, wm.nextSibling);
    document.title = SPORT !== "nba" ? "Signals · " + SPORT.toUpperCase() : "Signals";
    document.documentElement.setAttribute("data-sport", SPORT);
  }

  function init() {
    sportSwitch();
    $("back-btn").addEventListener("click", function () { setStep(state.step - 1); });
    $("next-btn").addEventListener("click", function () { setStep(state.step + 1); });
    dropTarget($("slip-panel"), function () { return state.activeSlip; });
    $("slip-bar").addEventListener("click", function () { $("slip-panel").scrollIntoView({ behavior: "smooth", block: "start" }); });
    document.addEventListener("click", function () { if (state.addMenu) { state.addMenu = null; render(); } });
    $("refresh-btn").addEventListener("click", doRefresh);
    $("settings-btn").addEventListener("click", openSettings);
    $("drawer-close").addEventListener("click", closeDrawer);
    $("drawer-backdrop").addEventListener("click", closeDrawer);
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !$("drawer").hidden) { e.preventDefault(); closeDrawer(); }
      // simple focus trap inside the drawer
      if (e.key === "Tab" && !$("drawer").hidden) {
        var f = Array.prototype.filter.call($("drawer").querySelectorAll("button, summary, [href], [tabindex]:not([tabindex='-1'])"),
          function (el) { return el.offsetParent !== null; });
        if (!f.length) return;
        var first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
        else if (!$("drawer").contains(document.activeElement)) { e.preventDefault(); first.focus(); }
      }
    });
    render();
    loadSlate(false);
    loadDates();
    loadMismatches();
    loadBoardToday(false);
    checkSetup();
    board.liveTimer = setTimeout(pollLive, 1500);
    setTimeout(function () { renderTicker(false); }, 800);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
