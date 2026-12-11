# CST Studio Suite 2025 — cst.interface VBA 命令参考（本机实测验证）

> **读前提要（可信度分层，2026-11-30 校订）**
>
> - 来源：Neil2DP/cst-paper-sim-skills（skills/cst-em-sim/references/），MIT License，原文版权归原作者。
> - **「实测通过」指的是原作者的实测环境**，不等于本机复验。本机（CST Studio Suite 2025，2024-08-30）
>   逐条复验过的范围只有两处：**第 13 节** + **文末「本机增补（2026-09-16 实测）」**，以及
>   `scripts/cst_runner.py` **已封装**的那些调用路径（封装过 = 跑通过；没封装的多半没跑过）。
> - 第 1–12 节按**上游语法参考**使用：语法大体正确，参数与行为可能随版本漂移，动手前先在 GUI 录一次宏核对。
> - 冲突时的优先级：**本机实测（第 13 节 / 本机增补 / runner 源码） > 本文件第 1–12 节**。
>   已被本机结论推翻的上游说法就地标注 `⚠️ 本机结论`（见第 1 节 Python 解释器那条）。
> - 权威来源：`<CST安装目录>\Online Help\mergedProjects\VBA_3D\` 与 `...\3D\`。

## 1. 关键事实（违反即报错）

- **Python 解释器**（上游原文）：必须用 `<CST安装目录>\AMD64\python\Scripts\python.exe`（3.9.15）；系统 Python 3.13 不支持 `cst.interface`（仅 3.8–3.12）。
  `⚠️ 本机结论`：**系统 Python 3.10.2 实测可用，无需 CST 自带解释器**——runner 只在 `sys.path` 里补
  `AMD64\python_cst_libraries` 与 `AMD64` 即可（见 SKILL.md「环境事实」）。上游「必须用自带 Python」的说法在本机不成立。
- **建几何/设置的唯一入口**：`m.add_to_history(header, vba_code)` 追加 → `m.full_history_rebuild()` 触发。`model3d` 的 `Solid/Port/Boundary/Material/Monitor` 对象**只有 Get 查询方法，没有 Create/Set**。
- **默认单位**：Length=mm, Frequency=GHz。建模坐标直接用 mm 数值，频率直接用 GHz 数值，**不要写字符串后缀**（`FrequencyRange(22,28)` 不是 `"22GHz"`）。
- **几何名查询**：`Solid.DoesExist('name')` 返回 False，要 `DoesExist('component1:name')`。默认组件名 `component1`。

## 2. 连接 / 新建

```python
from cst import interface
de = interface.DesignEnvironment.new()      # 新建 DE 实例（启动 CST 后台进程）
proj = de.new_mws()                          # 新建高频(MWS)空工程
m = proj.model3d                             # 建模/求解/结果入口
proj = de.active_project                     # 取已激活工程
de = interface.DesignEnvironment.connect_to_any()  # 连已运行实例
```

## 3. Brick（长方体）

来源：`VBA_3D/common_vbabasicsolids/common_vbabrick_object.htm`

```vba
With Brick
 .Reset
 .Name ("b1")
 .Component ("component1")
 .Material ("PEC")          ' 或 "Vacuum"、"Lossy metal" 等
 .Xrange (-2, 2)
 .Yrange (-1, 1)
 .Zrange (0, 2)
 .Create
End With
```

- 全部方法：`Reset/Name/Component/Material/Xrange/Yrange/Zrange/Create`。
- **不存在** `.Type`/`.Corner`/`.Background`。背景材质由独立 Background 对象控制（见 §5）。

## 4. Cylinder（圆柱）

```vba
With Cylinder
 .Reset
 .Name ("cyl")
 .Component ("component1")
 .Material ("PEC")
 .OuterRadius (1.0)
 .InnerRadius (0)            ' 实心=0
 .Xrange (0, 0)              ' 轴沿 x 时用；轴沿 z 则 Zrange 给高度区间
 .Yrange (0, 0)
 .Zrange (0, 5)
 .Axis ("z")                 ' x/y/z
 .Segments (0)
 .Create
End With
```

## 5. Background（背景材料 = 真空）

来源：`VBA_3D/special_vbasolver/special_vbasolver_background_object.htm`

```vba
With Background
 .Reset
 .Type ("normal")            ' normal=介质背景; 默认 pec(PEC外壳)！
 .Epsilon (1.0)
 .Mu (1.0)
 .XminSpace (0)              ' 背景在各方向的延伸量(mm)
 .XmaxSpace (0)
 .YminSpace (0)
 .YmaxSpace (0)
 .ZminSpace (0)
 .ZmaxSpace (0)
