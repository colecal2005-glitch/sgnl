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
  var STEPS = ["Slate", "Targets", "Mismatch", "Review"];
  var ODDS_PICKS = [200, 300, 500, 800, 1000];
  var SVGNS = "http://www.w3.org/2000/svg";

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
    mismatches: [],
    mismatchError: null,
    mismatch: "pnr",          // mismatch shown in the detail box (last one clicked)
    picked: { pnr: true },    // mismatches the build will use (one or more)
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
    return fetch(path, init).then(function (res) {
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
      mismatches: pickedMismatches().map(function (m) { return m.key; })
    };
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
    showNotice("Pulling fresh stats, injuries, lineups and DK lines. This can take a minute…");
    api("/api/refresh", { method: "POST" }).then(function (res) {
      if (res.freshness) { state.freshness = res.freshness; renderFreshness(); }
      var items = SOURCES.map(function (src) {
        var r = (res.results || {})[src.key];
        if (!r) return null;
        return h("li", null, h("span", { class: r.ok ? "ok" : "fail" }, r.ok ? "✓ " : "✗ "),
          h("b", null, src.name + ": "), r.message || (r.ok ? "ok" : "failed"));
      });
      var anyFail = Object.keys(res.results || {}).some(function (k) { return !res.results[k].ok; });
      showNotice([h("strong", null, anyFail ? "Refresh finished with problems" : "Refresh complete"), h("ul", null, items)], anyFail);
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
    return api("/api/slate").then(function (res) {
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
    }).then(function () { state.slateLoading = false; render(); });
  }

  function loadMismatches() {
    return api("/api/mismatches").then(function (list) {
      state.mismatches = list || [];
      if (state.mismatches.length && !currentMismatch()) state.mismatch = state.mismatches[0].key;
      if (!pickedMismatches().length && state.mismatches.length) state.picked[state.mismatch] = true;
    }).catch(function (err) { state.mismatchError = err.message; }).then(render);
  }

  // ------------------------------------------------------------------ render root
  function render() {
    renderTabs();
    renderStep();
    renderNav();
    renderSummary();
    var d = $("slate-date");
    d.textContent = state.slateDate ? "Slate for " + fmtGameDate(state.slateDate) : "";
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
    var fns = [stepSlate, stepTargets, stepMismatch, stepReview];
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

  function stepTargets() {
    var wrap = h("div");
    wrap.appendChild(section("Target odds", "Quick picks, or fine-tune below.", h("div", { class: "chips" },
      ODDS_PICKS.map(function (o) {
        return chip(fmtOdds(o), state.targetOdds === o, function () { state.targetOdds = o; render(); });
      }))));
    var grid = h("div", { class: "stepper-grid" },
      stepper("Target odds", fmtOdds(state.targetOdds),
        function () { state.targetOdds = Math.max(100, state.targetOdds - 50); render(); },
        function () { state.targetOdds = Math.min(10000, state.targetOdds + 50); render(); },
        state.targetOdds > 100, state.targetOdds < 10000, "target odds"),
      stepper("Legs", [String(state.legs), h("small", null, " legs")],
        function () { state.legs = Math.max(2, state.legs - 1); render(); },
        function () { state.legs = Math.min(6, state.legs + 1); render(); },
        state.legs > 2, state.legs < 6, "legs"),
      stepper("Hit rate · last 5", [String(state.l5), h("small", null, " / 5")],
        function () { state.l5 = Math.max(0, state.l5 - 1); render(); },
        function () { state.l5 = Math.min(5, state.l5 + 1); render(); },
        state.l5 > 0, state.l5 < 5, "last 5 hit target"),
      stepper("Hit rate · last 10", [String(state.l10), h("small", null, " / 10")],
        function () { state.l10 = Math.max(0, state.l10 - 1); render(); },
        function () { state.l10 = Math.min(10, state.l10 + 1); render(); },
        state.l10 > 0, state.l10 < 10, "last 10 hit target"),
      stepper("Hit rate · last 20", [String(state.l20), h("small", null, "%")],
        function () { state.l20 = Math.max(0, state.l20 - 5); render(); },
        function () { state.l20 = Math.min(100, state.l20 + 5); render(); },
        state.l20 > 0, state.l20 < 100, "last 20 hit percentage"));
    wrap.appendChild(section("Fine-tune", null, grid,
      h("p", { class: "hint" }, "None of these is a hard cutoff; results are ranked by how close they get.")));
    return wrap;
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
          if (state.picked[m.key] && m.key === state.mismatch) delete state.picked[m.key];
          else state.picked[m.key] = true;
          state.mismatch = m.key;
          render();
        }
      },
        h("span", { class: "check", "aria-hidden": "true" }, "✓"),
        h("span", { class: "mm-group" }, m.group),
        h("span", { class: "mm-label" }, m.label),
        h("span", { class: "mm-markets" }, m.markets.map(marketName).join(" · ")));
    }));
    var n = pickedMismatches().length;
    var tools = h("div", { class: "inline-actions" },
      h("button", { type: "button", class: "link-btn", onclick: function () { state.mismatches.forEach(function (m) { state.picked[m.key] = true; }); render(); } }, "Select all"),
      h("button", { type: "button", class: "link-btn", onclick: function () { state.picked = {}; render(); } }, "Clear"),
      h("span", { class: "muted small" }, n + " selected"));
    wrap.appendChild(section("Pick one or more mismatches",
      "Every leg must be justified by at least one of them: player strength × opponent weakness. Tap a card to select it; tap a selected card again to remove it.",
      h("div", null, grid, tools)));
    var mm = currentMismatch();
    if (mm) {
      var ov = marketOverlap();
      wrap.appendChild(h("div", { class: "detail-box" },
        h("h3", null, mm.label),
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
  function stepReview() {
    var wrap = h("div");
    var blocker = buildBlocker();
    var btn = h("button", {
      type: "button", class: "btn btn-primary btn-lg" + (state.building ? " busy" : ""),
      disabled: !!blocker || state.building, onclick: doBuild
    }, h("span", { class: "spinner", "aria-hidden": "true" }), state.building ? "Building…" : (state.result ? "Rebuild parlay" : "Build parlay"));
    wrap.appendChild(h("div", { class: "build-row" }, btn,
      blocker ? h("span", { class: "muted small" }, blocker) :
        h("span", { class: "muted small" }, "Searches every combo of qualifying overs and ranks the 5 closest to your targets.")));

    var res = h("div", { class: "results", "aria-live": "polite" });
    wrap.appendChild(res);
    if (state.building) {
      res.appendChild(h("div", { class: "skeleton" }));
      res.appendChild(h("div", { class: "skeleton" }));
    } else if (state.buildError) {
      res.appendChild(h("div", { class: "empty error" }, h("strong", null, "Build failed"), state.buildError));
    } else if (!state.result) {
      res.appendChild(h("div", { class: "empty" }, h("strong", null, "Ready when you are"),
        "Check your request on the right, then hit Build parlay."));
    } else if (!state.result.parlays || !state.result.parlays.length) {
      var dg = state.result.diagnostics || {};
      res.appendChild(h("div", { class: "empty" },
        h("strong", null, state.result.message || "No parlays found."),
        dg.props_in_games != null ? h("div", { class: "diag" },
          dg.props_in_games + " props in your games · " + (dg.dropped_market || 0) + " outside this mismatch's bet types · " +
          (dg.dropped_no_mismatch || 0) + " didn't qualify · " + (dg.dropped_minutes_or_out || 0) + " low minutes / out") : null,
        elapsedNode(state.result)));
    } else {
      res.appendChild(h("div", { class: "results-meta" },
        state.result.parlays.length + " closest parlay" + (state.result.parlays.length === 1 ? "" : "s") +
        " from " + state.result.candidate_legs + " qualifying legs", elapsedNode(state.result, true)));
      state.result.parlays.forEach(function (p, i) { res.appendChild(parlayCard(p, i)); });
      res.appendChild(h("p", { class: "muted small", style: { margin: 0 } }, "Tap any leg to see its last 20 games and why it's a mismatch."));
    }
    return wrap;
  }

  function elapsedNode(r, inline) {
    if (r.elapsed_s == null) return null;
    return h("span", { class: "muted small tabular", style: inline ? null : { display: "block", marginTop: "6px" } },
      (inline ? " · " : "") + "searched in " + fmtNum(r.elapsed_s, 2) + "s");
  }

  function doBuild() {
    if (state.building || buildBlocker()) return;
    state.building = true;
    state.buildError = null;
    render();
    api("/api/build", { method: "POST", body: buildRequest() }).then(function (r) {
      state.result = r;
      if (r.freshness) { state.freshness = r.freshness; renderFreshness(); }
    }).catch(function (err) {
      state.buildError = err.message; state.result = null;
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
        h("span", { class: "badge", title: "Average mismatch score across legs" }, "avg mismatch " + fmtNum(p.avg_mismatch, 2))),
      h("div", { class: "tiles" },
        tile("Odds", fmtOdds(odds.actual), fmtOdds(odds.target), oddsClose,
          h("span", { class: "approx", title: p.odds_note || "Product of single-leg prices; DK's same-game price can differ" }, "approx.")),
        tile("Legs", String(legs.actual), String(legs.target), legs.actual === legs.target),
        h("div", { class: "tile", title: hitTitle },
          h("div", { class: "tile-label" }, "Hit rate"),
          h("div", { class: "tile-value " + (hitAct != null && hitAct >= hitTgt - 1e-9 ? "hit" : "off") }, fmtPct(hitAct)),
          h("div", { class: "tile-target" }, "target " + fmtPct(hitTgt))),
        h("div", { class: "ring-wrap", title: "Closeness to your targets: 100 = perfect" },
          ring(p.closeness), h("div", { class: "tile-label" }, "Closeness"))),
      h("div", { class: "legs" }, (p.legs || []).map(legRow)));
  }

  function dec(a) { a = Number(a); return a > 0 ? 1 + a / 100 : 1 + 100 / Math.abs(a); }

  function injuryBadge(status) {
    if (!status) return null;
    var cls = /out/i.test(status) ? "bad" : /questionable|doubtful|probable|gtd/i.test(status) ? "warn" : "";
    return h("span", { class: "badge " + cls, title: "Official injury report" }, status);
  }

  function legRow(leg) {
    var name = leg.player_name || leg.player_name_raw || "Player " + leg.player_id;
    var open = function () { openDrawer(leg); };
    return h("div", {
      class: "leg", role: "button", tabindex: "0",
      "aria-label": name + ", over " + leg.line + " " + marketName(leg.market) + ", " + fmtOdds(leg.over_odds) + (leg.is_alt ? ", alt line" : "") + ". Open details",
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
        h("span", { class: "leg-odds" }, fmtOdds(leg.over_odds)),
        leg.is_alt ? h("span", { class: "badge alt", title: "DraftKings alternate line (Over only)" }, "Alt line") : null,
        h("span", { class: "leg-open", "aria-hidden": "true" }, "Details ›")),
      h("div", { class: "leg-stats" },
        h("span", null, "L5 ", h("b", null, hitCount(leg.l5, leg.l5_n))),
        h("span", null, "L10 ", h("b", null, hitCount(leg.l10, leg.l10_n))),
        h("span", null, "L20 ", h("b", null, leg.l20_n ? fmtPct(leg.l20) : "—")),
        h("span", null, "Mismatch ", h("b", null, fmtNum(leg.mismatch_score, 2))),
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
        return h("li", null, h("span", { class: "badge mm-tag" }, (m && m.label) || j.label || j.key), " ", j.reason);
      })));
  }

  // ------------------------------------------------------------------ summary panel
  function renderSummary() {
    var dl = clear($("summary"));
    function row(k, v, warn) { dl.appendChild(h("dt", null, k)); dl.appendChild(h("dd", { class: warn ? "warn" : null }, v)); }
    var ids = selectedGameIds();
    var gamesText;
    if (state.slateLoading && !state.games.length) gamesText = "loading…";
    else if (!state.games.length) gamesText = "none tonight";
    else if (!ids.length) gamesText = "none selected";
    else if (ids.length === state.games.length) gamesText = "All " + ids.length + " games";
    else gamesText = state.games.filter(function (g) { return state.selected[g.game_id]; })
      .map(function (g) { return g.away + " @ " + g.home; }).join(", ");
    row("Games", gamesText, !ids.length);
    row("Legs from", state.sameGame ? "Same game only" : "Any selected game");
    row("Lines", state.includeAlt ? "Main + alt lines" : "Main lines only");
    var mk = selectedMarkets();
    row("Bet types", mk.length === MARKETS.length ? "All 5" : mk.length ? mk.map(marketShort).join(", ") : "none", !mk.length);
    row("Target odds", fmtOdds(state.targetOdds));
    row("Legs", String(state.legs));
    row("Hit rate", "L5 " + state.l5 + "/5 · L10 " + state.l10 + "/10 · L20 " + state.l20 + "%");
    var mm = currentMismatch();
    var ov = marketOverlap();
    var picked = pickedMismatches();
    row(picked.length > 1 ? "Mismatches (" + picked.length + ")" : "Mismatch",
      picked.length ? picked.map(function (m) { return m.label; }).join(" · ") : "none selected",
      !picked.length || (ov && !ov.length));
    var b = $("summary-build");
    if (state.step === STEPS.length - 1) {
      b.textContent = state.building ? "Building…" : state.result ? "Rebuild parlay" : "Build parlay";
      b.disabled = !!buildBlocker() || state.building;
    } else {
      b.textContent = "Review & build";
      b.disabled = false;
    }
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
    body.appendChild(h("div", { class: "drawer-loading" }, h("span", { class: "spinner" }), "Loading game log and evidence…"));
    $("drawer-close").focus();

    var key = [leg.player_id, leg.market, leg.line, mismatch].join("|");
    var token = ++drawerToken;
    var p = legCache[key] ? Promise.resolve(legCache[key]) :
      api("/api/leg?" + new URLSearchParams({ player_id: leg.player_id, market: leg.market, line: leg.line, mismatch: mismatch }).toString());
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
          }, ((m && m.label) || j.key) + " · " + fmtNum(j.score, 2));
        })));
    }
  }

  function renderDrawerBody(leg, d) {
    var body = clear($("drawer-body"));
    body.appendChild(gameLogSection(leg, d));
    body.appendChild(whySection(d));
    body.appendChild(edgeSection(d));
  }

  // --- 1. last 20 games
  function gameLogSection(leg, d) {
    var games = (d.game_log || []).slice().sort(function (a, b) { return String(a.game_date).localeCompare(String(b.game_date)); });
    var line = Number(d.line != null ? d.line : leg.line);
    var sec = h("section", { class: "d-section" });
    var overs = games.filter(function (g) { return g.value != null && g.value > line; }).length;
    sec.appendChild(h("h3", null, "Last " + (games.length || 20) + " games",
      games.length ? h("span", { class: "muted tabular" }, "Over " + line + " in " + overs + " of " + games.length) : null));
    if (!games.length) {
      sec.appendChild(h("div", { class: "empty" }, "No games yet this season."));
      return sec;
    }
    sec.appendChild(h("div", { class: "chart-box" }, barChart(games, line, d.market || leg.market),
      h("div", { class: "chart-legend" },
        h("span", null, h("i", { class: "swatch", style: { background: "#34D399" } }), "Over"),
        h("span", null, h("i", { class: "swatch", style: { background: "#6B3A3F" } }), "Under"),
        h("span", null, h("i", { class: "swatch", style: { background: "#F59E0B", height: "2px", verticalAlign: "3px" } }), "Tonight's line " + line),
        h("span", null, "@ = road game"))));
    var rows = games.slice().reverse().map(function (g) {
      var over = g.value != null && g.value > line;
      return h("tr", null,
        h("td", null, fmtGameDate(g.game_date)),
        h("td", null, (g.home ? "v " : "@ ") + g.opp),
        h("td", { class: "r" }, fmtNum(g.min, 0)),
        h("td", { class: "r" }, fmtNum(g.value)),
        h("td", { class: "r" }, h("span", { class: over ? "yes" : "no", "aria-label": over ? "over" : "under" }, over ? "✓" : "✗")));
    });
    sec.appendChild(h("div", { class: "table-wrap" }, h("table", { class: "data" },
      h("thead", null, h("tr", null, h("th", null, "Date"), h("th", null, "Opp"), h("th", { class: "r" }, "Min"),
        h("th", { class: "r" }, marketShort(d.market || leg.market)), h("th", { class: "r" }, "Over?"))),
      h("tbody", null, rows))));
    sec.lastChild.insertBefore(h("div", { class: "muted small", style: { marginBottom: "4px" } }, "Most recent first"), sec.lastChild.firstChild);
    return sec;
  }

  function barChart(games, line, market) {
    var W = 600, H = 240, padL = 30, padR = 8, padT = 18, padB = 44;
    var iw = W - padL - padR, ih = H - padT - padB;
    var maxV = Math.max(line, Math.max.apply(null, games.map(function (g) { return Number(g.value) || 0; })));
    var top = niceMax(maxV * 1.1);
    var y = function (v) { return padT + ih - (v / top) * ih; };
    var slot = iw / games.length, bw = Math.max(6, slot * 0.68);
    var svg = s("svg", { viewBox: "0 0 " + W + " " + H, role: "img",
      "aria-label": "Bar chart of " + marketName(market) + " over the last " + games.length + " games against a line of " + line });
    // gridlines + y labels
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
      var grp = s("g", null,
        s("title", null, fmtGameDate(g.game_date) + " · " + (g.home ? "vs " : "@ ") + g.opp + " · " + fmtNum(g.min, 0) + " min · " +
          fmtNum(g.value) + " " + marketShort(market) + (over ? " (over)" : " (under)")),
        s("rect", { x: (cx - bw / 2).toFixed(1), y: (padT + ih - hgt).toFixed(1), width: bw.toFixed(1), height: hgt.toFixed(1), rx: 2,
          fill: over ? "#34D399" : "#6B3A3F" }),
        s("text", { x: cx.toFixed(1), y: (padT + ih - hgt - 4).toFixed(1), "text-anchor": "middle", fill: over ? "#E8EAED" : "#9AA3B2",
          "font-size": 10, "font-family": "Inter, sans-serif" }, fmtNum(g.value)),
        s("text", { x: 0, y: 0, "text-anchor": "end", fill: "#9AA3B2", "font-size": 10, "font-family": "Inter, sans-serif",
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

  // --- 2. why it's a mismatch
  function whySection(d) {
    var sc = d.score, ex = d.explain || {};
    var sec = h("section", { class: "d-section" }, h("h3", null, "Why it's a mismatch"));
    if (!sc) {
      sec.appendChild(h("div", { class: "empty" }, "No mismatch score for this player tonight."));
      if (ex.data_source) sec.appendChild(h("div", { class: "source-line" }, "Data: " + ex.data_source));
      return sec;
    }
    if (sc.reason) sec.appendChild(h("div", { class: "reason-box" }, sc.reason));
    sec.appendChild(h("div", { class: "sides" },
      sideBox("Player side", ex.player_side, sc.player_metrics, sc.player_pct),
      sideBox("Defense side", ex.defense_side, sc.defense_metrics, sc.defense_pct != null ? sc.defense_pct : d.tonight_def_pct)));
    var pp = sc.player_pct, dp = sc.defense_pct;
    sec.appendChild(h("div", { class: "formula" },
      h("div", { class: "muted small" }, "Combined mismatch score"),
      h("div", { class: "eq" }, "S = √(", fmtNum(pp, 2), " × ", fmtNum(dp, 2), ") = ", h("b", null, fmtNum(sc.score, 2))),
      h("div", { class: "muted small" }, "Player percentile × defense percentile — both must be high." +
        (sc.boost ? " Includes a +" + fmtNum(sc.boost, 2) + " boost." : "") +
        (sc.qualifies === false ? " Does not meet the qualifying threshold." : ""))));
    if (sc.notes && sc.notes.length) sec.appendChild(h("ul", { class: "notes" }, sc.notes.map(function (n) { return h("li", null, n); })));
    if (ex.data_source) sec.appendChild(h("div", { class: "source-line" }, "Where the data comes from: " + ex.data_source));
    return sec;
  }

  function sideBox(title, explain, metrics, pct) {
    return h("div", { class: "side" },
      h("h4", null, title, pct != null ? h("span", { class: "muted small tabular" }, " · " + Math.round(pct * 100) + "th pct") : null),
      explain ? h("p", { class: "explain" }, explain) : null,
      (metrics && metrics.length) ? metrics.map(metricRow) : h("div", { class: "muted small" }, "No metrics."));
  }

  function metricRow(m) {
    var meta = [];
    if (m.pct != null) meta.push(h("span", null, ordinal(Math.round(m.pct * 100)) + " pct"));
    if (m.rank != null && m.of != null) meta.push(h("span", null, m.rank + " of " + m.of));
    if (m.league_avg != null) meta.push(h("span", null, "lg avg " + fmtMetricValue({ value: m.league_avg, unit: m.unit })));
    return h("div", { class: "metric" },
      h("div", { class: "metric-top" }, h("span", null, m.label), h("span", { class: "metric-val" }, fmtMetricValue(m))),
      m.pct != null ? h("div", { class: "pbar", role: "img", "aria-label": Math.round(m.pct * 100) + "th percentile" },
        h("i", { style: { width: Math.max(2, Math.min(100, m.pct * 100)) + "%" } })) : null,
      meta.length ? h("div", { class: "metric-meta" }, meta) : null);
  }

  function ordinal(n) {
    var v = n % 100;
    if (v >= 11 && v <= 13) return n + "th";
    return n + ({ 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th");
  }

  // --- 3. evidence of edge
  function edgeSection(d) {
    var sec = h("section", { class: "d-section" }, h("h3", null, "Evidence of edge",
      h("span", { class: "muted" }, "vs tonight's line " + d.line)));
    var splits = d.splits || [];
    if (!splits.length) {
      sec.appendChild(h("div", { class: "empty" }, "No split data available."));
    } else {
      sec.appendChild(h("div", { class: "table-wrap" }, h("table", { class: "data" },
        h("thead", null, h("tr", null, h("th", null, "Split"), h("th", { class: "r" }, "G"), h("th", { class: "r" }, "Avg"),
          h("th", { class: "r" }, "Min"), h("th", { class: "r" }, "Hit"))),
        h("tbody", null, splits.map(function (sp) {
          if (!sp.n) return h("tr", null, h("td", null, sp.label), h("td", { class: "r" }, "0"),
            h("td", { class: "r muted", colspan: 3 }, "No games yet"));
          return h("tr", null,
            h("td", null, sp.label, sp.small_sample ? [" ", h("span", { class: "badge warn" }, "small sample")] : null),
            h("td", { class: "r" }, String(sp.n)),
            h("td", { class: "r" }, fmtNum(sp.avg, 1)),
            h("td", { class: "r" }, fmtNum(sp.avg_min, 1)),
            h("td", { class: "r" }, fmtPct(sp.hit_rate)));
        })))));
      sec.appendChild(compareBox(splits[1], splits[2], Number(d.line)));
    }
    if (d.edge && d.edge.summary) {
      sec.appendChild(h("p", { class: "edge-summary" }, d.edge.summary,
        d.edge.small_sample ? [" ", h("span", { class: "badge warn" }, "small sample")] : null));
    } else {
      sec.appendChild(h("p", { class: "edge-summary muted" },
        "Not enough games against both friendly and tough defenses to compare yet."));
    }
    if (d.disclaimer) sec.appendChild(h("div", { class: "disclaimer" }, d.disclaimer));
    return sec;
  }

  function compareBox(fr, tg, line) {
    if (!fr || !tg) return null;
    if (!fr.n && !tg.n) {
      return h("div", { class: "compare muted small" },
        "Friendly vs tough defenses: no games yet against either third this season.");
    }
    var box = h("div", { class: "compare" }, h("div", { class: "muted small" }, "Friendliest third vs toughest third of defenses for this mismatch"));
    function bars(title, getVal, fmt, maxV, mark) {
      var rows = [["Friendly", fr, "#34D399"], ["Tough", tg, "#9AA3B2"]].map(function (x) {
        var sp = x[1], v = sp && sp.n ? getVal(sp) : null;
        var w = v == null ? 0 : Math.max(2, Math.min(100, (v / maxV) * 100));
        return h("div", { class: "cbar-row" },
          h("span", null, x[0] + (sp && sp.n ? " (" + sp.n + "g)" : "")),
          h("div", { class: "cbar" }, v == null ? null : h("i", { style: { width: w + "%", background: x[2] } }),
            mark != null ? h("span", { class: "lineMark", style: { left: Math.min(100, (mark / maxV) * 100) + "%" }, title: "Tonight's line" }) : null),
          h("span", { class: "r " + (v == null ? "muted" : "") }, v == null ? "none yet" : fmt(v)));
      });
      return [h("h4", null, title), rows];
    }
    var maxAvg = Math.max(line || 0, fr.avg || 0, tg.avg || 0) * 1.15 || 1;
    box.appendChild(h("div", null, bars("Hit rate vs line", function (sp) { return sp.hit_rate; }, function (v) { return fmtPct(v); }, 1, null)));
    box.appendChild(h("div", null, bars("Average (orange tick = line)", function (sp) { return sp.avg; }, function (v) { return fmtNum(v, 1); }, maxAvg, line)));
    return box;
  }

  // ------------------------------------------------------------------ wiring
  function init() {
    $("back-btn").addEventListener("click", function () { setStep(state.step - 1); });
    $("next-btn").addEventListener("click", function () { setStep(state.step + 1); });
    $("summary-build").addEventListener("click", function () {
      if (state.step !== STEPS.length - 1) setStep(STEPS.length - 1);
      else doBuild();
    });
    $("refresh-btn").addEventListener("click", doRefresh);
    $("drawer-close").addEventListener("click", closeDrawer);
    $("drawer-backdrop").addEventListener("click", closeDrawer);
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && !$("drawer").hidden) { e.preventDefault(); closeDrawer(); }
      // simple focus trap inside the drawer
      if (e.key === "Tab" && !$("drawer").hidden) {
        var f = $("drawer").querySelectorAll("button, [href], [tabindex]:not([tabindex='-1'])");
        if (!f.length) return;
        var first = f[0], last = f[f.length - 1];
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
        else if (!$("drawer").contains(document.activeElement)) { e.preventDefault(); first.focus(); }
      }
    });
    render();
    loadSlate(false);
    loadMismatches();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
