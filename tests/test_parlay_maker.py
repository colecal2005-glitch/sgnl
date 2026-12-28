"""Parlay maker engine (web/maker.js): every pick carries the same units, never two legs from one game."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ENGINE = Path(__file__).resolve().parents[1] / "web" / "maker.js"
node = shutil.which("node")
pytestmark = pytest.mark.skipif(not node, reason="node isn't installed")

SCRIPT = """
const M = require(process.argv[1]);
const cases = JSON.parse(process.argv[2]);
const out = cases.map(c => {
  const r = M.build(c.picks, c.opt);
  if (r.error) return { error: r.error };
  return { uses: r.stats.uses, even: r.stats.even, maxPair: r.stats.maxPair, avgEV: r.stats.avgEV, reached: r.reached,
           parlays: r.parlays.map(p => p.legs), games: r.parlays.map(p => p.legs.map(i => c.picks[i].game)) };
});
console.log(JSON.stringify(out));
"""


def run(cases):
    r = subprocess.run([node, "-e", SCRIPT, str(ENGINE), json.dumps(cases)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def picks(n, games, edge=0.05):
    return [{"p": 0.5 + edge, "q": 0.5, "d": 1.91, "game": games[i % len(games)]} for i in range(n)]


def test_equal_exposure_no_same_game_no_repeats():
    cases = [{"picks": picks(10, "aabbcddefg"), "opt": {"r": r, "kmin": a, "kmax": b, "target": t, "seed": 3}}
             for r, a, b, t in ((1, 2, 3, 0.3), (3, 2, 4, 0.3), (6, 2, 5, 0.8), (12, 3, 4, 0.5))]
    for c, res in zip(cases, run(cases)):
        r = c["opt"]["r"]
        assert "error" not in res, res
        assert res["even"] and res["uses"] == [r] * 10                      # every pick in exactly r parlays
        assert all(len(set(g)) == len(g) for g in res["games"])            # never two legs from one game
        keys = [tuple(sorted(p)) for p in res["parlays"]]
        assert len(keys) == len(set(keys))                                 # no parlay twice
        assert all(c["opt"]["kmin"] <= len(p) <= c["opt"]["kmax"] for p in res["parlays"])


def test_hits_a_reachable_target():
    # Each leg returns 1.05 per $1: 2 legs ≈ +10%, 3 legs ≈ +16%, so +15% needs a mix
    res = run([{"picks": picks(12, "abcdefghijkl", edge=0.0497), "opt": {"r": 4, "kmin": 2, "kmax": 5, "target": 0.15, "seed": 1}}])[0]
    assert res["reached"] and abs(res["avgEV"] - 0.15) < 0.02


def test_refuses_what_cant_be_balanced():
    one_game = run([{"picks": picks(4, "a"), "opt": {"r": 2}}])[0]
    assert "one game" in one_game["error"]
    crowded = run([{"picks": picks(6, "aaaaab"), "opt": {"r": 2, "kmin": 2, "kmax": 2}}])[0]
    assert "error" in crowded