End With
```

- **关键**：默认 `Type("pec")`（PEC 外壳），天线辐射必须显式 `Type("normal")` + `Epsilon=Mu=1` 才是真空背景。
- **不存在** `Background.Material("Vacuum")`。

## 6. Boundary（边界条件）

来源：`VBA_3D/special_vbasolver/special_vbasolver_boundary_object.htm`

```vba
With Boundary
 .Xmin ("open")
 .Xmax ("open")
 .Ymin ("open")
 .Ymax ("open")
 .Zmin ("electric")
 .Zmax ("open")
End With
```

- 枚举值：`electric / magnetic / tangential / normal / open / expanded open / periodic / conducting wall / unit cell`。
- ⚠️ **"HF 默认六面全 electric"在本机不成立（2026-08-26 实测纠正）**：`de.new_mws()` 新建工程实测默认边界是 open 类——闭合波导器件若不显式设 electric，端口错位/能量泄漏，直波导 S21 仅 -17dB（应为 -0.03dB）。加 `set_boundary` 六面 electric 后立即恢复 -0.03dB。**凡是封闭传输线/滤波器/弯头类仿真，一律显式写六面边界，不要依赖任何"默认值"。**
- 对称面：`.Xsymmetry/Ysymmetry/Zsymmetry ("electric"|"magnetic"|"none")`。

## 7. Solver 频率范围

来源：`VBA_3D/special_vbasolver/special_vbasolver_solver_object.htm`

```vba
With Solver
 .Reset
 .FrequencyRange (22, 28)    ' GHz 数值, 无字符串后缀
End With
```

- **不存在** `Solver.Method("Time Domain")`。HF 时域求解器就是默认求解器，直接 `Solver.Start` 启动。
- 查询：`m.Solver.GetFmin() / GetFmax()`。

## 8. Waveguide Port（波导端口）

来源：`VBA_3D/special_vbaports/special_vbaports_port_object.htm`

```vba
With Port
 .Reset
 .PortNumber (1)
 .NumberOfModes (2)
 .AdjustPolarization (False)
 .PolarizationAngle (0.0)
 .ReferencePlaneDistance (-5)   ' 可选
 .Coordinates ("Free")          ' Free | Full | Picks
 .Orientation ("zmin")          ' xmin|xmax|ymin|ymax|zmin|zmax
 .PortOnBound (False)
 .ClipPickedPortToBound (False)
 .Xrange (-4.3, 4.3)            ' 端口矩形角点(mm)
 .Yrange (-2.15, 2.15)
 .Zrange (-5, -5)               ' 法向轴两端相等,表示端口平面位置
 .Create
End With
```

- **不存在** `Port.FaceId(...)`。端口用 Coordinates+Orientation+Xrange/Yrange/Zrange 几何定义。
- WR-34 标准波导：a=8.636mm, b=4.318mm（覆盖 22–33 GHz）。

## 9. Farfield Monitor（远场监视器）

来源：`VBA_3D/special_vbamonitors/special_vbamonitors_monitor_object.htm`

```vba
With Monitor
 .Reset
 .Name ("ff25")
 .FieldType ("Farfield")
 .Domain ("Frequency")
 .Frequency (25)                ' GHz 数值
 .Create
End With
```

- `FieldType` 枚举含 `Farfield`（远场）、`Efield`、`Hfield` 等。
- 查询：`m.Monitor.GetNumberOfMonitors()`、`GetMonitorNameFromIndex(i)`、`GetMonitorFrequencyFromIndex(i)`。

## 10. 启动时域求解器

⚠️ **关键：`Solver.Start` 不能塞进 `add_to_history` 的 VBA 字符串**（报 `no such property or method`）。
必须用 `model3d.start_solver()` 方法：

```python
m.start_solver()   # 同步阻塞, 返回即求解完成
```

- **求解前必须先 `Mesh.Update` 生成网格**，否则 `start_solver` 报 "Unknown error"：

```python
m.add_to_history("Update mesh", "Mesh.Update")
m.full_history_rebuild()
print(m.Mesh.GetNumberOfMeshCells())   # 应 >0
m.start_solver()
```

- `start_solver()` 偶发抛 `RuntimeError: Unknown error` 或 `already running`——这是 **COM 时序问题，求解器可能实际已启动**。必须捕获异常后轮询确认：

```python
import time
try:
    m.start_solver()
