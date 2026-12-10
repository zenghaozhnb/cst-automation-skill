# 优化与参数研究：三种做法、边界与收敛判据

本文件回答一个具体问题：**在 CST 里想把一个指标调好，脚本应该怎么写，哪些数字能进论文**。
所有 API 名称都来自本机 CST 2025 官方帮助（`VBA_3D/special_vbasolver/special_vbasolver_optimizer_object.htm`、
`.../special_vbasolver_parametersweep_object.htm`），实测入口是 `cst.interface`，不依赖 `cst.results`。

## 0. 先决定用哪条路

| 做法 | 适用 | 代价 | 可复现性 |
|---|---|---|---|
| A. 脚本扫点 `run_study` | 1–3 个变量、需要逐点审计、论文里要画"指标 vs 参数" | 每点一次求解 | 最高：每点一个工程/导出文件 + JSON 账本 |
| B. CST 内置优化器（VBA） | 变量多、目标复杂、已在 GUI 里配好结果模板 | 求解次数由算法控制，不可预测 | 中：优化器状态在工程内，需要额外导出 |
| C. 代理模型 + 全波复核 | 单次求解很贵（> 10 min）、需要全局搜索 | 额外建模拟合，且必须全波复核 | 中：依赖采样与模型选择记录 |

默认选 A。B 适合"已经在手动调、想让它自动跑"的情况；C 只在 A/B 都太慢时上，见第 5 节。

## 1. A：脚本扫点（`run_study`）

```python
from cst_runner import CSTRunner
import cst_opt

goal = cst_opt.min_in_band("S11 depth", 2.8, 3.0)      # 2.8–3.0 GHz 内的最低 |S11|
designs = [{"Lp": v, "d": 18.0} for v in (10, 11, 12, 13, 14)]

with CSTRunner().new_project("patch_scan") as r:
    res = r.run_study(designs, goal,
                      "1D Results\\S-Parameters\\S1,1",
                      str(r.export_dir / "s11_L{Lp}_d{d}.txt"))
print(res["best"], res["n_ok"], "/", res["n_total"])
```

产物：`Export/s11_L10.0_d18.0.txt` 每点一份，`Export/_study.json` 账本（含每点状态、分数、时间）。
账本按"参数四舍五入 12 位"去重，`resume=True`（默认）重跑时跳过已完成且文件仍在的点——**中断后重跑不会重复算**。

写论文时报告：点数、每点求解时间、搜索范围、最优点的完整工程参数、以及第 4 节的收敛证据。

## 2. B：CST 内置优化器（VBA）

`cst.interface` 没有任何优化器 API；内置优化器只能通过工程内 VBA 调用。下面每个方法名都核对过本机帮助：

```vba
' 1) 声明参数与范围（名字必须是工程里 <Parameter List> 的参数名）
Optimizer.SelectParameter "Lp", True
Optimizer.SetParameterInit "Lp", 12.0
Optimizer.SetParameterMin  "Lp", 10.0
Optimizer.SetParameterMax  "Lp", 14.0

' 2) 定义目标：类型只有 "0D Result" / "1D Result" / "1DC Result"
goalID = Optimizer.AddGoal("1D Result")
Optimizer.SelectGoal goalID, True
Optimizer.SetGoalOperator "<"
Optimizer.SetGoalTarget 0.0
Optimizer.SetGoalWeight 1.0
Optimizer.SetGoalTemplateBased0DResultName "S11_fctr"   ' 目标必须绑定工程里的 result template

' 3) 选算法并开跑
Optimizer.SetOptimizerType "Trust_Region"
Optimizer.SetNumRefinements 1
Optimizer.SetMinMaxAuto 10        ' 每个参数 10 个初始采样
Optimizer.Start

' 4) 停止条件（任选，可叠加）
Optimizer.SetMaxEval 200
Optimizer.SetGoalFunctionLevel -20
Optimizer.SetMinSimplexSize 1e-3
Optimizer.SetAccuracy 0.01        ' 1%
```

