# cst-automation — CST Studio Suite 2025 电磁仿真自动化技能

[![CI](https://github.com/zenghaozhnb/cst-automation-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/zenghaozhnb/cst-automation-skill/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![CST](https://img.shields.io/badge/CST-Studio%20Suite%202025-blue)](docs/VALIDATION.md)

让编码 agent（Claude Code / OpenCode / DeepSeek Harness / 其它支持 skill 的 agent）能直接建模、求解、导出并
**复核** CST 工程；所有能力都在本机 CST 2025 上实测过，读数写在 [`docs/VALIDATION.md`](docs/VALIDATION.md)。

一句话：CST 的 Python 面（`cst.interface`）只提供"往工程 history 里塞 VBA 命令"的通道，剩下的全靠对 VBA 的熟悉度。
这个技能把那部分熟悉度写成文档，外加一个把脏活都包好的执行库和一套可审计的产物。

## 为什么需要它

- `cst.interface` 只有 `DesignEnvironment` / `Project` / `Solver` 三个薄封装，没有几何、材料、网格、结果 API；
  本机 `python_cst_libraries\cst` 里只有 `__init__.py`（78 行）、`results.py`（只读 0D/1D）、`units.py`。
- `cst.results` 不能读正在仿真的工程，导出型工作流又常常"写出去就不管了"——截断、导错列、导成上一条曲线都不会报错。
- 老脚本重跑会在已存在的几何上重复 `Create`，CST 抛 `This name already exists`，然后整个流程死在读结果阶段。
- 优化器只能在工程内用 VBA 调，脚本调不到；扫参一崩，值→文件映射只活在终端里。

这四条是这个项目存在的理由，对应四个机制：VBA 幂等、导出回读校验、原子账本、坐标模式搜索。

## 能力

| 层 | 能力 |
|---|---|
| 建模 | 长方体/圆柱/多边形拉伸、布尔、参数化（`set_parameter`）、材料、组件 |
| 物理 | 真空背景、unit cell / 波导边界、波导端口、平面波、远场/E/H 场监视器 |
| 求解 | 时域求解（同步，报真实错误）、网格生成、求解器精度设置 |
| 导出 | S 参数 ASCII、远场 CSV（θ/φ 网格）、场点云；**导出后逐点回读校验** |
| 参数研究 | `run_study()` 批量设计点、续跑账本、目标函数评分、最优设计 |
| 优化 | `optimize()` 坐标模式搜索或差分进化（`method="pattern"` / `"de"`，预算可控、可复现）；CST 内置 TRF/CMA-ES/GA/PSO 的 VBA 配方 |
| DOE | LHS / 全因子 / OAT、敏感性斜率、Pareto 前沿、可贴论文的 markdown 表 |
| 取数 | 离线读 ASCII（无需 CST）、`cst.results` 只读路径、运行指纹 manifest |
| 治理 | 单实例锁、幂等、原子 JSON 账本、`verify_export` 一致性断言 |
| 排障 | 坑清单、求解器排障、证据三档（E1/E2/E3）、论文→模型模板 |

## 快速开始

```powershell
# 1) 离线回归（不启动 CST，约 20 秒）
python tests\test_compat.py
python tests\test_lock.py
python tests\test_idempotent_sweep.py
python tests\test_opt.py
python tests\test_study.py

# 2) 环境体检（只读）
python scripts\selfcheck.py

# 3) 真机 golden case：WR-90 两端口直通线（约 2.5 分钟）
python examples\01_wr90_golden.py   # 约 2.5 分钟
python examples\02_study.py         # 5 点扫参 + 账本，约 11 分钟
python examples\03_optimize.py      # 真机优化 6 次，约 9 分钟
```

第一次建模：

```python
import sys
sys.path.insert(0, r"<安装目录>\scripts")
from cst_runner import CSTRunner, cleanup_cst

with CSTRunner().new_project("demo") as r:
    r.add_brick("patch", (-31.5, -31.5, 0), (31.5, 31.5, 0.035), material="PEC")
    r.set_background_vacuum()
    r.set_boundary(zmin="electric", zmax="open", xmin="open", xmax="open",
                   ymin="open", ymax="open")
    r.set_frequency_range(2.7, 3.2)
    r.add_waveguide_port(1, (-31.5, -31.5, 0), (31.5, 31.5, 0), orientation="zmin", modes=1)
    r.add_standard_monitors([2.93])
    r.rebuild()
    r.run_time_domain_solver(timeout=1200)
    r.export_result(r"1D Results\S-Parameters\S1,1", "s11.txt", must_contain="S1,1")
    r.verify_export("s11.txt", r"1D Results\S-Parameters\S1,1")
cleanup_cst()
```

扫点与优化：

```python
import cst_opt
goal = cst_opt.min_in_band("S11", 2.8, 3.0)

with CSTRunner().new_project("scan") as r:
    res = r.run_study([{"Lp": v} for v in (10, 11, 12)],
                      goal, r"1D Results\S-Parameters\S1,1",
                      str(r.export_dir / "s11_Lp{Lp}.txt"))
    print(res["best"], res["n_ok"], "/", res["n_total"])
```

## 验证状态

完整读数见 [`docs/VALIDATION.md`](docs/VALIDATION.md)。摘要：

| 项目 | 结果 |
|---|---|
| WR-90 链路检查 | 1,620 格、112 s；最差 \|S11\| −102.90 dB、\|S21\| −0.000…0.000 dB、1001 点逐点回读一致 |
| Zhang 2016 复现 | 谐振 2.9102 GHz、−22.1 dB、Dmax 10.76 dBi（论文 2.912 / −30.5 / 11.1） |
| 主平面切面对齐 | φ=0 / φ=90 → HPBW 68° / 34°，峰值均在 θ=0°；换馈电轴后精确互换 |
| 导出一致性 | 1001/1001 点，max\|Δ\| = 0.0 dB |
| 负例 | 截断 598 点、导错曲线 142 点、tree 路径错误——三种都被 `verify_export` 判失败 |
| 离线测试 | 5 个脚本全过（VBA 语法、幂等、锁、扫参账本、优化算法、study/optimize） |
| 优化 | 自研坐标模式搜索在 6 次评估预算内收敛；CST 内置优化器只有 VBA 配方、未做收敛对比 |

**没验证过的**：CST 2024 及更早、多进程并发、色散/各向异性材料、暗室实测精度（见 VALIDATION §5）。

## 目录

```
SKILL.md                  agent 入口（触发词、工作流、坑清单、状态标签）
references/               知识库：VBA 速查、论文→模型、证据与验证、优化、排障、踩坑账本
scripts/cst_runner.py     执行库：CSTRunner（建模/求解/导出/校验/账本）
scripts/cst_opt.py        算法库：目标函数、DOE、Pareto、模式搜索（纯计算）
scripts/selfcheck.py      环境体检（CST 安装/版本/DE/依赖）
tests/                    五个离线测试（假对象，不启动 CST）
examples/                 01_wr90_golden.py（真机回归门）、02_study.py（扫参）、03_optimize.py（优化）
docs/                     架构、验证报告、复现指南
.github/workflows/ci.yml  CI：py_compile + 五个离线测试（不含真机）
```

## 安装

整个目录放进任一 agent 的工程级技能根即可（`<project>/.dsh/skills/`、`<project>/.claude/skills/`、
`<project>/.opencode/skills/`），或用技能管理器装到用户级根。只依赖 CST 自带的 `cst.interface` 与 Python 标准库
（Python 3.9+，本机 3.10）。

## 设计原则

1. **幂等**：同一条 VBA 第二次执行跳过，避免"静默双份几何"。
2. **独占**：同一时刻只允许一个脚本驱动一个 DE，锁文件记录持有者。
3. **可验证**：每次导出都回读比对；每个运行都写指纹；每个批量任务都有原子账本。

详见 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)。

## 已知限制

- 只用 CST 2025 验证；2024 及更早未测（`cst.interface` 启动签名可能不同）。
- 单实例、单进程；没有并行扫点。
- 结果读取走"导出文件"路线，不支持直接锁工程的 `cst.results` 实时监控。
- 内存受限环境（< 2 GB 可用）需要按 `references/lessons.md` 降网格。

## 引用

如果这个技能帮到了你的论文，见 [`CITATION.cff`](CITATION.cff)。第三方代码与许可证见
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)（`cst_runner.py` 的 VBA 配方移植自 Neil2DP/cst-paper-sim-skills，MIT）。

## 贡献

见 [`CONTRIBUTING.md`](CONTRIBUTING.md)。改动后跑 `python tests\*.py` 与 `python scripts\selfcheck.py`；
新坑请先记进 `references/lessons.md`（append-only），再改代码。