except RuntimeError as e:
    if "unknown error" in str(e).lower():
        time.sleep(2)
        if not m.is_solver_running():
            raise   # 真的没启动
while m.is_solver_running():
    time.sleep(6)
```

- 中止：`m.abort_solver()`。查询状态：`m.is_solver_running()`。

## 11. 结果导出（ASCIIExport）

来源：`VBA_3D/common_vbaimpexp/asciiexport_object.htm`

```vba
SelectTreeItem ("1D Results\S-Parameters\S1,1")   ' 必须先选中!
With ASCIIExport
 .Reset
 .FileName ("D:/path/s11.txt")
 .Mode ("FixedNumber")
 .Execute
End With
```

- **必须先 `SelectTreeItem` 选中结果树项再 export**。未选中或结果未生成会失败。
- `Mode`: `FixedNumber`(固定采样点数) | `FixedWidth`(固定列宽)。1D 信号无需 Step。
- Touchstone（.sNp）**仅 GUI 支持**，VBA 无专用导出对象；`p1.spi` 是 CST 内部二进制缓存不是 Touchstone。S 参数自动化取数用 ASCIIExport 选 `1D Results\S-Parameters\S1,1`。
- **批量导出陷阱**（2026-08-15 实测）：把多条 SelectTreeItem+ASCIIExport 攒进 `add_to_history` 一次性 rebuild，所有导出会在**最后一次** SelectTreeItem 之后统一回放 → 所有文件内容相同。必须逐条"选中→导出→立即执行"。
- **history 残留导出条目 = 重开弹地雷**（2026-08-29 实测）：`add_to_history` 加的 ASCIIExport 条目**永久留在 history**，下次打开项目重放时无结果视图可选中 → 弹 `The ASCII export option is not available for the current view (0)` + `Inconsistent model information. Please perform a structure update` 两个弹窗，用户每次打开都被炸。export_result 已修为**导出后立即 `_ResizeHistory(n-1)` 裁掉该条目**。批量清理已中毒项目：quiet mode 打开 → `_GetHistory()["list"]` 从尾部数 ASCIIExport 条目 → `_ResizeHistory(keep)` → rebuild → `SaveAs(绝对路径)`（现成脚本 `scripts/fix_export_history.py`，2026-08-29 修 13 模型全通过）。另注意 `_execute_vba_code`（§13.D）是"执行但不进 history"的候选路线，未对 ASCIIExport 实测。
- **结果树探询 API 不可靠**（同上实测）：`ResultTree.IsResult` 报 bad lexical cast；`GetTreeResults` 对 1D 返回 0 项。可靠做法：`rt.RefreshView()`/`UpdateTree()` 后用 `GetFirstChildName`/`GetNextItemName` 遍历拿真实名称。

## 12. 直接读 1D 结果（不落盘）

```python
res = proj.result1d("1D Results\\S-Parameters\\S1,1")  # 返回 Result1D
x = res.get_xdata()      # 频率数组
y = res.get_ydata()      # 幅度/相位
```

⚠️ **2026-08-15 实测：`proj.result1d` 属性不存在，`cst.results.ProjectFile` 只能读 3D 结果无 1D——本节写法不可用，仅存档备查。** 1D 数据可靠取法只有 §11 的 ASCIIExport 导出后读文件。

## 13. 实战避坑（天线辐射仿真全流程，本机血泪经验）

### A. 波导端口必须有 PEC 壁 ⚠️ 最重要

天线用 open/expanded open 边界（辐射），但**波导端口在 open 边界下没有金属壁会无法计算模式，求解失败**。必须显式建 PEC 波导壁：

```python
# 外层 PEC 块
r.add_brick("wg_pec", (xmin-wt, ymin-wt, zmin), (xmax+wt, ymax+wt, zmax), material="PEC")
# 内层 Vacuum 腔
r.add_brick("wg_void", (xmin, ymin, zmin), (xmax, ymax, zmax), material="Vacuum")
# 布尔减: PEC块 - Vacuum块 = 空心波导壁
r.subtract("wg_void", "wg_pec")
```

（wt = 壁厚，约 0.5-1mm）。波导端口贴在 Vacuum 腔的端面。

### B. 背景 spacing 控制网格量

`Background` 的 `*Space` 是背景在各方向的延伸量。天线四周和上方需 >0（让 open 边界远离结构，避免影响辐射），但**太大→网格暴涨→求解极慢/超时**。推荐：四周 3-5mm，zmax 8-10mm，zmin(端口侧) 0（端口贴底）。

### C. 离散端口(DiscretePort)的坑

`DiscretePort` 的 P1/P2 必须是**拾取的几何点**（落在 PEC 表面），纯坐标会报 "No points picked"。`add_to_history` 能接受语法但 rebuild 时几何验证失败。**天线馈电优先用波导端口（配 PEC 壁）**，离散端口仅用于明确拾取了点的场景。
- `Type` 枚举：`"Sparameter"`（非 "S-Parameter"）、`"Voltage"`、`"Current"`。
- 全部参数是字符串：`.PortNumber "1"`、`.Impedance "50.0"`、`.SetP1 "True","x","y","z"`。

### D. `With...End With` vs 过程式 vs `_execute_vba_code`

- `add_to_history(header, code)`：code 用 **CST 私有简写**（`With Brick ... End With`），存入可重建历史。适合几何/边界/端口/监视器。
- `m._execute_vba_code(code)`：code 必须是**标准 VBA**（不能直接 `With DiscretePort`，需对象引用）。适合临时执行、不想进历史的命令。
- 过程式 `DiscretePort.Reset` 也能进 history，但多行序列对某些对象会失败。

### E. 结果树路径含小数，需探测

远场结果名含频率小数，路径可能是 `Farfields\farfield f=25 [1]` 或 `f=25.0 [1]`。导出前先 `SelectTreeItem` 探测，或用 `proj.result1d()` 读取。

### F. 多边形拉伸（Polygon3D + ExtrudeCurve，2026-12-11 实测）

```vba
Curve.NewCurve "c1"
With Polygon3D
 .Reset
 .Name ("p1")
 .Curve ("c1")
 .Point ("x1", "y1", "z1")
 ...                 ' 最后一个点必须等于第一个点，否则 Create 报
 .Create             ' (&H8000ffff) The specified curve is not closed and planar
