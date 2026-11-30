"""④ 幂等 / ⑤ 扫参账本 —— 不启动 CST 的离线验证。"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import _stub  # noqa: E402

_stub.install()

import cst_runner as R  # noqa: E402

WORK = Path(tempfile.mkdtemp(prefix="cst_idem_"))


class FakeSolid:
    def __init__(self, owner):
        self.owner = owner

    def DoesExist(self, full_name):
        return str(full_name).split(":")[-1] in self.owner.shapes


class FakeM:
    """只实现 runner 用到的那几个调用。"""

    def __init__(self):
        self.items = []
        self.shapes = set()
        self.rebuilds = 0
        self.Solid = FakeSolid(self)
        self.broken_history = False

    def add_to_history(self, name, code):
        self.items.append({"name": name, "contents": code})

    def _GetHistory(self):
        if self.broken_history:
            raise RuntimeError("COM 掉了")
        return {"list": list(self.items)}

    def full_history_rebuild(self):
        self.rebuilds += 1


def new_runner(m=None):
    r = object.__new__(R.CSTRunner)
    r.m = m or FakeM()
    r.de = None
    r.project = None
    r.project_dir = WORK
    r.export_dir = WORK
    r.force_lock = True
    r._owned_pids = set()
    r._applied = set()
    r.duplicates_skipped = []
    r._hist_warned = False
    return r


fails = []


def check(label, cond, extra=""):
    print(("ok   " if cond else "FAIL ") + label + (f"  [{extra}]" if extra else ""))
    if not cond:
        fails.append(label)


# ---------------------------------------------------------------- ④ 幂等
print("\n== ④ add_history 幂等 ==")
r = new_runner()
r.add_history("Add brick a", "With Brick\n .Name (\"a\")\nEnd With")
r.add_history("Add brick a", "With Brick\n  .Name (\"a\")  \nEnd With")  # 只差空白
check("同一段 history 第二次被跳过", len(r.m.items) == 1, f"items={len(r.m.items)}")
check("跳过记录进 duplicates_skipped", len(r.duplicates_skipped) == 1, r.duplicates_skipped)

r.add_history("Add brick a", "With Brick\n .Name (\"a\")\n .Xrange (0,1)\nEnd With")
check("同名但代码不同 -> 照常追加", len(r.m.items) == 2)

r.add_history("Add brick a", "With Brick\n .Name (\"a\")\nEnd With", on_duplicate="allow")
check("on_duplicate='allow' 叠第二份（旧行为）", len(r.m.items) == 3)

try:
    r.add_history("x", "y", on_duplicate="nope")
    check("非法 on_duplicate 抛 ValueError", False)
except ValueError:
    check("非法 on_duplicate 抛 ValueError", True)

# shape 守卫：history 里没有，但几何已在
r2 = new_runner()
r2.m.shapes.add("brick9")
r2.add_brick("brick9", (0, 0, 0), (1, 1, 1))
check("几何已存在 -> 不追加 history", len(r2.m.items) == 0, f"items={len(r2.m.items)}")
check("跳过原因写明几何已存在", "几何 brick9 已存在" in r2.duplicates_skipped[0], r2.duplicates_skipped)

# history 读不到时退化为进程内去重
r3 = new_runner()
r3.m.broken_history = True
r3._GetHistory = None
r3.add_history("H", "code")
r3.add_history("H", "code")
check("history 不可读 -> 进程内去重仍生效", len(r3.m.items) == 1, f"items={len(r3.m.items)}")

# 真实重跑场景：整段 build 跑两遍
print("\n== ④ 重跑整段 build ==")


def build(runner):
    runner.add_brick("wr90_body", (-11.43, -5.08, 0), (11.43, 5.08, 30))
    runner.add_cylinder("probe", (0, 0, 15), 1.0, 5.0)
    runner.add_history("Set frange", "/With FDSolver", rebuild=False)


rb = new_runner()
build(rb)
first = len(rb.m.items)
build(rb)
check("第二遍 build 不再新增 history（第一次 %d 条）" % first, len(rb.m.items) == first,
      f"第二次后 {len(rb.m.items)} 条")
check("第二遍拦下 3 条", len(rb.duplicates_skipped) == 3, rb.duplicates_skipped)

# ---------------------------------------------------------------- ⑤ 扫参账本
print("\n== ⑤ sweep_parameter 账本 ==")
man = WORK / "_sweep_L.json"
for p in WORK.glob("_sweep_*.json*"):
    p.unlink()
for p in WORK.glob("s11_*.txt"):
    p.unlink()

r4 = new_runner()
calls = []


def fake_set(name, value):
    calls.append(("set", value))


def fake_solve(timeout=0):
    last = calls[-1][1]
    if last == 2:
        raise RuntimeError("CST 进程没了")
    return 1


def fake_export(tree, out, must_contain=None):
    Path(out).write_text("S1,1\n0 -20\n", encoding="utf-8")
    return True


r4.set_parameter = fake_set
r4.rebuild = lambda: None
r4.run_time_domain_solver = fake_solve
r4.export_result = fake_export
pattern = str(WORK / "s11_L{value}.txt")

crashed = False
try:
    r4.sweep_parameter("L", [1, 2, 3], "1D Results\\S1,1", pattern, manifest=man)
except RuntimeError as e:
    crashed = True
    check("崩在 value=2 时异常照常抛出", "CST 进程没了" in str(e))
check("崩溃前不是白跑（异常已抛）", crashed)
state = json.loads(man.read_text(encoding="utf-8"))
pts = {p["value"]: p for p in state["points"]}
check("账本记到 value=1 ok", pts["1"]["status"] == "ok", pts["1"])
check("账本记到 value=2 failed + 错误原文", pts["2"]["status"] == "failed" and "CST 进程没了" in pts["2"]["error"],
      pts["2"].get("error"))
check("value=2 的文件路径也留在账本里", pts["2"]["out_file"].endswith("s11_L2.txt"))
check("没有 running 悬案", all(p["status"] != "running" for p in state["points"]))

# 修好之后续跑：应跳过 1，只跑 2、3
calls.clear()
r5 = new_runner()
r5.set_parameter = fake_set
r5.rebuild = lambda: None
r5.run_time_domain_solver = lambda timeout=0: 1
r5.export_result = fake_export
res = r5.sweep_parameter("L", [1, 2, 3], "1D Results\\S1,1", pattern, manifest=man)
state = json.loads(man.read_text(encoding="utf-8"))
pts = {p["value"]: p for p in state["points"]}
check("续跑后三个点全 ok", all(pts[str(v)]["status"] == "ok" for v in (1, 2, 3)),
      {k: v["status"] for k, v in pts.items()})
check("续跑跳过 value=1（没再调 set_parameter(1)）", ("set", 1) not in calls, calls)
check("续跑补跑 2 和 3", ("set", 2) in calls and ("set", 3) in calls, calls)
check("返回值和账本一致", [x[2] for x in res] == [True, True, True], res)
check("没有 .tmp 残留", not list(WORK.glob("*.tmp")), list(WORK.glob("*.tmp")))

# 导出失败 != 崩溃：记 failed 但继续下一点
r6 = new_runner()
r6.set_parameter = lambda n, v: None
r6.rebuild = lambda: None
r6.run_time_domain_solver = lambda timeout=0: 1
r6.export_result = lambda tree, out, must_contain=None: False
man2 = WORK / "_sweep_B.json"
r6.sweep_parameter("B", [1, 2], "tree", str(WORK / "b{value}.txt"), manifest=man2)
st2 = json.loads(man2.read_text(encoding="utf-8"))
check("导出失败的点记 failed 且不中断", [p["status"] for p in st2["points"]] == ["failed", "failed"],
      [p["status"] for p in st2["points"]])

print("\n" + ("ALL PASS" if not fails else "FAILED: " + "; ".join(fails)))
sys.exit(1 if fails else 0)
