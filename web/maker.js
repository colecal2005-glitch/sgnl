/* Parlay maker engine: a balanced set of parlays over picks you choose.
 *
 * Every pick goes into exactly `r` parlays, every parlay is the same stake, so every pick has the same
 * units riding on it, just like betting each one as a single at the same size. Within that rule we
 *   - never put two legs from one game in a parlay (legs stay independent),
 *   - spread the pairings so no two picks lean on each other more than they have to,
 *   - steer the set's average expected return (model) toward your target.
 * Moves only ever swap or move a pick between parlays, so the equal exposure can't drift.
 *
 * pick = { p: model chance, q: market chance, d: decimal odds, game: game id }
 */
(function (root) {
  "use strict";

  function rng(seed) {   // mulberry32: repeatable shuffles
    var a = seed >>> 0;
    return function () {
      a |= 0; a = (a + 0x6D2B79F5) | 0;
      var t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // How many parlays of each size: total slots M = N·r split into sizes kmin..kmax, closest to the target
  // using the pool's average leg multiplier m (a k-leg parlay returns about m^k - 1), keeping sizes tight.
  function planSizes(M, kmin, kmax, m, target, minB) {
    var best = null;
    function score(counts) {
      var b = 0, sum = 0, ks = 0, ks2 = 0;
      for (var k = kmin; k <= kmax; k++) {
        var c = counts[k - kmin]; b += c; sum += c * Math.pow(m, k); ks += c * k; ks2 += c * k * k;
      }
      if (!b || b < (minB || 0)) return null;   // a crowded game needs at least this many parlays
      var mean = ks / b, sd = Math.sqrt(Math.max(0, ks2 / b - mean * mean));
      return { b: b, ev: sum / b - 1, s: Math.abs(sum / b - 1 - target) + 0.04 * sd };
    }
    var counts = [];
    (function go(k, left) {
      if (k === kmin) {
        if (left % kmin) return;
        counts[0] = left / kmin;
        var s = score(counts);
        if (s && (!best || s.s < best.s)) best = { s: s.s, ev: s.ev, counts: counts.slice() };
        return;
      }
      for (var c = 0; c * k <= left; c++) { counts[k - kmin] = c; go(k - 1, left - c * k); }
    })(kmax, M);
    if (!best) return null;
    var sizes = [];
    for (var k = kmax; k >= kmin; k--) for (var i = 0; i < best.counts[k - kmin]; i++) sizes.push(k);
    return { sizes: sizes, ev: best.ev };
  }

  function check(picks, r, kmin, kmax) {
    var n = picks.length, games = {};
    picks.forEach(function (p) { games[p.game] = (games[p.game] || 0) + 1; });
    var g = Object.keys(games).length;
    if (n < 2) return { error: "Pick at least 2." };
    if (g < 2) return { error: "These picks are all from one game. A parlay needs legs from different games." };
    kmax = Math.min(kmax, g); kmin = Math.min(kmin, kmax);
    var M = n * r;
    if (M < kmin) return { error: "Not enough picks for a " + kmin + "-leg parlay." };
    return { n: n, games: games, g: g, kmin: kmin, kmax: kmax, M: M };
  }

  function build(picks, opt) {
    opt = opt || {};
    var r = Math.max(1, opt.r || 3), target = opt.target != null ? opt.target : 0.5;
    var c = check(picks, r, Math.max(2, opt.kmin || 2), Math.max(2, opt.kmax || 4));
    if (c.error) return { error: c.error };
    var n = c.n, kmin = c.kmin, kmax = c.kmax, M = c.M, rand = rng(opt.seed || 1);
    var mult = picks.map(function (p) { return p.p * p.d; });
    var m = mult.reduce(function (a, x) { return a + x; }, 0) / n;
    // Every game can appear once per parlay, so a game with c picks needs at least c·r parlays.
    var big = Object.keys(c.games).sort(function (a, b) { return c.games[b] - c.games[a]; })[0], minB = c.games[big] * r;
    var plan = planSizes(M, kmin, kmax, m, target, minB), sizes = plan && plan.sizes;
    if (!sizes) {
      if (Math.floor(M / kmin) < minB) {
        var lab = (picks.filter(function (p) { return p.game === big; })[0] || {}).gameLabel || "One game";
        var fit = Math.floor((n - c.games[big]) / Math.max(1, kmin - 1));
        return { error: lab + " has " + c.games[big] + " of these picks, and no parlay can hold two of them, so with each pick in " + r +
          " parlays it needs " + minB + " parlays; these picks only fill " + Math.floor(M / kmin) + ". " +
          (fit >= 1 ? "Check picks from other games, " : "") + "uncheck one from " + lab + ", or lower the fewest legs." };
      }
      return { error: "Can't split " + M + " slots into " + kmin + " to " + kmax + "-leg parlays. Change the legs or the count." };
    }
    var B = sizes.length;

    // Initial fill: hardest picks (most crowded game) first, into the roomiest parlay that can take them.
    var P = null;
    for (var attempt = 0; attempt < 60 && !P; attempt++) P = fill();
    function fill() {
      var par = sizes.map(function (k) { return { cap: k, legs: [] }; });
      var tokens = [];
      for (var i = 0; i < n; i++) for (var t = 0; t < r; t++) tokens.push(i);
      tokens.sort(function (a, b) { return (c.games[picks[b].game] - c.games[picks[a].game]) || (rand() - 0.5); });
      for (var x = 0; x < tokens.length; x++) {
        var i2 = tokens[x], best = null, bestRoom = -1;
        for (var j = 0; j < par.length; j++) {
          var q = par[j], room = q.cap - q.legs.length;
          if (room <= 0 || !ok(q.legs, i2, -1)) continue;
          var score = room + rand() * 0.9;
          if (score > bestRoom) { bestRoom = score; best = q; }
        }
        if (!best) return null;
        best.legs.push(i2);
      }
      return par.map(function (q) { return q.legs; });
    }
    function ok(legs, i, skip) {   // can pick i join these legs (ignoring position `skip`)?
      for (var a = 0; a < legs.length; a++) {
        if (a === skip) continue;
        if (legs[a] === i || picks[legs[a]].game === picks[i].game) return false;
      }
      return true;
    }
    if (!P) return { error: "Couldn't fit the picks without two legs from one game. Try fewer parlays per pick or fewer legs." };

    // Pair counts, products, objective.
    var co = [];
    for (var i = 0; i < n; i++) { co.push([]); for (var j = 0; j < n; j++) co[i].push(0); }
    var prod = P.map(function (legs) { return legs.reduce(function (a, i) { return a * mult[i]; }, 1); });
    var sq = 0;
    P.forEach(function (legs) { pairs(legs, 1); });
    function pairs(legs, s) {
      for (var a = 0; a < legs.length; a++) for (var b = a + 1; b < legs.length; b++) {
        var x = legs[a], y = legs[b], v = co[x][y];
        sq += (v + s) * (v + s) - v * v; co[x][y] = co[y][x] = v + s;
      }
    }
    function withOne(i, legs, skip, s) {   // add/remove pairs of i with legs (minus position skip)
      for (var a = 0; a < legs.length; a++) {
        if (a === skip) continue;
        var y = legs[a], v = co[i][y];
        sq += (v + s) * (v + s) - v * v; co[i][y] = co[y][i] = v + s;
      }
    }
    var sumProd = prod.reduce(function (a, x) { return a + x; }, 0);
    // Pair spread, scaled so 1 = as even as it gets for this many pair slots.
    var allowed = 0;
    for (var a = 0; a < n; a++) for (var b = a + 1; b < n; b++) if (picks[a].game !== picks[b].game) allowed++;
    function pairFloor() {
      var psi = 0; P.forEach(function (l) { psi += l.length * (l.length - 1) / 2; });
      return Math.max(1, psi * psi / Math.max(1, allowed));
    }
    // Out of reach with these legs? Aim at the closest the sizes allow, so the search never buys return by
    // stacking the best picks together (that would concentrate risk, the thing this is here to stop).
    var tol = Math.max(0.02, Math.abs(target) * 0.04);
    var aim = Math.abs(plan.ev - target) > tol ? plan.ev : target;
    function J() { var ev = sumProd / B - 1; return Math.pow((ev - aim) / tol, 2) + 8 * (sq / pairFloor() - 1) + 40 * dupes(); }
    function key(l) { return l.slice().sort(function (x, y) { return x - y; }).join(","); }
    function dupes() {
      var seen = {}, d = 0;
      P.forEach(function (l) { var k = key(l); if (seen[k]) d++; seen[k] = 1; });
      return d;
    }

    var cur = J(), iters = opt.iters || Math.min(60000, 4000 + 400 * M), T0 = 2;
    for (var it = 0; it < iters; it++) {
      var temp = T0 * (1 - it / iters) + 0.01;
      var A = Math.floor(rand() * B), Bi = Math.floor(rand() * B);
      if (A === Bi) continue;
      var LA = P[A], LB = P[Bi];
      var move = rand() < 0.3 && LA.length > kmin && LB.length < kmax;
      var xa = Math.floor(rand() * LA.length), x = LA[xa];
      if (move) {
        if (!ok(LB, x, -1)) continue;
        var oldA = prod[A], oldB = prod[Bi];
        withOne(x, LA, xa, -1); withOne(x, LB, -1, 1);
        LA.splice(xa, 1); LB.push(x);
        prod[A] = oldA / mult[x]; prod[Bi] = oldB * mult[x]; sumProd += prod[A] + prod[Bi] - oldA - oldB;
        var nx = J();
        if (nx <= cur || rand() < Math.exp((cur - nx) / temp)) { cur = nx; continue; }
        LB.pop(); LA.splice(xa, 0, x);
        withOne(x, LB, -1, -1); withOne(x, LA, xa, 1);
        sumProd += oldA + oldB - prod[A] - prod[Bi]; prod[A] = oldA; prod[Bi] = oldB;
      } else {
        var yb = Math.floor(rand() * LB.length), y = LB[yb];
        if (x === y || !ok(LB, x, yb) || !ok(LA, y, xa)) continue;
        var oA = prod[A], oB = prod[Bi];
        withOne(x, LA, xa, -1); withOne(y, LB, yb, -1);
        LA[xa] = y; LB[yb] = x;
        withOne(y, LA, xa, 1); withOne(x, LB, yb, 1);
        prod[A] = oA / mult[x] * mult[y]; prod[Bi] = oB / mult[y] * mult[x]; sumProd += prod[A] + prod[Bi] - oA - oB;
        var ny = J();
        if (ny <= cur || rand() < Math.exp((cur - ny) / temp)) { cur = ny; continue; }
        withOne(y, LA, xa, -1); withOne(x, LB, yb, -1);
        LA[xa] = x; LB[yb] = y;
        withOne(x, LA, xa, 1); withOne(y, LB, yb, 1);
        sumProd += oA + oB - prod[A] - prod[Bi]; prod[A] = oA; prod[Bi] = oB;
      }
    }

    var parlays = P.map(function (legs) {
      legs = legs.slice().sort(function (x, y) { return picks[y].p - picks[x].p; });
      var d = 1, p = 1, q = 1, h = 1;
      legs.forEach(function (i) { d *= picks[i].d; p *= picks[i].p; q *= picks[i].q; h *= (picks[i].p + picks[i].q) / 2; });
      return { legs: legs, dec: d, p: p, q: q, half: h, ev: p * d - 1, evHalf: h * d - 1 };
    }).sort(function (a, b) { return (a.legs.length - b.legs.length) || (a.dec - b.dec); });
    return { parlays: parlays, r: r, kmin: kmin, kmax: kmax, target: target, reached: Math.abs(plan.ev - target) <= tol, stats: stats(picks, parlays, r, opt.sims || 20000, rand) };
  }

  function stats(picks, parlays, r, sims, rand) {
    var n = picks.length, B = parlays.length, uses = [], maxCo = 0, co = {};
    for (var i = 0; i < n; i++) uses.push(0);
    parlays.forEach(function (pl) {
      pl.legs.forEach(function (i) { uses[i]++; });
      for (var a = 0; a < pl.legs.length; a++) for (var b = a + 1; b < pl.legs.length; b++) {
        var k = Math.min(pl.legs[a], pl.legs[b]) + "," + Math.max(pl.legs[a], pl.legs[b]);
        co[k] = (co[k] || 0) + 1; if (co[k] > maxCo) maxCo = co[k];
      }
    });
    function sim(field) {   // independent legs; profit of the whole set at 1u a parlay
      var win = 0, half = 0, tot = 0, hit = new Array(n);
      for (var s = 0; s < sims; s++) {
        for (var i = 0; i < n; i++) hit[i] = rand() < field(picks[i]);
        var pay = 0;
        for (var j = 0; j < B; j++) {
          var L = parlays[j].legs, all = true;
          for (var a = 0; a < L.length; a++) if (!hit[L[a]]) { all = false; break; }
          if (all) pay += parlays[j].dec;
        }
        var pr = pay - B; tot += pr;
        if (pr > 0) win++;
        if (pr <= -B / 2) half++;
      }
      return { profit: win / sims, loseHalf: half / sims };
    }
    var model = sim(function (p) { return p.p; }), halfE = sim(function (p) { return (p.p + p.q) / 2; });
    var sum = function (f) { return parlays.reduce(function (a, x) { return a + f(x); }, 0); };
    var singles = picks.reduce(function (a, p) { return a + p.p * p.d - 1; }, 0) * r;
    var singlesHalf = picks.reduce(function (a, p) { return a + (p.p + p.q) / 2 * p.d - 1; }, 0) * r;
    return {
      parlays: B, stake: B, uses: uses, even: uses.every(function (u) { return u === r; }), maxPair: maxCo,
      avgEV: sum(function (x) { return x.ev; }) / B, avgEVHalf: sum(function (x) { return x.evHalf; }) / B,
      avgDec: sum(function (x) { return x.dec; }) / B, avgLegs: sum(function (x) { return x.legs.length; }) / B,
      expProfit: sum(function (x) { return x.ev; }), expProfitHalf: sum(function (x) { return x.evHalf; }),
      singles: { stake: n * r, exp: singles, expHalf: singlesHalf },
      model: model, half: halfE
    };
  }

  // The range of average returns reachable with these legs (all smallest vs all largest), for the target control.
  function reach(picks, kmin, kmax) {
    if (!picks.length) return null;
    var m = picks.reduce(function (a, p) { return a + p.p * p.d; }, 0) / picks.length;
    return { lo: Math.pow(m, kmin) - 1, hi: Math.pow(m, kmax) - 1 };
  }

  var api = { build: build, reach: reach, planSizes: planSizes };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.SGNLMaker = api;
})(this);
