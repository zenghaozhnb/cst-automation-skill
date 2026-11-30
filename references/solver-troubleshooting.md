# CST 2025 Time-Domain 求解器启动故障排查指南

> 适用版本: CST Studio Suite 2025.2
> 适用现象: `start_solver()` 报 "Simulation could not be started. Unknown error"
> 所有结论均经过真机验证 (Python COM + 进程监控 + 日志读取), 非泛泛而谈。
>
> 来源：Neil2DP/cst-paper-sim-skills（skills/cst-em-sim/references/），MIT License，
> 原文版权归原作者；本工作区增补内容见文末「本机增补（2026-09-16）」章节。
> ⚠️ 原文与「本机增补」冲突的表述（如 Python 解释器要求）以本机增补为准。

---

## TL;DR (核心结论)

遇到 "Simulation could not be started. Unknown error" 时, 最常见的**不是** license、
DCS、求解器 exe、权限、依赖的问题, 而是两个独立的问题:

1. **测试模型缺少激励源** (无端口/无平面波) —— 时域求解器必须有激励源, 否则会报
   `ERROR: No valid excitation sources defined. Maybe some ports are defined
   outside the calculation domain`. 这是真正的根因。
2. **`m.start_solver()` (异步) 会把这个真实错误吞掉**, 只对外抛 "Unknown error",
   误导排查方向。**改用 `m.run_solver()` (同步) 才会显示真实错误信息。**

---

## 一、根因诊断

### 1.1 失败真相: 用 run_solver 才能看到真实错误

| 调用方式 | 行为 | 错误信息 |
|---------|------|---------|
| `m.start_solver()` (异步) | 立即返回, 看似成功或抛 "Unknown error"; `is_solver_running()` 报 True ~30s 但实际无进程 | "Simulation could not be started. **Unknown error**" (误导) |
| `m.run_solver()` (同步) | 阻塞到完成, 抛出真实异常 | "**ERROR: No valid excitation sources defined.** Maybe some ports are defined outside the calculation domain" |

### 1.2 排查时先排除的"嫌疑犯"

| 嫌疑 | 检查方法 | 排除依据 |
|------|---------|---------|
| 求解器 exe 缺失/损坏 | `<CST安装目录>\AMD64\Solver_HF_TD_AMD64.exe` 是否存在且数字签名有效; `Result\MCalc.log` 是否记录 `Solver_HF_TD_AMD64` 已运行 | exe 完好且日志显示实际执行过, 则排除 |
| DCS (分布式计算服务) 配置错误 | 关闭 DC (`UseDistributedComputingForParameters(False)`) 后重试, 行为是否变化 | 行为完全不变, 则 DCS 不是问题 |
| License 被拒 | 仅当 `run_solver()` 报 license 类错误时才需要排查; 一般 "Unknown error" 与 license 无关 | 授权问题请走所在机构/许可证管理员的流程, 不建议自行处置 |

### 1.3 唯一真正的根因

**模型缺少激励源 (excitation source)。** 时域求解器需要至少一个激励 (Waveguide Port /
Discrete Port / Plane Wave / 远场激励) 才能运行。仅有 PEC brick + 全电壁边界 + 频率范围
**不足以**启动求解 —— 这套配置没有能量注入路径, 求解器在 pre-dispatch 检查阶段就拒绝了。

`start_solver()` 在 pre-dispatch 失败时只抛 "Unknown error" 是 CST COM API 的已知行为
(异步接口不回传详细错误); `run_solver()` (同步) 才会回传 solver 真实报错。

---

## 二、修复方法 (按优先级)

### 修复 1 (首要): 确保模型有有效激励源

时域求解器必须至少有一个下列激励:

- **Waveguide Port** (波导端口, 最常用, S 参数精度最高) —— 适合同轴线/微带/波导口
- **Discrete Port** (离散端口, S/V/I 型) —— 适合快速验证、内部馈电点
- **Plane Wave** (平面波) —— 适合 RCS、天线接收方向图
- **Field Source / Farfield Source** —— 适合近场-远场耦合

最小可跑示例见下文 "五、最小可运行模型模板"。

### 修复 2 (配套): 用 run_solver 替代 start_solver

自动化脚本里凡是 `self.m.start_solver()` 并把 "Unknown error" 当作 "COM 时序问题"
重试轮询的写法**都是错误的**, 它掩盖了真实错误。改用同步 `run_solver()`,
让真实错误直接抛出:

```python
try:
    self.m.run_solver()        # 同步, 阻塞到完成, 抛真实错误
    print("    求解完成")
    return 1
except RuntimeError as e:
    msg = str(e)
    print(f"    求解失败: {msg[:300]}")
    return 0
```

### 修复 3 (可选): 显式关闭分布式计算, 强制本地求解

若怀疑 DCS 介入 (作为排查手段):

```python
m.UseDistributedComputingForParameters(False)   # 关闭参数扫描的 DC
m.UseDistributedComputingMemorySetting(False)   # 关闭 DC 内存模式
m.run_solver()                                   # 本地直接求解
```

或 GUI 路径: `Home -> Simulation -> Solver` 对话框里把 "Distributed Computing" 取消勾选。

---

## 三、快速诊断流程 (下次遇到 "Unknown error" 按此走)

