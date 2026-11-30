# cst-automation-skill

[![ci](https://github.com/zenghaozhnb/cst-automation-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/zenghaozhnb/cst-automation-skill/actions/workflows/ci.yml)

**CST Studio Suite 2025 电磁仿真自动化技能**：让 Claude Code / OpenCode / DSH 这类编码 agent 能直接建模仿真、跑 S 参数、导远场，而不是对着 CST 的 COM 接口瞎猜。

> 一句话：CST 的 Python 面（`cst.interface`）只提供了一个「往工程 history 里塞 VBA 命令」的通道，剩下的全靠你对 VBA 命令和它的坑熟不熟。这个技能把那部分「熟不熟」写成了文件——外加一个把脏活都包好的执行器。

---

## 它解决什么

用 agent 跑 CST，失败的姿势高度固定：

| 典型翻车 | 这个技能的答案 |
|---|---|
| 编造不存在的 API（`project.Solid.Brick.Create(...)`、`ResultTree.GetResultFromTree(...)`） | `references/cst-interface-guide.md` 给出**实测过**的真实命令形态 |
| 远场 `ASCIIExport` 报 "No plot data available" | 换成 `FarfieldPlot` 列表 API（`export_farfield_csv`） |
| 求解器报 "Unknown error" | 改用同步 `run_solver`，拿到真实错误 |
| 重跑脚本 → 几何悄悄变两份，S 参数全错 | `add_history()` 默认**幂等**（2026-11-30 增补） |
| 两个脚本同时抢 CST，结果互相污染 | 单实例锁 `%TEMP%\cst_runner.lock` |
| 扫参崩在第 17/20 个点，值→文件映射只在 stdout 里 | `sweep_parameter()` 写原子账本，可续跑 |
| 收尾把用户手动开的 CST 窗口一起杀掉 | `cleanup_cst()` 默认只关**自己创建/接管**的进程 |
| 从论文起手：猜了一堆尺寸，跑完不知道该信哪个数 | `paper-to-model.md` 要求参数带状态（confirmed/estimated/assumed/missing），`evidence-and-validation.md` 把结果分成 E1/E2/E3 三档 |
| 导出「成功」了，但文件被截断 / 是隔壁那条曲线 | `verify_export()` 用 `cst.results` 离线回读同一结果项，逐点比 dB / 频率 / 点数（不需要 CST 在运行） |

## 内容

```
cst-automation-skill/
├── SKILL.md                          # 技能主文件（工作流、纪律、坑清单、状态标签）
├── scripts/
│   ├── cst_runner.py                 # 执行器 CSTRunner（1000+ 行，本技能的核心）
│   └── selfcheck.py                  # 环境自检：Python / CST 安装 / cst.interface 可导入
└── references/
    ├── cst-interface-guide.md        # VBA 命令速查与已验证配方（含可信度分层）
    ├── paper-to-model.md             # 论文 → 模型：按需检索、参数状态四值、一页建模计划
    ├── evidence-and-validation.md    # 证据三档 E1/E2/E3：什么才能算「复现」
    ├── solver-troubleshooting.md     # 求解器排障（端口悬浮诊断、S 参数异常对照）
    ├── project-layout.md             # .cst 工程内部结构
    └── lessons.md                    # 踩坑账本（append-only，新坑先写这里）
```

另外仓库自带 `tests/`（62 项离线断言，不需要 CST）和 `.github/workflows/ci.yml`（Linux + Windows 双平台跑）。

## 前置条件

- **Windows**（`cst.interface` 是 Windows COM，`_cst_interface.cp310` 是 Windows pyd）
- **CST Studio Suite**（在 2025 上实测；更早版本的部分 API 不同，见 guide 的版本注记）
- **自己有效的 CST license** —— 本仓库不含、不绕过、不提供任何 license 相关东西
- **Python 3.10，且位数与 CST 一致**（64 位 CST → 64 位 Python）。系统 Python 即可，不必用 CST 自带的那一份
- 无第三方 Python 依赖（纯标准库）

## 安装

技能就是一个目录，放进**载具的技能根**即可，三种载具都是 `<技能根>/cst-automation/SKILL.md`：

| 载具 | 技能根 |
|---|---|
| Claude Code | `~/.claude/skills/` |
| OpenCode | `<项目>/.opencode/skills/` |
| DeepSeek Harness (DSH) | `<项目>/.dsh/skills/` 或 `~/.dsh/skills/` |

```bash
git clone https://github.com/zenghaozhnb/cst-automation-skill.git \
  ~/.claude/skills/cst-automation
```

DSH 会 watch 技能目录，新增/改动**无需重启**，下一次目录刷新即可 `skill(name="cst-automation")`。

## 快速开始

先自检：

```bash
python scripts/selfcheck.py
```

它只做只读检查（Python 版本与位数、CST 安装位置、`cst.interface` 能否导入、当前生效的环境变量），
**不会启动 CST、不会碰任何工程**。输出最后一行是 `RESULT: OK` 或 `RESULT: FAIL` + 原因。

最小建模示例（同步阻塞，跑完就清场）：

```python
import sys
sys.path.insert(0, r"<本技能目录>\scripts")
from cst_runner import CSTRunner, cleanup_cst

r = CSTRunner().new_project("my_project")
r.add_brick("pec", (-10, -5, 0), (10, 5, 2), material="PEC")
r.set_background_vacuum()                    # ⚠️ 必须先于端口
r.set_boundary(xmin="electric", xmax="electric", ymin="electric",
               ymax="electric", zmin="electric", zmax="open")
r.set_frequency_range(8.2, 12.4)
r.add_waveguide_port(1, (-10, -5, 0), (10, 5, 0), orientation="zmin", modes=1)
r.add_standard_monitors([10.0])              # 远场 + E/H 场，必须在求解前
r.rebuild()
ok = r.run_time_domain_solver(timeout=1200)  # 同步；失败返回 0
r.export_result(r"1D Results\S-Parameters\S1,1", "s11.txt", must_contain="S1,1")
r.save(); r.close(); cleanup_cst()
```

## 环境变量

| 变量 | 默认 | 作用 |
|---|---|---|
| `CST_ROOT` | 自动探测 | CST 安装根目录（`C:\Program Files*\CST Studio Suite*` / `D:\CST Studio Suite*`）；探测失败时显式给 |
| `CST_OUTPUT_ROOT` | `~/CST/output` | 工程默认根目录（`new_project("名称")` 落在 `<root>\名称\`） |
| `CST_RUNNER_LOCK` | `%TEMP%\cst_runner.lock` | 单实例锁文件路径；跨会话/跨用户互斥要指到同一路径 |
| `CST_IDEMPOTENT` | `1` | `0` = `add_history()` 不判重，无条件追加（旧版行为） |
| `CST_LOCK` | `1` | `0` = 不抢锁（旧版行为，双开自负） |
| `CST_SWEEP_RESUME` | `1` | `0` = `sweep_parameter()` 不读账本，全量重跑 |

## 设计要点

- **只走 VBA history**：本机实测的 `cst` 包只有 3 个文件（版本检查 + `interface`/`results`/`units` 薄封装），
  没有 Python 侧的建模对象树。所有几何/求解器操作都是 `add_to_history("Name", "With ...")` 字符串。
- **一次 rebuild**：批量追加 history 后只 rebuild 一次，比每条命令各自 rebuild 快一个数量级。
- **幂等优先于方便**：同一个 `Create` 跑两遍会多出一份实体，而 `shape_exists()` 仍返回 True——
  看着一切正常，S 参数却是错的。这是这类自动化最贵的 bug，所以默认拦。
- **归属制清理**：新建前后各拍一次 `CST DESIGN*` 进程快照取差集，`cleanup_cst()` 只关这个集合；
  接管已有 DE 时用 `adopt=True` 明确表态。

## 可信度与局限

诚实说明，免得你踩我们踩过的：

- **实测环境**：作者机器上的 Windows + CST Studio Suite 2025（2025.0 Release 2024-08-30）+ 系统 Python 3.10.2。
  文中「本机」都指这个环境。其它版本/其它机器请先跑 `selfcheck.py`，再按 `references/lessons.md` 的格式记录你的差异。
- **文档分层**：`cst-interface-guide.md` 第 1–12 节是上游移植内容，**本机未逐条复验**；第 13 节与文末「本机增补」、
  以及 runner 已封装的路径才是实测。冲突时优先级：本机实测 > runner 源码 > 上游正文。
- **幂等判重**依赖 CST history 条目的 `name`/`contents` 文本形态，**2026-11-30 已在真机（CST 2025）验过**：
  真实条目的字段是 `contents / error / exclude / has_undo / hide / name / version`，`contents` 就是提交的 VBA 原文；
  同一段 VBA 连交两次，第二次被拦、`_GetHistory()` 仍只有 1 条、`rebuild()` 后 `Solid.DoesExist("smoke:b1")` 为真。
  CI 里跑的是假对象版本；最坏情况是「该拦的没拦」，用 `CST_IDEMPOTENT=0` 或 `on_duplicate="allow"` 绕过即可。
- **无 Linux/macOS 支持**，也没打算做。
- 这里没有任何 CST 安装文件、license 或破解内容。

## 测试

三套离线测试，**不启动 CST、不碰任何工程**，靠 `tests/_stub.py` 提供的 `cst` 假包 + 假对象跑完：

```bash
python tests/test_compat.py             # 33 项：兼容开关、adopt 接管、扫参续跑、verify_export 回读
python tests/test_lock.py               #  9 项：单实例锁（活锁拦截 / 死锁接管 / 只删自己的）
python tests/test_idempotent_sweep.py   # 20 项：幂等判重、账本落盘与失败记录
```

三套脚本失败时以非 0 退出，最后一行打印 `ALL PASS` 或 `FAILED: ...`。
CI 在 Ubuntu 与 Windows 的 Python 3.10 / 3.12 上各跑一遍（`.github/workflows/ci.yml`）。

这些测试覆盖的是**控制流**（锁、判重、账本、开关），不覆盖 CST 本身的行为：
真实 history 条目的 `name`/`contents` 形态与求解器返回值只能真机验证 —— 幂等那一条已于 2026-11-30 用真机冒烟验过
（见下面「可信度与局限」）。

## 反馈

踩到新坑：按 `references/lessons.md` 的四栏格式（现象可 grep / 根因 / 改了哪一处 / 怎么验证）提 PR 或 issue ——
这个仓库最有价值的部分就是这张坑表。

## License

MIT，见 [LICENSE](LICENSE)。执行器 `scripts/cst_runner.py` 移植自
[Neil2DP/cst-paper-sim-skills](https://github.com/Neil2DP/cst-paper-sim-skills)（MIT, © Neil2DP），
原始版权与许可全文见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)；本仓库在其之上做了修复与增补。
