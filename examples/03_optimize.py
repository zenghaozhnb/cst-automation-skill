"""Example 03 — derivative-free optimisation driven by real solves.

Maximises the reflection depth of the WR-90 iris over the slot width (a
one-dimensional pattern search for a start).  Why a hand-rolled search instead
of CST's built-in optimiser: the built-in one is configured through result
templates inside the project and has no Python surface — see
`references/optimization.md` for that recipe.  A pattern search needs only
`set_parameter` + solve + export, so it works on any project the runner can run.

Every evaluation lands in `_optimization.json` (parameters, score, file), so the
path to the optimum is auditable and re-runnable.

Run:        ``python examples/03_optimize.py``              (~2 min per evaluation)
Audit only: ``python examples/03_optimize.py --verify-only`` (re-checks a finished run)
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _wr90 as m  # noqa: E402
from cst_opt import min_in_band  # noqa: E402
from cst_runner import CSTRunner, cleanup_cst  # noqa: E402

OUT_DIR = Path(__file__).resolve().parents[1] / "_out" / "opt_wr90_slot"
MANIFEST = OUT_DIR / "Export" / "_optimization.json"
START = 9.0                      # mm
BOUNDS = {m.PARAM_SLOT: (2.0, 16.0)}
MAX_EVALS = 6                    # keep the demo under ~15 min


def report(ledger: dict, best_params: dict, best_score: float) -> bool:
    evals = [e for e in ledger.get("evaluations", []) if e.get("ok")]
    print("\neval  slot(mm)   |S11| (dB)")
    for i, e in enumerate(evals, 1):
        print(f"{i:4d}  {e['params'][m.PARAM_SLOT]:7.1f}   {e['score']:8.2f}")

    scores = [float(e["score"]) for e in evals]
    best_slot = float(best_params[m.PARAM_SLOT])
    improved = bool(scores) and min(scores) <= scores[0] + 1e-9
    ok = (
        len(evals) >= 3
        and improved
        and BOUNDS[m.PARAM_SLOT][0] <= best_slot <= BOUNDS[m.PARAM_SLOT][1]
        and abs(best_slot - best_params[m.PARAM_SLOT]) < 1e-9
    )
    print(f"\nbest slot = {best_slot:.2f} mm, score = {best_score:.2f} dB, "
          f"evals = {len(evals)}/{MAX_EVALS}")
    print("OPTIMIZE OK" if ok else "OPTIMIZE FAILED")
    return ok


def main() -> int:
    if "--verify-only" in sys.argv:
        ledger = json.loads(MANIFEST.read_text(encoding="utf-8"))
        best = ledger.get("best", {})
        return 0 if report(ledger, best.get("params", {}), float(best.get("score", 1e9))) else 1

    r = CSTRunner()
    try:
        r.new_project(OUT_DIR)
        m.build_iris(r, slot_mm=START)
        result = r.optimize(
            start={m.PARAM_SLOT: START},
            deltas={m.PARAM_SLOT: 2.0},
            goal=min_in_band("S11_min", m.FMIN, m.FMAX),
            export_tree=m.TREE_S11,
            out_pattern=str(OUT_DIR / "Export" / "s11_eval{i:02d}_slot{slot_w:.1f}.txt"),
            bounds=BOUNDS,
            max_evals=MAX_EVALS,
            step_floor=0.5,
        )
        ledger = json.loads(Path(result["manifest"]).read_text(encoding="utf-8"))
        return 0 if report(ledger, result["x"], float(result["score"])) else 1
    finally:
        try:
            r.close(save=False)
        except Exception:
            pass
        cleanup_cst()


if __name__ == "__main__":
    sys.exit(main())
