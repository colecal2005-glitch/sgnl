/* Theme picker: a few presets plus four color wheels (background, cards, text, accent).
   Everything else (secondary text, rules, hovers, tints) is mixed from those four, and win/loss colors
   switch for light vs dark backgrounds. Saved per browser in localStorage. Loaded in <head> so the
   saved theme is applied before the page paints. */
(function () {
  "use strict";
  var KEY = "signals-theme-v2";   // v2: everyone starts on Neon once; pick any other theme in the picker
  var PRESETS = [
    { id: "neon", name: "Neon", skin: "neon", c: { bg: "#05060D", surface: "#0B0F1F", ink: "#E8F3FF", accent: "#00F0FF" } },
    { id: "deathnote", name: "Death Note", skin: "deathnote", c: { bg: "#070707", surface: "#101010", ink: "#ECE6DA", accent: "#D21F2C" } },
    { id: "ticket", name: "Winning ticket", skin: "ticket", c: { bg: "#050D0A", surface: "#0C1D16", ink: "#F5F7F4", accent: "#00DD94" } },
    { id: "ticket-light", name: "Winning ticket light", skin: "ticket", tone: "light", c: { bg: "#EEF4F0", surface: "#FFFFFF", ink: "#08140F", accent: "#00965F" } },
    { id: "parchment", name: "Parchment", c: null },   // the stylesheet's own colors
    { id: "graphite", name: "Graphite", c: { bg: "#0E1013", surface: "#171A1F", ink: "#E8EBEF", accent: "#F97316" } },
    { id: "midnight", name: "Midnight", c: { bg: "#0A0F1E", surface: "#111A2E", ink: "#E4EAF6", accent: "#38BDF8" } },
    { id: "terminal", name: "Terminal", c: { bg: "#000000", surface: "#0C0C0C", ink: "#E6E6E6", accent: "#FFB000" } },
    { id: "forest", name: "Forest", c: { bg: "#0B1410", surface: "#122019", ink: "#E3EEE7", accent: "#4ADE80" } },
    { id: "paper", name: "Paper", c: { bg: "#F3F4F6", surface: "#FFFFFF", ink: "#111418", accent: "#E8590C" } },
    { id: "ice", name: "Ice", c: { bg: "#EEF3F9", surface: "#FFFFFF", ink: "#0F172A", accent: "#2563EB" } }
  ];
  var VARS = ["--bg", "--surface", "--ink", "--ink-2", "--muted", "--rule", "--rule-soft", "--hover", "--accent", "--accent-bg",
    "--up", "--up-bg", "--dn", "--dn-bg", "--sig", "--sig-bg", "--warn", "--warn-bg", "--shadow"];

  function rgb(hex) { var n = parseInt(hex.slice(1), 16); return [n >> 16 & 255, n >> 8 & 255, n & 255]; }
  function hex(c) { return "#" + c.map(function (v) { return Math.round(v).toString(16).padStart(2, "0"); }).join(""); }
  function mix(a, b, t) { var x = rgb(a), y = rgb(b); return hex(x.map(function (v, i) { return v + (y[i] - v) * t; })); }
  function lum(h) { var c = rgb(h).map(function (v) { v /= 255; return v <= .03928 ? v / 12.92 : Math.pow((v + .055) / 1.055, 2.4); });
    return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]; }

  function palette(c) {
    var dark = lum(c.bg) < .2, s = c.surface, k = c.ink;
    return {
      "--bg": c.bg, "--surface": s, "--ink": k, "--ink-2": mix(k, s, .22), "--muted": mix(k, s, .45),
      "--rule": mix(k, s, .80), "--rule-soft": mix(k, s, .88), "--hover": mix(k, s, .94),
      "--accent": c.accent, "--accent-bg": mix(c.accent, s, dark ? .82 : .86),
      "--up": dark ? "#34D399" : "#0E9F57", "--up-bg": mix(dark ? "#34D399" : "#0E9F57", s, .84),
      "--dn": dark ? "#F87171" : "#E03E3E", "--dn-bg": mix(dark ? "#F87171" : "#E03E3E", s, .84),
      "--sig": dark ? "#7AA7FF" : "#2563EB", "--sig-bg": mix(dark ? "#7AA7FF" : "#2563EB", s, .84),
      "--warn": dark ? "#F2B45C" : "#B45309", "--warn-bg": mix(dark ? "#F2B45C" : "#B45309", s, .84),
      "--shadow": dark ? "0 10px 30px rgba(0,0,0,.55)" : "0 10px 30px rgba(20,25,35,.16)",
      dark: dark
    };
  }

  function load() { try { return JSON.parse(localStorage.getItem(KEY) || "null"); } catch (e) { return null; } }
  function save(t) { try { t ? localStorage.setItem(KEY, JSON.stringify(t)) : localStorage.removeItem(KEY); } catch (e) { /* private mode */ } }

  function apply(t) {
    var root = document.documentElement;
    VARS.forEach(function (v) { root.style.removeProperty(v); });
    root.style.removeProperty("color-scheme");
    root.removeAttribute("data-theme");
    root.removeAttribute("data-skin");
    root.removeAttribute("data-tone");
    if (t && t.skin) {   // a full skin (neon.css) brings its own colors, fonts and effects; tone "light" = its light version
      var light = t.tone === "light";
      root.setAttribute("data-skin", t.skin); root.setAttribute("data-theme", light ? "light" : "dark"); root.style.setProperty("color-scheme", light ? "light" : "dark");
      if (light) root.setAttribute("data-tone", "light");
      return;
    }
    if (!t || !t.c) return;
    var p = palette(t.c);
    VARS.forEach(function (v) { root.style.setProperty(v, p[v]); });
    root.style.setProperty("color-scheme", p.dark ? "dark" : "light");
    root.setAttribute("data-theme", p.dark ? "dark" : "light");
  }

  var NEON = { id: "neon", skin: "neon", c: PRESETS[0].c };
  function skinOf(p) { return { id: p.id, skin: p.skin, tone: p.tone, c: p.c }; }
  var current = load();
  if (current === null) current = NEON;            // new default look
  else if (current && current.skin) {               // a saved skin: use the preset as it is now
    var sp = PRESETS.filter(function (p) { return p.id === current.id && p.skin; })[0];
    current = sp ? skinOf(sp) : NEON;
  }
  apply(current);

  // What the page is showing right now, as four colors (for seeding the wheels from the default theme).
  function shown() {
    var cs = getComputedStyle(document.documentElement);
    function g(v) { var x = cs.getPropertyValue(v).trim(); return /^#[0-9a-f]{6}$/i.test(x) ? x : "#888888"; }
    return { bg: g("--bg"), surface: g("--surface"), ink: g("--ink"), accent: g("--accent") };
  }

  function el(tag, attrs, kids) {
    var e = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) { if (k === "on") Object.keys(attrs.on).forEach(function (ev) { e.addEventListener(ev, attrs.on[ev]); }); else e.setAttribute(k, attrs[k]); });
    (kids || []).forEach(function (k) { if (k != null) e.appendChild(typeof k === "string" ? document.createTextNode(k) : k); });
    return e;
  }

  function buildUI() {
    var right = document.querySelector(".tb-right");
    if (!right) return;
    var btn = el("button", { type: "button", class: "btn btn-sm theme-btn", "aria-haspopup": "dialog", "aria-expanded": "false", title: "Theme" },
      [el("span", { class: "theme-dot", "aria-hidden": "true" }), "Theme"]);
    right.insertBefore(btn, right.querySelector("#refresh-btn"));
    // Light/dark switch for themes that come in both (Winning ticket): one click flips between them
    var PAIR = { "ticket": "ticket-light", "ticket-light": "ticket" };
    var sw = el("button", { type: "button", class: "tone-sw", role: "switch", on: { click: function () {
      var to = PRESETS.filter(function (p) { return current && p.id === PAIR[current.id]; })[0];
      if (!to) return;
      current = skinOf(to); save(current); apply(current); syncSw(); if (!panel.hidden) render();
    } } }, [el("span", { class: "tone-ico", "aria-hidden": "true" }, ["☀"]), el("span", { class: "tone-track", "aria-hidden": "true" }, [el("i")]),
      el("span", { class: "tone-ico", "aria-hidden": "true" }, ["☾"])]);
    right.insertBefore(sw, btn);
    function syncSw() {
      var on = !!(current && PAIR[current.id]), light = on && current.tone === "light";
      sw.hidden = !on;
      sw.setAttribute("aria-checked", String(!light));
      sw.setAttribute("aria-label", light ? "Light mode: switch to dark" : "Dark mode: switch to light");
      sw.title = light ? "Switch to the dark Winning ticket" : "Switch to the light Winning ticket";
    }
    syncSw();
    var panel = el("div", { class: "theme-panel", role: "dialog", "aria-label": "Theme", hidden: "" });
    document.body.appendChild(panel);

    function render() {
      panel.innerHTML = "";
      var active = (current && current.id) || "parchment";
      if (current && current.id === "parchment") current = null;
      panel.appendChild(el("div", { class: "tp-head" }, [el("b", {}, ["Theme"]),
        el("button", { type: "button", class: "tp-x", "aria-label": "Close", on: { click: close } }, ["✕"])]));
      panel.appendChild(el("div", { class: "tp-presets" }, PRESETS.map(function (p) {
        var c = p.c || shown();
        if (!p.c && current && current.c) c = { bg: "#F1E8D6", surface: "#FBF6EC", ink: "#1F1A12", accent: "#E8590C" };
        return el("button", { type: "button", class: "tp-swatch" + (active === p.id ? " on" : ""), "aria-pressed": String(active === p.id),
          on: { click: function () {
            current = p.skin ? skinOf(p) : p.c ? { id: p.id, c: Object.assign({}, p.c) } : null;
            save(current || { id: "parchment" }); apply(current); render(); syncSw(); } } },
          [el("span", { class: "tp-chip", style: "background:" + c.bg + ";border-color:" + c.surface }, [
            el("i", { style: "background:" + c.surface }), el("i", { style: "background:" + c.accent })]), p.name]);
      })));
      var cur = (current && current.c) || shown();
      panel.appendChild(el("div", { class: "tp-label" }, ["Or mix your own"]));
      panel.appendChild(el("div", { class: "tp-wheels" }, [["bg", "Background"], ["surface", "Cards"], ["ink", "Text"], ["accent", "Accent"]].map(function (f) {
        var input = el("input", { type: "color", value: cur[f[0]], "aria-label": f[1], on: { input: function (e) {
          var c = Object.assign({}, (current && current.c) || shown()); c[f[0]] = e.target.value;
          current = { id: "custom", c: c }; save(current); apply(current); syncSw();
          panel.querySelectorAll(".tp-swatch").forEach(function (s) { s.classList.remove("on"); s.setAttribute("aria-pressed", "false"); });
        } } });
        return el("label", { class: "tp-wheel" }, [input, el("span", {}, [f[1]])]);
      })));
      panel.appendChild(el("button", { type: "button", class: "btn btn-sm tp-reset",
        on: { click: function () { current = NEON; save(null); apply(NEON); render(); syncSw(); } } }, ["Reset to Neon"]));
    }
    function open() { render(); panel.hidden = false; btn.setAttribute("aria-expanded", "true"); }
    function close() { panel.hidden = true; btn.setAttribute("aria-expanded", "false"); }
    btn.addEventListener("click", function () { panel.hidden ? open() : close(); });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !panel.hidden) close(); });
    document.addEventListener("mousedown", function (e) { if (!panel.hidden && !panel.contains(e.target) && !btn.contains(e.target)) close(); });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", buildUI); else buildUI();
})();
