"""Optimization toolkit for CST design studies: goals, DOE, sensitivity, Pareto.

Pure standard library; imports nothing from CST.  Everything here operates on
plain numbers (frequency axis + result values), so it is unit-testable on any
platform and usable without CST running.

Typical flow::

    from cst_opt import summarize_s11, latin_hypercube, Goal, min_in_band

    s = summarize_s11(freqs, s11_db)          # min / resonance / -10 dB band
    designs = latin_hypercube(12, {"Lp": (10, 14), "d": (14, 20)}, seed=7)
    g = min_in_band("s11@3.0GHz", 2.90, 3.10)

Goal values are *scores*: lower is better by convention (the runner negates
"max"-style goals before handing them to CST).  ``Goal.direction`` records the
user-facing intent so tables and CST optimizer goals can be built correctly.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence

__all__ = [
    "Goal",
    "bandwidth_below",
    "bandwidth_below_db",
    "best_record",
    "design_table",
    "find_resonance",
    "full_factorial",
    "goal_value_at",
    "latin_hypercube",
    "load_manifest",
    "max_in_band",
    "min_in_band",
    "oat_points",
    "oat_sensitivity",
    "pareto_front",
    "pattern_search",
    "summarize_s11",
    "value_at",
    "value_at_goal",
]


# --------------------------------------------------------------------------- #
# interpolation and derived metrics
# --------------------------------------------------------------------------- #
def _check_axis(freqs: Sequence[float], values: Sequence[float]) -> None:
    if len(freqs) != len(values):
        raise ValueError(
            "frequency and value arrays differ in length: %d vs %d"
            % (len(freqs), len(values))
        )
    if len(freqs) < 2:
        raise ValueError("need at least two frequency points")


def value_at(freqs: Sequence[float], values: Sequence[float], f_ghz: float) -> float:
    """Linear interpolation of ``values`` at ``f_ghz`` (GHz); raises outside the axis."""
    _check_axis(freqs, values)
    if freqs[0] > freqs[-1]:                      # tolerate descending axes
        freqs = list(reversed(list(freqs)))
        values = list(reversed(list(values)))
    lo, hi = float(freqs[0]), float(freqs[-1])
    if not (lo <= f_ghz <= hi):
        raise ValueError(
            "frequency %.6g GHz is outside the result axis [%.6g, %.6g]"
            % (f_ghz, lo, hi)
        )
    if f_ghz == lo:
        return float(values[0])
    if f_ghz == hi:
        return float(values[-1])
    for i in range(1, len(freqs)):
        f1, f2 = float(freqs[i - 1]), float(freqs[i])
        if f1 <= f_ghz <= f2:
            t = 0.0 if f2 == f1 else (f_ghz - f1) / (f2 - f1)
            return float(values[i - 1]) + t * (float(values[i]) - float(values[i - 1]))
    raise ValueError("interpolation failed for %.6g GHz" % f_ghz)  # pragma: no cover


def find_resonance(freqs: Sequence[float], values: Sequence[float]) -> tuple[float, float]:
    """Return ``(f_ghz, value)`` of the minimum, refined by a parabola when possible.

    For an S11 curve the minimum is the resonance.  Parabolic refinement removes
    the "the grid says 2.88 so it must be 2.88" error of reading a discrete
    sweep: at 10 MHz steps it typically recovers a few MHz.
    """
    _check_axis(freqs, values)
    i = min(range(len(values)), key=lambda k: values[k])
    f, v = float(freqs[i]), float(values[i])
    if 0 < i < len(freqs) - 1:
        f0, f1, f2 = float(freqs[i - 1]), f, float(freqs[i + 1])
        v0, v1, v2 = float(values[i - 1]), v, float(values[i + 1])
        d = (f0 - f1) * (f0 - f2) * (f1 - f2)
        if d:
            a = (f2 * (v1 - v0) + f1 * (v0 - v2) + f0 * (v2 - v1)) / d
            b = (
                f2 * f2 * (v0 - v1)
                + f1 * f1 * (v2 - v0)
                + f0 * f0 * (v1 - v2)
            ) / d
            if a > 0:                             # convex → real minimum
                f_new = -b / (2 * a)
                if f0 < f_new < f2:
                    c = (
                        f1 * f2 * (f1 - f2) * v0
                        + f2 * f0 * (f2 - f0) * v1
                        + f0 * f1 * (f0 - f1) * v2
                    ) / d
                    v_new = a * f_new * f_new + b * f_new + c
                    return f_new, v_new
    return f, v


def bandwidth_below(
    freqs: Sequence[float], values: Sequence[float], level_db: float = -10.0
) -> tuple[float, float, float] | None:
    """Width (GHz), lower and upper crossing of ``values <= level_db``.

    Returns ``None`` when the curve never reaches the level.  Works on the
    contiguous segment around the minimum, which is what "the -10 dB band" means
    for a single-band antenna; multi-band curves need one call per band.
    """
    _check_axis(freqs, values)
    f = [float(x) for x in freqs]
    v = [float(x) for x in values]
    if f[0] > f[-1]:
        f, v = f[::-1], v[::-1]
    i = min(range(len(v)), key=lambda k: v[k])
    if v[i] > level_db:
        return None
    lo_i = i
    while lo_i > 0 and v[lo_i - 1] <= level_db:
        lo_i -= 1
    hi_i = i
    while hi_i < len(v) - 1 and v[hi_i + 1] <= level_db:
        hi_i += 1
    f_lo = _crossing(f, v, max(lo_i - 1, 0), lo_i, level_db)
    f_hi = _crossing(f, v, hi_i, min(hi_i + 1, len(v) - 1), level_db)
    if f_lo is None or f_hi is None:
        return None
    return f_hi - f_lo, f_lo, f_hi


def _crossing(
    freqs: Sequence[float], values: Sequence[float], i, j, level_db: float
) -> float | None:
    if i == j:
        return float(freqs[i])
    v1, v2 = float(values[i]), float(values[j])
    if v1 == v2:
        return float(freqs[j])
    t = (level_db - v1) / (v2 - v1)
    if not (0.0 <= t <= 1.0):
        return None
    return float(freqs[i]) + t * (float(freqs[j]) - float(freqs[i]))


def bandwidth_below_db(freqs, values, level_db: float = -10.0) -> float:
    """Just the width in GHz (0.0 when the curve never crosses ``level_db``)."""
    bw = bandwidth_below(freqs, values, level_db)
    return 0.0 if bw is None else bw[0]


def summarize_s11(
    freqs: Sequence[float], values: Sequence[float], level_db: float = -10.0
) -> dict:
    """One-dict summary of a return-loss curve (dB values, S11 in dB)."""
    _check_axis(freqs, values)
    f, v = find_resonance(freqs, values)
    bw = bandwidth_below(freqs, values, level_db)
    return {
        "min_db": round(float(min(values)), 3),
        "f_min_ghz": round(f, 5),
        "value_at_f_min_db": round(v, 3),
        "bandwidth_mhz": 0.0 if bw is None else round(bw[0] * 1000.0, 1),
        "f_lo_ghz": None if bw is None else round(bw[1], 5),
        "f_hi_ghz": None if bw is None else round(bw[2], 5),
        "level_db": level_db,
        "points": len(freqs),
    }


# --------------------------------------------------------------------------- #
# goals
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Goal:
    """A scalar objective evaluated on ``(freqs, values)``.

    ``direction`` is the *human* intent: ``"min"`` (smaller is better, e.g.
    |S11| in dB), ``"max"`` (larger is better, e.g. gain) or ``"target"``
    (closest to ``target``).  ``fn`` returns the raw physical quantity; the
    runner converts it to a score (see :meth:`score`).
    """

    name: str
    fn: Callable[[Sequence[float], Sequence[float]], float]
    direction: str = "min"
    target: float | None = None
    weight: float = 1.0
    unit: str = ""
    description: str = ""

    def evaluate(self, freqs: Sequence[float], values: Sequence[float]) -> float:
        return float(self.fn(freqs, values))

    def score(self, freqs: Sequence[float], values: Sequence[float]) -> float:
        """Normalized score, always minimized (weight already applied)."""
        raw = self.evaluate(freqs, values)
        if self.direction == "min":
            return raw * self.weight
        if self.direction == "max":
            return -raw * self.weight
        if self.direction == "target":
            if self.target is None:
                raise ValueError("goal %r has direction 'target' but no target" % self.name)
            return abs(raw - float(self.target)) * self.weight
        raise ValueError("unknown goal direction %r" % self.direction)


def min_in_band(name: str, f1_ghz: float, f2_ghz: float) -> Goal:
    """Minimum value inside ``[f1, f2]`` (use for |S11| in dB)."""

    def fn(freqs, values):
        pts = [(float(a), float(b)) for a, b in zip(freqs, values) if f1_ghz <= a <= f2_ghz]
        if not pts:
            raise ValueError("no result points inside [%g, %g] GHz" % (f1_ghz, f2_ghz))
        return min(p[1] for p in pts)

    return Goal(name, fn, direction="min", unit="dB",
                description="min |S11| in band %.3f-%.3f GHz" % (f1_ghz, f2_ghz))


def max_in_band(name: str, f1_ghz: float, f2_ghz: float) -> Goal:
    """Maximum value inside ``[f1, f2]``."""

    def fn(freqs, values):
        pts = [(float(a), float(b)) for a, b in zip(freqs, values) if f1_ghz <= a <= f2_ghz]
        if not pts:
            raise ValueError("no result points inside [%g, %g] GHz" % (f1_ghz, f2_ghz))
        return max(p[1] for p in pts)

    return Goal(name, fn, direction="max",
                description="max value in band %.3f-%.3f GHz" % (f1_ghz, f2_ghz))


def value_at_goal(name: str, f_ghz: float) -> Goal:
    """Value at a single frequency (use for |S11| at the design frequency)."""
    return Goal(
        name,
        lambda freqs, values: value_at(freqs, values, f_ghz),
        direction="min",
        unit="dB",
        description="value at %.4f GHz" % f_ghz,
    )


def bandwidth_goal(name: str, level_db: float = -10.0) -> Goal:
    """-10 dB bandwidth in GHz, maximized."""
    return Goal(
        name,
        lambda freqs, values: bandwidth_below_db(freqs, values, level_db),
        direction="max",
        unit="GHz",
        description="bandwidth below %.1f dB" % level_db,
    )


# --------------------------------------------------------------------------- #
# design of experiments
# --------------------------------------------------------------------------- #
def _bounds_ok(bounds: Mapping[str, tuple]) -> None:
    if not bounds:
        raise ValueError("bounds must not be empty")
    for k, b in bounds.items():
        if len(tuple(b)) != 2 or float(b[0]) >= float(b[1]):
            raise ValueError("bound for %r must be (low, high) with low < high" % k)


def latin_hypercube(
    n: int, bounds: Mapping[str, tuple], seed: int = 0
) -> list[dict]:
    """``n`` stratified samples: one point per stratum in every dimension.

    Deterministic for a given ``seed`` so a DOE can be re-run and audited.
    """
    if n < 1:
        raise ValueError("n must be >= 1")
    _bounds_ok(bounds)
    rng = random.Random(seed)
    keys = list(bounds.keys())
    strata = {k: list(range(n)) for k in keys}
    for k in keys:
        rng.shuffle(strata[k])
    out = []
    for i in range(n):
        point = {}
        for k in keys:
            lo, hi = (float(x) for x in bounds[k])
            frac = (strata[k][i] + rng.random()) / n
            point[k] = lo + frac * (hi - lo)
        out.append(point)
    return out


def full_factorial(levels: Mapping[str, Sequence[float]]) -> list[dict]:
    """Cartesian product of per-parameter levels, in a stable order."""
    if not levels:
        raise ValueError("levels must not be empty")
    keys = list(levels.keys())
    out: list[dict] = [{}]
    for k in keys:
        vals = [float(v) for v in levels[k]]
        if not vals:
            raise ValueError("parameter %r has no levels" % k)
        out = [dict(d, **{k: v}) for d in out for v in vals]
    return out


def oat_points(
    center: Mapping[str, float],
    deltas: Mapping[str, float],
    include_center: bool = True,
) -> list[dict]:
    """One-at-a-time design: centre, then ``centre ± delta`` per parameter.

    The classic screen before spending solver time on a DOE: it answers "which
    knob actually moves the objective, and in which direction".
    """
    if set(center) != set(deltas):
        raise ValueError("center and deltas must have identical parameter names")
    c = {k: float(v) for k, v in center.items()}
    pts = [dict(c)] if include_center else []
    for k in c:
        d = float(deltas[k])
        if d <= 0:
            raise ValueError("delta for %r must be > 0" % k)
        pts.append(dict(c, **{k: c[k] + d}))
        pts.append(dict(c, **{k: c[k] - d}))
    return pts


def oat_sensitivity(
    records: Sequence[Mapping], reference: Mapping[str, float], score_key: str = "score"
) -> list[dict]:
    """Per-parameter effect from one-at-a-time records.

    Each record needs ``{"params": {...}, "score": float}``.  For every parameter
    we locate the runs that differ from the reference only in that parameter and
    report ``(score_plus - score_minus) / (2 * delta)``: signed, per-unit.  A
    positive slope means increasing the parameter makes the score worse
    (score is always "lower is better").
    """
    ref = {k: float(v) for k, v in reference.items()}
    out = []
    for k, v0 in ref.items():
        plus = minus = None
        for rec in records:
            params = rec.get("params") or {}
            if set(params) != set(ref):
                continue
            if any(abs(float(params[o]) - ref[o]) > 1e-12 for o in ref if o != k):
                continue
            pv = float(params[k])
            if plus is None and pv > v0:
                plus = (pv, float(rec[score_key]))
            elif minus is None and pv < v0:
                minus = (pv, float(rec[score_key]))
        if plus and minus and plus[0] != minus[0]:
            slope = (plus[1] - minus[1]) / (plus[0] - minus[0])
            out.append(
                {
                    "parameter": k,
                    "reference": v0,
                    "low": minus[0],
                    "high": plus[0],
                    "score_low": round(minus[1], 6),
                    "score_high": round(plus[1], 6),
                    "slope_per_unit": round(slope, 6),
                    "direction": "worse-when-up" if slope > 0 else "better-when-up",
                }
            )
    out.sort(key=lambda r: -abs(r["slope_per_unit"]))
    return out


# --------------------------------------------------------------------------- #
# selection and reporting
# --------------------------------------------------------------------------- #
def _dominates(a: Mapping, b: Mapping, objectives: Sequence[tuple[str, str]]) -> bool:
    better_or_equal = True
    strictly_better = False
    for key, direction in objectives:
        va, vb = float(a[key]), float(b[key])
        if direction == "min":
            if va > vb:
                better_or_equal = False
                break
            strictly_better = strictly_better or va < vb
        else:
            if va < vb:
                better_or_equal = False
                break
            strictly_better = strictly_better or va > vb
    return better_or_equal and strictly_better


def pareto_front(
    records: Sequence[Mapping], objectives: Sequence[tuple[str, str]]
) -> list[Mapping]:
    """Non-dominated records for ``objectives=[("s11_db","min"), ("gain_dbi","max")]``."""
    if not objectives:
        raise ValueError("objectives must not be empty")
    front = []
    for rec in records:
        if not all(k in rec for k, _ in objectives):
            continue
        if not any(_dominates(other, rec, objectives) for other in records if other is not rec):
            front.append(rec)
    return front


def best_record(
    records: Sequence[Mapping], key: str = "score", direction: str = "min"
) -> Mapping | None:
    usable = [r for r in records if key in r and r[key] is not None]
    if not usable:
        return None
    pick = min if direction == "min" else max
    return pick(usable, key=lambda r: float(r[key]))


def design_table(records: Sequence[Mapping], columns: Sequence[str] | None = None) -> str:
    """Markdown table: one row per design, params flattened into their own columns."""
    if not records:
        return "| (no designs) |"
    cols = list(columns) if columns else sorted({k for r in records for k in r})
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for rec in records:
        cells = []
        for c in cols:
            v = rec.get(c)
            cells.append("" if v is None else (("%.6g" % v) if isinstance(v, float) else str(v)))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def load_manifest(path: str | Path) -> list[dict]:
    """Read a sweep manifest (``_sweep_<parameter>.json``) into a list of rows."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    runs = data.get("runs", data) if isinstance(data, dict) else data
    if isinstance(runs, dict):
        return [dict(v, value=k) for k, v in runs.items()]
    return [dict(r) for r in runs]


