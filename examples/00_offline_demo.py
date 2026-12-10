#!/usr/bin/env python
"""离线演示：不需要 CST、不需要网络，几秒内跑完。

它证明两件事——装不了 CST 的机器（评审、CI、刚克隆下来的用户）也能验证这个
技能的计算层确实是活的，而不是"只有作者机器上能跑"：

1. **算法层**（`cst_opt`）：目标函数、敏感性、坐标模式搜索、差分进化、账本回读。
2. **取数层**（`cst_runner.analyze_curve`）：解析导出文件、算谐振点与 −10 dB 带宽。
   这一层平时要 CST 才能产生输入文件，这里用测试用的假 `cst` 包把 import 垫过去，
   再喂一条按公式生成的曲线。

用法::

    python examples/00_offline_demo.py

退出码 0 表示全部断言通过。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))

import _stub  # noqa: E402

_stub.force_utf8_stdio()
_stub.install()          # 让 cst_runner 在没装 CST 的机器上也能 import

import cst_opt  # noqa: E402
import cst_runner  # noqa: E402


def fake_curve(path: Path, f0: float = 5.0, depth: float = -22.0, half: float = 0.18) -> Path:
    """按 |S11| = depth + ((f-f0)/half)^2 造一条曲线，−10 dB 带宽恰好 2*half*√12/…"""
    rows = []
    f = 4.0
    while f <= 6.0001:
        v = depth + ((f - f0) / half) ** 2
        rows.append((round(f, 6), round(min(v, 0.0), 6)))
        f += 0.01
    body = "\n".join(f"  {a:12.6f}  {b:14.6f}" for a, b in rows)
    path.write_text(
        "        Frequency / GHz                S1,1/abs,dB\n"
        + "-" * 70 + "\n" + body + "\n",
        encoding="utf-8",
    )
    return path


def main() -> int:
    failures: "list[str]" = []

    def check(name: str, cond: bool, extra: object = "") -> None:
        print(f"  {'ok  ' if cond else 'FAIL'} {name}{'' if cond else '  ' + str(extra)}")
        if not cond:
            failures.append(name)

    print("== 1. 算法层：目标函数与敏感性 ==")
    freqs = [round(4.0 + 0.01 * i, 4) for i in range(201)]
    s11 = [fake_curve_value(f) for f in freqs]  # 4.0–6.0 GHz，中心 5.0
    goal = cst_opt.min_in_band("S11", 4.8, 5.2)
    score = goal.evaluate(freqs, s11) if hasattr(goal, "evaluate") else goal(freqs, s11)
    check("min_in_band 在带内取最小值", score <= -20.0, score)
    sens = cst_opt.oat_sensitivity(
        [
            {"params": {"L": 10.0, "W": 2.0}, "score": 0.0},   # 参考点
            {"params": {"L": 12.0, "W": 2.0}, "score": -1.5},  # L 上探
            {"params": {"L": 8.0, "W": 2.0}, "score": 1.5},    # L 下探
            {"params": {"L": 10.0, "W": 4.0}, "score": 0.5},   # W 上探
            {"params": {"L": 10.0, "W": 1.0}, "score": -0.25},  # W 下探
        ],
        {"L": 10.0, "W": 2.0},
    )
    check("OAT 敏感性覆盖两个参数", len(sens) == 2, sens)
    check("L 增大让分数变好（斜率为负）", sens[0]["slope_per_unit"] < 0, sens[0])

    print("\n== 2. 算法层：两种优化器都能收敛到同一个谷底 ==")
    def bowl(x: "dict[str, float]") -> float:
        return (x["a"] - 2.0) ** 2 + (x["b"] + 1.0) ** 2

    bounds = {"a": (0.0, 4.0), "b": (-4.0, 2.0)}
    p = cst_opt.pattern_search(bowl, {"a": 1.0, "b": 0.0}, {"a": 0.5, "b": 0.5}, bounds, max_evals=200)
    d = cst_opt.differential_evolution(bowl, bounds, popsize=8, max_evals=400, seed=3)
    check("pattern_search 收敛", abs(p["x"]["a"] - 2.0) < 0.1 and abs(p["x"]["b"] + 1.0) < 0.1, p["x"])
    check("differential_evolution 收敛", abs(d["x"]["a"] - 2.0) < 0.1 and abs(d["x"]["b"] + 1.0) < 0.1, d["x"])
    check("两者都记录了评估次数", p["evals"] > 2 and d["evals"] > 2, (p["evals"], d["evals"]))

    print("\n== 3. 取数层：解析导出文件、算谐振与带宽 ==")
    with tempfile.TemporaryDirectory() as tmp:
        path = fake_curve(Path(tmp) / "s11_demo.txt")
        a = cst_runner.analyze_curve(path)
        check("谐振点 ≈ 5.0 GHz", abs(a["f_res_ghz"] - 5.0) < 0.02, a["f_res_ghz"])
        check("最深点 ≈ −22 dB", abs(a["min_db"] + 22.0) < 0.1, a["min_db"])
        lo, hi = a["band"]
        check("−10 dB 带关于谐振点对称", abs((lo + hi) / 2 - 5.0) < 0.02, a["band"])
        check("带宽为正且量级合理", 0.9 < a["bandwidth_mhz"] / 1000 < 1.6, a["bandwidth_mhz"])

    print("\n== 4. 账本：写进去、读回来、挑最优 ==")
    with tempfile.TemporaryDirectory() as tmp:
        ledger = Path(tmp) / "study.json"
        records = [
            {"design": {"L": 10.0}, "score": -12.0, "status": "ok"},
            {"design": {"L": 12.0}, "score": -18.0, "status": "ok"},
            {"design": {"L": 14.0}, "score": None, "status": "failed", "error": "demo"},
            {"design": {"L": 12.5}, "score": -17.5, "status": "ok"},
        ]
        cst_runner._write_json_atomic(ledger, records)
        back = cst_opt.load_manifest(ledger)
        best = cst_opt.best_record(back)
        check("账本往返一致", len(back) == 4 and back[1]["design"]["L"] == 12.0, back)
        check("best_record 跳过失败点", best["score"] == -18.0, best)

    print()
    if failures:
        print(f"DEMO FAILED: {failures}")
        return 1
    print("DEMO OK —— 没有 CST 也验证了计算层与取数层")
    return 0


def fake_curve_value(f: float) -> float:
    return min(-22.0 + ((f - 5.0) / 0.18) ** 2, 0.0)


if __name__ == "__main__":
    sys.exit(main())
