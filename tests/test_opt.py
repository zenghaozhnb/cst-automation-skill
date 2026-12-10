"""Offline tests for cst_opt.py — goals, DOE, sensitivity, Pareto, reporting.

No CST, no network, no solver: everything is plain numbers.
"""
import json
import math
import os
import sys
import tempfile
from pathlib import Path

SCRIPTS = os.environ.get("CST_SKILL_SCRIPTS") or str(Path(__file__).resolve().parents[1] / "scripts")
sys.path.insert(0, SCRIPTS)

import cst_opt as O  # noqa: E402

FAILED = []


def check(name, cond, extra=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {extra}")
        FAILED.append(name)


def close(a, b, tol=1e-9):
    return abs(float(a) - float(b)) <= tol


print("[interpolation]")
F = [1.0, 2.0, 3.0]
V = [-3.0, -7.0, -1.0]
check("value_at returns an endpoint exactly", close(O.value_at(F, V, 1.0), -3.0))
check("value_at interpolates linearly", close(O.value_at(F, V, 1.5), -5.0))
check("value_at handles a descending axis", close(O.value_at(F[::-1], V[::-1], 2.5), -4.0))
try:
    O.value_at(F, V, 9.0)
    check("value_at rejects out-of-axis frequencies", False, "no exception")
except ValueError as e:
    check("value_at rejects out-of-axis frequencies", "outside" in str(e))

print("[resonance]")
grid = [2.80 + 0.01 * i for i in range(31)]
f_true, v_true = 2.9123, -27.4
vals = [v_true + 900.0 * (f - f_true) ** 2 for f in grid]
f0, v0 = O.find_resonance(grid, vals)
check("parabolic refinement beats the grid step", abs(f0 - f_true) < 0.0006, f"got {f0:.5f}")
check("refined value is at or below the sampled minimum", v0 <= min(vals) + 1e-9)

print("[bandwidth]")
fb = [0.0, 1.0, 2.0, 3.0, 4.0]
vb = [0.0, -5.0, -15.0, -5.0, 0.0]
bw = O.bandwidth_below(fb, vb, -10.0)
check("bandwidth returns width/edges", bw is not None and close(bw[0], 1.0) and close(bw[1], 1.5) and close(bw[2], 2.5))
check("bandwidth_below_db returns 0.0 when never crossing",
      O.bandwidth_below_db([1.0, 2.0], [-1.0, -2.0], -10.0) == 0.0)
check("summarize_s11 reports min/resonance/band",
      (lambda s: close(s["min_db"], -15.0) and close(s["f_min_ghz"], 2.0) and close(s["bandwidth_mhz"], 1000.0))(O.summarize_s11(fb, vb)))

print("[goals]")
g = O.min_in_band("s11", 1.0, 3.0)
check("min_in_band picks the band minimum", close(g.evaluate(fb, vb), -15.0))
check("min goal score is the raw value", close(g.score(fb, vb), -15.0))
gmax = O.max_in_band("g", 0.0, 4.0)
check("max goal is negated for minimization", close(gmax.score(fb, vb), -max(vb)))
gt = O.Goal("t", lambda f, v: 7.0, direction="target", target=5.0)
check("target goal scores absolute distance", close(gt.score(fb, vb), 2.0))
check("value_at_goal evaluates at one frequency", close(O.value_at_goal("s", 2.0).evaluate(fb, vb), -15.0))
check("bandwidth_goal maximises width", O.bandwidth_goal("bw").direction == "max")
try:
    O.Goal("bad", lambda f, v: 0.0, direction="target").score(fb, vb)
    check("target goal without a target raises", False)
except ValueError:
    check("target goal without a target raises", True)

print("[DOE]")
bounds = {"Lp": (10.0, 14.0), "d": (14.0, 20.0)}
pts = O.latin_hypercube(8, bounds, seed=3)
check("LHS returns the requested count", len(pts) == 8)
check("LHS is deterministic for a seed", pts == O.latin_hypercube(8, bounds, seed=3))
strata = {}
for k, (lo, hi) in bounds.items():
    idx = sorted(int((p[k] - lo) / (hi - lo) * 8) for p in pts)
    strata[k] = idx
check("LHS covers every stratum in each dimension",
      all(strata[k] == list(range(8)) for k in bounds), str(strata))
check("LHS stays inside bounds",
      all(lo <= p[k] <= hi for p in pts for k, (lo, hi) in bounds.items()))
try:
    O.latin_hypercube(3, {"x": (1.0, 1.0)})
    check("LHS rejects empty bounds", False)
except ValueError:
    check("LHS rejects empty bounds", True)

ff = O.full_factorial({"a": [1, 2], "b": [10, 20, 30]})
check("full factorial has the product of levels", len(ff) == 6)
check("full factorial keeps the first level first", ff[0] == {"a": 1.0, "b": 10.0})

print("[sensitivity]")
center = {"x": 1.0, "y": 1.0}
pts = O.oat_points(center, {"x": 1.0, "y": 1.0})
check("OAT has centre + 2 per parameter", len(pts) == 5)
recs = [
    {"params": {"x": 1.0, "y": 1.0}, "score": 5.0},
    {"params": {"x": 2.0, "y": 1.0}, "score": 4.0},
    {"params": {"x": 0.0, "y": 1.0}, "score": 8.0},
    {"params": {"x": 1.0, "y": 2.0}, "score": 5.5},
    {"params": {"x": 1.0, "y": 0.0}, "score": 6.0},
]
sens = O.oat_sensitivity(recs, center)
check("sensitivity ranks by |slope|", sens[0]["parameter"] == "x", str(sens))
check("sensitivity slope sign is correct", close(sens[0]["slope_per_unit"], -2.0))
check("sensitivity marks improving direction", sens[0]["direction"] == "better-when-up")
check("sensitivity covers every parameter", {r["parameter"] for r in sens} == {"x", "y"})

print("[selection]")
records = [
    {"id": "a", "s11_db": -20.0, "gain_dbi": 9.0},
    {"id": "b", "s11_db": -25.0, "gain_dbi": 8.0},
    {"id": "c", "s11_db": -15.0, "gain_dbi": 10.0},
    {"id": "dominated", "s11_db": -10.0, "gain_dbi": 5.0},
]
front = O.pareto_front(records, [("s11_db", "min"), ("gain_dbi", "max")])
ids = {r["id"] for r in front}
check("pareto keeps the trade-off designs", ids == {"a", "b", "c"}, str(ids))
check("pareto drops the dominated design", "dominated" not in ids)
check("best_record minimizes by default",
      O.best_record([{"score": 3}, {"score": 1}])["score"] == 1)
check("best_record maximizes on request",
      O.best_record([{"score": 3}, {"score": 1}], direction="max")["score"] == 3)

print("[search]")
quad = lambda p: (p["a"] - 2.0) ** 2 + (p["b"] - 3.0) ** 2
cache = {}
res = O.pattern_search(quad, {"a": 0.0, "b": 0.0}, {"a": 2.0, "b": 2.0},
                       bounds={"a": (0.0, 5.0), "b": (0.0, 5.0)},
                       max_evals=40, step_floor=0.1, cache=cache)
check("pattern_search reaches the quadratic minimum",
      abs(res["x"]["a"] - 2.0) < 0.05 and abs(res["x"]["b"] - 3.0) < 0.05, str(res["x"]))
check("pattern_search reports a score", res["score"] < 0.01, str(res["score"]))
check("pattern_search logs every real evaluation",
      len(res["history"]) == len(cache) and res["evals"] == len(res["history"]))
check("pattern_search respects the evaluation budget", res["evals"] <= 40)
res2 = O.pattern_search(quad, {"a": 0.0, "b": 0.0}, {"a": 2.0, "b": 2.0},
                        max_evals=3)
check("pattern_search stops at max_evals", res2["evals"] <= 3)
try:
    O.pattern_search(quad, {"a": 0.0}, {"b": 1.0})
    check("pattern_search validates parameter names", False)
except ValueError:
    check("pattern_search validates parameter names", True)

print("[differential evolution]")
quad = lambda p: (p["a"] - 2.0) ** 2 + 2.0 * (p["b"] - 3.0) ** 2          # noqa: E731
box = {"a": (0.0, 5.0), "b": (0.0, 5.0)}
de = O.differential_evolution(quad, box, popsize=6, max_evals=200, seed=1)
check("differential_evolution reaches the quadratic minimum",
      abs(de["x"]["a"] - 2.0) < 0.05 and abs(de["x"]["b"] - 3.0) < 0.05, str(de["x"]))
check("differential_evolution respects the evaluation budget", de["evals"] <= 200)
check("differential_evolution logs every real evaluation",
      len(de["history"]) == de["evals"])
check("differential_evolution is deterministic for a fixed seed",
      O.differential_evolution(quad, box, popsize=6, max_evals=200, seed=1) == de)
check("differential_evolution honours a caller cache",
      len(O.differential_evolution(quad, box, popsize=6, max_evals=200, seed=1,
                                   cache=dict())["history"]) == 200)
tiny = O.differential_evolution(quad, box, max_evals=3)
check("differential_evolution survives a budget below the population", tiny["evals"] <= 3)
try:
    O.differential_evolution(quad, {"a": (5.0, 0.0)})
    check("differential_evolution validates bounds", False)
except ValueError:
    check("differential_evolution validates bounds", True)
try:
    O.differential_evolution(quad, box, popsize=2)
    check("differential_evolution validates popsize", False)
except ValueError:
    check("differential_evolution validates popsize", True)

print("[reporting]")
tbl = O.design_table([{"Lp": 12.0, "s11_db": -20.5}], ["Lp", "s11_db"])
check("design_table emits a markdown table", tbl.startswith("| Lp | s11_db |"))
manifest = {
    "param": "d",
    "runs": {
        "14.0": {"file": "out/d14/s11.txt", "status": "ok"},
        "16.0": {"file": "out/d16/s11.txt", "status": "failed"},
    },
}
tmp = Path(tempfile.mkdtemp(prefix="cst_opt_")) / "m.json"
tmp.write_text(json.dumps(manifest), encoding="utf-8")
rows = O.load_manifest(tmp)
check("load_manifest flattens the runs dict", len(rows) == 2)
check("load_manifest keeps the swept value", {r["value"] for r in rows} == {"14.0", "16.0"})
check("load_manifest keeps status", {r["status"] for r in rows} == {"ok", "failed"})

print()
if FAILED:
    print(f"FAILED: {FAILED}")
    raise SystemExit(1)
print("ALL PASS (cst_opt)")