# --------------------------------------------------------------------------- #
# derivative-free search (our own loop, no CST optimizer / templates needed)
# --------------------------------------------------------------------------- #
def pattern_search(
    evaluate: Callable[[dict], float],
    x0: Mapping[str, float],
    deltas: Mapping[str, float],
    bounds: Mapping[str, tuple] | None = None,
    max_evals: int = 40,
    step_floor: float = 0.2,
    shrink: float = 0.5,
    cache: dict | None = None,
) -> dict:
    """Greedy coordinate pattern search on a scalar (lower-is-better) objective.

    This is the search we can *guarantee* works with any CST version: it only
    calls ``evaluate`` (one solver run per point), never touches CST's built-in
    optimizer or its result templates.  Compass search with step halving —
    robust for the noisy, expensive objectives of EM simulation, and re-runnable
    because every evaluation is logged with its parameters.

    - ``evaluate(design) -> float``; exceptions propagate (a failed solve is not
      a score)
    - steps shrink by ``shrink`` when no direction improves; stops when every
      step is below ``step_floor`` (in parameter units) or ``max_evals`` is hit
    - ``cache`` (dict) is honoured and filled, so repeated points cost nothing
    """
    if max_evals < 1:
        raise ValueError("max_evals must be >= 1")
    keys = list(x0.keys())
    if set(keys) != set(deltas):
        raise ValueError("x0 and deltas must have identical parameter names")
    bounds = dict(bounds or {})

    def _clip(k: str, v: float) -> float:
        if k in bounds:
            lo, hi = (float(x) for x in bounds[k])
            return min(max(v, lo), hi)
        return v

    def _key(p: Mapping[str, float]) -> tuple:
        return tuple(round(float(p[k]), 12) for k in keys)

    memo = cache if cache is not None else {}
    history: list[dict] = []
    used = [0]

    def _eval(p: Mapping[str, float], tag: str) -> float:
        p = {k: _clip(k, float(p[k])) for k in keys}
        k = _key(p)
        if k in memo:
            return memo[k]
        score = float(evaluate(p))
        memo[k] = score
        used[0] += 1
        history.append({"params": dict(p), "score": score, "tag": tag})
        return score

    x = {k: _clip(k, float(x0[k])) for k in keys}
    steps = {k: float(deltas[k]) for k in keys}
    best = _eval(x, "start")
    while used[0] < max_evals and max(steps.values()) >= step_floor:
        improved = False
        for k in keys:
            for sign in (1.0, -1.0):
                if used[0] >= max_evals:
                    break
                cand = dict(x)
                cand[k] = _clip(k, x[k] + sign * steps[k])
                if abs(cand[k] - x[k]) < 1e-12:
                    continue          # clipped onto the boundary, no new point
                score = _eval(cand, f"{k}{'+' if sign > 0 else '-'}")
                if score < best - 1e-12:
                    best, x, improved = score, cand, True
                    break             # greedy: move now, keep this step size
            if improved:
                break
        if not improved:
            steps = {k: s * shrink for k, s in steps.items()}
    return {
        "x": dict(x),
        "score": best,
        "evals": used[0],
        "history": history,
        "steps": dict(steps),
        "converged": max(steps.values()) < step_floor,
    }


