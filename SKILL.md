---
name: cst-automation
license: MIT
description: CST Studio Suite 2025 电磁仿真自动化（本机实测验证）。触发词：CST 仿真、CST 建模、跑 CST、CST 工程、.cst、S 参数、S11、S21、远场、方向图、场监视器、场分布、扫参、参数扫描、优化、波导、天线、WR-90、cst.interface、CST Studio Suite。Use when building/modifying/running CST models, extracting S-parameters/farfield/field data, parameter sweeps, or optimizer setup on this machine.
---

# CST 自动化（CST Studio Suite 2025，本机实测）

## 环境事实（参考；每台机器不同，先体检）

- CST：**CST Studio Suite 2025**（2025.0 Release 2024-08-30 起）。默认装在 `C:\Program Files\CST Studio Suite 2025\`；
  runner 会按 `CST_ROOT` → `CST_STUDIO_ROOT` → `Program Files` → `C:\` → `D:\` 自动探测，装在别处就设 `CST_ROOT`。
- Python：**3.10 / 3.11 / 3.12，64 位**（CST 2025 的 `AMD64` 下自带 `_cst_interface.cp310/cp311/cp312` 三个 pyd；3.9 及以下被本 skill 的 `X | None` 注解挡住，3.13 无对应 pyd）。**无需** CST 自带解释器；真机实测 3.10.2 与 3.11.0 均全流程通过。
- 导入（runner 已内置两处 sys.path）：`<CST_ROOT>\AMD64\python_cst_libraries`（`cst` 包）+ `<CST_ROOT>\AMD64`（`_cst_interface`）。
- 先用体检脚本确认：`python scripts\selfcheck.py`，末行 `RESULT: OK` 才动手；新机器读 `docs/QUICKSTART.md`。
- API 启动的 DE 处于 quiet/scripting 模式（`in_quiet_mode() == True`）：会显示
  "Quiet/Scripting mode is active" 通知框，属正常现象，不影响自动化
- 工程默认目录：`$CST_OUTPUT_ROOT/<名称>/`，默认 `~/CST/output`（`new_project("名称")` 自动处理）

## 执行库

`scripts/cst_runner.py`（移植自 Neil2DP/cst-paper-sim-skills，MIT；本机修复与增补，2026-09-16 实测）。

安装方式：整个目录放进任一 agent 的工程级技能根（`<project>/.dsh/skills/`、`<project>/.claude/skills/`、
`<project>/.opencode/skills/`），或用技能管理器装到用户级根。它只依赖 CST 自带的 `cst.interface` 与 Python 标准库。

```python
import sys
sys.path.insert(0, r"<安装目录>\scripts")   # 或设置 CST_SKILL_SCRIPTS
from cst_runner import CSTRunner, cleanup_cst

r = CSTRunner().new_project("my_project")      # 或 new_project(r"D:\...\dir")
r.add_brick("pec", (-10, -5, 0), (10, 5, 2), material="PEC")
r.set_background_vacuum()                      # ⚠️ 必须先于端口！
r.set_boundary(xmin="electric", xmax="electric", ymin="electric",
               ymax="electric", zmin="electric", zmax="open")
