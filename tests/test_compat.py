"""合版（2026-11-30）验证：旧版兼容开关 + connect_existing 接管清理。

不需要启动 CST：所有 CST 调用点都用假对象打桩。
"""
import importlib
import json
import os
import sys
import tempfile
from pathlib import Path

SCRIPTS = os.environ.get("CST_SKILL_SCRIPTS") or str(Path(__file__).resolve().parents[1] / "scripts")
WORK = Path(tempfile.mkdtemp(prefix="cst_compat_"))
LOCK = WORK / "compat.lock"
os.environ["CST_RUNNER_LOCK"] = str(LOCK)
sys.path.insert(0, SCRIPTS)

import _stub  # noqa: E402

_stub.install()

import cst_runner as R  # noqa: E402

FAILED = []


def check(name, cond, extra=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {extra}")
        FAILED.append(name)


def _raises(fn, exc=Exception):
    try:
        fn()
    except exc:
        return True
    return False


class FakeSolid:
    def __init__(self, owner):
        self.owner = owner

    def DoesExist(self, full_name):
        return str(full_name).split(":")[-1] in self.owner.shapes


class FakeM:
    def __init__(self):
        self.items = []
        self.shapes = set()
        self.params = {}
        self.rebuilds = 0
        self.Solid = FakeSolid(self)

    def add_to_history(self, name, code):
        self.items.append({"name": name, "contents": code})

    def _GetHistory(self):
        return {"list": list(self.items)}

    def full_history_rebuild(self):
        self.rebuilds += 1

    def StoreParameter(self, name, value):
        self.params[str(name)] = str(value)


def reload_runner(**env):
    for k, v in env.items():
        os.environ[k] = str(v)
    return importlib.reload(R)


def drop_lock():
    try:
        LOCK.unlink()
    except FileNotFoundError:
        pass


def fake_runner(mod):
    r = mod.CSTRunner()
    r.m = FakeM()
    r.export_dir = WORK
    r.calls = []
    r.set_parameter = lambda name, value: (r.calls.append(("param", value)), r)[1]
    r.rebuild = lambda: r
    r.run_time_domain_solver = lambda timeout=1200: (r.calls.append(("solve",)), 1)[1]
    r.export_result = lambda tree, out, must_contain=None: (
        Path(out).write_text("x", encoding="utf-8"), True)[1]
    return r


print("A. _env_on 语义")
check("未设置 -> 默认 True", R._env_on("CST_NO_SUCH_FLAG") is True)
for raw in ("0", "false", "NO", " off "):
    os.environ["CST_PROBE"] = raw
    check(f"{raw!r} -> False", R._env_on("CST_PROBE") is True and False or R._env_on("CST_PROBE") is False)
os.environ["CST_PROBE"] = "1"
check("'1' -> True", R._env_on("CST_PROBE") is True)

print("B. 默认幂等（CST_IDEMPOTENT 未设置）")
m1 = fake_runner(R)
m1.add_history("Add brick b1", "With Block\n.Name \"b1\"\nEnd With")
m1.add_history("Add brick b1", "With Block\n.Name \"b1\"\nEnd With")
check("同一段只进 history 一次", len(m1.m.items) == 1, m1.m.items)
check("拦下 1 条并记录", len(m1.duplicates_skipped) == 1, m1.duplicates_skipped)

print("B0. 空 history 不该误报警告")
import contextlib
import io

fresh = fake_runner(R)
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    fresh.add_history("Add brick b2", "With Block\n.Name \"b2\"\nEnd With")
check("新工程空 history 静默放行", "读不到 history" not in buf.getvalue(), buf.getvalue())
check("空 history 也真的追加", len(fresh.m.items) == 1, fresh.m.items)

print("C. 旧版行为（CST_IDEMPOTENT=0）")
R2 = reload_runner(CST_IDEMPOTENT="0")
m2 = fake_runner(R2)
check("开关读到 False", R2._IDEMPOTENT_ENABLED is False)
m2.add_history("Add brick b1", "With Block\n.Name \"b1\"\nEnd With")
m2.add_history("Add brick b1", "With Block\n.Name \"b1\"\nEnd With")
check("同一条确实追加两次", len(m2.m.items) == 2, m2.m.items)
check("没有拦任何一条", m2.duplicates_skipped == [])
R3 = reload_runner(CST_IDEMPOTENT="1")
check("恢复默认后开关为 True", R3._IDEMPOTENT_ENABLED is True)

print("D. 锁开关（CST_LOCK）")
SENTINEL = RuntimeError("STUB_REACHED")
R4 = reload_runner(CST_LOCK="1")
R4.interface.DesignEnvironment.new = lambda *a, **k: (_ for _ in ()).throw(SENTINEL)
drop_lock()
LOCK.write_text(json.dumps({"pid": os.getppid(), "started_at": "x", "project": "other-chain"}),
                encoding="utf-8")
try:
    R4.CSTRunner().new_project(WORK / "p_lock_on")
    check("CST_LOCK=1 被锁拦住", False)
except RuntimeError as e:
    check("CST_LOCK=1 被锁拦住", e is not SENTINEL, str(e)[:60])

R5 = reload_runner(CST_LOCK="0")
R5.interface.DesignEnvironment.new = lambda *a, **k: (_ for _ in ()).throw(SENTINEL)
try:
    R5.CSTRunner().new_project(WORK / "p_lock_off")
    check("CST_LOCK=0 不抢锁、直接走到 CST", False)
except RuntimeError as e:
    check("CST_LOCK=0 不抢锁、直接走到 CST", e is SENTINEL)
check("CST_LOCK=0 时锁文件仍是别人的", json.loads(LOCK.read_text(encoding="utf-8"))["project"] == "other-chain")
drop_lock()

print("E. connect_existing 接管清理（早期版本收尾语义）")
R6 = reload_runner(CST_LOCK="1")


class FakeProject:
    model3d = FakeM()

    def filename(self):
        return str(WORK / "existing.cst")


class FakeDE:
    def active_project(self):
        return FakeProject()


R6.interface.DesignEnvironment.connect_to_any = lambda *a, **k: FakeDE()
R6._de_pids = lambda: {4242}
R6._OWNED_PIDS.clear()
a = R6.CSTRunner().connect_existing()
check("adopt=True 把实例记进归属", a._owned_pids == {4242} and 4242 in R6._OWNED_PIDS)
R6._OWNED_PIDS.clear()
b = R6.CSTRunner().connect_existing(adopt=False)
check("adopt=False 不动归属", b._owned_pids == set() and R6._OWNED_PIDS == set())
R6._OWNED_PIDS.add(4242)
drop_lock()

print("F. 扫参 resume 默认值跟随 CST_SWEEP_RESUME")
man = WORK / "_sweep_L.json"
out1 = WORK / "s11_L1.txt"
out1.write_text("old", encoding="utf-8")
man.write_text(json.dumps({"parameter": "L", "started_at": "x", "updated_at": "x",
                           "points": [{"value": "1", "out_file": str(out1), "status": "ok", "at": "x"}]}),
               encoding="utf-8")

R7 = reload_runner(CST_SWEEP_RESUME="1")
r7 = fake_runner(R7)
r7.sweep_parameter("L", [1, 2], "1D Results\\S-Parameters\\S1,1", str(WORK / "s11_L{value}.txt"))
check("resume 开：第 1 点按账本跳过", [c for c in r7.calls if c[0] == "param"] == [("param", 2)], r7.calls)

man.write_text(json.dumps({"parameter": "L", "started_at": "x", "updated_at": "x",
                           "points": [{"value": "1", "out_file": str(out1), "status": "ok", "at": "x"}]}),
               encoding="utf-8")
R8 = reload_runner(CST_SWEEP_RESUME="0")
r8 = fake_runner(R8)
r8.sweep_parameter("L", [1, 2], "1D Results\\S-Parameters\\S1,1", str(WORK / "s11_L{value}.txt"))
check("resume 关（旧版）：两个点都真跑", [c for c in r8.calls if c[0] == "param"] == [("param", 1), ("param", 2)],
      r8.calls)

print("G. 建模自检 verify_model / assert_model")
r9 = fake_runner(R)
r9.get_parameters = lambda: {"W": "63", "Dp": "37.8"}
r9.shape_exists = lambda n: n in {"ground", "patch"}
check("缺参数与缺实体都能报出来",
      r9.verify_model(params=["W", "L"], solids=["ground", "probe"]) ==
      {"missing_params": ["L"], "missing_solids": ["probe"]},
      r9.verify_model(params=["W", "L"], solids=["ground", "probe"]))
try:
    r9.assert_model(params=["W"], solids=["probe"])
    raised = False
except RuntimeError as e:
    raised = "模型不完整" in str(e)
check("assert_model 缺实体抛 RuntimeError", raised)
check("参数名大小写不敏感", r9.verify_model(params=["w", "DP"], solids=["patch"]) ==
      {"missing_params": [], "missing_solids": []})
r9.shape_exists = lambda n: True
check("齐全时 assert_model 返回自身", r9.assert_model(params=["W"], solids=["ground"]) is r9)

print("H. offline read-back: verify_export")
WORK.mkdir(parents=True, exist_ok=True)
exp_h = WORK / "s11_fake_ok.txt"
exp_h.write_text(
    "        Frequency / GHz                S1,1/abs,dB\n"
    "----------------------------------------------------------------------\n"
    "                       1.0                      -3.0103\n"
    "                       2.0                     -10.0000\n",
    encoding="utf-8")
mag = lambda db: complex(10 ** (db / 20), 0.0)
r10 = fake_runner(R)
r10.project_dir = WORK / "proj"
r10.read_result_offline = lambda item, run_id=0: ([1.0, 2.0], [mag(-3.0103), mag(-10.0)])
v = r10.verify_export(exp_h, "1D Results\\S-Parameters\\S1,1")
check("identical curve -> ok", v["ok"] is True and v["max_db_diff"] <= 0.01, v)
check("reports point counts", v["points_file"] == 2 and v["points_result"] == 2, v)

r10.read_result_offline = lambda item, run_id=0: ([1.0, 2.0], [mag(-3.5), mag(-10.0)])
v = r10.verify_export(exp_h, "1D Results\\S-Parameters\\S1,1")
check("0.5 dB deviation -> rejected", v["ok"] is False and "dB" in v.get("reason", ""), v)

r10.read_result_offline = lambda item, run_id=0: ([1.0], [mag(-3.0103)])
v = r10.verify_export(exp_h, "1D Results\\S-Parameters\\S1,1")
check("truncated file -> rejected", v["ok"] is False and "\u70b9\u6570" in v.get("reason", ""), v)

r10.read_result_offline = lambda item, run_id=0: (_ for _ in ()).throw(FileNotFoundError("no .cst"))
v = r10.verify_export(exp_h, "1D Results\\S-Parameters\\S1,1")
check("unsaved project -> rejected with reason", v["ok"] is False and "no .cst" in v.get("reason", ""), v)

f, x = R._parse_ascii_1d(exp_h)
check("ascii parser skips headers", f == [1.0, 2.0] and abs(x[0] + 3.0103) < 1e-6, (f, x))
cx = R._to_complex_list({"real": [1.0], "imag": [2.0]})
check("dict ydata -> complex", cx == [complex(1.0, 2.0)], cx)
cx2 = R._to_complex_list([1.0, 2.0])
check("real list -> complex", cx2 == [complex(1.0, 0.0), complex(2.0, 0.0)], cx2)
exp_h.unlink()

print("K. analyze_curve：谐振点与 −10 dB 带宽（纯离线）")
def write_curve(path, rows, header="        Frequency / GHz                S1,1/abs,dB"):
    body = "\n".join(f"  {f:12.6f}  {v:14.6f}" for f, v in rows)
    path.write_text(header + "\n" + "-" * 60 + "\n" + body + "\n", encoding="utf-8")
    return path


c1 = WORK / "curve_band.txt"
write_curve(c1, [(4.0, -3.0), (4.5, -10.0), (5.0, -20.0), (5.5, -10.0), (6.0, -3.0)])
a = R.analyze_curve(c1)
check("finds the resonance", a["f_res_ghz"] == 5.0 and a["min_db"] == -20.0, a)
check("−10 dB crossings land on samples", a["band"] == (4.5, 5.5), a["band"])
check("bandwidth in MHz", a["bandwidth_mhz"] == 1000.0, a)
check("center derived from band", a["center_ghz"] == 5.0, a)

c1b = WORK / "curve_interp.txt"
write_curve(c1b, [(4.0, -5.0), (5.0, -20.0), (6.0, -5.0)])
b = R.analyze_curve(c1b)
lo, hi = b["band"]
check("interpolates between samples", abs(lo - 4.3333333333) < 1e-6 and abs(hi - 5.6666666667) < 1e-6, b["band"])
check("bandwidth from interpolation", abs(b["bandwidth_mhz"] - 1333.3333) < 1e-3, b)

c2 = WORK / "curve_flat.txt"
write_curve(c2, [(1.0, -3.0), (2.0, -5.0), (3.0, -2.0)])
a2 = R.analyze_curve(c2)
check("no crossing -> band None (not 0)", a2["band"] is None and a2["bandwidth_mhz"] is None, a2)
check("still reports the minimum", a2["min_db"] == -5.0 and a2["f_res_ghz"] == 2.0, a2)

c3 = WORK / "curve_unsorted.txt"
write_curve(c3, [(6.0, -3.0), (5.0, -20.0), (4.0, -3.0)])
a3 = R.analyze_curve(c3)
check("unsorted export still finds resonance", a3["f_res_ghz"] == 5.0 and a3["min_db"] == -20.0, a3)
check("band window restricts the search", R.analyze_curve(c1, band=(4.9, 6.0))["f_res_ghz"] == 5.0)
check("window with no data -> all None", R.analyze_curve(c1, band=(7.0, 9.0))["f_res_ghz"] is None)
check("reversed window -> ValueError", _raises(lambda: R.analyze_curve(c1, band=(6.0, 4.0))))
for p in (c1, c1b, c2, c3):
    p.unlink()

# ---- L. portable CST root detection (the v0.6.0 fix) ----------------------
import tempfile as _tempfile

fake_root = Path(_tempfile.mkdtemp(prefix="fake_cst_"))
(fake_root / "AMD64").mkdir()
saved_env = {k: os.environ.get(k) for k in ("CST_ROOT", "CST_STUDIO_ROOT")}
try:
    os.environ["CST_ROOT"] = str(fake_root)
    os.environ.pop("CST_STUDIO_ROOT", None)
    roots = R._cst_roots()
    check("CST_ROOT 优先且被采纳", roots and roots[0] == fake_root, roots[:2])
    check("探测结果全是目录", all(p.is_dir() for p in roots), roots[:2])

    os.environ["CST_STUDIO_ROOT"] = str(fake_root)
    check("旧变量名 CST_STUDIO_ROOT 也认", R._cst_roots()[0] == fake_root)

    os.environ["CST_ROOT"] = r"C:\definitely-no-cst-here"
    os.environ.pop("CST_STUDIO_ROOT", None)
    roots2 = R._cst_roots()
    check("不存在的 CST_ROOT 被忽略", all(str(p) != r"C:\definitely-no-cst-here" for p in roots2), roots2[:2])
finally:
    for k, v in saved_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    for child in sorted((fake_root / "AMD64").glob("*")):
        child.unlink()
    (fake_root / "AMD64").rmdir()
    fake_root.rmdir()

print("M. 多边形自动闭合 + 离线读的显式工程参数")
m_poly = fake_runner(R)
m_poly.add_polygon_extrude("plate", [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], 1.0)
points_entries = [i for i in m_poly.m.items if ".Point" in i["contents"]]
n_points = points_entries[0]["contents"].count(".Point") if points_entries else 0
check("4 个角点被补成 5 点（含闭合点）", n_points == 5, n_points)
check("少于 3 点直接 ValueError",
      _raises(lambda: m_poly.add_polygon_extrude("bad", [(0, 0, 0), (1, 0, 0)], 1.0), ValueError))

proj_dir = WORK / "offline_proj"
proj_dir.mkdir(exist_ok=True)
proj_cst = proj_dir / "offline_proj.cst"
proj_cst.write_bytes(b"stub")
bare = R.CSTRunner()
check("显式 .cst 路径可解析", bare._results_file(proj_cst) == proj_cst)
check("显式工程目录可解析", bare._results_file(proj_dir) == proj_cst)
check("没有当前工程时返回 None", bare._results_file() is None)

drop_lock()
print()
if FAILED:
    print("FAILED:", FAILED)
    sys.exit(1)
print("ALL PASS")
