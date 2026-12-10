"""Offline tests for the study/optimize layer of cst_runner (no CST needed).

A fake runner replaces the DE: set_parameter/rebuild/solve/export are stubbed,
everything else (scoring, manifests, resume, pattern search wiring) is the real
code path.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

SCRIPTS = os.environ.get("CST_SKILL_SCRIPTS") or str(Path(__file__).resolve().parents[1] / "scripts")
sys.path.insert(0, SCRIPTS)

import _stub  # noqa: E402

_stub.install()

import cst_opt as O  # noqa: E402
import cst_runner as R  # noqa: E402

FAILED = []


def check(name, cond, extra=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {extra}")
        FAILED.append(name)


class FakeRunner(R.CSTRunner):
    """Same public surface as CSTRunner, but the 'solver' is a parabola."""

    def __init__(self, root: Path):
        self.project_dir = Path(root)
        self.export_dir = self.project_dir / "Export"
        self.export_dir.mkdir(parents=True, exist_ok=True)
        self.project = None
        self.m = None
        self.de = None
        self._params = {"Lp": 10.0, "d": 14.0}
        self._solves = 0

    def set_parameter(self, name, value):
        self._params[name] = float(value)
        return self

    def rebuild(self):
        return self

    def number_of_params(self):
        return dict(self._params)

    def run_time_domain_solver(self, accuracy_db=-30, timeout=480):
        self._solves += 1
        return 0 if self._params.get("Lp") is not None and self._params["Lp"] < 0 else 1

    def export_result(self, tree_item, out_file, must_contain=None):
        l_p, d_p = self._params["Lp"], self._params["d"]
        s11 = -30.0 + 10.0 * ((l_p - 12.0) ** 2 + (d_p - 16.0) ** 2)
        p = Path(out_file)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("# fake export\n# 2.9 dB\n2.9 %.6f\n" % s11, encoding="utf-8")
        return True


root = Path(tempfile.mkdtemp(prefix="cst_study_"))
runner = FakeRunner(root)
goal = O.min_in_band("s11@2.9", 2.8, 3.0)

print("[parse_export / score_export]")
runner.export_result("1D Results\\S-Parameters\\S1,1", root / "Export" / "probe.txt")
freqs, vals, is_db = R.parse_export(root / "Export" / "probe.txt")
check("parse_export reads the frequency axis", freqs == [2.9])
check("parse_export recognises a dB curve", is_db is True)
check("score_export applies the goal", abs(R.score_export(root / "Export" / "probe.txt", goal) - 50.0) < 1e-9)

print("[run_study]")
designs = [
    {"Lp": 12.0, "d": 16.0},
    {"Lp": 10.0, "d": 14.0},
    {"Lp": 11.0, "d": 15.0},
]
res = runner.run_study(designs, goal, "1D Results\\S-Parameters\\S1,1",
                      str(root / "s11_L{Lp}_d{d}.txt"), resume=False)
check("run_study runs every design", res["n_ok"] == 3 and res["n_total"] == 3)
check("run_study picks the best design", res["best"]["params"]["Lp"] == 12.0
      and res["best"]["params"]["d"] == 16.0, str(res["best"]))
check("run_study writes the manifest", Path(res["manifest"]).exists())
man = json.loads(Path(res["manifest"]).read_text(encoding="utf-8"))
check("study manifest keeps the goal name", man["goal"] == "s11@2.9")
check("study manifest keeps all records", len(man["records"]) == 3)
check("study records carry the export path",
      all(Path(r["out_file"]).exists() for r in man["records"] if r["status"] == "ok"))

print("[run_study resume]")
solves_before = runner._solves
res2 = runner.run_study(designs, goal, "1D Results\\S-Parameters\\S1,1",
                        str(root / "s11_L{Lp}_d{d}.txt"), resume=True)
check("resume skips the completed designs", runner._solves == solves_before, f"{runner._solves} vs {solves_before}")
check("resume returns the same best", res2["best"]["params"]["Lp"] == 12.0)

print("[optimize]")
opt = runner.optimize({"Lp": 14.0, "d": 18.0}, {"Lp": 1.0, "d": 1.0}, goal,
                      "1D Results\\S-Parameters\\S1,1",
                      str(root / "opt_L{Lp:.2f}_d{d:.2f}.txt"),
                      bounds={"Lp": (10.0, 14.0), "d": (14.0, 20.0)},
                      max_evals=30, step_floor=0.25)
check("optimize converges near the true optimum",
      abs(opt["x"]["Lp"] - 12.0) <= 0.5, str(opt["x"]))
check("optimize logs every evaluation", len(opt["evaluations"]) >= 5)
check("optimize writes the manifest", Path(opt["manifest"]).exists())
oman = json.loads(Path(opt["manifest"]).read_text(encoding="utf-8"))
check("optimize manifest records the best", "best" in oman and oman["evals"] >= 5)
check("optimize never exceeded the budget", opt["evals"] <= 30)

print("[optimize de]")
opt_de = runner.optimize({"Lp": 14.0, "d": 18.0}, {"Lp": 1.0, "d": 1.0}, goal,
                         "1D Results\\S-Parameters\\S1,1",
                         str(root / "de_L{Lp:.2f}_d{d:.2f}.txt"),
                         bounds={"Lp": (10.0, 14.0), "d": (14.0, 20.0)},
                         max_evals=40, method="de", popsize=4, seed=7)
check("optimize(method='de') approaches the true optimum",
      abs(opt_de["x"]["Lp"] - 12.0) <= 0.6 and abs(opt_de["x"]["d"] - 16.0) <= 0.8,
      str(opt_de["x"]))
check("optimize(method='de') stays inside the budget", opt_de["evals"] <= 40)
deman = json.loads(Path(opt_de["manifest"]).read_text(encoding="utf-8"))
check("de manifest records the method", deman["method"] == "de")
check("de manifest records the best", "best" in deman)
try:
    runner.optimize({"Lp": 14.0}, {"Lp": 1.0}, goal, "1D Results\\S-Parameters\\S1,1",
                    str(root / "no_bounds_{Lp}.txt"), max_evals=2, method="de")
    check("optimize(method='de') demands bounds", False)
except ValueError:
    check("optimize(method='de') demands bounds", True)
try:
    runner.optimize({"Lp": 14.0}, {"Lp": 1.0}, goal, "1D Results\\S-Parameters\\S1,1",
                    str(root / "bad_method_{Lp}.txt"), max_evals=2, method="simplex")
    check("optimize rejects an unknown method", False)
except ValueError:
    check("optimize rejects an unknown method", True)

print("[manifest / provenance]")
env_backup = dict(os.environ)
os.environ["CST_IDEMPOTENT"] = "1"
try:
    prov = runner.manifest(root / "_run_manifest.json")
finally:
    os.environ.clear()
    os.environ.update(env_backup)
check("manifest records the skill version", prov["skill"]["version"] == R.__version__)
check("manifest records python and platform", "version" in prov["python"] and prov["platform"])
check("manifest records CST env switches", prov["env"].get("CST_IDEMPOTENT") == "1")
check("manifest is written to disk", (root / "_run_manifest.json").exists())
check("manifest schema is versioned", prov["schema"] == 1)

print("[context manager]")
cm_runner = FakeRunner(root / "cm")
with cm_runner as entered:
    check("with 返回 runner 自身", entered is cm_runner)
check("with 退出不抛异常（关工程/清 DE/放锁）", True)

print()
if FAILED:
    print(f"FAILED: {FAILED}")
    raise SystemExit(1)
print("ALL PASS (study)")
