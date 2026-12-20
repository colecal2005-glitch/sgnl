/* NBA Parlay Builder — vanilla JS front end. All API strings go through textContent (see h()). */
(function () {
  "use strict";

  // ------------------------------------------------------------------ sport (NBA / NFL)
  // One app, two sports: ?sport=nfl (or the last choice, kept in this browser). Every API call carries it.
  var SPORT = (function () {
    var q = /[?&]sport=(nba|nfl)\b/i.exec(location.search), v = q ? q[1].toLowerCase() : null;
    try { v = v || localStorage.getItem("signals-sport"); } catch (e) { /* private mode */ }
    return v === "nfl" ? "nfl" : "nba";
  })();
  var NFL = SPORT === "nfl";
  var NTEAMS = NFL ? 32 : 30;
  function switchSport(sp) {
    try { localStorage.setItem("signals-sport", sp); } catch (e) { /* private mode */ }
    location.href = location.pathname + (sp === "nfl" ? "?sport=nfl" : "");
  }
  // Sport-specific words
  var W = NFL ? { tip: "kickoff", beforeTip: "Before kickoff", day: "Last week", today: "This week", night: "week",
    role: "snap %", teams: 32, usualN: 8 }
    : { tip: "tip", beforeTip: "Before tip", day: "Yesterday", today: "Today", night: "night", role: "min", teams: 30, usualN: 10 };
  // Where the lines came from: DraftKings (The Odds API) or Kalshi. NBA keeps its "DK" wording.
  function BK() {
    if (!NFL) return "DK";
    var o = state && state.freshness && state.freshness.odds;
    return o && /^Kalshi/.test(o.message || "") ? "Kalshi" : "DK";
  }

  // ------------------------------------------------------------------ constants
  var MARKETS = NFL ? [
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
    { key: "pra", name: "Pts+Reb+Ast", short: "PRA" }
  ];
  var MARKET_BY_KEY = {};
  MARKETS.forEach(function (m) { MARKET_BY_KEY[m.key] = m; });
  // Lines come from DraftKings (The Odds API) or, when that's out of credits, Kalshi: label the chip by where they came from.
  function srcName(src, r) { return src.key === "odds" && /^Kalshi/.test((r && r.message) || "") ? "Kalshi lines" : src.name; }
  var SOURCES = NFL ? [
    { key: "nfl", name: "NFL stats" },
    { key: "injuries", name: "Injuries" },
    { key: "odds", name: "DK lines" }
  ] : [
    { key: "nba", name: "NBA stats" },
    { key: "injuries", name: "Injuries" },
    { key: "lineups", name: "Lineups" },
    { key: "odds", name: "DK lines" }
  ];
  var STEPS = ["Signal sheet", "Positions", "Track record"];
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
    date: null,            // slate date YYYY-MM-DD; null = today (server decides)
    dates: [],             // [{date, label: Today|Tomorrow, games, props}]
    mode: "recommended",   // recommended (Today's best picks) | targets = closest to odds/legs/hit targets; best_value = biggest edges
    mismatches: [],
    mismatchError: null,
    mismatch: NFL ? "pass_d" : "pnr",          // mismatch shown in the detail box (last one clicked)
    picked: {},               // mismatches the build will use (one or more); all by default
    browseTab: "singles",     // singles | parlays
    provenOnly: false,        // singles: only picks whose matchup is proven in his past games
    simLineOnly: false,       // singles: only picks that cleared tonight's line in 85%+ of similar games
    l20Only: false,           // singles: only picks over tonight's line in 65%+ of his last 20
    filtersOpen: false,
    browseMarket: "all",      // bet-type filter on the singles lists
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
      else if (k === "style" && typeof v === "object") Object.keys(v).forEach(function (p) { el.style[p] = v[p]; });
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
    if (NFL) path += (path.indexOf("?") >= 0 ? "&" : "?") + "sport=nfl";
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
    showNotice((NFL ? "Pulling fresh NFL stats, the injury report and lines for " : "Pulling fresh stats, injuries, lineups and DK lines for ") + dateLabel() + ". This can take a minute…");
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
      var note = !d.games ? "not loaded" : (d.props ? d.games + " games" : d.games + " games · no " + (NFL ? "" : "DK ") + "lines yet");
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
      showNotice([h("strong", null, "No " + (NFL ? "" : "DK ") + "lines cached for " + d.label.toLowerCase() + " yet. "),
        NFL ? "Hit Refresh to check (Kalshi's public markets are free)." : "Hit Refresh to check; it costs nothing while DraftKings hasn't posted them."]);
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
    renderTabs();
    renderStep();
    renderNav();
    renderSlip();
    var d = $("slate-date");
    d.textContent = state.slateDate ? longDate(state.slateDate) + (state.games.length ? " · " + state.games.length + " games on the slate" : "") : "";
    renderDateSwitch();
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
    var fns = [stepBrowse, positionsPage, trackPage];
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
      .then(function () { results.loading = false; if (state.step === 2) renderStep(); });
  }

  function refreshScores() {
    results.refreshing = true; results.msg = null; renderStep();
    api("/api/results/refresh", { method: "POST" }).then(function (r) { results.msg = r.message; },
      function (e) { results.msg = "Couldn't pull scores: " + e.message; })
      .then(function () { results.refreshing = false; loadResults(true); loadBoard(true); });
  }

  function brierCell(v) { return v == null ? "—" : v.toFixed(3); }
  function winnerTag(diff) {
    if (diff == null) return h("span", { class: "muted" }, "—");
    return h("span", { class: "rs-win " + (diff > 0 ? "us" : "book") }, diff > 0 ? "Model" : "Market");
  }

  function positionsPage() {
    var wrap = h("div", { class: "page results" });
    wrap.appendChild(pageHead("Positions", "Frozen at the price when taken · live in-game · graded at the final"));
    var sc = edgeScoreboard();
    if (sc) wrap.appendChild(sc);
    wrap.appendChild(boardResults());
    return wrap;
  }

  // ------------------------------------------------------------------ tonight: model vs market
  // Every unique pick you hold tonight (same player/stat/line on several tickets counts once).
  // Live: where they're tracking vs what the model and the market expected.
  // Finished games: who was closer (Brier) and what the edge was worth at DK's prices.
  function edgeStats() {
    var seen = {}, picks = [];
    (board.today || []).forEach(function (e) {
      e.legs.forEach(function (l) {
        var k = l.player_id + "|" + l.market + "|" + l.line;
        if (seen[k] || l.our_chance == null || l.book_fair == null) return;
        seen[k] = 1;
        var r = liveLeg(e, l) || {};
        if (l.result === "void" || r.state === "out" || r.state === "dnp") return;
        var hit = l.result === "hit" || r.state === "cleared" ? 1 : l.result === "miss" || r.state === "dead" ? 0 : null;
        var fin = l.result === "hit" || l.result === "miss" || r.status === "final" || r.state === "dead";
        picks.push({ l: l, r: r, hit: hit, fin: fin && hit != null,
          pace: hit === 1 || (hit == null && r.proj != null && r.proj > l.line) });
      });
    });
    if (!picks.length) return null;
    function sum(a, f) { return a.reduce(function (t, x) { return t + f(x); }, 0); }
    var F = picks.filter(function (x) { return x.fin; });
    var st = { n: picks.length, model: sum(picks, function (x) { return x.l.our_chance; }), book: sum(picks, function (x) { return x.l.book_fair; }),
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
      st.fn ? h("div", { class: "es-final" },
        h("div", { class: "es-k" }, "Finished games · " + st.fn + " pick" + (st.fn > 1 ? "s" : "")),
        h("div", { class: "es-frow" },
          h("span", null, h("b", null, st.fhits + " hit"), " · model said " + fmtNum(st.fmodel, 1) + ", market " + fmtNum(st.fbook, 1)),
          h("span", { class: "es-win " + (st.bm < st.bb ? "up" : "dn") }, st.bm < st.bb ? "Model closer" : "Market closer")),
        h("div", { class: "es-frow small muted" },
          h("span", null, "Brier model " + st.bm.toFixed(3) + " vs market " + st.bb.toFixed(3) + " (lower is closer)"),
          h("span", { class: st.units >= 0 ? "pos" : "neg" }, (st.units >= 0 ? "+" : "−") + Math.abs(st.units).toFixed(2) + "u at DK prices"))) : null);
    return box;
  }

  function trackPage() {
    var wrap = h("div", { class: "page results" });
    wrap.appendChild(pageHead("Track record", "Daily sheet logged before tip · model vs no-vig market · Brier score"));
    wrap.appendChild(autoResults());
    return wrap;
  }

  function autoResults() {
    loadResults(false);
    var d = results.data;
    var wrap = h("div");
    var today = new Date();
    var yest = new Date(today.getFullYear(), today.getMonth(), today.getDate() - 1);
    var yestStr = yest.getFullYear() + "-" + String(yest.getMonth() + 1).padStart(2, "0") + "-" + String(yest.getDate()).padStart(2, "0");

    function setPeriod(p, date) { results.period = p; results.date = date || null; results.data = null; loadResults(false); renderStep(); }
    var bar = h("div", { class: "rs-bar" },
      h("div", { class: "seg" },
        (NFL ? [["day", "One week"], ["month", "This month"], ["all", "All time"]]
          : [["day", "Yesterday"], ["week", "This week"], ["month", "This month"], ["all", "All time"]]).map(function (o) {
          var on = o[0] === "day" ? (results.period === "day" && (results.date || yestStr) === yestStr) : results.period === o[0];
          return h("button", { type: "button", class: "seg-btn", "aria-selected": String(on),
            onclick: function () { setPeriod(o[0], o[0] === "day" ? yestStr : null); } }, o[1]);
        })),
      d && d.all_dates && d.all_dates.length ? h("select", { class: "rs-day", "aria-label": "Pick a slate",
        onchange: function (e) { if (e.target.value) setPeriod("day", e.target.value); } },
        [h("option", { value: "" }, "Pick a day…")].concat(d.all_dates.map(function (x) {
          var o = h("option", { value: x }, fmtGameDate(x));
          if (results.period === "day" && results.date === x) o.selected = true;
          return o;
        }))) : null,
      h("button", { type: "button", class: "btn btn-primary rs-refresh", disabled: results.refreshing, onclick: refreshScores },
        results.refreshing ? "Pulling scores…" : "Refresh scores"));
    wrap.appendChild(bar);
    if (results.msg) wrap.appendChild(h("p", { class: "muted small" }, results.msg));
    if (d && d.last_graded) wrap.appendChild(h("p", { class: "muted small" }, "Scores last pulled " + fmtTime(d.last_graded) + "."));

    if (results.error) { wrap.appendChild(h("div", { class: "empty" }, results.error)); return wrap; }
    if (!d || results.loading) { wrap.appendChild(h("div", { class: "empty" }, "Loading the record…")); return wrap; }

    var title = d.period === "day" ? fmtGameDate(d.start) + (d.start === yestStr ? " (yesterday)" : "") : d.label;
    wrap.appendChild(h("h3", { class: "section-title" }, title));

    if (!d.logged) {
      wrap.appendChild(h("div", { class: "empty" }, d.period === "day"
        ? "No signals were logged for this slate. The sheet is logged automatically each day before the first tip, while the app is running."
        : "Nothing logged in this period yet."));
      return wrap;
    }
    if (!d.n) {
      wrap.appendChild(h("div", { class: "empty" }, d.logged + " signals logged, " + d.ungraded +
        " waiting on results. Hit Refresh scores once the games are final."));
      if (d.picks) wrap.appendChild(picksTable(d.picks));
      return wrap;
    }

    var usWin = d.diff > 0;
    wrap.appendChild(h("div", { class: "rs-verdict " + (usWin ? "us" : "book") }, d.verdict));
    wrap.appendChild(h("div", { class: "rs-cards" },
      h("div", { class: "rs-card" },
        h("div", { class: "rs-k" }, "Signals that hit"),
        h("div", { class: "rs-v" }, d.hits + " of " + d.n),
        h("div", { class: "rs-s" }, fmtPct(d.hit_rate) + (d.voids ? " · " + d.voids + " didn't play (void)" : "") +
          (d.ungraded ? " · " + d.ungraded + " waiting" : ""))),
      h("div", { class: "rs-card" },
        h("div", { class: "rs-k" }, "Hits expected"),
        h("div", { class: "rs-v" }, h("span", { class: "rs-us" }, "Model " + fmtNum(d.our_expected, 1)), " · ",
          h("span", { class: "rs-book" }, "Market " + fmtNum(d.book_expected, 1))),
        h("div", { class: "rs-s" }, "The sum of each side's chances. The real count was " + d.hits + ".")),
      h("div", { class: "rs-card" },
        h("div", { class: "rs-k" }, "Brier score (lower is closer)"),
        h("div", { class: "rs-v" }, h("span", { class: "rs-us" + (usWin ? " best" : "") }, "Model " + brierCell(d.our_brier)), " · ",
          h("span", { class: "rs-book" + (usWin ? "" : " best") }, "Market " + brierCell(d.book_brier))),
        h("div", { class: "rs-s" }, "The model was closer on " + d.closer_count + " of " + d.n + " signals. A coin flip scores 0.250.")),
      h("div", { class: "rs-card" },
        h("div", { class: "rs-k" }, "Flat $1 on every pick"),
        h("div", { class: "rs-v " + (d.roi >= 0 ? "good" : "bad") }, (d.roi >= 0 ? "+" : "") + fmtPct(d.roi, 1)),
        h("div", { class: "rs-s" }, "Return at the DK price we logged."))));

    if (d.buckets && d.buckets.length) {
      wrap.appendChild(h("h4", { class: "rs-h" }, "Calibration"));
      wrap.appendChild(h("table", { class: "rs-table" },
        h("thead", null, h("tr", null, ["Model said", "Signals", "Model avg", "Market avg", "Actually hit"].map(function (t) { return h("th", null, t); }))),
        h("tbody", null, d.buckets.map(function (b) {
          var closer = Math.abs(b.our_avg - b.hit_rate) <= Math.abs(b.book_avg - b.hit_rate);
          return h("tr", null, h("td", null, b.range), h("td", null, String(b.n)),
            h("td", { class: closer ? "best" : "" }, fmtPct(b.our_avg)), h("td", { class: closer ? "" : "best" }, fmtPct(b.book_avg)),
            h("td", null, h("b", null, fmtPct(b.hit_rate))));
        }))));
    }

    if (d.period !== "day" && d.days && d.days.length) {
      wrap.appendChild(h("h4", { class: "rs-h" }, "Day by day"));
      wrap.appendChild(h("table", { class: "rs-table" },
        h("thead", null, h("tr", null, ["Slate", "Hit", "Expected (model / market)", "Brier (model / market)", "Closer"].map(function (t) { return h("th", null, t); }))),
        h("tbody", null, d.days.map(function (x) {
          return h("tr", { class: "rs-click", onclick: function () { setPeriod("day", x.date); } },
            h("td", null, fmtGameDate(x.date)),
            h("td", null, x.n ? x.hits + "/" + x.n : (x.ungraded ? x.ungraded + " waiting" : "—")),
            h("td", null, x.n ? fmtNum(x.our_expected, 1) + " / " + fmtNum(x.book_expected, 1) : "—"),
            h("td", null, x.n ? brierCell(x.our_brier) + " / " + brierCell(x.book_brier) : "—"),
            h("td", null, winnerTag(x.diff)));
        }))));
    }
    if (d.picks) wrap.appendChild(picksTable(d.picks));
    wrap.appendChild(h("details", { class: "rs-how" }, h("summary", null, "How this is scored"),
      h("p", null, "Every pick ends up 1 (went over) or 0 (didn't). Each side's penalty on a pick is (its chance − result)². " +
        "Say 60% and it hits: 0.16. Say 60% and it misses: 0.36. So a 60% that misses still counts, it just costs more. " +
        "Average the penalties over every pick: the lower number was closer to the truth."),
      h("p", null, "The book's chance has DraftKings' cut taken out (Over + Under add up to about 106%, so we scale them back to 100%). " +
        "Players who didn't play are void and left out."),
      h("p", null, "One night is noisy. The verdict says how many standard errors apart the two sides are: under 1 could be luck, over 2 is unlikely to be.")));
    return wrap;
  }

  function picksTable(picks) {
    return h("div", null, h("h4", { class: "rs-h" }, "The full sheet"),
      h("table", { class: "rs-table rs-picks" },
        h("thead", null, h("tr", null, ["Player", "Signal", "Model", "Market", "Result", "Penalty (model / market)"].map(function (t) { return h("th", null, t); }))),
        h("tbody", null, picks.map(function (p) {
          var res = p.result === "hit" ? h("span", { class: "rs-hit" }, "✓ " + fmtNum(p.actual))
            : p.result === "miss" ? h("span", { class: "rs-miss" }, "✗ " + fmtNum(p.actual))
            : p.result === "void" ? h("span", { class: "muted" }, "DNP") : h("span", { class: "muted" }, "waiting");
          var pen = p.our_pen == null ? "—" : null;
          return h("tr", null,
            h("td", null, p.player_name, h("div", { class: "muted small" }, p.team_abbr + " v " + p.opp_abbr)),
            h("td", null, "O " + p.line + " " + marketShort(p.market), h("div", { class: "muted small" }, fmtOdds(p.over_odds))),
            h("td", null, fmtPct(p.our_chance)), h("td", null, fmtPct(p.book_fair)), h("td", null, res),
            h("td", null, pen || h("span", null,
              h("span", { class: p.our_pen <= p.book_pen ? "best" : "" }, p.our_pen.toFixed(2)), " / ",
              h("span", { class: p.book_pen < p.our_pen ? "best" : "" }, p.book_pen.toFixed(2)))));
        }))));
  }

  // ------------------------------------------------------------------ My Board: picks and parlays you chose
  // Saved on the server (so the share link sees the same board), frozen at the price when added,
  // graded with the same box scores and scored the same way as the auto picks.
  var board = { period: "all", date: null, data: null, key: null, loading: false, error: null,
    today: null, todayKey: null, busy: {}, live: null, liveAt: null, liveTimer: null };

  // Live: while My Board is on screen, pull in-game numbers every 30s. Finals get graded server-side.
  function boardVisible() { return state.step === 1 && !document.hidden; }
  function pollLive() {
    clearTimeout(board.liveTimer);
    if (document.hidden) { board.liveTimer = setTimeout(pollLive, 5000); return; }
    var fast = false;
    api("/api/board/live").then(function (r) {
      detectFlashes(r);
      board.live = r; board.liveAt = new Date(); fast = !!r.any_live;
      renderTicker(false);
      if (r.settled) { boardChanged(); }
      if (boardVisible()) { loadHoldings(); renderStep(); focusEntry(); }
    }, function () { /* keep the last numbers */ })
      .then(function () { board.liveTimer = setTimeout(pollLive, fast ? 20000 : 30000); });
  }

  // ------------------------------------------------------------------ score flashes
  // Each poll, compare every live leg's number with the last poll. When it goes up, flash a banner
  // with his bar, clock and pace, and a link straight to the position.
  var flash = { prev: null, seen: {} };
  function detectFlashes(r) {
    var legs = (r && r.legs) || {}, now = {}, hits = {};
    var byId = {};
    (board.today || []).forEach(function (e) { byId[e.id] = e; });
    Object.keys(legs).forEach(function (k) {
      var x = legs[k];
      if (x.value == null) return;
      now[k] = { v: x.value, st: x.state };
      if (!flash.prev || !flash.prev[k]) return;
      var before = flash.prev[k], d = x.value - before.v;
      var clearedNow = x.state === "cleared" && before.st !== "cleared";
      if (d <= 0 && !clearedNow) return;
      var parts = k.split("|"), e = byId[parts[0]];
      var l = e && e.legs.filter(function (g) { return String(g.idx) === parts[1]; })[0];
      if (!l) return;
      var key = l.player_id + "|" + l.market;
      if (hits[key]) {
        var hk = hits[key]; hk.count++;
        if (hk.lines.indexOf(l.line) < 0) hk.lines.push(l.line);
        if (clearedNow) hk.cleared = true;
        return;
      }
      var g = r.games ? r.games[l.game_id] : null;
      hits[key] = { eid: e.id, leg: l, live: x, game: g, delta: d, cleared: clearedNow, count: 1, lines: [l.line] };
    });
    flash.prev = now;
    Object.keys(hits).forEach(function (k) { showFlash(hits[k]); });
  }
  // ------------------------------------------------------------------ live feed box
  // Every time a player on your positions adds to his number, a line goes on top of the feed and pushes the
  // rest down. Tap a line to see where he's at right now and which of your tickets he's on.
  var feed = { items: null, itemsKey: null, open: null, collapsed: false };
  function feedKey() { return "signals-feed-" + (NFL ? "nfl-" : "") + (state.slateDate || "today"); }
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
      clock: g ? g.text : null });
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
  function paceCls(st, proj, line) { return st === "cleared" ? "good" : st === "dead" ? "bad" : proj == null ? "" : proj > line ? "pace" : "behind"; }

  // Your tickets with this player/stat/line, and his live numbers right now.
  function feedTickets(it) {
    var out = [];
    (board.today || []).forEach(function (e) {
      e.legs.forEach(function (l) {
        if (l.player_id === it.pid && l.market === it.market) out.push({ e: e, l: l, r: liveLeg(e, l) });
      });
    });
    return out;
  }
  function feedDetail(it) {
    var t = feedTickets(it), r = (t[0] && t[0].r) || null, g = board.live && board.live.games ? board.live.games[it.gid] : null;
    var v = r && r.value != null ? r.value : it.value, proj = r ? r.proj : it.proj;
    var line = feedLine(it, v), st = r && r.state === "dead" ? "dead" : v > line ? "cleared" : (r ? r.state : it.state);
    if (st === "cleared" && v <= line) st = "alive";
    var pct = Math.min(100, (v / Math.max(line, 0.5)) * 100), cls = paceCls(st, proj, line);
    var need = Math.max(0, Math.ceil(line - v + 1e-9));
    var lines = it.lines || [it.line];
    return h("div", { class: "fd-detail " + cls },
      h("div", { class: "fdd-row" }, h("b", { class: "fdd-num" }, fmtNum(v) + " / " + line + " " + marketShort(it.market)),
        h("span", { class: "fdd-need" }, st === "cleared" ? "✓ cleared" : st === "dead" ? "✗ dead" : need + " to go")),
      h("div", { class: "fdd-bar" }, h("span", { style: { width: pct + "%" } })),
      h("div", { class: "fdd-meta" }, [
        st === "cleared" ? "Over the line" : proj != null ? "Pace " + fmtNum(proj) + (proj > line ? ", on track" : ", behind") : (NFL ? "Pace shows after 8 min of game time" : "Pace shows after 6 min"),
        lines.length > 1 ? "lines " + lines.join(", ") : null,
        g ? g.text : it.clock, r && r.minutes != null ? Math.round(r.minutes) + " min" : null,
        r && r.status === "live" ? (r.on_court ? "on the floor" : "on the bench") : null, g && g.score ? g.score : null
      ].filter(Boolean).join(" · ")),
      h("div", { class: "fdd-tk-h" }, t.length ? "On " + t.length + " ticket" + (t.length > 1 ? "s" : "") : "Not on any ticket today"),
      t.map(function (x) {
        var e = x.e;
        var label = (e.kind === "parlay" ? (e.name || e.n_legs + "-leg parlay") : "Single") + " · O " + x.l.line;
        return h("button", { type: "button", class: "fdd-tk", onclick: function (ev) { ev.stopPropagation(); goToEntry(e.id); } },
          h("span", { class: "fdd-tk-name" }, label, h("span", { class: "muted" }, " " + (e.american_odds != null ? fmtOdds(e.american_odds) : "") +
            (e.kind === "parlay" ? " · " + e.n_legs + " legs" : ""))),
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
    el.appendChild(h("button", { type: "button", class: "tk-head", "aria-expanded": String(!feed.collapsed),
      onclick: function () { feed.collapsed = !feed.collapsed; renderTicker(false); } },
      h("i", { class: "live-dot" + (live ? "" : " off") }), h("span", null, "Live feed"),
      h("span", { class: "tk-count" }, items.length ? String(items.length) : ""),
      h("span", { class: "tk-caret", "aria-hidden": "true" }, feed.collapsed ? "▴" : "▾")));
    if (!feed.collapsed) {
      var list = h("div", { class: "tk-list" });
      if (!items.length) list.appendChild(h("p", { class: "tk-empty" }, live
        ? "Games are on. Every time a player on your positions scores, it lands here."
        : "When your players score, it lands here."));
      items.forEach(function (it, i) {
        var cls = paceCls(it.cleared ? "cleared" : it.state, it.proj, it.line), open = feed.open != null && feed.open === it.id;
        var last = it.name.split(" ").slice(1).join(" ") || it.name;
        var ln = feedLine(it, it.value), pct = Math.min(100, (it.value / Math.max(ln, 0.5)) * 100);
        list.appendChild(h("div", { class: "tk-item" + (open ? " open" : "") + (fresh && i === 0 ? " new" : "") },
          h("button", { type: "button", class: "tk-row " + cls, "aria-expanded": String(open),
            onclick: function () { feed.open = open ? null : it.id; renderTicker(false); } },
            h("b", { class: "tk-d" }, it.cleared ? "✓" : "+" + fmtNum(it.delta)),
            h("span", { class: "tk-n" }, h("span", { class: "tk-name" }, last), h("span", { class: "tk-m" }, " " + marketShort(it.market)),
              h("span", { class: "tk-bar" }, h("span", { style: { width: pct + "%" } }))),
            h("span", { class: "tk-v" }, fmtNum(it.value) + "/" + ln),
            h("span", { class: "tk-ago" }, feedAgo(it.t))),
          open ? feedDetail(it) : null));
      });
      el.appendChild(list);
      list.scrollTop = fresh ? 0 : keep;
    }
    document.documentElement.style.setProperty("--feed-h", (el.offsetHeight + 16) + "px");
  }
  setInterval(function () { renderTicker(false); }, 60000);   // keep the "2m" ages fresh

  // Score events go straight to the feed (no pop-up banners).
  function showFlash(f) { feedPush(f); }
  window.__signalsFlash = showFlash;   // for testing from the console

  // Jump to one position on the Positions page and highlight it.
  function goToEntry(eid) {
    board.target = eid;
    if (board.period !== "today") { board.period = "today"; board.data = null; board.key = null; }
    setStep(1);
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
    var q = "period=" + board.period + (board.period === "day" && board.date ? "&date=" + board.date : "");
    api("/api/kalshi/holdings?" + q).then(function (r) { board.hold = r; board.holdErr = null; },
      function (e) { board.holdErr = e.message; })
      .then(function () { board.holdBusy = false; if (boardVisible()) { renderStep(); focusEntry(); } });
  }
  function holdFor(e, l, i) {
    var hs = board.hold && board.hold.holdings;
    return hs ? hs[e.id + ":" + (l.idx != null ? l.idx : i)] : null;
  }
  function money(v) { return (v < 0 ? "−$" : "$") + Math.abs(v).toFixed(2); }
  function holdingStrip(hd) {
    var pnl = hd.pnl, pct = hd.cost > 0 && pnl != null ? pnl / hd.cost : null;
    var cls = pnl == null ? "" : pnl > 0.004 ? "pos" : pnl < -0.004 ? "neg" : "";
    function cell(k, v, sub, c) { return h("div", { class: "kh-cell" }, h("div", { class: "kh-k" }, k), h("div", { class: "kh-v " + (c || "") }, v), sub ? h("div", { class: "kh-s" }, sub) : null); }
    return h("div", { class: "kh" },
      h("span", { class: "kh-tag" }, "Kalshi"),
      cell("You hold", fmtNum(hd.contracts, 0) + " " + hd.side, "cost " + money(hd.cost)),
      cell("Bought at", hd.avg_price != null ? cents(hd.avg_price) : "—", hd.avg_price != null ? centsOdds(hd.avg_price) : null),
      cell("Now", hd.now != null ? cents(hd.now) : "—", "bid" + (hd.last != null ? " · last " + cents(hd.last) : "")),
      cell("Worth now", hd.value != null ? money(hd.value) : "—", "pays " + money(hd.contracts) + " if it hits"),
      cell("Profit / loss", pnl != null ? (pnl > 0 ? "+" : "") + money(pnl) : "—", pct != null ? (pct > 0 ? "+" : pct < 0 ? "−" : "") + Math.abs(Math.round(pct * 100)) + "%" : null, cls));
  }

  function loadBoard(force) {
    var key = board.period + "|" + (board.date || "");
    if (!force && (board.key === key || board.loading)) return;
    board.loading = true; board.error = null; board.key = key;
    api("/api/board?period=" + board.period + (board.period === "day" && board.date ? "&date=" + board.date : "")).then(function (d) {
      board.data = d;
      loadHoldings();
    }, function (e) { board.error = e.message; })
      .then(function () { board.loading = false; if (state.step === 1) { renderStep(); focusEntry(); } });
  }
  function boardChanged() { board.key = null; loadBoardToday(true); if (state.step === 1) loadBoard(true); }

  function boardLeg(l) {
    var e = l.edge || {};
    return { player_id: l.player_id, player_name: l.player_name || l.player_name_raw, game_id: l.game_id,
      team_abbr: l.team_abbr, opp_abbr: l.opp_abbr, market: l.market, line: l.line, over_odds: l.over_odds,
      est_odds: e.est_odds, is_alt: !!l.is_alt, our_chance: e.our_chance, edge_tier: l.edge_tier, mismatch: l.mismatch };
  }
  function boardSingle(l) {
    return (board.today || []).filter(function (x) {
      var g = x.legs[0];
      return x.kind === "single" && g && g.player_id === l.player_id && g.market === l.market && g.line === l.line;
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
    if (e.result === "hit") return h("span", { class: "bd-res hit" }, "✓ Hit");
    if (e.result === "miss") return h("span", { class: "bd-res miss" }, "✗ Miss");
    if (e.result === "void") return h("span", { class: "bd-res void" }, "Void");
    var rows = e.legs.filter(function (l) { return l.result !== "void"; }).map(function (l) { return liveLeg(e, l) || {}; });
    var live = rows.filter(function (r) { return r.state && r.state !== "waiting"; });
    if (rows.some(function (r) { return r.state === "dead"; })) return h("span", { class: "bd-res miss" }, "✗ Dead");
    if (rows.length && rows.every(function (r) { return r.state === "cleared"; })) return h("span", { class: "bd-res hit" }, "✓ Cashed");
    if (live.length) {
      var c = rows.filter(function (r) { return r.state === "cleared"; }).length;
      return h("span", { class: "bd-res live" }, h("i", { class: "live-dot" }), e.kind === "parlay" ? c + "/" + rows.length + " cleared" : "Live");
    }
    return h("span", { class: "bd-res wait" }, e.locked ? "Live" : W.beforeTip);
  }

  // One leg's live line: current number vs the line, a progress bar, clock and pace.
  function liveCell(e, l) {
    var r = liveLeg(e, l), g = liveGame(l);
    if (l.result || !r) return legResult(l);
    if (r.state === "out" || r.state === "dnp") return h("span", { class: "muted" }, r.state === "out" ? "Out" : "DNP");
    if (r.status === "pre") return h("span", { class: "muted small" }, g ? g.text : "waiting");
    var v = r.value || 0, pct = Math.min(100, (v / Math.max(l.line, 0.5)) * 100);
    var cls = r.state === "cleared" ? "good" : r.state === "dead" ? "bad" : (r.proj == null ? "" : r.proj > l.line ? "pace" : "behind");
    return h("span", { class: "lv " + cls, title: g && g.score ? g.score : null },
      h("span", { class: "lv-num" }, (r.state === "cleared" ? "✓ " : r.state === "dead" ? "✗ " : "") + fmtNum(v) + " / " + l.line),
      h("span", { class: "lv-bar" }, h("span", { style: { width: pct + "%" } })),
      h("span", { class: "lv-meta muted small" },
        (r.status === "live" && r.on_court ? "● " : "") + (g ? g.text : "") +
        (r.status === "live" && r.minutes != null ? " · " + Math.round(r.minutes) + " min" : "") +
        (r.proj != null && r.state === "alive" ? " · pace " + fmtNum(r.proj) : "")));
  }
  function legResult(l) {
    return l.result === "hit" ? h("span", { class: "rs-hit" }, "✓ " + fmtNum(l.actual))
      : l.result === "miss" ? h("span", { class: "rs-miss" }, "✗ " + fmtNum(l.actual))
      : l.result === "void" ? h("span", { class: "muted" }, "DNP") : h("span", { class: "muted" }, "waiting");
  }

  function boardCard(title, s, what) {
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
        " · ", "$1 each: " + (s.roi >= 0 ? "+" : "") + fmtPct(s.roi, 1) + " " + what));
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
    kx.leg = Object.assign({}, l, { slate_date: e.slate_date });
    kx.data = null; kx.err = null; kx.confirm = false; kx.msg = null; kx.busy = false; kx.move = null;
    kx.form = { action: "buy", count: 1, price: null, tif: "good_till_canceled" };
    $("drawer").hidden = false; $("drawer-backdrop").hidden = false; document.body.style.overflow = "hidden";
    drawerToken++;
    var wrap = clear($("drawer-title-wrap"));
    wrap.appendChild(h("h2", { id: "drawer-title" }, l.player_name));
    wrap.appendChild(h("div", { class: "drawer-sub" }, l.team_abbr + " v " + l.opp_abbr + " · Kalshi"));
    wrap.appendChild(h("div", { class: "drawer-line" }, h("span", { class: "big" }, "Over " + l.line + " " + marketName(l.market)),
      h("span", { class: "muted small" }, "= YES on “" + (Math.round(l.line + .5)) + "+”")));
    renderKalshi();
    loadKalshi();
    kx.timer = setInterval(function () { if (!document.hidden && !kx.busy && !kx.confirm && !(kx.move && kx.move.confirm)) loadKalshi(); }, 5000);
    $("drawer-close").focus();
  }
  function loadKalshi() {
    var l = kx.leg, token = drawerToken;
    var q = { date: l.slate_date, market: l.market, line: l.line, player_name: l.player_name, team: l.team_abbr || "", opp: l.opp_abbr || "" };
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
          h("span", null, (buy ? "Buy " : "Sell ") + fmtNum(Number(o.remaining_count_fp || 0), 0) + " @ " + cents(o.yes_price_dollars)),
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
      h("div", { class: "small" }, "Kalshi keeps cash in separate pots, and an order can only use the pot its market trades in. This " + (NFL ? "NFL" : "NBA") + " market trades in ",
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

  function kalshiTicket(d) {
    var f = kx.form, live = d.env === "prod";
    var price = Math.min(99, Math.max(1, Math.round(Number(f.price) || 50))), count = Math.max(1, Math.floor(Number(f.count) || 1));
    var cost = count * price / 100, win = count * (100 - price) / 100;
    var avail = d.account ? Number(d.account.available) : null, short = f.action === "buy" && avail != null && cost > avail + 1e-9;
    function set(k, v) { f[k] = v; kx.confirm = false; renderKalshi(); }
    var form = h("section", { class: "kx-ticket" },
      h("div", { class: "seg kx-seg" }, [["buy", "Buy YES (over)"], ["sell", "Sell YES"]].map(function (o) {
        return h("button", { type: "button", class: "seg-btn", "aria-selected": String(f.action === o[0]), onclick: function () { set("action", o[0]); } }, o[1]);
      })),
      h("div", { class: "kx-fields" },
        h("label", null, h("span", null, "Contracts"), h("input", { type: "number", min: "1", max: "500", step: "1", value: String(count),
          oninput: function (ev) { f.count = ev.target.value; kx.confirm = false; } , onchange: function () { renderKalshi(); } })),
        h("label", null, h("span", null, "Limit price (¢)"), h("input", { type: "number", min: "1", max: "99", step: "1", value: String(price),
          oninput: function (ev) { f.price = ev.target.value; kx.confirm = false; }, onchange: function () { renderKalshi(); } })),
        h("label", null, h("span", null, "If not filled"), h("select", { onchange: function (ev) { set("tif", ev.target.value); } },
          h("option", { value: "good_till_canceled", selected: f.tif === "good_till_canceled" ? "" : null }, "Rest on the book"),
          h("option", { value: "immediate_or_cancel", selected: f.tif === "immediate_or_cancel" ? "" : null }, "Cancel the rest")))),
      h("p", { class: "small muted" }, f.action === "buy"
        ? "Costs up to $" + cost.toFixed(2) + " · pays $" + count.toFixed(0) + " if he goes over (profit $" + win.toFixed(2) + ", before fees) · " + centsOdds(price / 100)
        : "Sells up to " + count + " YES you hold at " + price + "¢ or better · brings in up to $" + cost.toFixed(2)));
    if (!kx.confirm) {
      if (short) form.appendChild(h("p", { class: "small neg" }, "This costs $" + cost.toFixed(2) + " but only $" + avail.toFixed(2) +
        " is in the pot this market uses. Move cash above first, or lower the size."));
      form.appendChild(h("button", { type: "button", class: "btn btn-primary kx-go", disabled: kx.busy || short,
        onclick: function () { f.count = count; f.price = price; kx.confirm = true; renderKalshi(); } }, "Review order"));
    } else {
      form.appendChild(h("div", { class: "kx-confirm" + (live ? " live" : "") },
        h("b", null, (f.action === "buy" ? "Buy " : "Sell ") + count + " YES at " + price + "¢"),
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
    if ($("drawer").hidden || !kx.leg) return;
    var body = $("drawer-body"), keep = body.scrollTop;
    clear(body);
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
      body: { ticker: m.ticker, action: f.action, count: Number(f.count), price: Number(f.price) / 100, tif: f.tif } }).then(function (r) {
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

  function boardResults() {
    loadBoard(false);
    if (!board.liveTimer) pollLive();
    var d = board.data;
    var wrap = h("div", { class: "board" });
    function setPeriod(p) { board.period = p; board.data = null; loadBoard(false); renderStep(); }
    wrap.appendChild(h("div", { class: "rs-bar" },
      h("div", { class: "seg" }, (NFL ? [["today", "This week"], ["month", "This month"], ["all", "All time"]]
        : [["today", "Today"], ["day", "Yesterday"], ["week", "This week"], ["month", "This month"], ["all", "All time"]]).map(function (o) {
        return h("button", { type: "button", class: "seg-btn", "aria-selected": String(board.period === o[0]), onclick: function () { setPeriod(o[0]); } }, o[1]);
      })),
      h("button", { type: "button", class: "btn btn-primary rs-refresh", disabled: results.refreshing, onclick: refreshScores },
        results.refreshing ? "Pulling scores…" : "Refresh scores")));
    if (results.msg) wrap.appendChild(h("p", { class: "muted small" }, results.msg));
    if (board.live && board.live.error) wrap.appendChild(h("p", { class: "muted small" }, board.live.error));
    if (board.live && board.live.note) wrap.appendChild(h("p", { class: "muted small" }, board.live.note));
    else if (board.liveAt && Object.keys(board.live.legs || {}).length) wrap.appendChild(h("p", { class: "muted small live-note" },
      h("i", { class: "live-dot" + (board.live.any_live ? "" : " off") }), "Live stats from " + (board.live.source || "NBA.com") + ", updated " + fmtTime(board.liveAt.toISOString()) +
      " · refreshes every 30 seconds. Legs settle the moment their game goes final."));
    if (board.error) { wrap.appendChild(h("div", { class: "empty" }, board.error)); return wrap; }
    if (!d || board.loading) { wrap.appendChild(h("div", { class: "empty" }, "Loading positions…")); return wrap; }

    wrap.appendChild(h("h3", { class: "section-title" }, d.period === "day" || d.period === "today" ? fmtGameDate(d.start) : d.label));
    if (!d.entries.length) {
      wrap.appendChild(h("div", { class: "empty" }, h("strong", null, "No positions here yet"),
        "Use + Pos on a signal, or Add to positions on a parlay. " +
        "Each is frozen at the current price and graded after the game."));
      return wrap;
    }
    var L = d.legs;
    if (L.n) wrap.appendChild(h("div", { class: "rs-verdict " + (L.diff > 0 ? "us" : "book") },
      "Every leg you took (" + L.n + " graded): " + L.verdict.replace(/ over \d+ picks/, "")));
    wrap.appendChild(h("div", { class: "rs-cards" },
      boardCard("Singles", d.singles, "at DK's price"),
      boardCard("Parlays", d.parlays, "at the combined price"),
      boardCard("Every leg (singles + parlay legs)", d.legs, "if each leg were bet alone")));

    wrap.appendChild(h("h4", { class: "rs-h" }, "All positions"));
    wrap.appendChild(h("div", { class: "bd-list" }, d.entries.map(function (e) {
      var single = e.kind !== "parlay" && e.legs[0];
      return h("article", { class: "bd-entry " + (e.result || "wait") + (single ? " clickable" : ""), id: "pos-" + e.id,
          title: single ? "Click for the full analysis" : null,
          onclick: single ? function (ev) { if (!ev.target.closest("button, a")) openPosition(e, e.legs[0]); } : null },
        h("div", { class: "bd-head" },
          h("div", { class: "bd-title" }, e.kind !== "parlay" && e.legs[0]
              ? h("button", { type: "button", class: "bd-open", title: "Open the analysis", onclick: function () { openPosition(e, e.legs[0]); } },
                  h("strong", null, e.legs[0].player_name), h("span", { class: "bd-open-ico", "aria-hidden": "true" }, " ›"))
              : h("strong", null, e.name),
            h("span", { class: "muted small" }, " " + fmtGameDate(e.slate_date) + (e.kind === "parlay" ? " · " + e.n_legs + " legs" : ""))),
          entryStatus(e)),
        h("div", { class: "bd-nums small" },
          h("span", null, (e.estimated ? "≈" : "") + (e.american_odds != null ? fmtOdds(e.american_odds) : "—")),
          h("span", null, "Model " + fmtPct(e.our_chance)), h("span", { class: "muted" }, "Market " + fmtPct(e.book_fair)),
          e.result === "hit" ? h("span", { class: "pos" }, "+" + (dec(e.american_odds) - 1).toFixed(2) + "u")
            : e.result === "miss" ? h("span", { class: "neg" }, "−1.00u") : null,
          h("span", { class: "spacer" }),
          !e.locked && e.result == null ? h("button", { type: "button", class: "link-btn danger", disabled: !!board.busy["rm" + e.id],
            onclick: function () { removeFromBoard(e.id); } }, "Remove") : null),
        h("div", { class: "bd-legs" }, e.legs.map(function (l, i) {
          return h("div", { class: "bd-leg clickable" + (l.result === "void" ? " void" : ""),
              onclick: function (ev) { if (!ev.target.closest("button, a")) { ev.stopPropagation(); openPosition(e, l); } } },
            h("button", { type: "button", class: "bd-leg-name bd-open", title: "Open the analysis", onclick: function () { openPosition(e, l); } },
              e.kind === "parlay" ? h("strong", null, l.player_name + " ") : null,
              "O " + l.line + " " + marketShort(l.market), h("span", { class: "muted small" }, " " + l.team_abbr + " v " + l.opp_abbr +
                " · " + (l.estimated ? "est. " : "") + fmtOdds(l.over_odds) + " · model " + fmtPct(l.our_chance)),
              h("span", { class: "bd-open-ico", "aria-hidden": "true" }, " See analysis ›")),
            l.market && l.result == null ? h("button", { type: "button", class: "kx-btn", title: "Kalshi order book and order ticket",
              onclick: function (ev) { ev.stopPropagation(); openKalshi(e, l); } }, "Kalshi") : null,
            liveCell(e, l),
            holdFor(e, l, i) ? holdingStrip(holdFor(e, l, i)) : null);
        })));
    })));
    wrap.appendChild(h("details", { class: "rs-how" }, h("summary", null, "How positions are scored"),
      h("p", null, "Each pick or parlay is frozen when you add it: the line, DraftKings' price, our chance and the book's chance with DK's cut taken out. " +
        "You can remove it until its game tips; after that it stays on the record."),
      h("p", null, "A parlay hits only if every leg goes over. If a player doesn't play, that leg is void and dropped, like DK does, and the parlay is graded on the legs left. " +
        "Parlay chances multiply the legs as if they were independent, so they're rough."),
      h("p", null, "u = units: +1.50u means you'd be up $1.50 betting $1 on each. Brier works as on the Track record page: lower is closer; a coin flip scores 0.250. " +
        "'Every leg' scores each leg on its own, so you can tell whether a parlay lost on the signals or just on the long odds.")));
    return wrap;
  }

  // ------------------------------------------------------------------ filters (games, bet types, mismatches, lines, edge)
  var MM_SHORT = { pnr: "PnR handler", roll: "Roll man", rim: "Rim attacker", three: "Volume shooter", reb: "Rebounder",
    defout: "Key defender out", usage: "Usage bump", pace: "Pace-up", playmaker: "Playmaker", iso: "Isolation",
    transition: "Transition", post: "Post-up",
    pass_d: "Soft pass D", run_d: "Soft run D", mate_out: "Teammate out", big_fav: "Big favorite", script_high: "High team total" };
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
        { title: g.has_props ? g.n_props + " " + BK() + " props" + (g.n_alt ? ", " + g.n_alt + " alt lines" : "") : (NFL ? "No lines yet" : "No DraftKings props yet") });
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
        h("h3", null, p.n_legs + " legs · " + fmtOdds(p.american_odds)),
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
    if (!NFL) return null;
    var e = (leg && leg.edge) || {}, lu = e.lineup, mates = roomMates(lu), mk = marketShort(leg.market), out = [];
    if (mates.length) out.push(h("span", { class: "badge " + (lu.mode === "unclear" ? "bad" : "warn"),
      title: mates.map(function (m) { return mateHead(m) + ": " + mateNums(m, mk); }).join("; ") + (roomTail(lu) ? "; " + roomTail(lu) : "") },
      mates.slice(0, 2).map(mateHead).join(", ") + (mates.length > 2 ? " +" + (mates.length - 2) : "")));
    liveCautions(e, mates).forEach(function (c) {
      out.push(h("span", { class: "badge bad", title: c.detail + ". " + c.why + " (Measured on 2023-2025; lowers our chance.)" }, c.label));
    });
    return out.length ? out : null;
  }
  function roomLine(leg) {                 // cards: one alert line, only when something big changed or a caution applies
    if (!NFL) return null;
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
        return h("span", { class: "badge bad", title: c.detail + ". " + c.why + " (Measured on 2023-2025; lowers our chance.)" }, c.label);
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
      worse = e.matchup_diff <= 0;
      why = ["Averages ", h("b", null, fmtNum(e.avg_similar, 1)), " " + String(e.similar_label || "in similar games").replace(/^games\s+/, "") +
        " vs ", h("b", null, fmtNum(e.avg_other, 1)), " otherwise" + (pct != null ? " (" + (pct > 0 ? "+" : "") + pct + "%)" : "")];
    } else if (primary && primary.reason) {
      why = primary.reason;
    }
    var facts = [];
    if (e && e.priced === false) facts.push("No " + BK() + " price" + (e.est_odds != null ? ", est. " + fmtOdds(e.est_odds) : ""));

    var strip = formStrip(leg);
    if (!strip && e && e.n20) facts.push("Over in " + e.hits20 + " of last " + e.n20);
    if (e && e.sim_line_n) facts.push("This line in similar games: " + e.sim_line_hits + "/" + e.sim_line_n +
      (e.oth_line_n ? " (" + Math.round(e.sim_line_rate * 100) + "% vs " + Math.round(e.oth_line_rate * 100) + "% otherwise)" : ""));
    var others = js.filter(function (j) { return j !== primary; });
    return h("div", {
      class: "leg", role: "button", tabindex: "0",
      "aria-label": name + ", over " + leg.line + " " + marketName(leg.market) + ", " + fmtOdds(leg.over_odds) + (leg.is_alt ? ", alt line" : "") +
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
          h("div", { class: "leg-line" }, h("strong", null, "Over " + leg.line + " " + marketShort(leg.market)),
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
      var over = v > line;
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
      var over = v > line, inL5 = i >= n - n5;
      if (over) { overs++; if (inL5) overs5++; }
      var x = i * (bw + gap) + (inL5 ? split : 0);
      var sim = !!simSet[ids[i]], away = !!outSet[String(ids[i])];
      if (roomed && !away) { nRoom++; if (over) roomOver++;
        svg.appendChild(s("rect", { x: x - 1, y: TZ, width: bw + 2, height: H0, rx: 1, style: { fill: "var(--sig-bg)" } })); }
      if (sim) { nSim++; if (over) simOver++;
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
    if (compact) return h("span", { class: "form-mini", title: "Last " + n + " games, oldest to newest. Green = cleared " + line + ", red = fell short." + hl + markHelp }, svg);
    var strip = h("div", { class: "form-strip", title: "Last " + n + " games, oldest to newest. Green = cleared " + line + ", red = fell short." + hl + " Dashed line = tonight's line." + markHelp },
      svg,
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
    { key: "parlays", name: "Parlays" }
  ];
  var GOALS = [
    { key: "recommended", name: "Best", help: "Solid-or-better edges at everyday prices (−400 to +150) that keep clearing tonight's line." },
    { key: "safest", name: "Safest", help: "Only picks that beat their price, stacked likeliest-first. Shorter odds, smaller payouts." },
    { key: "best_value", name: "Best value", help: "The biggest edges over the price, best first. Often longer odds." },
    { key: "targets", name: "Hit my targets", help: "Set the odds, legs and hit rates you want; we find the parlays that come closest." }
  ];
  var SINGLES_SORTS = [
    { key: "edge", name: "Largest edge", val: function (p) { return (p.edge || {}).edge_pts || 0; } },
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
    body.appendChild(state.browseTab === "parlays" ? parlaysTab(r) : singlesTab(r));
    return wrap;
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

  function singlesTab(r) {
    var box = h("div");
    var d = singlesData(r);
    var base = state.provenOnly ? d.provenList : d.all;
    if (!d.all.length) {
      box.appendChild(h("div", { class: "empty" }, h("strong", null, "No signals passed the screen"), r.message || "Open the screen to add games or signal types, or lower the minimum edge."));
      return box;
    }
    var sort = SINGLES_SORTS.filter(function (o) { return o.key === state.singlesSort; })[0] || SINGLES_SORTS[0];
    box.appendChild(h("div", { class: "list-tools" },
      marketFilter(base),
      h("div", { class: "list-tools-right" },
        chip("Validated only", state.provenOnly, function () { state.provenOnly = !state.provenOnly; render(); }, { title: PROVEN_HELP }),
        chip("Similar 85%+", state.simLineOnly, function () { state.simLineOnly = !state.simLineOnly; render(); },
          { title: "Only picks that cleared tonight's exact line in 85% or more of his similar games this season" }),
        chip("Last 20 65%+", state.l20Only, function () { state.l20Only = !state.l20Only; render(); },
          { title: NFL ? "Only picks he's gone over in 65%+ of his games this season" : "Only picks he's gone over in 13 or more of his last 20 games (65%+)" }),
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
    var list = base.filter(function (l) { return (state.browseMarket === "all" || l.market === state.browseMarket) && (!state.simLineOnly || simLineOk(l)) && (!state.l20Only || l20Ok(l)); });
    list = list.slice().sort(function (a, b) { return sort.val(b) - sort.val(a); });   // base line: rows don't jump while you step
    if (state.singlesView === "table") {
      box.appendChild(h("div", { class: "sig-table", role: "table", "aria-label": "Signals" },
        sigHeader(sort.key),
        list.map(function (l, i) { return sigRow(l, i, !!d.proven[legKey(l)]); })));
    } else {
      box.appendChild(h("div", { class: "legs cards" }, list.map(function (l, i) { return browseRow(l, i, !!d.proven[legKey(l)]); })));
    }
    box.appendChild(h("p", { class: "muted small list-foot" }, "Tap a signal for the full report. Model = our chance he goes over; market = DraftKings' chance with its margin removed. " +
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
  function simLine(e) {
    if (!e || !e.sim_line_n) return null;
    var good = e.sim_line_rate >= SIM_LINE_MIN;
    return h("div", { class: "sub num sim-line" + (good ? " good" : ""),
      title: "Cleared tonight's line in " + e.sim_line_hits + " of " + e.sim_line_n + " similar games" +
        (e.oth_line_n ? ", vs " + e.oth_line_hits + " of " + e.oth_line_n + " in his other games" : "") },
      "Line " + e.sim_line_hits + "/" + e.sim_line_n + " (" + Math.round(e.sim_line_rate * 100) + "%)" +
      (e.oth_line_n ? " vs " + Math.round(e.oth_line_rate * 100) + "%" : ""));
  }
  function simLineOk(l) { var e = effLeg(l).edge || {}; return e.sim_line_n > 0 && e.sim_line_rate >= SIM_LINE_MIN; }
  var L20_MIN = 0.65;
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
      worse = e.matchup_diff <= 0;
      ev = fmtNum(e.avg_similar, 1) + " vs " + fmtNum(e.avg_other, 1) + (pct != null ? " (" + (pct > 0 ? "+" : "") + pct + "%)" : "");
    }
    var fc = formCounts(leg);
    var edge = e.edge_pts;
    var open = function () { openDrawer(leg); };
    var row = h("div", {
      class: "sr" + (state.lineLoading[k] ? " loading" : ""), role: "row", tabindex: "0",
      "aria-label": name + ", over " + leg.line + " " + marketName(leg.market) + ". " + edgeWords(e) + ". Open report",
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
        simLine(e)),
      h("div", { class: "c c-form" }, formStrip(leg, true),
        h("div", { class: "sub num" }, fc ? fc.o5 + "/" + fc.n5 + " · " + fc.o + "/" + fc.n + (fc.ns ? " · " : "") : "", fc && fc.ns ? h("span", { class: "simc" }, fc.os + "/" + fc.ns) : null)),
      h("div", { class: "c c-num" }, pct1(e.our_chance)),
      h("div", { class: "c c-num muted" }, e.book_chance != null ? pct1(e.book_chance) : (e.est_book_chance != null ? "~" + pct1(e.est_book_chance) : "—")),
      h("div", { class: "c c-num c-edge " + (edge > 0 ? "up" : edge < 0 ? "dn" : "") }, pts1(edge), h("span", { class: "meter m" + ({ Strong: 3, Solid: 2, Lean: 1 }[t] || 0), title: tierName(t) })),
      h("div", { class: "c c-act", onclick: stopEv }, boardButton(leg), addButton(leg)));
    makeDraggable(row, leg);
    return row;
  }

  function parlaysTab(r) {
    var box = h("div");
    var goal = GOALS.filter(function (g) { return g.key === state.mode; })[0] || GOALS[0];
    box.appendChild(h("div", { class: "chips", role: "group", "aria-label": "Parlay style" },
      GOALS.map(function (g) { return chip(g.name, state.mode === g.key, function () { state.mode = g.key; render(); }); })));
    box.appendChild(h("p", { class: "muted small goal-help" }, goal.help));
    var grid = h("div", { class: "stepper-grid" },
      stepper("Legs", [String(state.legs), h("small", null, " legs")],
        function () { state.legs = Math.max(2, state.legs - 1); render(); },
        function () { state.legs = Math.min(6, state.legs + 1); render(); },
        state.legs > 2, state.legs < 6, "legs"));
    if (state.mode === "targets") {
      grid.appendChild(stepper("Target odds", fmtOdds(state.targetOdds),
        function () { state.targetOdds = Math.max(100, state.targetOdds - 50); render(); },
        function () { state.targetOdds = Math.min(10000, state.targetOdds + 50); render(); },
        state.targetOdds > 100, state.targetOdds < 10000, "target odds"));
      grid.appendChild(stepper("Hit rate · last 10", [String(state.l10), h("small", null, " / 10")],
        function () { state.l10 = Math.max(0, state.l10 - 1); render(); },
        function () { state.l10 = Math.min(10, state.l10 + 1); render(); },
        state.l10 > 0, state.l10 < 10, "last 10 hit target"));
    }
    grid.appendChild(h("div", { class: "stepper" }, h("div", { class: "stepper-label" }, "Games"),
      h("div", { class: "chips chips-sm" },
        chip("Any", !state.sameGame, function () { state.sameGame = false; render(); }),
        chip("Same game", state.sameGame, function () { state.sameGame = true; render(); }))));
    box.appendChild(grid);
    if (state.mode === "targets") box.appendChild(h("div", { class: "chips chips-sm" }, ODDS_PICKS.map(function (o) {
      return chip(fmtOdds(o), state.targetOdds === o, function () { state.targetOdds = o; render(); });
    })));
    var ps = r.parlays || [];
    if (!ps.length) {
      box.appendChild(h("div", { class: "empty" }, h("strong", null, r.message || "No parlays found."), "Try another style, fewer legs, or more games."));
      return box;
    }
    ps.forEach(function (p, i) { box.appendChild(parlayCard(p, i)); });
    return box;
  }

  // ------------------------------------------------------------------ singles rows with a line stepper
  function legKey(l) { return l.player_id + "|" + l.market; }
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

  function slipStoreKey() { return "laybuilder.slips." + (NFL ? "nfl." : "") + (state.date || state.slateDate || "today"); }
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
  function addToSlip(leg, slipId) {
    var sl = slipById(slipId) || createSlip();
    putLeg(sl, leg);
    state.activeSlip = sl.id;
    saveSlips();
    flashSlip();
    render();
  }
  function addLegsToSlip(legs, slipId) {
    var sl = slipById(slipId) || createSlip();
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

    var key = [leg.player_id, leg.market, leg.line, leg.over_odds, mismatch, leg.slate_date || ""].join("|");
    var token = ++drawerToken;
    var q = { player_id: leg.player_id, market: leg.market, line: leg.line, mismatch: mismatch };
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
      h("span", { class: "big" }, "Over " + leg.line + " " + marketName(leg.market)),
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
    if (!NFL) return null;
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
      items.push(h("li", null, h("b", null, c.label + ": "), c.detail + ". " + c.why + " Lowers our chance (measured on 2023-2025)."));
    });
    if (!items.length) return null;
    return h("section", { class: "d-section" }, secHead("", "What changed this week", null), h("ul", { class: "plain-list" }, items));
  }

  function renderDrawerBody(leg, d) {
    var body = clear($("drawer-body"));
    body.appendChild(heroSection(leg, d));
    var lc = lineupSection(d);
    if (lc) body.appendChild(lc);
    body.appendChild(whySection(d));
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
    var overs = games.filter(function (g) { return g.value != null && g.value > line; }).length;
    var sims = games.filter(function (g) { return g.similar; });
    var simOver = sims.filter(function (g) { return g.value != null && g.value > line; }).length;
    sec.appendChild(secHead("", "Last " + (games.length || 20) + " games",
      games.length ? "Cleared " + line + " in " + overs + " of " + games.length : null));
    if (!games.length) {
      sec.appendChild(h("div", { class: "empty" }, "No games yet this season."));
      return sec;
    }
    sec.appendChild(h("div", { class: "chart-box" }, barChart(games, line, d.market || leg.market),
      h("div", { class: "chart-legend" },
        h("span", null, h("i", { class: "swatch", style: { background: "var(--up)" } }), "Cleared"),
        h("span", null, h("i", { class: "swatch", style: { background: "var(--dn)" } }), "Fell short"),
        h("span", null, h("i", { class: "swatch sim" }), "Game like tonight"),
        h("span", null, h("i", { class: "swatch", style: { background: "var(--ink)", height: "2px", verticalAlign: "3px" } }), "Tonight's line (" + line + ")"),
        h("span", null, h("i", { class: "swatch", style: { background: "var(--accent)", height: "2px", width: "8px", verticalAlign: "3px" } }), "His usual going in")),
      markLegend(games.map(function (g) { return g.flags; }), "mk-legend chart-legend")));
    sec.appendChild(h("p", { class: "caption" },
      "Each bar is his " + stat + " in one game, oldest on the left. Highlighted bars are " + String((d.edge && d.edge.similar_label) || "similar games").replace(/^games/, "games") +
      (sims.length ? ": he went over " + line + " in " + simOver + " of those " + sims.length + "." : " (none in this stretch).") +
      " The small bronze tick is what he'd been averaging going into that game. @ = road game."));
    var rows = games.slice().reverse().map(function (g) {
      var over = g.value != null && g.value > line;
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
          h("th", { class: "r" }, marketShort(d.market || leg.market)), h("th", { class: "r" }, "His usual"), h("th", { class: "r" }, "Over?"),
          NFL ? h("th", null, "Notes") : null)),
        h("tbody", null, rows)))));
    return sec;
  }

  function barChart(games, line, market) {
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
      var over = g.value != null && val > line;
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
        h("th", { class: "r" }, "Minutes"), h("th", { class: "r" }, "Beat tonight's line"))),
      h("tbody", null, splits.map(function (sp) {
        if (!sp.n) return h("tr", null, h("td", null, sp.label), h("td", { class: "r" }, "0"),
          h("td", { class: "r muted", colspan: 3 }, "No games yet"));
        var beat = sp.hit_rate == null ? "—" : fmtPct(sp.hit_rate) + " (" + Math.round(sp.hit_rate * sp.n) + " of " + sp.n + ")";
        return h("tr", { class: (sp.similar || /like tonight/i.test(sp.label)) ? "sim-row" : null },
          h("td", null, sp.label, sp.small_sample ? [" ", h("span", { class: "badge warn" }, "small sample")] : null),
          h("td", { class: "r" }, String(sp.n)),
          h("td", { class: "r" }, fmtNum(sp.avg, 1)),
          h("td", { class: "r" }, fmtNum(sp.avg_min, 1)),
          h("td", { class: "r" }, beat));
      })))));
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

  // ------------------------------------------------------------------ wiring
  function sportSwitch() {
    var wrap = h("div", { class: "sport-switch", role: "group", "aria-label": "Sport" },
      ["nba", "nfl"].map(function (sp) {
        var on = sp === SPORT;
        return h("button", { type: "button", class: "sport-btn" + (on ? " on" : ""), "aria-pressed": String(on),
          title: on ? "Showing the " + sp.toUpperCase() : "Switch to the " + sp.toUpperCase(),
          onclick: function () { if (!on) switchSport(sp); } }, sp.toUpperCase());
      }));
    var wm = document.querySelector(".wordmark");
    if (wm && wm.parentNode) wm.parentNode.insertBefore(wrap, wm.nextSibling);
    document.title = NFL ? "Signals · NFL" : "Signals";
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
    board.liveTimer = setTimeout(pollLive, 1500);
    setTimeout(function () { renderTicker(false); }, 800);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
