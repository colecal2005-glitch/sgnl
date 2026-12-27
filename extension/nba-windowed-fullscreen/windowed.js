/* SGNL: NBA windowed fullscreen. Runs in NBA.com's page. When the player asks for fullscreen, it stretches the
   player over the Chrome window instead, and tells the player it's fullscreen so its controls behave as usual.
   It reads nothing and sends nothing anywhere. */
(function () {
  "use strict";
  if (window.__sgnlWindowed) return;
  window.__sgnlWindowed = true;

  var CLS = "sgnl-windowed-fs", ANC = "sgnl-windowed-anc";
  var current = null;

  function addStyle() {
    if (document.getElementById("sgnl-windowed-style")) return;
    var st = document.createElement("style");
    st.id = "sgnl-windowed-style";
    st.textContent =
      "." + CLS + "{position:fixed!important;inset:0!important;top:0!important;left:0!important;" +
      "width:100vw!important;height:100vh!important;max-width:none!important;max-height:none!important;" +
      "margin:0!important;z-index:2147483647!important;background:#000!important;transform:none!important;}" +
      "." + CLS + " video{width:100%!important;height:100%!important;object-fit:contain!important;}" +
      // Ancestors with a transform or filter would trap position:fixed inside them, so switch those off.
      "." + ANC + "{transform:none!important;filter:none!important;contain:none!important;" +
      "will-change:auto!important;perspective:none!important;backdrop-filter:none!important;z-index:auto!important;}" +
      "html.sgnl-windowed-on,html.sgnl-windowed-on body{overflow:hidden!important;}";
    (document.head || document.documentElement).appendChild(st);
  }

  function fire(el) {
    // Dispatched on the player and bubbling up to the document, as Chrome does.
    ["fullscreenchange", "webkitfullscreenchange"].forEach(function (t) {
      (el && el.isConnected ? el : document).dispatchEvent(new Event(t, { bubbles: true }));
    });
  }

  function enter(el) {
    if (current === el) return Promise.resolve();
    if (current) leave(true);
    addStyle();
    current = el;
    el.classList.add(CLS);
    for (var p = el.parentElement; p && p !== document.documentElement; p = p.parentElement) p.classList.add(ANC);
    document.documentElement.classList.add("sgnl-windowed-on");
    fire(el);
    window.dispatchEvent(new Event("resize"));
    return Promise.resolve();
  }

  function leave(quiet) {
    var el = current;
    if (!el) return Promise.resolve();
    current = null;
    el.classList.remove(CLS);
    document.querySelectorAll("." + ANC).forEach(function (n) { n.classList.remove(ANC); });
    document.documentElement.classList.remove("sgnl-windowed-on");
    if (!quiet) fire(el);
    window.dispatchEvent(new Event("resize"));
    return Promise.resolve();
  }

  function request() { return enter(this); }
  ["requestFullscreen", "webkitRequestFullscreen", "webkitRequestFullScreen"].forEach(function (k) {
    Element.prototype[k] = request;
  });
  // Some players use the video's own fullscreen: stretch its container instead.
  HTMLVideoElement.prototype.webkitEnterFullscreen = HTMLVideoElement.prototype.webkitEnterFullScreen = function () {
    enter(this.parentElement || this);
  };

  ["exitFullscreen", "webkitExitFullscreen", "webkitCancelFullScreen"].forEach(function (k) {
    Document.prototype[k] = function () { return leave(false); };
  });

  function getter(name, fn) {
    try { Object.defineProperty(Document.prototype, name, { configurable: true, get: fn }); } catch (e) {}
  }
  getter("fullscreenElement", function () { return current; });
  getter("webkitFullscreenElement", function () { return current; });
  getter("webkitCurrentFullScreenElement", function () { return current; });
  getter("fullscreen", function () { return !!current; });
  getter("webkitIsFullScreen", function () { return !!current; });
  getter("fullscreenEnabled", function () { return true; });
  getter("webkitFullscreenEnabled", function () { return true; });

  // Esc leaves, like real fullscreen. If the player is removed from the page, leave too.
  window.addEventListener("keydown", function (e) {
    if (current && e.key === "Escape") { e.stopPropagation(); leave(false); }
  }, true);
  setInterval(function () { if (current && !current.isConnected) leave(false); }, 1000);
})();
