"""Example 02 — a parameter study, scored, with a ledger you can resume.

Sweeps the inductive-iris slot width of the WR-90 model and records |S11| for
every design point.  Two things are being demonstrated:

1. `run_study()` writes a JSON ledger before and after every solve, so an
   interrupted study resumes instead of restarting, and every number in a paper
   table can be traced to a file and a design point.
2. A parameter must actually change the physics.  Slot width does — it moves
   |S11| by more than 10 dB across 5-12 mm, with the deepest match near 10 mm.
   (The iris's *z position* does not: |S11| magnitude is independent of where a
   discontinuity sits along a matched line — see `_wr90.py`.)

Run: ``python examples/02_study.py``   (~2 min per point)
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _wr90 as m  # noqa: E402
from cst_opt import min_in_band  # noqa: E402
from cst_runner import CSTRunner, cleanup_cst  # noqa: E402

SLOTS = [12.0, 10.0, 8.0, 6.0, 5.0]   # mm, wide → narrow
OUT_DIR = Path(__file__).resolve().parents[1] / "_out" / "study_wr90_slot"


def main() -> int:
    r = CSTRunner()
    try:
        r.new_project(OUT_DIR)
        m.build_iris(r, slot_mm=SLOTS[0])
        result = r.run_study(
            designs=[{m.PARAM_SLOT: s} for s in SLOTS],
            goal=min_in_band("S11_min", m.FMIN, m.FMAX),
            export_tree=m.TREE_S11,
            out_pattern=str(OUT_DIR / "Export" / "s11_slot{slot_w:.1f}.txt"),
        )
        rows = [rec for rec in result["records"] if rec.get("status") == "ok"]
        print("\nslot(mm)   |S11| (dB)")
        for rec in rows:
            print(f"{rec['params'][m.PARAM_SLOT]:7.1f}   {rec['score']:8.2f}")

        scores = [float(rec["score"]) for rec in rows]
        spread_db = (max(scores) - min(scores)) if scores else 0.0
        distinct = len({round(v, 2) for v in scores})
        best = result["best"]
        print(f"\nbest = {best['params'] if best else None} score={best['score'] if best else None}")
        print(f"score spread across designs = {spread_db:.2f} dB, distinct scores = {distinct}")

        ledger = json.loads(Path(result["manifest"]).read_text(encoding="utf-8"))
        # The claim being checked is "this parameter changes the physics", not
        # "the trend is monotonic" — it is not: the iris matches best near 10 mm.
        ok = (
            len(rows) == len(SLOTS)
            and spread_db >= 3.0
            and distinct == len(SLOTS)
            and best is not None
            and len(ledger["records"]) == len(SLOTS)
        )
        print("STUDY OK" if ok else "STUDY FAILED")
        return 0 if ok else 1
    finally:
        try:
            r.close(save=False)
        except Exception:
            pass
        cleanup_cst()


if __name__ == "__main__":
    sys.exit(main())
