"""Golden case: WR-90 two-port through-line (link check, ~2 min).

Checks the whole chain -- build, mesh, solve, export, verify -- plus the
physical sanity a matched guide must satisfy: |S11| well below the noise floor
and |S21| flat at 0 dB. Recorded numbers (this machine, CST 2025) are in
docs/VALIDATION.md section 1.

    python examples\\01_wr90_golden.py
"""
import sys

import _wr90
import cst_runner
from cst_runner import CSTRunner, cleanup_cst

EXPECT_POINTS = 1001
S11_CEILING_DB = -30.0      # a matched guide reflects almost nothing
S21_FLAT_DB = 0.10          # |S21| stays within +-0.1 dB of 0 over the band


def main() -> int:
    print(f"cst_runner {cst_runner.__version__} | CST {cst_runner.cst_version_string() or '(version unknown)'}")
    r = CSTRunner().new_project("golden_wr90")
    try:
        _wr90.build(r)
        cells = r.update_mesh()
        print(f"mesh cells: {cells}")
        rc = r.run_time_domain_solver(timeout=300)
        if rc != 1:
            print(f"FAIL solver returned {rc}")
            return 1
        r.save()   # verify_export 要离线打开工程，必须先落盘

        out11 = str(r.export_dir / "s11.txt")
        out21 = str(r.export_dir / "s21.txt")
        r.export_result(_wr90.TREE_S11, out11, must_contain="S1,1")
        r.export_result(_wr90.TREE_S21, out21, must_contain="S2,1")
        for out, tree in ((out11, _wr90.TREE_S11), (out21, _wr90.TREE_S21)):
            chk = r.verify_export(out, tree)
            if not chk["ok"]:
                print(f"FAIL verify_export {tree}: {chk.get('reason')} {chk.get('detail')}")
                return 1
            print(f"verify {tree}: {chk['points_file']}/{chk['points_result']} points, "
                  f"max|d|={chk['max_db_diff']} dB")

        f11, v11, db11 = cst_runner.parse_export(out11)
        f21, v21, db21 = cst_runner.parse_export(out21)
        worst_s11 = max(v11)
        s21_flat = max(v21) - min(v21)
        print(f"points={len(f11)} worst|S11|={worst_s11:.2f} dB "
              f"|S21| range=[{min(v21):.3f}, {max(v21):.3f}] dB")

        bad = []
        if len(f11) != EXPECT_POINTS:
            bad.append(f"S11 points {len(f11)} != {EXPECT_POINTS}")
        if len(f21) != EXPECT_POINTS:
            bad.append(f"S21 points {len(f21)} != {EXPECT_POINTS}")
        if worst_s11 > S11_CEILING_DB:
            bad.append(f"worst |S11| {worst_s11:.2f} > {S11_CEILING_DB}")
        if abs(max(v21)) > S21_FLAT_DB or abs(min(v21)) > S21_FLAT_DB:
            bad.append(f"|S21| leaves +-{S21_FLAT_DB} dB")
        if bad:
            print("FAIL " + "; ".join(bad))
            return 1

        r.manifest()
        print("GOLDEN OK")
        print(f"  mesh cells = {cells}")
        print(f"  worst |S11| = {worst_s11:.2f} dB (ceiling {S11_CEILING_DB})")
        print(f"  |S21| range = [{min(v21):.3f}, {max(v21):.3f}] dB (flat +-{S21_FLAT_DB})")
        return 0
    finally:
        cleanup_cst()


if __name__ == "__main__":
    sys.exit(main())
