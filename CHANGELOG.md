# Changelog

所有值得记录的变更都写在这里。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
版本号遵循 [SemVer](https://semver.org/lang/zh-CN/)。

## [0.6.1] — 2026-12-11

### 新增
- `read_result_offline(tree_item, project=...)`：可以传 `.cst` 路径或工程目录，**不需要**先打开工程
  就能离线读结果（此前只能读当前打开的那个工程，关掉 DE 即失效）。
- `add_polygon_extrude()` 自动补闭合点：CST 的 `Polygon3D` 要求首尾同点，只给 4 个角点会报
  `The specified curve is not closed and planar`；现在函数替你补齐，点少于 3 个直接 `ValueError`。

### 修复
- `docs/VALIDATION.md` §5 新增"能力矩阵核对"：多边形拉伸、布尔减、场点云导出、Python 3.11
  四个格子从 ⚠️ 升级为 ✅，判据是同一虹膜用三种建模式给出逐点最大差 **0.0001 dB** 的 |S11| 曲线。
- Python 版本说明纠正：CST 2025 自带 `_cst_interface.cp310/cp311/cp312` 三个 pyd，
  3.10/3.11/3.12 都可用（原文误写"只有 3.10.x"）；`selfcheck.py` 的版本闸门同步放宽。
- `references/cst-interface-guide.md` 增加「多边形拉伸」VBA 模板与三条硬约束；
  `references/lessons.md` 补两条当日新坑。

## [0.6.0] — 2026-12-10

### 新增
- `examples/00_offline_demo.py`：无需 CST 的离线演示（目标函数 + 敏感性 + 两种优化器 +
  曲线分析 + 账本），把"算法层/取数层"变成任何人可自证的证据。
- `scripts/check_repo.py`：仓库卫生门禁——必备文件、相对链接、版本号一致（runner/CHANGELOG/CITATION）、
  SKILL frontmatter、绝对路径、疑似令牌、CI 是否覆盖全部测试。
- `docs/QUICKSTART.md` / `docs/FAQ.md`：15 分钟上手 + 按报错原文查的常见问题。
- `CSTRunner.analyze_curve()`：离线读导出的 ASCII（S 参数或远场样本列），返回谐振点、最小值、
  −10 dB 带与中心频率；采样精度语义（不插值出假极值）。

### 修复
- **（P0）移除了硬编码的 CST 安装路径**：`cst_runner.py` 顶部改为 `_cst_roots()` + `_load_interface()`，
  自动探测 `CST_ROOT`/`CST_STUDIO_ROOT`/`Program Files`/`C:\`/`D:\`；找不到时抛带四步排查的
  `ImportError`，而不是 import 期直接失败。此前 CST 装在非 `D:\` 的机器**完全无法导入**。
- 补上被调用但从未定义的 `_cst_roots()`（此前 `cst_version_string()` 等路径存在潜在 `NameError`）。
- `cst_version_string()` 在 API 不返回版号时，从安装目录名（`CST Studio Suite 2025`）推断年份。
- `selfcheck.py` 移入源目录（原只存在于发布副本），与仓库同源。
- 文档中的本机绝对路径（CST 盘符、论文 PDF 路径）改为通用描述。
- check_repo.py / selfcheck.py 强制 stdout 为 UTF-8：Windows 控制台默认 cp1252，
  打印中文会 UnicodeEncodeError（CI 的 Windows 任务实测挂在 print 上，Linux 任务不受影响）。

### 文档
- README 增加"前置条件"表（系统/CST/精确 Python 版本/依赖/内存）、每客户端安装表、
  离线 demo 与预期输出、下载后自证路径；"已知限制"补充单机验证与版本范围。
- `SKILL.md`：frontmatter 补 `license: MIT`；"环境事实（勿改）"改为"参考，每台机器不同"，写明 `CST_ROOT`。

### 测试
- `tests/test_compat.py` 新增 K 段 12 项：`analyze_curve` 的谐振/交叉/带窗/异常/乱序导出。
- CI 增加 `examples/00_offline_demo.py` 与 `scripts/check_repo.py` 两步。

## [0.5.0] — 2026-12-10

### 新增
- `cst_opt.differential_evolution()`：DE/rand/1/bin，盒约束、固定 `seed` 可复现、`max_evals` 硬上限；
  预算小于种群大小时退化为“随机采样取最优”，不假装收敛。
- `CSTRunner.optimize(method="de")`：把 DE 接到真机求解上（`popsize`/`seed` 可选），`_optimization.json`
  新增 `method` 字段；缺 `bounds` 或方法名未知时立即报错，而不是静默退回。
- `references/optimization.md` §5 补“什么时候用 DE、什么时候回到模式搜索”，README/SKILL 同步。

### 测试
- `tests/test_opt.py` 新增 8 项：到达二次极小、预算上限、评估日志完整、同种子可复现、缓存复用、
  小预算退化、边界校验、种群校验。
- `tests/test_study.py` 新增 6 项：DE 接真机路径收敛、预算、账本 `method`、缺边界报错、未知方法报错。

## [0.4.0] — 2026-12-10

### 新增
- `scripts/cst_opt.py`：目标函数（`Goal`、`min_in_band`、`max_in_band`、`value_at_goal`、`bandwidth_goal`）、
  插值与谐振细化（`value_at`、`find_resonance`）、带宽计算（`bandwidth_below`、`summarize_s11`）、
  DOE（`latin_hypercube`、`full_factorial`、`oat_points`）、敏感性（`oat_sensitivity`）、
  多目标（`pareto_front`、`best_record`）、报告表（`design_table`）、坐标模式搜索（`pattern_search`）。
- `CSTRunner.run_study()`：批量设计点 + 目标函数 + 续跑账本 + 最优设计。
- `CSTRunner.optimize()`：坐标模式搜索驱动 CST，预算可控，失败点可软处理，写 `_optimization.json`。
- `CSTRunner.manifest()`：运行指纹（技能版本、Python、平台、CST 版本、`CST_*` 环境变量）。
- `parse_export()` / `score_export()` / `cst_version_string()` / `CSTRunner.evaluate_design()`。
- `references/optimization.md`：三种优化路线（脚本扫点 / CST 内置优化器 / 代理模型）的取舍、内置优化器
  VBA 配方、收敛判据、DOE 与常见坑。
- `docs/ARCHITECTURE.md`、`docs/VALIDATION.md`、`docs/REPRODUCIBILITY.md`。
- `examples/01_wr90_golden.py`：真机回归门（WR-90 两端口直通线，约 2.5 分钟）。
- `examples/02_study.py`：真机扫参示例（虹膜槽宽 5 点），分数跨度 10.9 dB，账本续跑实测 5/5 命中。
- `examples/03_optimize.py`：真机优化示例（模式搜索 6 次求解，收敛到 10.00 mm / −21.92 dB），`--verify-only` 可离线复核。
- 更正一条历史判断：早期"虹膜沿 z 平移结果不变"被误读为参数化重建失效；实为 |S11| 幅度与轴向位置无关。`run_study`/`optimize` 由此取得真机验证（`docs/VALIDATION.md` §2.6）。
- `tests/test_opt.py`、`tests/test_study.py`：离线验证算法层与 study/optimize 层。
- 项目文件：`README.md`、`CITATION.cff`、`CONTRIBUTING.md`、`SECURITY.md`、本 CHANGELOG。

### 变更
- 默认工程根从硬编码路径改为 `~/CST/output`（可用 `CST_OUTPUT_ROOT` 覆盖）。
- 离线测试从 3 个扩到 5 个；CI 覆盖全部 + examples 编译。

### 修复
- `tests/test_study.py` 在 `import cst_runner` 前先安装 `cst` 替身（`_stub.install()`）。没有安装 CST 的机器（含 GitHub Actions 的四种组合）此前会在 `from cst import interface` 处直接崩溃，CI 因此全红；本机侥幸通过掩盖了它。修复后 CI 首次覆盖 examples 编译 + 五个测试套件，ubuntu/windows × py3.10/3.12 四路全绿（run 48577504959）。

### 验证
- 真机 WR-90 两端口直通线：1,620 格、112 s、最差 |S11| −102.90 dB、|S21| −0.000…0.000 dB、1001 点逐点回读一致。
- 论文复现试跑（Zhang 2016）：谐振 2.9102 GHz、−22.14 dB、Dmax 10.76 dBi；馈电点扫描 6 点账本。
- 主平面切面对齐：φ=0/90 → HPBW 68°/34°，峰值均在 θ=0°；对照实验证明换馈电轴后精确互换。

## [0.3.0] — 2026-11-30

### 新增
- `add_history()` 幂等（`on_duplicate="skip"`、`duplicates_skipped`、`CST_IDEMPOTENT=0` 可关）。
- 单实例锁：`%TEMP%\cst_runner.lock`、死进程自动接管、`force_lock` / `CST_LOCK=0`。
- `sweep_parameter()` 原子账本 + 续跑（`_sweep_<参数>.json`）。
- `verify_export()`：导出后逐点回读比对（点数、dB、频率轴）。
- `cleanup_cst(only_owned=True)` 与 `connect_existing(adopt=True)` 的进程归属。
- 证据三档 E1/E2/E3、论文→模型模板、坑清单。

### 验证
- 早期一次 2.7–3.2 GHz 天线实验（模型未入库）：网格 +5.7%，带内平均差 1.3 dB、谐振频移 0.33%。
  本条只保留方法结论，具体读数不再作为 WR-90 的验证依据（见 `docs/VALIDATION.md` §1.1）。
- 导出一致性：1001/1001 点，max|Δ| = 0.0 dB；截断/导错曲线/tree 错误三种负例均被拦截。

## [0.2.0] — 2026-09-17

### 新增
- 首个全自动建模—求解—导出的端到端脚本（贴片天线），验证 `cst.interface` 与 VBA history 的完整链路。

## [0.1.0] — 2026-09-16

### 新增
- `scripts/cst_runner.py`：CSTRunner 初版，VBA 配方移植自 Neil2DP/cst-paper-sim-skills（MIT）。
- `SKILL.md`、`references/cst-interface-guide.md`、坑清单初版。
