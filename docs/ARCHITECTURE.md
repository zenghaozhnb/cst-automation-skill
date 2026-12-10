# 架构与设计决策

这份文档面向"要审这个技能到底靠不靠谱"的人：它为什么这样分层、哪些不变量在保护结果的正确性、
出错时错误以什么形式出现、以及扩展新功能时应该挂在哪个位置。

## 1. 分层

```
SKILL.md / references/*.md        知识层：CST 的坑、验证配方、论文复现模板
        │
scripts/cst_runner.py             执行层：CSTRunner，把"意图"翻译成 VBA + 文件
scripts/cst_opt.py                算法层：目标函数、DOE、Pareto、模式搜索（纯计算，不碰 CST）
scripts/selfcheck.py              环境层：CST 安装/版本/DE 端口/依赖，只读
scripts/check_repo.py             卫生层：文档链接、版本号、绝对路径、CI 覆盖，只读
        │
cst.interface (本机 CST 自带)     CST 唯一官方 Python 入口：建 DE、开工程、run_solver、锁
        │
add_to_history(VBA)               唯一能改模型/读取运行结果的通道
        │
CST Studio Suite 2025
```

**为什么必须走 VBA**：`cst.interface` 只提供 `DesignEnvironment`、`Project`、`Solver` 这几个薄封装，
没有几何、材料、网格、结果 API。本机 `python_cst_libraries\cst` 里只有 `__init__.py`（78 行）、
`results.py`（只读 0D/1D）、`units.py`。所有建模与结果读取都通过 `add_to_history` 写 VBA 完成。

**为什么结果读文件而不读 `cst.results`**：`cst.results` 要求工程未在仿真、且必须 unpacked/unprotected，
会与锁、自动化流程打架；导出成 ASCII/CSV 再由 `parse_export`/`read_result_offline` 解析，可以离线复核、
可以进 CI、可以给论文当原始数据。

## 2. 三条正确性不变量

**(a) VBA 幂等**：同一段 history 命令第二次执行直接跳过，不再发给 CST。
实现：`add_history` 先读 `Project.m._GetHistory()`，把"名字 + 内容"归一化后与已有条目比较；
命中即返回 `{"skipped": True, "reason": "duplicate-history"}`。
前提：模型一直由本工具建模。手动在 GUI 里搭的模型不要依赖幂等（可用 `CST_IDEMPOTENT=0` 关掉）。
这一条解决的是真实故障：旧脚本第二次运行在已存在的几何上重复 `Create`，CST 抛
`This name already exists`，然后整个流程在"读结果"阶段以莫名其妙的错误收场。

**(b) 单实例独占**：同一时刻只允许一个脚本驱动一个 DE。锁文件 `%TEMP%\cst_runner.lock`（可用
`CST_RUNNER_LOCK` 覆盖），内容 `{pid, project, at}`；`new_project` 首先 `acquire_lock`，
PID 存活且不是自己就抛 `RuntimeError`。结束后 `cleanup_cst` 释放。`CST_LOCK=0` 是给"确定都清理干净了"
的场景留的开关，不是默认值。

**(c) 导出必须被验证**：`export_result` 之后用 `verify_export` 读回落盘文件、与 CST 内同一条曲线比较：
点数一致、每个点 |ΔdB| ≤ 0.05、谐振 |Δf| ≤ 1e-4 GHz。任何一条不满足即判失败。
这一条挡住的是"导出路径写错、导出了别的曲线、文件被 Excel 打开截断"这类静默错误——它们不会报错，
只会让论文里的数错。

## 3. 错误模型

- **参数/前置条件错误 → `ValueError`**：例如 `out_pattern` 里出现未知占位符、bounds 的键与 design 不一致。
- **CST 侧失败 → `RuntimeError`**：VBA 执行失败、DE 连接失败、锁被占、`verify_export` 不一致（附带两侧读数）。
- **可降级的情形 → 标准 `warnings.warn`**：例如读不到 history 时退回"进程级幂等"、`accuracy_db` 已被新流程
  取代。默认不打断流程，但会在 stderr 留痕，便于事后解释。
- **单点失败不污染整批**：`run_study` 里一个点失败记 `status="failed"` + `error` 字符串继续跑；
  `optimize` 里失败点记 `1e9` 分继续（`fail_soft=False` 可关掉）。批量任务"跑完再看哪几个失败"，
  而不是"一个点失败全部重来"。

## 4. 产物布局

```
<project_dir>/                      CST 工程（<name>.cst + 同名目录）
  ├─ Export/
  │    ├─ s11_L10.0_d18.0.txt       每个设计点一个导出文件（名字模式由调用方决定）
  │    ├─ _study.json               扫点账本：goal/params/score/status/时间
  │    ├─ _optimization.json        优化账本：start/deltas/bounds/evaluations/best
  │    └─ _run_manifest.json        运行指纹：skill 版本、Python、平台、CST 版本、CST_* 环境变量
```

账本全部是 `_write_json_atomic`（先写 `.tmp` 再 `os.replace`），中途断电不会留下半个 JSON。
同一目录下 CST 自己的 `Result/`、`Model/`、`Temp/` 不要动，那是求解器的工作区。

## 5. 一个气口：真机内存

本机可用物理内存常年在 1.7–1.9 GB（`Win32_PerfFormattedData_PerfOS_Memory` 实测；`systeminfo` 与
磁盘配额接口在沙箱里被拒）。时域求解器在网格 ~7 万格时即可报
`Error during construction of pre-conditioner. Not enough memory.`。
这不是脚本错误，是环境限制；`references/lessons.md` 记录了降网格的具体做法（缩腔体、减 L、收 zmax）。
判断依据：同一几何、同一设置，只有网格变密才复现 → 内存问题。

## 6. 扩展点

- **新建模原语**：在 `CSTRunner` 加 `add_*` 方法，内部用 `add_to_history` 写 VBA；同步在 `tests/test_compat.py`
  加一条 fake 断言，并在 `references/cst-interface-guide.md` 记一条语法与实测状态。
- **新结果类型**：优先导出成文件 + `parse_export` 支持，而不是去调 `cst.results`。
- **新优化算法**：在 `cst_opt` 里加一个 `(evaluate, x0, ...) -> dict` 的函数，`CSTRunner.optimize` 只负责
  把它接上求解器；这样算法可以离线测（`tests/test_opt.py` 不启动 CST）。
- **新验证配方**：加到 `references/evidence-and-validation.md`，必须给出"用什么工程、断言什么、实测读数"。

## 7. 未做的事（诚实清单）

- 只用本机 CST 2025 验证过；2024 及更早版本未测（`cst.interface` 的 `new()`/`connect_to_any()` 签名可能不同）。
- 没有做多进程并发建模（锁是进程级单实例）。
- 没有封装材料库/边界条件全集，只覆盖真空背景、unit cell、波导端口、平面波。
- `verify_export` 的容差（0.05 dB / 1e-4 GHz）对非常陡的谐振可能偏严，遇到时用 `atol_db` 放宽并在报告里注明。