def differential_evolution(
    evaluate: Callable[[dict], float],
    bounds: Mapping[str, tuple],
    *,
    popsize: int = 5,
    max_evals: int = 40,
    F: float = 0.7,
    CR: float = 0.9,
    seed: int = 0,
    cache: dict | None = None,
) -> dict:
    """DE/rand/1/bin on a box-constrained, lower-is-better objective.

    Why this next to ``pattern_search``: compass search walks one axis at a time
    and stalls on a narrow, rotated valley (common when two dimensions trade off,
    e.g. patch length against feed inset).  Differential evolution moves whole
    vectors, so it escapes those valleys with the same black-box interface —
    ``evaluate(design) -> float``, one solver run per point.

    - ``bounds``: **required** — ``{name: (lo, hi)}``; DE needs a box
    - ``popsize``: individuals per generation (>= 3; 5 is a good default)
    - ``F``: differential weight, ``CR``: crossover rate (0.7/0.9 are the
      literature defaults for 2–10 dimensions)
    - ``max_evals``: hard cap on real evaluations — the budget you can afford
    - ``seed``: fixed by default, so a run is reproducible given the same
      objective; every point is logged with its generation tag
    - ``cache`` (dict) is honoured, so a point seen twice costs nothing

    Returns ``{"x", "score", "evals", "history", "generations", "converged"}``.
    ``converged`` is always ``False``: DE has no step floor, the honest stop
    condition is the evaluation budget.
    """
    import random

    if max_evals < 1:
        raise ValueError("max_evals must be >= 1")
    if popsize < 3:
        raise ValueError("popsize must be >= 3")
    keys = list(bounds)
    if not keys:
        raise ValueError("bounds 不能为空")
    lo = {k: float(bounds[k][0]) for k in keys}
    hi = {k: float(bounds[k][1]) for k in keys}
    for k in keys:
        if hi[k] <= lo[k]:
            raise ValueError(f"bounds 上界必须大于下界: {k}")

    memo = cache if cache is not None else {}
    history: list[dict] = []
    used = [0]
    rng = random.Random(seed)

    def _clip(p: Mapping[str, float]) -> dict:
        return {k: min(max(float(p[k]), lo[k]), hi[k]) for k in keys}

    def _key(p: Mapping[str, float]) -> tuple:
        return tuple(round(float(p[k]), 12) for k in keys)

    def _eval(p: Mapping[str, float], tag: str) -> float:
        p = _clip(p)
        k = _key(p)
        if k in memo:
            return memo[k]
        score = float(evaluate(p))
        memo[k] = score
        used[0] += 1
        history.append({"params": dict(p), "score": score, "tag": tag})
        return score

    pop = []
    for _ in range(popsize):
        if used[0] >= max_evals:
            break
        ind = {k: rng.uniform(lo[k], hi[k]) for k in keys}
        pop.append({"x": ind, "score": _eval(ind, "init")})
    pop.sort(key=lambda d: d["score"])
    best = {"x": dict(pop[0]["x"]), "score": pop[0]["score"]}
    generations = 0

    # A population smaller than 4 cannot donate three distinct vectors; with a
    # budget that small, "the best of a random sample" is the honest answer.
    while used[0] < max_evals and len(pop) >= 4:
        generations += 1
        for i in range(len(pop)):
            if used[0] >= max_evals:
                break
            donors = rng.sample([j for j in range(len(pop)) if j != i], 3)
            a, b, c = (pop[j] for j in donors)
            mutant = _clip({k: a["x"][k] + F * (b["x"][k] - c["x"][k]) for k in keys})
            jrand = rng.randrange(len(keys))
            trial = {}
            for n, k in enumerate(keys):
                take = rng.random() < CR or n == jrand
                trial[k] = mutant[k] if take else pop[i]["x"][k]
            score = _eval(trial, f"gen{generations}")
            if score < pop[i]["score"] - 1e-12:
                pop[i] = {"x": trial, "score": score}
        pop.sort(key=lambda d: d["score"])
        if pop[0]["score"] < best["score"] - 1e-12:
            best = {"x": dict(pop[0]["x"]), "score": pop[0]["score"]}

    return {
        "x": dict(best["x"]),
        "score": best["score"],
        "evals": used[0],
        "history": history,
        "generations": generations,
        "converged": False,
    }


def goal_value_at(name: str, f_ghz: float, direction: str = "min") -> Goal:
    """Value at one frequency with an explicit direction (max-style goals)."""
    return Goal(
        name,
        lambda freqs, values: value_at(freqs, values, f_ghz),
        direction=direction,
        description="value at %.4f GHz (%s)" % (f_ghz, direction),
    )
