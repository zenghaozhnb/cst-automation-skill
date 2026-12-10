# 复现指南

目标：换一台装了 CST 2025 的 Windows 机器，按下面步骤能在 15 分钟内得到 `docs/VALIDATION.md` 里的关键读数。
所有路径以仓库根为准；脚本不依赖本机目录，`CST_ROOT` 可指定安装位置。

## 0. 前置

- Windows 10/11，CST Studio Suite 2025（默认装在 `C:\Program Files\CST Studio Suite 2025`；装在别处时设 `CST_ROOT`）
- Python 3.9+（本机 3.10），只用标准库，无第三方依赖
- 至少 2 GB 可用物理内存；8 万格以上的模型会撞内存上限（见 VALIDATION §5）

```powershell
python scripts\selfcheck.py          # 应输出 RESULT: OK 和 CST 版本
```

`selfcheck.py` 只读，不启动 CST、不写工程。

## 1. 离线回归（不需要 CST，约 20 秒）

```powershell
python tests\test_compat.py
python tests\test_lock.py
python tests\test_idempotent_sweep.py
python tests\test_opt.py
python tests\test_study.py
```

期望：五个脚本都以 `ALL PASS` 结尾。它们用假对象替掉 CST，覆盖 VBA 语法、幂等、锁、扫参账本、
目标函数/DOE/模式搜索、`run_study`/`optimize` 的账本与恢复逻辑。CI 只跑这一层。

## 2. 真机 golden case：WR-90 两端口直通线（约 2.5 分钟）

```powershell
python examples\01_wr90_golden.py
```

它建 40 mm 的 WR-90 直通线、跑时域、从两个端口各导出 1001 点并逐点回读校验，断言：

- 最差 `|S11| ≤ −30 dB`（本机实测 −102.90 dB）；
- `|S21|` 全带在 ±0.1 dB 内（实测 −0.000…0.000 dB）；
- 两个端口的 `verify_export` 都一致（实测 1001/1001 点，max|Δ| = 0.0 dB）。

打印 `GOLDEN OK` 即通过；失败时脚本打印实测值并以非 0 退出。换 CST 版本后这一步是回归门槛。
它**不测谐振**——空波导没有可反射的东西；谐振与带宽的读数在 `VALIDATION.md` §2。

## 3. 参数研究（真机，约 11 分钟）

```powershell
python examples\02_study.py     # WR-90 感性虹膜槽宽 5 点: 12/10/8/6/5 mm
```

每个设计点约 2 分钟，共 ~11 分钟；输出 `Export\s11_slot<宽>.txt` 与账本
`Export\_study.json`。断言用三条"可证伪"的条件：5 点全 ok、分数跨度 ≥ 3 dB、
5 个分数互不相同——即参数确实进入了求解器。中断后再跑一次，账本里已 ok 且文件仍在的点
会直接跳过（本次实测 5/5 全跳过）。

历史教训：早期用"虹膜沿 z 平移"当探针，四点结果逐点差 < 1e-5 dB，曾被误判为
"参数化重建没生效"。实际上匹配线上单个不连续体的 |S11| 幅度与轴向位置无关，只改相位；
换槽宽后立刻出现 10.9 dB 的差异。`references/lessons.md` 2026-12-10 行记了这件事。

`optimize()` 的算法层（目标函数、DOE、模式搜索、Pareto）由 `tests/test_opt.py` 与
`tests/test_study.py` 离线覆盖；真机优化案例见 §4 与 `examples\03_optimize.py`。

## 4. 论文里的扫点（Zhang 2016 馈电点，6 点，约 9 分钟）

见 `VALIDATION.md` §2.4：每个馈电位置一个工程，逐点重建几何、求解、导出。
这是本仓验证过的扫参写法，代价是每点重建几何而不是改参数。
## 5. 论文复现案例（Zhang 2016）

原始工程与脚本不随仓库分发（体积与版权原因），复现步骤：

1. 按 `references/paper-to-model.md` 的模板，把论文 Table I 的参数填成建模脚本；
2. 4 个主平面监视器 + 波导端口，fmax 3.2 GHz，网格 8 万格以内；
3. 跑完用 `verify_export` 复核 S11 导出，再用 `export_farfield_csv` 导方向图；
4. 与 `VALIDATION.md` §2 的读数对照：谐振 2.91 GHz 量级、Dmax 10.7 dBi 量级、φ=0/90 的 HPBW 68°/34°。

若读数系统性偏离（例如谐振偏 50 MHz 以上），先查馈电点口径（距中心 vs 角点）与介质厚度单位。

## 6. 换机器时最容易错的三件事

1. **CST 安装路径**：设 `CST_ROOT`，或在 `Program Files` 下装；`selfcheck` 会打印实际找到的路径。
2. **端口/许可证**：`cst.interface` 启动 DE 需要本机 license；无 license 时 `new_project` 会抛
   `failed to start DesignEnvironment`，此时测不了真机案例，只能跑 §1 的离线回归。
3. **内存**：任务管理器里可用物理内存 < 2 GB 时，把 fmax 与腔体尺寸按 `references/lessons.md` 的降网格做法
   缩到 5–8 万格，否则会看到 pre-conditioner 内存错误（那不是脚本 bug）。

## 7. 时间预算

| 步骤 | 本机实测 |
|---|---|
| 离线回归 | ~20 s |
| golden case | ~90 s |
| 长度 3 点扫描 | ~2 min |
| 优化 6 次评估 | ~4 min |
| 论文复现（含 4 平面方向图） | ~15 min |