End With
With ExtrudeCurve
 .Reset
 .Name ("solid1")
 .Component ("component1")
 .Material ("PEC")
 .Thickness ("1.0")
 .Twistangle ("0.0")
 .Taperangle ("0.0")
 .Curve ("c1:p1")
 .Create
End With
```

三条硬约束：**闭合**（首尾同点）、**共面**、**一次 rebuild**（曲线+拉伸要批量追加，
中途 rebuild 会让 ExtrudeCurve 二次消费曲线，DE 崩溃）。`CSTRunner.add_polygon_extrude()`
已经替你补闭合点；镜像结构（左右偶极子臂）同点序下法向相反，第二个的 `Thickness` 要取负。

## 本机增补（2026-09-16 实测）

### 参数读写
- 写入：`StoreParameter("name", "value")`；判存在：`DoesParameterExist("name")`
- 读回必须**按索引（0 起）**：`GetNumberOfParameters()` / `GetParameterName(i)` / `GetParameterSValue(i)`
  （按名调用 GetParameterSValue 报 `bad lexical cast`）

### 单位
- `Units.SetUnit "Length", "mm"`（写成 `Units: "mm"` 会报语法错）

### 端口与背景（重要）
- 端口前必须 `set_background_vacuum()`；否则默认背景延伸（约 7.28mm）会把
  `PortOnBound=True` 的端口吸附到延伸后的计算域边界（悬浮在结构外），
  得到 S11≈0dB、S21≈-40dB 的物理错误结果

### 远场取数（官方 GRASP 宏路线）
```vba
SelectTreeItem "Farfields\farfield (f=10) [1]"
With FarfieldPlot
 .Reset
 .SetPlotMode "efield"
 .SetScaleLinear "True"
 .Origin "bbox"
 .UseFarfieldApproximation "True"
End With
FarfieldPlot.AddListItem(theta, phi, 0)
FarfieldPlot.CalculateList("farfield (f=10) [1]")   ' 裸名，无 Farfields\ 前缀
v = FarfieldPlot.GetListItem(i, "th_re")            ' th_re/th_im/ph_re/ph_im
```
- 结果树枚举：`ResultTree.GetFirstChildName/GetNextItemName` 在本版本返回**全路径**；
  远场项没有子节点，`2D/3D Results` 有「组/叶子」两层

### 导出内容校验（防假阳性）
- `SelectTreeItem` 对错误路径**静默失败** → `ASCIIExport` 会导出"上一次选中项"
- 每次导出后必须校验表头（`must_contain`，如 "S1,1"）