可选算法：`Trust_Region`、`Nelder_Mead_Simplex`、`CMAES`、`Genetic_Algorithm`、`Particle_Swarm`、
`Interpolated_NR_VariableMetric`、`Classic Powell`。停止条件的语义：参数归一化变化低于阈值、评估次数用完、
目标函数达到设定水平，任一满足即停；目标值 ≤ 0 时自动终止。

**三个硬前提，缺一即失败：**
1. 目标必须是工程里已存在的 **result template**（0D/1D/1DC），不能传一个表达式；
2. 老式 "S-Parameter goal" 已废弃，`min/max` 运算符只对 S 参数模板的 amplitude/dB 可用；
3. 优化器在**当前**求解器上跑，脚本开跑前要 `run_solver()` 把工程"提交"给优化器。

跑完把最优参数与结果**导出成文件**（`export_result` / `export_1d_csv`），否则优化只留在工程里，无法审计。

参考：CST 官方说明"局部优化器收敛快但易陷局部极小，应与参数研究/全局方法配合"；CST 的 TRF 培训材料建议
把 face constraint 与灵敏度一起用，并以归一化参数变化 < 1% 为收敛判据。

## 3. C：代理模型 + 全波复核

文献里成熟的做法（Fu 2025：特征辅助 ANN 代理 + trust region；Koziel 2022：response features + inverse
surrogate；Farooq 2026：LHS 采样 + 代理引导 DE，每轮只用 10–12 次全波复核）：

1. `cst_opt.latin_hypercube(n, bounds)` 采样 20–40 点，全部真跑（这些是"训练集"，也是复核基线）；
2. 用 sklearn 的 `GaussianProcessRegressor` 或 `RandomForest` 拟合 `score → 参数`；
3. 在代理上做全局搜索（DE/PSO/BO），得到 1–3 个候选；
4. **每个候选真跑一次**，与代理预测比较：偏差超阈值（例如 |Δscore| > 3 dB）就加采样点重拟合；
5. 直到"代理最优"与"真跑最优"一致，或预算耗尽。

关键纪律：代理只用来**排序候选**，不用来出数；论文里的每个数字都必须来自全波求解。采样点与复核记录进
`_study.json`，拟合脚本与随机种子一起提交。

## 4. 收敛证据：什么叫"算够了"

三件事分开做，缺一不可：

**4.1 网格收敛**（本技能 E2 实测流程）：同一几何、同一求解器设置，改 fmax（或 `set_mesh_cells_per_wavelength`
的密度）得到 2–3 个网格，比较 |S11| 曲线最大差与谐振频率偏移。本机一次 2.7–3.2 GHz 天线实验里，
网格加 5.7% 带来 +9.4 MHz 的谐振频移，而逐点最大差到十几 dB、带内平均差 1.3 dB
（该模型未随仓库分发，数字不能直接引用；详见 `docs/VALIDATION.md` §1.1）。
**结论：在陡峭谐振点附近最大值差会很大，判据应放在关注频段的平均差 + 谐振频移，而不是全带最大值。**

**4.2 求解器收敛**：时域求解器的自适应网格判据（`run_time_domain_solver(accuracy_db=-30)`，-30 dB 对应
约 1%），以及相邻两次 mesh adaptation 的 ΔS。文献（Coelho 2026）把 ΔS < 1e-3 作为停网格的条件；
CST 高级培训材料用 ΔS < 1%。二者都是"相邻迭代"的判据，不是"与真值"的判据。

**4.3 与外部证据比对**：解析解（WR-90 空波导）、实测（论文 Fig. 11 数字化）、或另一篇论文的仿真值。
本技能的 `references/evidence-and-validation.md` 给了两条完整实例与各自的读数。

写进论文的最小集合：网格表（格数、f_res、带内平均差）、求解器精度设置、与外部证据的偏差与被解释的原因。

## 5. 本技能的优化循环（`optimize`）