```
1. 改用 run_solver() 跑一次, 读取真实异常信息
   └─ 若 "No valid excitation sources defined" -> 加端口/平面波 (最常见)
   └─ 若 "Unable to generate mesh lines"        -> 检查几何/背景材料/边界
   └─ 若 "ports defined outside the calculation domain" -> 检查端口位置 vs 背景范围
   └─ 若 license 相关错误                        -> 走所在机构授权流程, 勿自行处置

2. DCS 检查 (仅当怀疑分布式问题):
   m.UseDistributedComputingForParameters(False) 后重试
   - 行为不变 -> DCS 不是问题
   - 行为变好 -> DCS 配置问题, 查 DC 日志:
     C:\ProgramData\CST AG\DC\<主控端口>\CSTDCMainController*.log
     C:\ProgramData\CST AG\DC\<求解端口>\CSTDCSolverServer*.log

3. 读日志定位:
   <ProjectDir>\Result\Model.log        (求解器统计/错误)
   <ProjectDir>\Result\MCalc.log        (矩阵计算 + 求解器启动记录)
   <ProjectDir>\Result\output.txt       (求解器 stdout)
   <ProjectDir>\Result\simulation_overview.json  (return_code / license_type)
```

---

## 四、常见错误信息对照表

| run_solver 抛出的真实错误 | 根因 | 修复 |
|--------------------------|------|------|
| `No valid excitation sources defined` | 模型无端口/平面波 | 加 Waveguide Port 或 Discrete Port 或 Plane Wave |
| `ports are defined outside the calculation domain` | 端口超出背景材料范围 | 扩大 Background X/Y/Z range 包住端口 |
| `Unable to generate mesh lines` | 几何/材料/边界冲突 | 检查 brick material, 边界类型, 用 `Mesh.Update` 看报错 |
| `Terminated on unknown error` (无详细) | 通常是几何/网格问题 | 先单独 `Mesh.Update` 排查 |
| `License ...` 类 | 授权 | 走所在机构/许可证管理员的授权流程 |
| `start_solver` 抛 "Unknown error" | start_solver 吞错误 | **改用 run_solver() 看真实错误** |

---

## 五、最小可运行模型模板 (已验证语法)

以下模板验证过 VBA 语法正确 (注意 CST 2025 的属性名版本敏感):

```python
# 时域求解器最小可跑模型: PEC 腔体 + Discrete Port
import os, sys
sys.path.insert(0, os.path.join(os.environ["CST_INSTALLPATH_2025"],
                                "AMD64", "python_cst_libraries"))
import cst
from cst.interface import DesignEnvironment

de = DesignEnvironment()
proj = de.new_mws()
m = proj.model3d

# 全电壁边界 (构成封闭 PEC 腔体)
m.add_to_history("bounds", 'With Boundary\n'
    ' .Xmin "electric"\n .Xmax "electric"\n'
    ' .Ymin "electric"\n .Ymax "electric"\n'
    ' .Zmin "electric"\n .Zmax "electric"\n'
    'End With')

# 关键: 必须有激励源! 这里用 Discrete Port
# ⚠️ DiscretePort VBA 语法在不同 CST 版本差异大, 务必先在 GUI 录制一次宏确认
# CST 2025 验证语法 (Type 必须是 "SParameter" 无连字符):
m.add_to_history("port", 'With DiscretePort\n'
    ' .Reset\n'
    ' .Type "SParameter"\n'        # 不是 "S-Parameter"
    ' .Impedance 50\n'
    ' .Create\n'
    'End With')

m.add_to_history("freq", 'Solver.FrequencyRange "1", "5"')
m.full_history_rebuild()
m.add_to_history("mesh", "Mesh.Update")
m.full_history_rebuild()

m.UseDistributedComputingForParameters(False)   # 本地求解
m.run_solver()    # 同步, 抛真实错误
```

**注意:** DiscretePort 的 `.SetP1/.P1/.PortNumber/.Name` 等属性在 CST 2025 的
ActiveX 接口里报 "no such property or method" —— 这些是 GUI 宏语法, COM 接口签名
不同。最稳妥的做法: **在 CST GUI 里手动建一个 Discrete Port, 然后 File → History →
Export 导出 VBA**, 用导出的确切语法。或者直接用 GUI 建好端口后保存, 再用脚本
`de.open_project()` 打开跑 `run_solver()`。

### DiscretePort COM 接口可用属性 (dir() 探测, CST 2025.2)

探测 `m.Solver` 对象得到以下可用方法 (端口/激励相关):
- `Solver.GetNumberOfPorts()` —— 已有端口数
- `Solver.GetStimulationPort()` / `Solver.GetStimulationMode()`
- `Solver.AKSGetNumberOfModes()`
- `Solver.GetFmin()` / `Solver.GetFmax()`

model3d 对象的 solver 控制方法:
- `m.run_solver()` —— **同步**运行 (推荐, 抛真实错误)
- `m.start_solver()` —— 异步启动 (吞错误, 不推荐)
- `m.abort_solver()` / `m.pause_solver()` / `m.resume_solver()`
- `m.is_solver_running()` / `m.get_active_solver_name()` / `m.get_solver_run_info()`
- `m.UseDistributedComputingForParameters(bool)` —— 关闭走本地
- `m.UseDistributedComputingMemorySetting(bool)`
- `m.ChangeSolverType(...)` / `m.GetSolverType()`

## 本机增补（2026-09-16 实测）

### 端口悬浮（背景延伸坑）
- 现象：求解"成功"，但 S11≈0dB、S21≈-40dB（直波导应 S11<-60dB、S21≈0dB）
- 诊断：`Port.GetPortCenterCoordinates(n)` 显示端口中心在结构外（如 z=-7.28）
- 原因：未设背景延伸 → 默认延伸把 `PortOnBound=True` 的端口吸到延伸后的计算域边界
- 对策：端口前 `set_background_vacuum()`；物理结果异常时先查端口坐标

### 几何诊断
- `Solid.GetVolume("component1:name")` 验证布尔运算结果（空管 vs 实心块）
- `Solid.DoesExist("component1:name")` 必须带组件前缀

### 私有 API 可用性（本版本）
- `_execute_vba_code` / `_GetHistory` / `_ResizeHistory` 均存在可用（版本敏感项）
