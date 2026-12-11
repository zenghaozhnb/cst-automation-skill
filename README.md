# cst-automation — CST Studio Suite 2025 电磁仿真自动化技能

[![CI](https://github.com/zenghaozhnb/cst-automation-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/zenghaozhnb/cst-automation-skill/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![CST](https://img.shields.io/badge/CST-Studio%20Suite%202025-blue)](docs/VALIDATION.md)

让编码 agent（Claude Code / OpenCode / DeepSeek Harness / 其它支持 skill 的 agent）能直接建模、求解、导出并
**复核** CST 工程。所有能力都在一台 Windows 机器上用 **CST Studio Suite 2025** 端到端实测过，读数写在
[`docs/VALIDATION.md`](docs/VALIDATION.md)；换机器/换版本前请先读[前置条件](#前置条件)与
[`docs/QUICKSTART.md`](docs/QUICKSTART.md)。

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

## 前置条件

| 条件 | 要求 | 说明 |
|---|---|---|
| 系统 | Windows 10/11 x64 | CST Studio Suite 没有 Linux/macOS 版 |
| CST | **Studio Suite 2025**，安装时勾选 Python 集成 | 2024 及更早版本**未验证**；缺该组件就没有 `python_cst_libraries` |
| Python | **3.10 / 3.11 / 3.12，64 位** | CST 2025 的 `AMD64` 下有 `_cst_interface.cp310/cp311/cp312` 三个 pyd（无 3.13）；本 skill 用了 `X \| None` 注解，3.9 及以下跑不起来。真机实测 3.10.2、3.11.0 |
| 依赖 | 无第三方包 | 仅标准库 + CST 自带 `cst` 包 |
| 内存 | ≥ 2 GB 可用 | 网格一大就报 `Not enough memory` |
| 权限 | 可写 `%TEMP%`（锁/账本）与工程输出目录 | 锁放在 `%TEMP%\cst_runner.lock` |

只跑离线测试与 `examples/00_offline_demo.py` 时，**不需要 CST**，只需 Python 3.10+。
CST 装在非常规路径时设 `CST_ROOT`（指向含 `AMD64` 的那一层）。逐条验证见
[`docs/QUICKSTART.md`](docs/QUICKSTART.md) 与 [`docs/FAQ.md`](docs/FAQ.md)。

## 快速开始

```powershell
# 0) 没有 CST 也能跑：算法层 + 取数层的离线演示（约 3 秒）
python examples\00_offline_demo.py

# 1) 离线回归（不启动 CST，约 30 秒）
python tests\test_compat.py
python tests\test_lock.py
python tests\test_idempotent_sweep.py
python tests\test_opt.py
python tests\test_study.py
python scripts\check_repo.py      # 仓库卫生：链接、版本号、绝对路径

# 2) 环境体检（只读）：末行必须是 RESULT: OK
python scripts\selfcheck.py

# 3) 真机 golden case：WR-90 两端口直通线
python examples\01_wr90_golden.py   # 约 2.5 分钟
python examples\02_study.py         # 5 点扫参 + 账本，约 11 分钟
python examples\03_optimize.py      # 真机优化 6 次，约 9 分钟
```

`01_wr90_golden.py` 的最后三行就是"链路通了"的证据：

```
GOLDEN OK
  mesh cells = 2730
  worst |S11| = -102.90 dB (ceiling -30.0)
  |S21| range = [-0.002, 0.000] dB (flat +-0.1)
```

网格数会随 CST 版本/机器略有差异，`worst |S11|` 应远低于 −30 dB、`|S21|` 应贴 0 dB；
对不上说明环境或求解器设置与验证时不同，先看 [`docs/FAQ.md`](docs/FAQ.md)。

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
| 离线 demo | `examples/00_offline_demo.py` 在无 CST 的机器上可跑通（算法层 + 取数层） |
| 优化 | 自研坐标模式搜索在 6 次评估预算内收敛；CST 内置优化器只有 VBA 配方、未做收敛对比 |

**没验证过的**：CST 2024 及更早、Linux/macOS、多进程并发、色散/各向异性材料、暗室实测精度（见 VALIDATION §5）。
上述读数全部来自**一台** Windows 机器；"别人能下载来用"靠的是离线层与 CI，不是这些读数。

## 目录

```
SKILL.md                  agent 入口（触发词、工作流、坑清单、状态标签）
references/               知识库：VBA 速查、论文→模型、证据与验证、优化、排障、踩坑账本
scripts/cst_runner.py     执行库：CSTRunner（建模/求解/导出/校验/账本）
scripts/cst_opt.py        算法库：目标函数、DOE、Pareto、模式搜索/差分进化（纯计算）
scripts/selfcheck.py      环境体检（Python/CST/依赖/DE/文件完整性/锁）
scripts/check_repo.py     仓库卫生（链接、版本号、绝对路径、令牌、CI 覆盖）
tests/                    五个离线测试（假对象，不启动 CST）
examples/                 00 离线演示；01 真机回归门；02 扫参；03 真机优化
docs/                     QUICKSTART、FAQ、架构、验证报告、复现指南
.github/workflows/ci.yml  CI：py_compile + 离线测试 + 离线 demo + 仓库卫生
```

## 安装

整个目录就是一个技能，放进某一 agent 的技能根即可（目录内必须有 `SKILL.md`）：

| agent | 用户级（所有项目可见） | 项目级 |
|---|---|---|
| DeepSeek Harness | `~/.dsh/skills/cst-automation` | `<项目>/.dsh/skills/cst-automation` |
| Claude Code | `~/.claude/skills/cst-automation` | `<项目>/.claude/skills/cst-automation` |
| OpenCode | — | `<项目>/.opencode/skills/cst-automation` |

```powershell
git clone https://github.com/zenghaozhnb/cst-automation-skill.git "$env:USERPROFILE\.dsh\skills\cst-automation"
```

不需要 `pip install`：只依赖 CST 自带的 `cst` 包与 Python 标准库。装完先跑
`python scripts\selfcheck.py`，末行 `RESULT: OK` 再往下用；完整步骤见
[`docs/QUICKSTART.md`](docs/QUICKSTART.md)。

## 设计原则

1. **幂等**：同一条 VBA 第二次执行跳过，避免"静默双份几何"。
2. **独占**：同一时刻只允许一个脚本驱动一个 DE，锁文件记录持有者。
3. **可验证**：每次导出都回读比对；每个运行都写指纹；每个批量任务都有原子账本。

详见 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)。

## 已知限制

- 只用 CST 2025 在**一台** Windows 机器上验证；2024 及更早未测（`cst.interface` 启动签名可能不同），
  Linux/macOS 不适用（CST 无此平台版本）。
- 单实例、单进程；没有并行扫点。
- 结果读取走"导出文件"路线，不支持直接锁工程的 `cst.results` 实时监控。
- 内存受限环境（< 2 GB 可用）需要按 `references/lessons.md` 降网格。
- 求解耗时强依赖网格与监视器数量；本仓给的分钟数是大致值（本机 2.5–60 分钟）。
- 内置优化器（TRF/CMA-ES/GA/PSO）只提供 VBA 配方，收敛性未与自研优化器做对比。

## 引用

如果这个技能帮到了你的论文，见 [`CITATION.cff`](CITATION.cff)。第三方代码与许可证见
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)（`cst_runner.py` 的 VBA 配方移植自 Neil2DP/cst-paper-sim-skills，MIT）。

## 贡献

见 [`CONTRIBUTING.md`](CONTRIBUTING.md)。改动后跑 `python tests\*.py` 与 `python scripts\selfcheck.py`；
新坑请先记进 `references/lessons.md`（append-only），再改代码。