```python
opt = r.optimize(start={"Lp": 13.0, "d": 19.0},
                 deltas={"Lp": 1.0, "d": 1.0},
                 goal=goal,
                 export_tree="1D Results\\S-Parameters\\S1,1",
                 out_pattern=str(r.export_dir / "opt_L{Lp:.2f}_d{d:.2f}.txt"),
                 bounds={"Lp": (10, 14), "d": (14, 20)},
                 max_evals=24, step_floor=0.2)
```

默认实现是**坐标模式搜索**：每轮沿各坐标 ±step 试探，取最优，全部失败则 step 减半，低于 `step_floor` 收敛。
优点：无梯度、无模型、每步可解释，预算完全可控（`max_evals`）。缺点：一次只动一个轴，遇到旋转的窄谷
（两个尺寸互相补偿）会来回横跳；此时换成 `method="de"`：

```python
opt = r.optimize(start={"Lp": 13.0, "d": 19.0},
                 deltas={"Lp": 1.0, "d": 1.0},      # pattern 用；de 忽略
                 goal=goal,
                 export_tree="1D Results\\S-Parameters\\S1,1",
                 out_pattern=str(r.export_dir / "de_L{Lp:.2f}_d{d:.2f}.txt"),
                 bounds={"Lp": (10, 14), "d": (14, 20)},   # de 必须给齐边界
                 method="de", popsize=4, seed=7,
                 max_evals=40)
```

**差分进化（DE/rand/1/bin）**：种群整体移动，不依赖初值，也不要求坐标解耦；`F=0.7`、`CR=0.9` 是
2–10 维的文献默认值。代价是每代要 `popsize` 次求解，所以小预算下先看模式搜索：`popsize=4` 时
40 次评估只有 10 代，够从远处拉近、不够收敛到小数点后两位。相同 `seed` 加相同目标函数 = 完全
相同的历史，这一点写进了 `tests/test_opt.py`。

选择建议：**有像样的初值 → pattern；初值不可信或变量互相补偿 → de**；单次求解 > 10 min → 两者都
太贵，先按第 3 节做代理模型。

预算估计：`单次求解时间 × (1 + max_evals)`。WR-90 实测 26 s/次，24 次约 10 min；全波工程 10 min/次时，
24 次就是 4 小时，先考虑代理模型。

`fail_soft=True` 时单点失败记 `1e9` 分继续，最后用 `manifest` 里的 `evaluations` 检查失败点；
`fail_soft=False` 则立即抛错——交付前建议后者，把问题暴露在跑完之前。

## 6. DOE 与敏感性（用来看"先调谁"）

```python
import cst_opt
pts   = cst_opt.latin_hypercube(12, {"Lp": (10, 14), "d": (14, 20)}, seed=7)
res   = r.run_study(pts, goal, tree, pattern)
sweep = cst_opt.oat_sensitivity(res["records"], res["records"][0])
print(cst_opt.design_table(res["records"], sort_by="score"))   # markdown 表，可直接贴进论文附录
```

`oat_sensitivity` 输出每个参数在其余参数固定时的斜率与方向（`better-when-up` / `worse-when-up`），
用来排优化顺序：先把"单调且敏感"的参数推到边界，再对剩余参数做模式搜索。
`pareto_front(records, [("Dmax","max"), ("area","min")])` 用于多目标取舍。

一条经验：**先 OAT 定范围，再 LHS 看交互，最后局部搜索收敛**。直接上全局优化器往往把一半预算花在坏区域。

## 7. 常见坑

1. 优化器目标绑不到模板 → `AddGoal` 的 goal 类型选错，或工程里没有对应 result template。
2. 扫参结果找不到 → 参数扫描是独立对象，结果存成 `3D:RunID:N`，要用 `get_result_1d` 带 `run_id` 读。
3. 改了参数没 `rebuild()` → 求解用的还是旧几何；`run_study`/`optimize` 内部已处理，手写循环别忘了。
4. 网格不随 fmax 加密 → 先看 `update_mesh` 是否报错（见 lessons.md），必要时手动 `Mesh.Reset` 或直接改
   全局网格属性。
5. 用 `cst.results` 读正在仿真的工程 → 报错；脚本路线应统一走 `export_result` 导出文件，再用
   `read_result_offline`/`verify_export` 复核。