r.set_frequency_range(8.2, 12.4)
r.add_waveguide_port(1, (-10, -5, 0), (10, 5, 0), orientation="zmin", modes=1)
r.add_standard_monitors([10.0])                # 远场+E场+H场（求解前！）
r.rebuild()
ok = r.run_time_domain_solver(timeout=1200)    # 内部先 Mesh.Update 再同步 run_solver
r.export_result(r"1D Results\S-Parameters\S1,1", "s11.txt", must_contain="S1,1")
r.verify_export("s11.txt", r"1D Results\S-Parameters\S1,1")   # 导出后回读校验（见下）
r.save()
r.close()
cleanup_cst()                                  # 收尾：关闭 CST 进程
```

方法速查见 `references/cst-interface-guide.md`。

## 从论文到模型（2026-11-30 增补）

从论文/需求起手时，**先写一页建模计划，再写代码**（详见 `references/paper-to-model.md`）：

- 按需检索：只读够建模的那几处（结构图、参数表、方法段），**不要从头通读**
- 每个数字带状态：`confirmed / estimated / assumed / missing`；进 CST 时 `assumed` 加 `ass_` 前缀、
  `missing` 加 `miss_` 前缀，`get_parameters()` 一眼能看出哪几个是猜的
- 拓扑/主尺度有歧义 → 停下来问人，不要用假设蒙过去
- **首轮模型不等于复现**：汇报说「建了这个模型、这几个数是猜的、下面怎么验」

## 标准工作流

1. **开工检查**：确认无其他 CST 会话（`running_des()`）；发现用户手动开的 CST → 停手问用户
2. **连接/新建**：`CSTRunner().new_project("名称")` 或 `connect_existing()`
3. **建模/改参**：`add_history()`（VBA 字符串）批量追加 → 一次 `rebuild()`；参数用 `set_parameter()`；
   建完必跑 `r.assert_model(params=[...], solids=[...])`（VBA 会静默失败，见坑清单末行）
4. **物理设置**：`set_background_vacuum()`（**先于端口**）→ `set_boundary()` → `set_frequency_range()`
5. **监视器**：`add_standard_monitors([...])`（**必须在求解前**，求解后不可补）
6. **求解**：`run_time_domain_solver()`（同步，报真实错误；失败返回 0）
7. **导出**：S 参数 `export_result(..., must_contain=...)`；远场 `export_farfield_csv()`；场点云 `export_field_ascii()`
   - **导出后必回读校验**：`r.verify_export("s11.txt", r"1D Results\S-Parameters\S1,1")`。它用 `cst.results.ProjectFile`
     离线读同一个结果项（**不需要 CST 在运行**），逐点比 dB、比频率轴、比点数；`ok=False` 时 `reason` 直接说明
     是截断、导错曲线还是工程没存盘。`must_contain` 只防「导出空文件」，防不了截断与列错
8. **存盘**：`save()`
9. **收尾**：`close()` + `cleanup_cst()`；汇报只给产出文件路径 + 状态标签 + **证据档**（E1/E2/E3）

## 幂等与扫参账本（2026-11-30 增补）

- **重跑建模脚本不会叠出双份几何**：`add_history()` 默认幂等——同一条 `(header, VBA)` 已在工程 history 里、
  或同名实体已存在，就跳过并记进 `r.duplicates_skipped`（收尾可据此汇报这次补了几条）。要叠两份用
  `on_duplicate="allow"`。⚠️ 必须这样：同一条 `Create` 执行两次会多出一份实体，而 `shape_exists()`
  仍返回 True——看着正常、S 参数却是错的，这种「静默双份」是最贵的 bug
- **扫参有账本、能续跑**：`sweep_parameter(..., manifest=..., resume=True)` 每点原子写
  `<export_dir>\_sweep_<参数>.json`（value → 文件 → status/错误原文），崩在第 17/20 个也只丢最后一点；
  重跑同一命令自动跳过已 ok 且文件仍在的点。**别用裸 for 循环扫参**——崩了值→文件映射只活在 stdout 里

## 扫参、优化与运行指纹（2026-12-10 增补）

- **扫点用 `run_study()`**：一次传一批设计点（`[{参数: 值}, ...]`）+ 一个目标函数，逐点求解、评分、写账本，
  返回最优设计。中断重跑自动跳过已完成的点。目标函数来自 `cst_opt`：`min_in_band` / `max_in_band` /
  `value_at_goal` / `bandwidth_goal`，也可以传任意 `callable(freqs, values) -> float`
- **优化用 `optimize()`**：默认坐标模式搜索（无梯度、预算可控），变量互相补偿时换 `method="de"`（差分进化，需给齐 `bounds`，`seed` 固定即可复现），参数都带边界，每步可解释；单点失败记 `1e9` 继续，
  `fail_soft=False` 则立即失败。它不碰 CST 内置优化器，所以在任意版本的工程上都能跑
- **DOE 与敏感性用 `cst_opt`**：`latin_hypercube()` 采样、`oat_sensitivity()` 看"先调谁"、
  `pareto_front()` 做多目标取舍、`design_table()` 直接生成可贴进论文的 markdown 表
- **运行指纹 `manifest()`**：把技能版本、Python、平台、CST 版本与 `CST_*` 环境变量写进
  `Export/_run_manifest.json`。出问题先看这个文件——"同一套脚本两台机器结果不同"多半能在这里找到答案
- **什么时候用 CST 内置优化器**（TRF/CMA-ES/GA/PSO）以及它的 VBA 配方、收敛判据、代理模型流程，
  见 `references/optimization.md`

产物布局（`Export/` 下）：`_study.json`（扫点账本）、`_optimization.json`（优化账本）、
`_sweep_<参数>.json`（单参数扫描）、`_run_manifest.json`（运行指纹）。都是原子写，可直接交给审稿人或同事复核。

## 单实例独占纪律

- 同一时刻只允许一条自动化链操作 CST；开工查进程、收尾清场，缺一不可
- `new_project()` 先抢 `%TEMP%\cst_runner.lock`（记 pid / 开始时间 / 工程名）：另一条**活着的**链正在跑就直接
  抛错并打印持有者，不会两个 CST 实例互相污染；持锁进程已死则自动接管（忘了收尾也不会卡死）。
  要强跑用 `CSTRunner(force_lock=True)`（或环境变量 `CST_LOCK=0`，= 旧版无锁）——CST 双开吃内存且会互相破坏结果，别当默认。
  注意 TEMP 被沙箱按会话隔离时锁只管本会话，跨会话互斥要把 `CST_RUNNER_LOCK` 指到同一路径
- `cleanup_cst()` 默认**只关本进程新建/接管的 DE**（pid 用新建前后快照差集归属 + `connect_existing(adopt=True)` 接管），
  用户手动打开的 CST 窗口不受影响；`cleanup_cst(only_owned=False)` 才是全杀，仅限本机独占时用
- 若新建时进程快照失败，收尾会打印告警而**不**退化成全杀——看到告警需手动确认
- `de.close()` 不保证进程退出（实测出现过残留 DE 进程），必须显式清理
- **异常路径也要收尾**：脚本用 `try: ... finally: cleanup_cst(); release_lock()`。实测代价——一次失败脚本没走
  finally，遗留的 DE 锁住了工程目录，下一次求解直接返回 0、锁文件挡住后续所有运行（2026-11-30）

## 旧脚本兼容（2026-11-30 合版）

2026-09 的早期版本（37118 B）是**无锁、无幂等、无账本**的全自动行为。合版把新机制默认全开，
但每个都能用环境变量单独关掉——老脚本一行不用改就能回到旧语义：

| 环境变量 | 默认 | 置 0 后 = 旧版行为 |
|---|---|---|
| `CST_IDEMPOTENT` | 1 | `add_history()` 无条件追加，不跳过重复 |
| `CST_LOCK` | 1 | 不抢 `cst_runner.lock`，不因另一条链在跑而报错（双开自负） |
| `CST_SWEEP_RESUME` | 1 | `sweep_parameter()` 不读账本，全量重跑 |
| `CST_OUTPUT_ROOT` | `~/CST/output` | 换工程根（早期版本硬编码的默认值） |

- `connect_existing(adopt=True)`（默认）：把连接时正在运行的 DE 记进归属，`cleanup_cst()` 会关掉它，
  保持旧版「脚本跑完不留残进程」的收尾语义；要保住用户手动开的窗口就 `connect_existing(adopt=False)`
- 早期脚本硬编码的 import 路径现在指向同一份 `cst_runner.py`，
  所以「回到旧行为」靠上面几个开关，**不要**再去 copy 旧文件覆盖

## 结果状态标签（汇报必附）

| 标签 | 含义 |
|---|---|
| model-built-not-solved | 几何已建，未完成求解 |
| solver-failed | 求解失败 |
| export-failed | 求解完成但导出缺失/无效 |
| CST-validated | 几何+端口+求解+导出全过验收 |
| CST-regressed | 新结果差于历史已完成的权威结果 |

**证据档**（与标签一起报，详见 `references/evidence-and-validation.md`）：E1 跑通（求解返回 >0、导出非空、
表头校验过）→ E2 物理自洽（无源性、端口一致性、网格收敛等判据）→ E3 与外部基准一致（给出偏差数字）。
`CST-validated` 至少要到 E2；**只有 E3 可以说「复现了论文」**，E1/E2 一律说「跑通 / 自洽」。

## 坑清单（本机实测，2026-09-16）

| 现象 | 原因 | 对策 |
|---|---|---|
| S11≈0dB 且 S21≈-40dB（物理错误） | 未设背景延伸，端口被吸到延伸后的计算域边界外 | 端口前必须 `set_background_vacuum()` |
| 导出文件里是上一条曲线 | `SelectTreeItem` 对错误路径静默失败 | 导出后用 `must_contain` 校验表头 |
| 远场 ASCIIExport 报 "No plot data available" | 远场不能走树导出 | 用 `export_farfield_csv()`（FarfieldPlot 列表 API） |
| `GetProjectPath()` 报缺参数 | CST 2025 该 API 需要参数 | 用 `project.filename()`（runner 已修） |
| 优化器参数数为 0 | 未初始化参数列表 | 先 `Optimizer.InitParameterList` 再 `SelectParameter` |
| `start_solver()` 报 "Unknown error" | 异步启动吞掉真实错误 | 用同步 `run_solver()`（runner 已封装） |
| 参数按名读取报 bad lexical cast | 读参数按索引（0 起） | 用 `get_parameters()` |
| `de.active_project` 拿不到对象 | 它是方法 | 调用 `active_project()`（runner 已修） |
| 建模"成功"、求解 rc=1、导出正常，但 `min\|S11\|` 只有 −0.01 dB（全带 ≈0 dB），`get_parameters()` 比声明少一个 | CST 的 VBA **静默失败**：参数名大小写不敏感，已有 `D` 时再建 `d` 被丢弃，引用 `d` 的几何表达式失效 → 探针/端口建在错误位置 | build 后 `r.assert_model(params=[...], solids=[...])`；参数名双字母起步（`dp` 而非 `d`） |
| 导出文件看着有数据，但点数是 598 而不是 1001 / 曲线是隔壁那一列 | ASCIIExport 被中断、或 `SelectTreeItem` 指到了别的图 | `r.verify_export(...)` 逐点比对；点数不等直接判失败 |
| 上游说「远场导出后 `save()` 会损坏工程，必须 `save=False`」 | cst-runtime-cli 的 trap T3（跨版本现象） | **本机 CST 2025 未复现**（2026-11-30 实测：导出 → `save()` → 关闭 → `open_project` 重开 → 再导出远场，全成功、S11 1001 点完好）。正常 `save()` 即可；真遇到打不开的工程，再优先怀疑这一步 |
| 脚本异常退出后下一次运行报「锁被占用」/求解返回 0 | 异常路径没走收尾 → DE 残留锁住工程目录、`cst_runner.lock` 也没释放 | 脚本一律 `try/finally`：`cleanup_cst()` + `release_lock()`；`new_project()` 遇到**已死**进程的锁会自动接管 |

**踩到新坑 → 先往 `references/lessons.md` 追加一条再继续**（可 grep 的现象 + 一句话根因 + 改了哪一处 + 怎么验证）。
这张表只收「已收敛、可速查」的结论；排障过程留在 `solver-troubleshooting.md` / `lessons.md`，别往本文件搬。

## 参考文件

- `references/cst-interface-guide.md` — VBA 命令速查与已验证配方（**第 1–12 节为上游移植、本机未逐条复验**；
  第 13 节与文末「本机增补」才是本机实测。冲突时实测 > runner 源码 > 上游正文）
- `references/paper-to-model.md` — 论文 → 模型：按需检索、一页建模计划、参数状态四值、何时必须问人
- `references/evidence-and-validation.md` — 证据三档（E1/E2/E3）与验证清单：什么能算「复现」
- `references/lessons.md` — 踩坑账本（append-only；**新坑先写这里**再继续）
- `references/solver-troubleshooting.md` — 求解器排障（含端口悬浮诊断）
- `references/optimization.md` — 优化与参数研究：三种做法的取舍、CST 内置优化器 VBA 配方、
  网格/求解器收敛判据、代理模型流程、DOE 与敏感性、常见坑
- `references/project-layout.md` — .cst 工程内部结构
- `docs/ARCHITECTURE.md` — 分层、三条正确性不变量、错误模型、扩展点、未做的事
- `docs/VALIDATION.md` — 本机验证报告：WR-90 直通线回归、Zhang 2016 复现、主平面切面对齐、导出一致性
- `docs/REPRODUCIBILITY.md` — 复现命令、时间预算、换机器注意事项
- `docs/QUICKSTART.md` — 新用户 15 分钟上手（前置条件、安装、验证、第一次真机运行）
- `docs/FAQ.md` — 按报错原文查的常见问题（导入失败、锁残留、内存不足、点数不一致等）
- `tests/` — 五个离线测试（假对象，不启动 CST），改代码后的回归门
- `examples/` — `01_wr90_golden.py`（真机回归门，约 2.5 分钟）、`02_study.py`（槽宽 5 点扫参 + 账本续跑，约 11 分钟）、`03_optimize.py`（真机模式搜索，6 次求解约 9 分钟；`--verify-only` 复核）
