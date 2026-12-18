/* NBA Parlay Builder — vanilla JS front end. All API strings go through textContent (see h()). */
(function () {
  "use strict";

  // ------------------------------------------------------------------ constants
  var MARKETS = [
    { key: "pts", name: "Points", short: "Pts" },
    { key: "reb", name: "Rebounds", short: "Reb" },
    { key: "ast", name: "Assists", short: "Ast" },
    { key: "3pm", name: "3PT made", short: "3PM" },
    { key: "pra", name: "Pts+Reb+Ast", short: "PRA" }
  ];
  var MARKET_BY_KEY = {};
  MARKETS.forEach(function (m) { MARKET_BY_KEY[m.key] = m; });
  var SOURCES = [
    { key: "nba", name: "NBA stats" },
    { key: "injuries", name: "Injuries" },
    { key: "lineups", name: "Lineups" },
    { key: "odds", name: "DK lines" }
  ];
  var STEPS = ["Slate", "Mismatch", "Browse"];
  var ODDS_PICKS = [200, 300, 500, 800, 1000];
  var SVGNS = "http://www.w3.org/2000/svg";
  var TIERS = ["Strong", "Solid", "Lean", "None"];
  var TIER_COLOR = { Strong: "#34D399", Solid: "#2DD4BF", Lean: "#F59E0B", None: "#6B7280" };
  var MIN_EDGE = [
    { key: "any", name: "Any", help: "No edge filter. Legs are picked on hit rate and matchup alone, even if the price already accounts for them." },
    { key: "lean", name: "Has an edge", help: "Only legs where our estimate beats the chance the price implies, by any amount." },
    { key: "solid", name: "Solid or better", help: "Only legs that beat the price by a fair margin, backed by enough past games." },
    { key: "strong", name: "Strong only", help: "Only legs that beat the price by a wide margin. Fewer legs, so parlays may land further from your targets." }
  ];
  // Plain-English definitions. Used by the drawer glossary and the "?" buttons next to jargon.
  var GLOSSARY = {
    line: ["Line", "The number the sportsbook picks. An “over 6.5 rebounds” bet wins if he gets 7 or more."],
    usual: ["His usual", "His average for this stat over his last 10 games. It's our stand-in for where a line would normally sit."],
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
    markets: { pts: true, reb: true, ast: true, "3pm": true, pra: true },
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
    mismatch: "pnr",          // mismatch shown in the detail box (last one clicked)
    picked: {},               // mismatches the build will use (one or more); all by default
    browseTab: "mismatch",    // mismatch (best mismatches) | singles | parlays
    browseMarket: "all",      // bet-type filter on the singles lists
    singlesSort: "edge",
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
      el.appendChild(typeof k === "object" ? k : document.createTextNode(String(k)));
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
      else if (k === "text") el.textContent = v;
      else if (k.slice(0, 2) === "on" && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k === "style" && typeof v === "object") Object.keys(v).forEach(function (p) { el.style[p] = v[p]; });
      else el.setAttribute(k, v === true ? "" : String(v));
    });
  }

  function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); return el; }

  function api(path, opts) {
    opts = opts || {};
    var init = { method: opts.method || "GET", headers: {} };
    if (opts.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.body);
    }
    if (location.protocol === "file:") {
      return Promise.reject(new Error("This page was opened as a file. Start the app with `python run.py` and use http://localhost:8000 instead."));
    }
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
  function tierName(t) { return t === "None" ? "No edge" : t === "Lean" ? "Lean" : t + " edge"; }
  function tierBadge(t, big) {
    return h("span", { class: "tier tier-" + t.toLowerCase() + (big ? " tier-big" : ""), title: tierName(t) }, tierName(t));
  }
  function signedPts(frac) {
    if (frac == null || isNaN(frac)) return "—";
    var n = Math.round(Number(frac) * 100);
    return (n > 0 ? "+" : n < 0 ? "−" : "") + Math.abs(n);
  }
  function edgeWords(e) {
    if (e && e.priced === false) return "No DK price at this line · we say " + fmtPct(e.our_chance) +
      (e.est_odds != null ? ", DK would likely be about " + fmtOdds(e.est_odds) : "");
    if (!e || e.edge_pts == null) return "Edge not available";
    return "Edge " + signedPts(e.edge_pts) + " pts · we say " + fmtPct(e.our_chance) + ", price says " + fmtPct(e.book_chance);
  }
  function backtestWords(e) {
    if (!e) return null;
    var what = String(e.similar_label || "similar games").replace(/^games\s+/, "");
    if (!e.n_similar) return "No games " + what + " yet this season";
    return "Beat a line this far from his average in " + e.beats + " of " + e.n_similar + " of those games";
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
    if (!selectedMarkets().length) return "Pick at least one bet type.";
    if (state.mismatches.length && !pickedMismatches().length) return "Pick at least one mismatch.";
    var ov = marketOverlap();
    if (ov && !ov.length) return pickedMismatches().length > 1 ? "None of these mismatches cover your bet types." : "This mismatch doesn't cover any of your bet types.";
    return null;
  }

  // ------------------------------------------------------------------ header: freshness + refresh
  function renderFreshness() {
    var box = clear($("freshness"));
    var f = state.freshness;
    if (!f) { box.textContent = "Data status unavailable"; return; }
    SOURCES.forEach(function (src) {
      var r = f[src.key] || { status: "never" };
      var t = fmtTime(r.last_ok);
      if (r.status === "failed") {
        var label = src.name + " failed";
        var btn = h("button", {
          type: "button", class: "fresh-item failed", title: (r.message || "failed") + (t ? " (last good pull " + t + ")" : ""),
          onclick: function () { showNotice([h("strong", null, label + ": "), r.message || "no details"], true); }
        }, h("b", null, label));
        box.appendChild(btn);
      } else if (!t) {
        box.appendChild(h("span", { class: "fresh-item never", title: r.message || "" }, src.name + " — not pulled"));
      } else {
        box.appendChild(h("span", { class: "fresh-item", title: r.message || "" }, src.name + " ", h("b", null, t)));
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
    showNotice("Pulling fresh stats, injuries, lineups and DK lines for " + dateLabel() + ". This can take a minute…");
    api("/api/refresh" + dateQuery("?"), { method: "POST" }).then(function (res) {
      if (res.freshness) { state.freshness = res.freshness; renderFreshness(); }
      var items = SOURCES.map(function (src) {
        var r = (res.results || {})[src.key];
        if (!r) return null;
        return h("li", null, h("span", { class: r.ok ? "ok" : "fail" }, r.ok ? "✓ " : "✗ "),
          h("b", null, src.name + ": "), r.message || (r.ok ? "ok" : "failed"));
      });
      var anyFail = Object.keys(res.results || {}).some(function (k) { return !res.results[k].ok; });
      showNotice([h("strong", null, anyFail ? "Refresh finished with problems" : "Refresh complete"), h("ul", null, items)], anyFail);
      loadDates();
      return loadSlate(true);
    }).catch(function (err) {
      showNotice([h("strong", null, "Refresh failed: "), err.message], true);
      return loadHealth();
    }).then(function () {
      state.refreshing = false;
      btn.classList.remove("busy");
      btn.disabled = false;
      btn.querySelector(".label").textContent = "Refresh";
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
    }).then(function () { state.slateLoading = false; loadSlips(); render(); });
  }

  function dateQuery(prefix) { return state.date ? prefix + "date=" + encodeURIComponent(state.date) : ""; }
  function dateLabel() {
    var d = state.dates.filter(function (x) { return x.date === (state.date || state.slateDate); })[0];
    return d ? d.label.toLowerCase() + "'s slate" : "this slate";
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
      var note = !d.games ? "not loaded" : (d.props ? d.games + " games" : d.games + " games · no DK lines yet");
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
        "Hit Refresh to pull its games, injury report, lineups and DK lines (lines usually go up the morning of game day)."]);
    } else if (!d.props) {
      showNotice([h("strong", null, "No DK lines cached for " + d.label.toLowerCase() + " yet. "),
        "Hit Refresh to check; it costs nothing while DraftKings hasn't posted them."]);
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
    d.textContent = state.slateDate ? "Slate for " + fmtGameDate(state.slateDate) : "";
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
      }, h("span", { class: "tab-n" }, String(i + 1)), h("span", null, name)));
    });
  }

  function renderNav() {
    var back = $("back-btn"), next = $("next-btn");
    back.disabled = state.step === 0;
    back.style.visibility = state.step === 0 ? "hidden" : "visible";
    if (state.step === STEPS.length - 1) {
      next.hidden = true;
    } else {
      next.hidden = false;
      next.textContent = "Next: " + STEPS[state.step + 1];
    }
  }

  function renderStep() {
    var body = clear($("step-body"));
    var fns = [stepSlate, stepMismatch, stepBrowse];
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

  // ------------------------------------------------------------------ step 1: slate
  function stepSlate() {
    var wrap = h("div");
    var gamesBody;
    if (state.slateLoading && !state.games.length) {
      gamesBody = h("div", { class: "empty" }, "Loading tonight's games…");
    } else if (state.slateError) {
      gamesBody = h("div", { class: "empty error" }, h("strong", null, "Couldn't load the slate"), state.slateError,
        h("div", { style: { marginTop: "12px" } }, h("button", { type: "button", class: "btn", onclick: function () { loadSlate(true); } }, "Try again")));
    } else if (!state.games.length) {
      gamesBody = h("div", { class: "empty" }, h("strong", null, "No games tonight"), "Hit Refresh in the header to re-check the schedule.");
    } else {
      gamesBody = [h("div", { class: "game-grid" }, state.games.map(function (g) {
        var on = !!state.selected[g.game_id];
        var tip = fmtTime(g.tip_utc);
        var status = g.status_text && !/ET$/i.test(String(g.status_text).trim()) ? g.status_text : null;
        return h("button", {
          type: "button", class: "toggle-card", "aria-pressed": String(on),
          "aria-label": g.away + " at " + g.home + (tip ? ", tip " + tip : "") + (g.has_props ? "" : ", no DraftKings props"),
          onclick: function () { state.selected[g.game_id] = !on; render(); }
        },
          h("span", { class: "check", "aria-hidden": "true" }, "✓"),
          h("span", { class: "matchup" }, g.away + " @ " + g.home),
          h("span", { class: "muted small tabular" }, status || (tip ? "Tip " + tip : "Tip time TBD")),
          h("span", null, g.has_props
            ? h("span", { class: "muted small tabular" }, g.n_props + " DK props" + (g.n_alt ? " · " + g.n_alt + " alt lines" : ""))
            : h("span", { class: "badge warn" }, "no DK props")));
      })),
      h("div", { class: "inline-actions" },
        h("button", { type: "button", class: "link-btn", onclick: function () { state.games.forEach(function (g) { state.selected[g.game_id] = true; }); render(); } }, "Select all"),
        h("button", { type: "button", class: "link-btn", onclick: function () { state.selected = {}; render(); } }, "Clear"))];
    }
    wrap.appendChild(section("Tonight's games", "Tap a game to include or exclude it.", gamesBody));
    wrap.appendChild(section("Combine legs from", null, h("div", { class: "chips" },
      chip("Any selected game", !state.sameGame, function () { state.sameGame = false; render(); }),
      chip("Same game only", state.sameGame, function () { state.sameGame = true; render(); }))));
    wrap.appendChild(section("Bet types", "Overs only, from DraftKings player props.", h("div", { class: "chips" },
      MARKETS.map(function (m) {
        return chip(m.name, state.markets[m.key], function () { state.markets[m.key] = !state.markets[m.key]; render(); });
      }))));
    if (!selectedMarkets().length) wrap.appendChild(h("div", { class: "warning" }, "Pick at least one bet type."));
    var anyAlt = state.games.some(function (g) { return g.n_alt > 0; });
    wrap.appendChild(section("Lines",
      "Alt lines are DraftKings' alternate ladders (e.g. Over 24.5 at −194 or Over 34.5 at +331 instead of the main 27.5). " +
      "They let the search trade odds for hit rate. Hit rates are always measured against the line you'd actually bet.",
      h("div", { class: "chips" },
        chip("Main lines only", !state.includeAlt, function () { state.includeAlt = false; render(); }),
        chip("Include alt lines", state.includeAlt, function () { state.includeAlt = true; render(); }))));
    if (state.includeAlt && state.games.length && !anyAlt)
      wrap.appendChild(h("p", { class: "muted small" }, "No alt lines cached for tonight yet. Hit Refresh to pull them."));
    return wrap;
  }

  // ------------------------------------------------------------------ step 2: targets
  function stepper(label, valueNode, dec, inc, canDec, canInc, aria) {
    return h("div", { class: "stepper" },
      h("div", { class: "stepper-label" }, label),
      h("div", { class: "stepper-row" },
        h("button", { type: "button", class: "stepper-btn", "aria-label": "Decrease " + aria, disabled: !canDec, onclick: dec }, "−"),
        h("div", { class: "stepper-value", "aria-live": "polite" }, valueNode),
        h("button", { type: "button", class: "stepper-btn", "aria-label": "Increase " + aria, disabled: !canInc, onclick: inc }, "+")));
  }

  function appendMinEdge(wrap) {
    var opt = minEdgeOpt(state.minEdge);
    wrap.appendChild(section("Minimum edge",
      "The edge is our chance of the pick hitting minus the chance the sportsbook's price implies. This is a hard filter: picks below it are left out.",
      h("div", { class: "chips", role: "group", "aria-label": "Minimum edge" }, MIN_EDGE.map(function (o) {
        return chip(o.name, state.minEdge === o.key, function () { state.minEdge = o.key; render(); });
      })),
      h("p", { class: "edge-help", "aria-live": "polite" }, h("b", null, opt.name + ": "), opt.help)));
  }

  // ------------------------------------------------------------------ step 3: mismatch
  function stepMismatch() {
    var wrap = h("div");
    if (state.mismatchError) {
      wrap.appendChild(h("div", { class: "empty error" }, h("strong", null, "Couldn't load mismatches"), state.mismatchError));
      return wrap;
    }
    if (!state.mismatches.length) { wrap.appendChild(h("div", { class: "empty" }, "Loading mismatches…")); return wrap; }
    var grid = h("div", { class: "mm-grid" }, state.mismatches.map(function (m) {
      var on = !!state.picked[m.key];
      return h("button", {
        type: "button", class: "toggle-card mm-card" + (m.key === state.mismatch ? " focused" : ""), "aria-pressed": String(on),
        onclick: function () {
          // Plain toggle: tap to add, tap again to remove. The detail box follows the last card tapped.
          if (state.picked[m.key]) delete state.picked[m.key];
          else state.picked[m.key] = true;
          state.mismatch = m.key;
          render();
        }
      },
        h("span", { class: "check", "aria-hidden": "true" }, "✓"),
        h("span", { class: "mm-group" }, m.group),
        h("span", { class: "mm-label" }, m.label),
        m.plain ? h("span", { class: "mm-plain" }, m.plain) : null,
        h("span", { class: "mm-markets" }, m.markets.map(marketName).join(" · ")));
    }));
    var n = pickedMismatches().length;
    var tools = h("div", { class: "inline-actions" },
      h("button", { type: "button", class: "link-btn", onclick: function () { state.mismatches.forEach(function (m) { state.picked[m.key] = true; }); render(); } }, "Select all"),
      h("button", { type: "button", class: "link-btn", onclick: function () { state.picked = {}; render(); } }, "Clear"),
      h("span", { class: "muted small" }, n + " selected"));
    wrap.appendChild(section("Pick one or more mismatches",
      "Every leg must be justified by at least one of them: player strength × opponent weakness. Tap a card to add it; tap it again to remove it.",
      h("div", null, grid, tools)));
    appendMinEdge(wrap);
    var mm = currentMismatch();
    if (mm) {
      var ov = marketOverlap();
      wrap.appendChild(h("div", { class: "detail-box" },
        h("h3", null, mm.label),
        mm.plain ? h("p", { class: "detail-plain" }, mm.plain) : null,
        h("div", { class: "detail-grid" },
          h("div", null, h("h4", null, "Player side"), h("p", null, mm.player_side)),
          h("div", null, h("h4", null, "Defense side"), h("p", null, mm.defense_side)),
          h("div", null, h("h4", null, "Where the data comes from"), h("p", null, mm.data_source)),
          h("div", null, h("h4", null, "Props it leans toward"), h("p", null, mm.markets.map(marketName).join(", ")))),
        ov && !ov.length ? h("div", { class: "warning", role: "alert" },
          "This mismatch only uses " + mm.markets.map(marketName).join(", ") +
          ", and none of those are in your bet types. Add one in Slate or pick another mismatch.") :
          (ov && ov.length < mm.markets.length ? h("p", { class: "muted small", style: { margin: "10px 0 0" } },
            "Using " + ov.map(marketName).join(", ") + " from your bet types.") : null)));
    }
    return wrap;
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
    var color = v >= 75 ? "#34D399" : v >= 50 ? "#F59E0B" : "#F87171";
    return s("svg", { class: "ring", width: 58, height: 58, viewBox: "0 0 58 58", role: "img", "aria-label": "Closeness " + v + " of 100" },
      s("circle", { cx: 29, cy: 29, r: r, fill: "none", stroke: "#2A2F3A", "stroke-width": 6 }),
      s("circle", { cx: 29, cy: 29, r: r, fill: "none", stroke: color, "stroke-width": 6, "stroke-linecap": "round",
        "stroke-dasharray": (c * v / 100).toFixed(2) + " " + c.toFixed(2), transform: "rotate(-90 29 29)" }),
      s("text", { x: 29, y: 34, "text-anchor": "middle", fill: "#E8EAED", "font-size": 16 }, String(v)));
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
        h("h3", null, p.n_legs + "-leg parlay"),
        h("div", { class: "parlay-edge" },
          TIERS.filter(function (t) { return (p.edge_tiers || {})[t]; }).map(function (t) {
            return h("span", { class: "tier tier-" + t.toLowerCase(), title: p.edge_tiers[t] + " leg" + (p.edge_tiers[t] === 1 ? "" : "s") + ": " + tierName(t) },
              p.edge_tiers[t] + " " + (t === "None" ? "no edge" : t));
          }),
          p.avg_edge_pts != null ? h("span", { class: "avg-edge", title: "Average of each leg's edge: our chance minus the price's chance" },
            "avg edge " + signedPts(p.avg_edge_pts) + " pts") : null)),
      chanceHeadline(p),
      p.closeness == null ? bestValueTiles(p) : h("div", { class: "tiles" },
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
        h("button", { type: "button", class: "btn btn-primary btn-sm", onclick: function () { addLegsToSlip(p.legs, null); } }, "+ Save as a new parlay"),
        activeSlip() ? h("button", { type: "button", class: "btn btn-sm", onclick: function () { addLegsToSlip(p.legs, state.activeSlip); } },
          "Add all legs to " + activeSlip().name) : null));
  }

  // The headline number on every parlay: our estimated chance that every leg hits.
  function chanceHeadline(p) {
    var our = p.parlay_our_chance, book = p.parlay_book_chance, roi = p.parlay_expected_roi;
    if (our == null) return null;
    var good = book != null && our > book;
    return h("div", { class: "chance-head" + (good ? " good" : "") },
      h("div", { class: "chance-big" }, fmtPct(our)),
      h("div", { class: "chance-words" },
        h("strong", null, "Our estimated chance all " + p.n_legs + " legs hit"),
        h("span", { class: "muted small" },
          (book != null ? "The " + fmtOdds(p.american_odds) + " price implies " + fmtPct(book) : "") +
          (roi != null ? " · expected " + (roi >= 0 ? "+" : "−") + Math.abs(Math.round(roi * 100)) + "¢ per $1" : "") +
          " · legs treated as independent, so a rough number")));
  }

  function dec(a) { a = Number(a); return a > 0 ? 1 + a / 100 : 1 + 100 / Math.abs(a); }

  // Best-value cards: no targets to compare against, so show price vs our estimate for the whole parlay.
  function bestValueTiles(p) {
    function t(label, value, sub, cls) {
      return h("div", { class: "tile" }, h("div", { class: "tile-label" }, label),
        h("div", { class: "tile-value " + (cls || "") }, value), h("div", { class: "tile-target" }, sub));
    }
    var our = p.parlay_our_chance, book = p.parlay_book_chance;
    return h("div", { class: "tiles" },
      t("Odds", fmtOdds(p.american_odds), "approx. payout", ""),
      t("Legs", String(p.n_legs), "players, none reused", ""),
      t("Avg edge", p.avg_edge_pts != null ? signedPts(p.avg_edge_pts) + " pts" : "—", "per leg, vs the price", p.avg_edge_pts > 0 ? "hit" : ""));
  }

  function injuryBadge(status) {
    if (!status) return null;
    var cls = /out/i.test(status) ? "bad" : /questionable|doubtful|probable|gtd/i.test(status) ? "warn" : "";
    return h("span", { class: "badge " + cls, title: "Official injury report" }, status);
  }

  function legRow(leg) {
    var name = leg.player_name || leg.player_name_raw || "Player " + leg.player_id;
    var open = function () { openDrawer(leg); };
    var e = leg.edge || null;
    var t = tierOf(e || leg);
    return h("div", {
      class: "leg", role: "button", tabindex: "0",
      "aria-label": name + ", over " + leg.line + " " + marketName(leg.market) + ", " + fmtOdds(leg.over_odds) + (leg.is_alt ? ", alt line" : "") +
        ". " + tierName(t) + ". " + edgeWords(e) + ". " + (backtestWords(e) || "") + ". Open details",
      onclick: open,
      onkeydown: function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } }
    },
      h("div", { class: "leg-main" },
        h("div", { class: "leg-player" }, name,
          h("span", { class: "leg-team" }, leg.team_abbr + " v " + leg.opp_abbr),
          injuryBadge(leg.injury_status),
          leg.small_sample ? h("span", { class: "badge warn", title: "Fewer games than usual behind this number" }, "small sample") : null,
          leg.stale ? h("span", { class: "badge warn", title: "Hit rates come from before this absence" }, "last played " + leg.days_since_last + "d ago") : null),
        h("div", { class: "leg-line" }, h("strong", null, "Over " + leg.line + " " + marketShort(leg.market)))),
      h("div", { class: "leg-side" },
        e && e.our_chance != null ? h("span", { class: "leg-chance", title: "Our estimated chance he goes over (the price implies " + fmtPct(e.book_chance) + ")" },
          fmtPct(e.our_chance), h("small", null, " to hit")) : null,
        leg.over_odds != null ? h("span", { class: "leg-odds" }, fmtOdds(leg.over_odds)) :
          h("span", { class: "leg-odds none", title: "DraftKings doesn't offer this line" }, "No DK line",
            e && e.est_odds != null ? h("small", null, " est. " + fmtOdds(e.est_odds)) : null),
        leg.is_alt ? h("span", { class: "badge alt", title: "DraftKings alternate line (Over only)" }, "Alt line") : null,
        h("span", { class: "leg-open", "aria-hidden": "true" }, "Details ›")),
      h("div", { class: "leg-edge tier-edge-" + t.toLowerCase(), "aria-hidden": "true" },
        tierBadge(t),
        h("div", { class: "leg-edge-text" },
          h("span", { class: "leg-edge-main" }, edgeWords(e)),
          e && e.n20 ? h("span", { class: "leg-proof" },
            h("b", null, "Over " + leg.line + " in " + e.hits20 + " of his last " + e.n20)) : null,
          e && e.matchup_diff != null ? h("span", { class: "leg-proof avg" + (e.matchup_diff > 0 ? "" : " worse") },
            "Averages " + fmtNum(e.avg_similar, 1) + " " + String(e.similar_label || "in similar games").replace(/^games\s+/, "") +
            " vs " + fmtNum(e.avg_other, 1) + " otherwise (" + (e.matchup_diff > 0 ? "+" : "") + fmtNum(e.matchup_diff, 1) + ")") : null,
          e ? h("span", { class: "leg-edge-bt" }, backtestWords(e),
            e.small_sample ? h("span", { class: "badge warn" }, "small sample") : null) : null)),
      h("div", { class: "leg-stats" },
        h("span", null, "Hit rate: L5 ", h("b", null, hitCount(leg.l5, leg.l5_n))),
        h("span", null, "L10 ", h("b", null, hitCount(leg.l10, leg.l10_n))),
        h("span", null, "L20 ", h("b", null, leg.l20_n ? fmtPct(leg.l20) : "—")),
        h("span", null, "Matchup ", h("b", null, fmtNum(leg.mismatch_score, 2))),
        leg.avg_min_l10 != null ? h("span", null, "Min L10 ", h("b", null, fmtNum(leg.avg_min_l10, 1))) : null),
      legWhy(leg));
  }

  function legWhy(leg) {
    var js = leg.mismatches && leg.mismatches.length ? leg.mismatches : (leg.reason ? [{ key: leg.mismatch, reason: leg.reason }] : []);
    if (!js.length) return null;
    var multiPick = pickedMismatches().length > 1;
    if (js.length === 1 && !multiPick) return h("div", { class: "leg-why" }, h("em", null, "Why it's a mismatch: "), js[0].reason);
    return h("div", { class: "leg-why" }, h("em", null, js.length > 1 ? "Why it's a mismatch (" + js.length + "):" : "Why it's a mismatch:"),
      h("ul", { class: "why-list" }, js.map(function (j) {
        var m = mismatchByKey(j.key);
        return h("li", null, h("span", { class: "badge mm-tag" }, (m && m.label) || j.label || j.key),
          j.edge_tier ? [" ", h("span", { class: "tier tier-sm tier-" + tierOf(j).toLowerCase() }, tierName(tierOf(j)))] : null, " ", j.reason);
      })));
  }

  // ------------------------------------------------------------------ summary panel
  // ------------------------------------------------------------------ step 3: browse
  var BROWSE_TABS = [
    { key: "mismatch", name: "Best mismatches", list: "best_mismatches" },
    { key: "singles", name: "All singles", list: "singles" },
    { key: "parlays", name: "Pre-made parlays", list: "parlays" }
  ];
  var GOALS = [
    { key: "recommended", name: "Today's best picks", help: "Solid-or-better edges at everyday prices (−400 to +150) that keep clearing tonight's line." },
    { key: "safest", name: "Safest", help: "Only picks that beat their price, stacked likeliest-first. Shorter odds, smaller payouts." },
    { key: "best_value", name: "Best value", help: "The biggest edges over the price, best first. Often longer odds." },
    { key: "targets", name: "Hit my targets", help: "Set the odds, legs and hit rates you want; we find the parlays that come closest." }
  ];
  var SINGLES_SORTS = [
    { key: "edge", name: "Biggest edge", val: function (p) { return (p.edge || {}).edge_pts || 0; } },
    { key: "chance", name: "Likeliest to hit", val: function (p) { return (p.edge || {}).our_chance || 0; } },
    { key: "roi", name: "Expected profit", val: function (p) { return p.expected_roi || 0; } },
    { key: "proof", name: "Biggest matchup gap", val: function (p) { return (p.edge || {}).matchup_diff_pct || 0; } }
  ];

  function stopEv(e) { e.stopPropagation(); }

  function requestSummaryText() {
    var ids = selectedGameIds(), mk = selectedMarkets(), mm = pickedMismatches();
    return [
      ids.length === state.games.length ? "All " + ids.length + " games" : ids.length + " of " + state.games.length + " games",
      mm.length === state.mismatches.length ? "all " + mm.length + " mismatches" : mm.length + " mismatch" + (mm.length === 1 ? "" : "es"),
      mk.length === MARKETS.length ? "all bet types" : mk.map(marketShort).join(", "),
      state.includeAlt ? "main + alt lines" : "main lines",
      "min edge: " + minEdgeOpt(state.minEdge).name.toLowerCase()
    ].join(" · ");
  }

  function stepBrowse() {
    var wrap = h("div", { class: "browse" });
    var blocker = buildBlocker();
    var stale = !state.result || state.resultKey !== requestKey();
    if (!blocker && stale && !state.building && state.errorKey !== requestKey()) setTimeout(doBuild, 0);

    wrap.appendChild(h("div", { class: "browse-head" },
      h("div", { class: "muted small browse-req" }, requestSummaryText(), " · ",
        h("button", { type: "button", class: "link-btn", onclick: function () { setStep(0); } }, "Change")),
      h("button", {
        type: "button", class: "btn btn-sm" + (state.building ? " busy" : ""), disabled: !!blocker || state.building, onclick: doBuild
      }, h("span", { class: "spinner", "aria-hidden": "true" }), state.building ? "Loading…" : "Refresh picks")));
    if (blocker) { wrap.appendChild(h("div", { class: "empty" }, h("strong", null, blocker))); return wrap; }

    var r = state.result;
    wrap.appendChild(h("div", { class: "seg", role: "tablist", "aria-label": "What to browse" }, BROWSE_TABS.map(function (t) {
      var n = r && r[t.list] ? r[t.list].length : null;
      return h("button", {
        type: "button", role: "tab", class: "seg-btn", "aria-selected": String(state.browseTab === t.key),
        onclick: function () { state.browseTab = t.key; render(); }
      }, t.name, n != null ? h("span", { class: "seg-n" }, String(n)) : null);
    })));

    if (state.buildError) wrap.appendChild(h("div", { class: "empty error" }, h("strong", null, "Couldn't load picks"), state.buildError));
    if (!r) {
      if (state.building) { wrap.appendChild(h("div", { class: "skeleton" })); wrap.appendChild(h("div", { class: "skeleton" })); }
      return wrap;
    }
    var body = h("div", { class: "browse-body" + (state.building ? " updating" : "") });
    wrap.appendChild(body);
    if (state.browseTab === "parlays") body.appendChild(parlaysTab(r));
    else body.appendChild(singlesTab(r, state.browseTab === "mismatch"));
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

  function singlesTab(r, proofOnly) {
    var box = h("div");
    var all = (proofOnly ? r.best_mismatches : r.singles) || [];
    box.appendChild(h("p", { class: "edge-help" }, proofOnly
      ? [h("b", null, "Best mismatches: "), "the backtest says the matchup really matters. In games like tonight he averages at least 8% of the line more than in his other games (4+ games), he cleared a line this far above his average in 60%+ of them, and the price still leaves a Solid edge. Biggest proven gap first."]
      : [h("b", null, "All singles: "), "every pick that fits your mismatches, one row per player and bet type. Use − / + to move the line; the odds, our chance and hit rates update."]));
    if (!all.length) {
      box.appendChild(h("div", { class: "empty" }, h("strong", null, proofOnly ? "Nothing passed the backtest tonight" : "No singles found"),
        proofOnly ? "Check All singles, or add mismatches or games." : (r.message || "Add mismatches or games, or lower the minimum edge.")));
      return box;
    }
    box.appendChild(marketFilter(all));
    var list = all.filter(function (l) { return state.browseMarket === "all" || l.market === state.browseMarket; });
    if (!proofOnly) {
      var sort = SINGLES_SORTS.filter(function (o) { return o.key === state.singlesSort; })[0] || SINGLES_SORTS[0];
      box.appendChild(h("div", { class: "chips chips-sm", role: "group", "aria-label": "Sort" },
        h("span", { class: "muted small" }, "Sort:"),
        SINGLES_SORTS.map(function (o) { return chip(o.name, o.key === sort.key, function () { state.singlesSort = o.key; render(); }); })));
      list = list.slice().sort(function (a, b) { return sort.val(b) - sort.val(a); });   // base line: rows don't jump while you step
    }
    box.appendChild(h("div", { class: "legs" }, list.map(function (l, i) { return browseRow(l, i, proofOnly); })));
    box.appendChild(h("p", { class: "muted small", style: { margin: "10px 0 0" } },
      "Tap a pick for its last 20 games and a plain-English walk-through. Drag it onto My parlays, or use + Add."));
    return box;
  }

  function parlaysTab(r) {
    var box = h("div");
    var goal = GOALS.filter(function (g) { return g.key === state.mode; })[0] || GOALS[0];
    box.appendChild(h("div", { class: "chips", role: "group", "aria-label": "Parlay style" },
      GOALS.map(function (g) { return chip(g.name, state.mode === g.key, function () { state.mode = g.key; render(); }); })));
    box.appendChild(h("p", { class: "edge-help" }, h("b", null, goal.name + ": "), goal.help));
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
    box.appendChild(grid);
    if (state.mode === "targets") box.appendChild(h("div", { class: "chips chips-sm" }, ODDS_PICKS.map(function (o) {
      return chip(fmtOdds(o), state.targetOdds === o, function () { state.targetOdds = o; render(); });
    })));
    var ps = r.parlays || [];
    if (!ps.length) {
      box.appendChild(h("div", { class: "empty" }, h("strong", null, r.message || "No parlays found."), "Try another style, fewer legs, or more games."));
      return box;
    }
    box.appendChild(h("p", { class: "results-note" }, "Each player is used in only one parlay. Save one to My parlays to edit it, or add single legs from it."));
    ps.forEach(function (p, i) { box.appendChild(parlayCard(p, i)); });
    return box;
  }

  // ------------------------------------------------------------------ singles rows with a line stepper
  function legKey(l) { return l.player_id + "|" + l.market; }
  function effLeg(base) { return state.lineOverrides[legKey(base)] || base; }

  function proofBanner(leg) {
    var e = leg.edge || {};
    if (e.avg_similar == null || e.avg_other == null) return null;
    var pct = e.avg_other > 0 ? Math.round((e.avg_similar / e.avg_other - 1) * 100) : null;
    return h("div", { class: "proof" },
      h("span", { class: "proof-tag" }, "Mismatch proof"),
      h("span", null, "Averages ", h("b", null, fmtNum(e.avg_similar, 1)), " " + String(e.similar_label || "").replace(/^games\s+/, "") +
        " vs ", h("b", null, fmtNum(e.avg_other, 1)), " otherwise" + (pct != null ? " (" + (pct > 0 ? "+" : "") + pct + "%)" : "") +
        ". Cleared a line this far above his average in ", h("b", null, e.beats + " of " + e.n_similar), " of those games."));
  }

  function browseRow(base, i, proof) {
    var leg = effLeg(base);
    var k = legKey(base);
    var row = legRow(leg);
    row.classList.add("browse-row");
    if (state.lineLoading[k]) row.classList.add("loading");
    var player = row.querySelector(".leg-player");
    player.insertBefore(h("span", { class: "rank" }, "#" + (i + 1)), player.firstChild);
    if (proof) {
      [".leg-proof.avg", ".leg-edge-bt"].forEach(function (sel) { var x = row.querySelector(sel); if (x) x.remove(); });
      var pb = proofBanner(leg);
      if (pb) row.insertBefore(pb, row.querySelector(".leg-edge"));
    }
    row.appendChild(h("div", { class: "leg-actions", onclick: stopEv, onkeydown: stopEv },
      lineStepper(leg, function (d) { stepBrowseLine(base, d); }, state.lineLoading[k]),
      leg !== base ? h("button", { type: "button", class: "link-btn", onclick: function () { delete state.lineOverrides[k]; render(); } },
        "Back to " + base.line) : null,
      h("span", { class: "spacer" }),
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

  function slipStoreKey() { return "laybuilder.slips." + (state.date || state.slateDate || "today"); }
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
    var label = same ? "✓ In " + act.name : i >= 0 ? "Use this line in " + act.name : "+ Add to " + (act ? act.name : "a new parlay");
    return h("div", { class: "add-wrap" },
      h("button", {
        type: "button", class: "btn btn-sm " + (same ? "added" : "btn-primary"),
        title: same ? "Click to remove it" : null,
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
        h("span", { class: "leg-chance sm", title: "Our estimated chance he goes over" }, fmtPct(e.our_chance))));
    return row;
  }

  function renderSlip() {
    var box = clear($("slip"));
    var act = activeSlip();
    box.appendChild(h("div", { class: "slip-head" },
      h("h2", null, "My parlays"),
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
      box.appendChild(h("div", { class: "slip-empty" }, h("strong", null, "Build your own parlay"),
        "Tap + Add on any pick, drag a pick here, or save one of the pre-made parlays. You can keep several going at once."));
      renderSlipBar(null);
      return;
    }
    if (!act.legs.length) {
      box.appendChild(h("div", { class: "slip-empty" }, "No legs yet. Tap + Add on a pick or drag one here."));
    } else {
      box.appendChild(h("div", { class: "slip-legs" }, act.legs.map(function (l, i) { return slipLegRow(act, l, i); })));
      var t = slipTotals(act);
      var good = t.our > t.book;
      box.appendChild(h("div", { class: "slip-total" + (good ? " good" : "") },
        h("div", { class: "chance-big" }, fmtPct(t.our)),
        h("div", { class: "chance-words" },
          h("strong", null, "Our chance all " + act.legs.length + " hit"),
          h("span", { class: "muted small" }, (t.est ? "≈" : "") + fmtOdds(t.american) + " payout · price implies " + fmtPct(t.book)),
          h("span", { class: "small " + (t.roi >= 0 ? "pos" : "neg") },
            "Expected " + (t.roi >= 0 ? "+" : "−") + Math.abs(Math.round(t.roi * 100)) + "¢ per $1"))));
      var warns = [];
      if (t.est) warns.push("Some legs use lines DK doesn't offer, so the payout is our estimate.");
      if (t.dupe) warns.push("Same player twice: those legs move together, so the real chance differs from this number.");
      else if (t.oneGame) warns.push("All legs are from one game; DK's same-game price will differ.");
      warns.push("Legs are treated as independent, so the chance is rough.");
      box.appendChild(h("ul", { class: "slip-notes" }, warns.map(function (w) { return h("li", null, w); })));
    }
    box.appendChild(h("div", { class: "slip-foot" },
      act.legs.length ? h("button", { type: "button", class: "link-btn", onclick: function () { act.legs = []; saveSlips(); render(); } }, "Clear legs") : null,
      h("button", { type: "button", class: "link-btn danger", onclick: function () { deleteSlip(act.id); } }, "Delete " + act.name)));
    renderSlipBar(act);
  }

  function renderSlipBar(act) {
    var bar = $("slip-bar");
    if (!bar) return;
    if (!act || !act.legs.length) { bar.hidden = true; return; }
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
    body.appendChild(h("div", { class: "drawer-loading" }, h("span", { class: "spinner" }), "Loading the edge, game log and matchup…"));
    $("drawer-close").focus();

    var key = [leg.player_id, leg.market, leg.line, leg.over_odds, mismatch].join("|");
    var token = ++drawerToken;
    var q = { player_id: leg.player_id, market: leg.market, line: leg.line, mismatch: mismatch };
    if (leg.over_odds != null) q.odds = leg.over_odds;
    else if (leg.edge && leg.edge.est_odds != null) q.odds = leg.edge.est_odds;
    if (state.date || state.slateDate) q.date = state.date || state.slateDate;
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
        h("span", { class: "muted small" }, "Justified by " + js.length + " mismatches:"),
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

  function renderDrawerBody(leg, d) {
    var body = clear($("drawer-body"));
    body.appendChild(heroSection(leg, d));
    body.appendChild(stepsSection(d));
    body.appendChild(whySection(d));
    body.appendChild(gameLogSection(leg, d));
    body.appendChild(splitsSection(d));
    body.appendChild(glossarySection());
    if (d.disclaimer) body.appendChild(h("div", { class: "disclaimer" }, d.disclaimer));
  }

  // --- 1. hero: tier, verdict, price vs our estimate
  function heroSection(leg, d) {
    var e = d.edge || leg.edge;
    var sec = h("section", { class: "d-section hero", "aria-label": "Edge verdict" });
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
      e.small_sample ? h("span", { class: "badge warn", title: "Only a few past games to go on" }, "small sample") : null));
    sec.appendChild(h("p", { class: "hero-verdict" }, e.verdict || tierName(t)));
    sec.appendChild(h("div", { class: "chance-bars" },
      chanceBar("The price says", "(" + fmtOdds(odds) + ")", e.book_chance, "#9AA3B2"),
      chanceBar("We say", "", e.our_chance, TIER_COLOR[t])));
    sec.appendChild(h("p", { class: "hero-edge" },
      h("span", { class: "hero-edge-num", style: { color: TIER_COLOR[t] } }, signedPts(e.edge_pts) + " pts"),
      h("span", null, e.edge_pts > 0 ? "edge: our chance minus the price's" : "no edge over the price")));
    return sec;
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
    var sec = h("section", { class: "d-section" }, h("h3", null, e.edge_pts > 0 ? "Why it's a good bet" : "Why we'd pass"));
    if (!sum.length) {
      sec.appendChild(h("p", { class: "muted" }, "Not enough games to judge this one."));
      return sec;
    }
    sec.appendChild(h("ul", { class: "why-bet" }, sum.map(function (line) { return h("li", null, line); })));
    if (e.how) sec.appendChild(h("p", { class: "muted small" }, e.how));
    return sec;
  }

  // --- 3. why this matchup
  function whySection(d) {
    var sc = d.score, ex = d.explain || {};
    var sec = h("section", { class: "d-section" }, h("h3", null, "Why this matchup",
      d.mismatch_label ? h("span", { class: "muted" }, d.mismatch_label) : null));
    if (d.mismatch_plain) sec.appendChild(h("p", { class: "plain-big" }, d.mismatch_plain));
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
      h("div", { class: "formula-top" }, h("span", null, "Matchup score"),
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
        ? "Better for him than about " + Math.round(pct * 30) + " of 30 teams"
        : "Better than " + fmtPct(pct) + " of players") : null,
      (metrics && metrics.length) ? metrics.map(function (m) { return metricRow(m, isTeam); }) : h("div", { class: "muted small" }, "No metrics."),
      explain ? h("p", { class: "explain" }, h("b", null, "How we measure it: "), explain) : null);
  }

  function metricRow(m, isTeam) {
    var meta = [];
    if (m.pct != null) {
      if (isTeam) meta.push(h("span", null, "Better for him than about " + Math.round(m.pct * (m.of && m.of <= 30 ? m.of : 30)) + " of " + (m.of && m.of <= 30 ? m.of : 30) + " teams"));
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
    sec.appendChild(h("h3", null, "His last " + (games.length || 20) + " games",
      games.length ? h("span", { class: "muted tabular" }, "Over " + line + " in " + overs + " of " + games.length) : null));
    if (!games.length) {
      sec.appendChild(h("div", { class: "empty" }, "No games yet this season."));
      return sec;
    }
    sec.appendChild(h("div", { class: "chart-box" }, barChart(games, line, d.market || leg.market),
      h("div", { class: "chart-legend" },
        h("span", null, h("i", { class: "swatch", style: { background: "#34D399" } }), "Went over"),
        h("span", null, h("i", { class: "swatch", style: { background: "#6B3A3F" } }), "Stayed under"),
        h("span", null, h("i", { class: "swatch sim" }), "Similar game"),
        h("span", null, h("i", { class: "swatch", style: { background: "#F59E0B", height: "2px", verticalAlign: "3px" } }), "Tonight's line (" + line + ")"),
        h("span", null, h("i", { class: "swatch", style: { background: "#E8EAED", height: "2px", width: "8px", verticalAlign: "3px" } }), "His usual going in"))));
    sec.appendChild(h("p", { class: "caption" },
      "Each bar is his " + stat + " in one game, oldest on the left. Highlighted bars are " + String((d.edge && d.edge.similar_label) || "similar games").replace(/^games/, "games") +
      (sims.length ? ": he went over " + line + " in " + simOver + " of those " + sims.length + "." : " (none in this stretch).") +
      " The small white tick is what he'd been averaging going into that game. @ = road game."));
    var rows = games.slice().reverse().map(function (g) {
      var over = g.value != null && g.value > line;
      return h("tr", { class: g.similar ? "sim-row" : null },
        h("td", null, fmtGameDate(g.game_date)),
        h("td", null, (g.home ? "v " : "@ ") + g.opp, g.similar ? h("span", { class: "sim-dot", title: "Similar game", "aria-label": "similar game" }, "●") : null),
        h("td", { class: "r" }, fmtNum(g.min, 0)),
        h("td", { class: "r" }, fmtNum(g.value)),
        h("td", { class: "r muted" }, fmtNum(g.usual, 1)),
        h("td", { class: "r" }, h("span", { class: over ? "yes" : "no", "aria-label": over ? "over" : "under" }, over ? "✓" : "✗")));
    });
    sec.appendChild(h("div", { class: "table-wrap" },
      h("div", { class: "muted small", style: { marginBottom: "4px" } }, "Most recent first. ● = similar game (see above)."),
      h("table", { class: "data" },
        h("thead", null, h("tr", null, h("th", null, "Date"), h("th", null, "Opponent"), h("th", { class: "r" }, "Min"),
          h("th", { class: "r" }, marketShort(d.market || leg.market)), h("th", { class: "r" }, "His usual"), h("th", { class: "r" }, "Over?"))),
        h("tbody", null, rows))));
    return sec;
  }

  function barChart(games, line, market) {
    var W = 600, H = 240, padL = 30, padR = 8, padT = 18, padB = 44;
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
      svg.appendChild(s("line", { x1: padL, x2: W - padR, y1: yy, y2: yy, stroke: "#2A2F3A", "stroke-width": 1 }));
      svg.appendChild(s("text", { x: padL - 6, y: yy + 4, "text-anchor": "end", fill: "#9AA3B2", "font-size": 11, "font-family": "Inter, sans-serif" }, fmtNum(v, top < 8 ? 1 : 0)));
    }
    games.forEach(function (g, i) {
      var val = Number(g.value) || 0;
      var over = g.value != null && val > line;
      var cx = padL + slot * i + slot / 2;
      var y0 = y(val), hgt = Math.max(1.5, padT + ih - y0);
      var opp = (g.home ? "" : "@") + g.opp;
      var dim = anySim && !g.similar;
      var grp = s("g", { opacity: dim ? 0.5 : 1 },
        s("title", null, fmtGameDate(g.game_date) + " · " + (g.home ? "vs " : "@ ") + g.opp + " · " + fmtNum(g.min, 0) + " min · " +
          fmtNum(g.value) + " " + marketShort(market) + (over ? " (over)" : " (under)") +
          (g.usual != null ? " · usual " + fmtNum(g.usual, 1) : "") + (g.similar ? " · similar game" : "")));
      if (g.similar) {
        grp.appendChild(s("rect", { x: (cx - slot / 2 + 1).toFixed(1), y: padT, width: (slot - 2).toFixed(1), height: ih, rx: 3,
          fill: "rgba(147,197,253,0.08)" }));
      }
      grp.appendChild(s("rect", { x: (cx - bw / 2).toFixed(1), y: (padT + ih - hgt).toFixed(1), width: bw.toFixed(1), height: hgt.toFixed(1), rx: 2,
        fill: over ? "#34D399" : "#6B3A3F", stroke: g.similar ? "#93C5FD" : "none", "stroke-width": g.similar ? 2 : 0 }));
      if (g.usual != null) {
        var uy = y(Number(g.usual));
        grp.appendChild(s("line", { x1: (cx - bw / 2 - 2).toFixed(1), x2: (cx + bw / 2 + 2).toFixed(1), y1: uy.toFixed(1), y2: uy.toFixed(1),
          stroke: "#E8EAED", "stroke-width": 1.5 }));
      }
      grp.appendChild(s("text", { x: cx.toFixed(1), y: (padT + ih - hgt - 4).toFixed(1), "text-anchor": "middle", fill: over ? "#E8EAED" : "#9AA3B2",
        "font-size": 10, "font-family": "Inter, sans-serif" }, fmtNum(g.value)));
      grp.appendChild(s("text", { x: 0, y: 0, "text-anchor": "end", fill: g.similar ? "#93C5FD" : "#9AA3B2", "font-size": 10,
        "font-weight": g.similar ? 700 : 400, "font-family": "Inter, sans-serif",
        transform: "translate(" + (cx + 3).toFixed(1) + "," + (padT + ih + 12) + ") rotate(-50)" }, opp));
      svg.appendChild(grp);
    });
    var ly = y(line);
    svg.appendChild(s("line", { x1: padL, x2: W - padR, y1: ly, y2: ly, stroke: "#F59E0B", "stroke-width": 2, "stroke-dasharray": "6 4" }));
    svg.appendChild(s("text", { x: 2, y: ly - 4, "text-anchor": "start", fill: "#FDE68A", "font-size": 10, "font-weight": 600,
      "font-family": "Inter, sans-serif" }, String(line)));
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
    var sec = h("section", { class: "d-section" }, h("h3", null, "How he does in different situations",
      h("span", { class: "muted" }, "vs tonight's line of " + d.line)));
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
    var like = null, other = null;
    splits.forEach(function (sp) {
      if (!like && (sp.similar || /like tonight/i.test(sp.label))) like = sp;
      else if (!other && /other games/i.test(sp.label)) other = sp;
    });
    sec.appendChild(compareBox(like, other, line));
    return sec;
  }

  function compareBox(fr, tg, line) {
    if (!fr || !tg) return null;
    if (!fr.n && !tg.n) return null;
    var box = h("div", { class: "compare" }, h("div", { class: "muted small" }, "Similar games vs all his other games"));
    function bars(title, getVal, fmt, maxV, mark) {
      var rows = [["Like tonight", fr, "#93C5FD"], ["Other games", tg, "#9AA3B2"]].map(function (x) {
        var sp = x[1], v = sp && sp.n ? getVal(sp) : null;
        var w = v == null ? 0 : Math.max(2, Math.min(100, (v / maxV) * 100));
        return h("div", { class: "cbar-row" },
          h("span", null, x[0] + (sp && sp.n ? " (" + sp.n + ")" : "")),
          h("div", { class: "cbar" }, v == null ? null : h("i", { style: { width: w + "%", background: x[2] } }),
            mark != null ? h("span", { class: "lineMark", style: { left: Math.min(100, (mark / maxV) * 100) + "%" }, title: "Tonight's line" }) : null),
          h("span", { class: "r " + (v == null ? "muted" : "") }, v == null ? "none yet" : fmt(v)));
      });
      return [h("h4", null, title), rows];
    }
    var maxAvg = Math.max(line || 0, fr.avg || 0, tg.avg || 0) * 1.15 || 1;
    box.appendChild(h("div", null, bars("How often he beat tonight's line", function (sp) { return sp.hit_rate; }, function (v) { return fmtPct(v); }, 1, null)));
    box.appendChild(h("div", null, bars("His average (orange tick = tonight's line)", function (sp) { return sp.avg; }, function (v) { return fmtNum(v, 1); }, maxAvg, line)));
    return box;
  }

  // --- 6. glossary
  function glossarySection() {
    var items = [];
    Object.keys(GLOSSARY).forEach(function (k) { items.push(GLOSSARY[k]); });
    JARGON.forEach(function (j) { items.push([j.term, j.def]); });
    return h("details", { class: "d-section glossary" },
      h("summary", null, "What do these words mean?"),
      h("dl", null, items.map(function (it) { return [h("dt", null, it[0]), h("dd", null, it[1])]; })));
  }

  // ------------------------------------------------------------------ wiring
  function init() {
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
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
