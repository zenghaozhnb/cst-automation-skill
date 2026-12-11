# CST 踩坑账本（append-only）

> **唯一规则：踩到新坑，先在这里追加一条，再继续干活。** 不写下来 = 这次教训随会话蒸发。
> 新条目加在表格**最上方**（最新在上）；历史行不重排、不改，改了就把发生过的事伪装成没发生。
> 更细的排障过程写在 `solver-troubleshooting.md`，这里只留「一句话根因 + 一句话修法」。

## 形状

| 日期 | 现象（可直接 grep 的错误文本） | 根因 | 修复 | 验证方式 |
|---|---|---|---|---|

- **现象**必须是可以粘贴搜索的原文（报错串、异常数值），不写「求解失败」这种概括。
- **修复**写到「改了哪个函数 / 哪个设置」这一级，不写「注意一下」。
- **验证方式**写你怎么确认它真的好了（重开无弹窗 / 与基线差多少 dB / 跑了几个模型）。

## 记录

| 日期 | 现象（可直接 grep 的错误文本） | 根因 | 修复 | 验证方式 |
|---|---|---|---|---|
| 2026-12-11 | `add_polygon_extrude` 用 4 个角点建矩形板，CST 报 `(&H8000ffff) The specified curve is not closed and planar. (.Create)`；同一函数文档还写着「首尾自动闭合」 | `Polygon3D` 不会自己闭合折线，`ExtrudeCurve` 只接受**闭合且共面**的曲线；4 点绕一圈回到起点在几何上闭合，在 CST 的点列里不闭合 | 函数内自动补首点（4 点 → 5 点），点少于 3 个直接 `ValueError`；文档同步改成实测行为 | 同一虹膜分别用 2×brick / 4 点多边形 / 布尔减建：三次求解网格都是 3,528 格、\|S11\| 最小都是 −18.8827 dB、逐点最大差 0.0001 dB（`docs/VALIDATION.md` §5） |
| 2026-12-11 | 关掉 DE 后 `read_result_offline()` 报 `FileNotFoundError: 工程还没存成 .cst`，可明明有存好的工程 | 它只从 `self.project_dir`（当前打开的工程）找 `.cst`，离开 DE 就没有可读对象 | 加 `project=` 参数：可传 `.cst` 路径或工程目录，不再依赖当前工程；`_results_file(project)` 统一解析 | Python 3.11 下对 `cell_bricks.cst` 离线读 1001 点、0.03 s、min −18.88 dB，与求解结果一致 |
| 2026-12-10 | 把虹膜沿 z 从 12 挪到 30 mm，\|S11\| 曲线逐点差 < 1e-5 dB，误判为「参数化重建不进求解器」，差点把 `run_study` 判死 | 匹配线上单个不连续体的 **\|S11\| 幅度与它沿传播方向的位移无关**（只改相位）——z 是一个结果恒定的探针，恒定不代表几何没生效 | 换可观测参数（槽宽）：5–12 mm 之间 \|S11\| 从 −16.4 变到 −21.9 dB，5 个设计点分数互不相同；`run_study`/`optimize` 由此获得真机验证 | `examples/02_study.py`：5 点全 ok、跨度 10.9 dB、5 个互异分数、账本 5 条；resume 路径再跑一遍全部跳过 |
| 2026-11-30 | `export_result()` 返回 True、文件也有 1,001 行，但内容是隔壁那条曲线（实测 `points_result=142`）或被截断（`points_file=598`）——只看「文件非空 + 表头有 S1,1」发现不了 | 导出路径只写不读：`must_contain` 校验的是表头字符串，证明不了「写出来的是同一个结果项、没被中断」 | `verify_export()`：用 `cst.results.ProjectFile` 离线读同一结果项（不需要 CST 在运行），逐点比 dB / 频率轴 / **点数完全相等**；`ok=False` 的 `reason` 直接说截断还是导错曲线 | 对真工程 `feed_y18.0` 比 1001 点：`max_db_diff 0.0`、min 两边都 −22.14；导错曲线 1001 vs 142、截断 598 vs 1001、未存盘均被拒（`test_compat.py` H 段 8 项） |
| 2026-11-30 | 脚本因 `TypeError` 中途退出后：下次运行报 `CST 自动化锁被占用：pid=...`（该 pid 已结束），求解直接返回 0，工程目录还被残留 DE 锁着删不掉 | 异常路径没走收尾：`cleanup_cst()` 未执行 → DE 残留占住 `Model\3D`、`Result\*.parmap`；`release_lock()` 未执行 → 锁文件留在 `%TEMP%` | 脚本一律 `try: ... finally: cleanup_cst(); release_lock()`；清理残留只杀自己这批（按 `--quiet` 启动时间辨认），别碰用户手动开的窗口 | 改正后重跑：`RESULT: T3_NOT_REPRODUCED`，锁文件消失、用户 3 个旧 CST 窗口未受影响 |
| 2026-11-30 | 论文只给 \|S11\| 曲线时，肉眼说「最低约 −31 dB」，数字化后是仿真 `-30.5 dB @ 2.912 GHz`、实测 `-32.0 dB @ 2.928 GHz`——两条从「差不多」变成差 0.55 % 频率、14 dB 工作点电平 | 目测会把两条线读成一条；论文写「well matched at 2.93 GHz」时，那句话可能只对实测曲线成立 | 矢量图直接用 `pymupdf` 的 `page.get_drawings()` 按 `d["color"]` 取路径点，用**刻度标签中心**（`get_text("words")`）做标定，别用外框 | `trial/digitize_fig11.py` 读出谐振/深度/带宽/工作点电平四个数，与 TABLE I 量级自洽；同图叠本轮曲线出 `fig11_compare.png` |
| 2026-11-30 | 论文写 d=18 mm，按「从贴片边缘量」建出来 `min\|S11\| = -22.14 dB @ 2.9102 GHz`；按「从中心量」同样 18 mm 则是 `-35.43 dB @ 2.8886 GHz`（差 13 dB） | 位置类参数没有基准说明，两种读法在 63 mm 贴片上差 4.5 mm；输入阻抗随馈电偏移变化极陡，|S11| 深度对它是 10 dB 量级敏感 | 建之前把两种读法都列出来（`<参数> mm（从 <基准> 量起）`），必要时各跑一次；阻抗对不对先扫馈电点，别先怀疑几何 | 两次仿真各 45 s，一次得到 −22 / −35 两个值，与论文 Fig. 11 的匹配深度量级对上后即可判定读法 |
| 2026-11-30 | 想用「再 add 一条同名 history」把实体挪位置，报 `(&H8000ffff) This name already exists, please choose a unique name`（错在 `.Create`） | history 里替换同名条目**不会先删旧实体**，回放到 `.Create` 时同名实体还在；字符串相同的条目才会被幂等跳过，内容不同就真的去建 | 要改实体位置只能：① 新工程从头建；② 先 `Solid.Delete` 再建；③ 改参数值让它自己重算——不要指望替换 history | 同一模型改成「新工程里直接建在 +x」后一次成功（对照实验），替换法两次都抛同名错误 |
| 2026-11-30 | 同一工程里改完 `set_frequency_range` 再 `update_mesh()`，单元数**一模一样**（75,600）；想强制重建网格调 `Mesh.Reset` 报 `Method or property not found` | `Mesh.Update` 只复用它已经生成的网格，频率变化不会让网格失效；CST 2025 的 VBA 里没有 `Mesh.Reset` 这个方法 | 网格收敛要开**两个工程**（两次 DE）：每个工程用各自的 fmax 从头建模、从头建网格；`update_mesh()` docstring 已写明这一点 | 跨工程：fmax 3.0 → 75,600 单元、3.2 → 79,920（×1.057）；谐振 2.879→2.889 GHz、深度 −33.25→−35.43 dB |
| 2026-11-30 | 求解 rc=1、导出 1001 点，但 `min\|S11\| = -0.006 dB`（全带约 0 dB）；`get_parameters()` 比声明少一个（8 个里只有 7 个） | 参数名大小写不敏感：先声明 `D`（37.8）再 `MakeSureParameterExists "d","16"` 被静默丢弃；引用 `d` 的几何表达式失效，探针建到错误位置，端口等于空接。CST 的 VBA 对这类错误不抛异常 | 参数改双字母（`dp`）；build 后强制 `r.verify_model(params=[...], solids=[...])` / `r.assert_model(...)`，缺参数或缺实体直接抛错 | 改名前 92,352 网格 / −0.006 dB；改名后 79,920 网格 / **−35.43 dB @ 2.8886 GHz**，与报告 −35.4 dB 对上 |
| 2026-11-30 | `shape_exists("component1:patch")` 恒返回 False，实体明明存在 | 该 API 内部已拼 `component:` 前缀，传带前缀的名字会拼成双前缀 | 传裸名：`shape_exists("patch")`（`verify_model` 已按此约定） | 建一个圆柱后两种写法各查一次：裸名 True、带前缀 False |
| 2026-11-30 | `ERROR: Error during construction of pre-conditioner. Not enough memory.`（伴随 `Terminated on unknown error`，`run_time_domain_solver` 返回 0），同一模型 9,856 单元必失败、8,208 单元通过 | 本会话可用内存只有约 1.77 GB；TD 求解器预条件器在计算域过大时直接失败，CST 又把它包成「unknown error」，看不出是内存 | 缩计算域（L 40→15 mm、`set_background_vacuum(zmax=3)`）把网格压到 8k 级；开跑前用 `Get-Counter '\Memory\Available MBytes'` 看余量，<2 GB 先缩模型再求解 | 缩域后同一脚本求解 77 s、返回 1、导出 1,001 点，S11@10 GHz = −24.9 dB |
| 2026-11-30 | `UnicodeDecodeError: 'utf-8' codec can't decode byte 0xbe in position 377`，栈顶是 `cst\interface\studio.py:47` 的 `super().__init__` | CST DE 的 Qt 启动日志是 GBK，日志里真正写的是 `CRITICAL: QProcess: CreateFile failed. (拒绝访问。)`；`cst.interface` 却按 utf-8 解这段 stdout，把「权限不足」伪装成编码错误 | 让调用进程在**完整权限**下运行（沙箱/受限令牌里 DE 写不了自己的目录，必然起不来）；判据是抓 `e.object` 按 GBK 解一遍看真话 | 全权限下同一脚本 DE 正常启动，`running_design_environments()` 有值、可建工程 |
| 2026-11-30 | 重跑建模脚本后模型里同一 `.Name` 有两份实体，`shape_exists()` 仍返回 True，S 参数整体偏移 | `add_history()` 无条件追加，脚本里的 `Create` 被重放两遍 | `add_history()` 默认幂等（history 规范化比对 + `Solid.DoesExist`），要叠两份才用 `on_duplicate="allow"` | `test_idempotent_sweep.py` 20 项：整段 build 跑两遍 history 仍 3 条，第二遍拦 3 条 |
| 2026-11-30 | `connect_existing()` 之后 `cleanup_cst()` 不杀进程，DE 残留越积越多 | 归属集合只记 `new_project()` 新建的 pid；接管来的实例不在里面（早期版本是全杀，所以没暴露） | `connect_existing(adopt=True)` 默认把连接时的 DE 记进归属；`adopt=False` 保留「不动用户窗口」 | `test_compat.py` E 段：adopt=True 后 pid 进 `_OWNED_PIDS`，adopt=False 不记 |
| 2026-11-30 | 老脚本照旧跑却撞上锁/被跳过：`CST 自动化锁被占用：pid=...`、`跳过重复 history: ...` | 新机制（锁/幂等/账本）默认全开，早期版本没有这些机制 | 三个环境变量 `CST_IDEMPOTENT` / `CST_LOCK` / `CST_SWEEP_RESUME` 置 0 即逐个回到旧语义，脚本不用改 | `test_compat.py` 21 项：置 0 下同条追加两次、不抢锁、账本不生效 |
| 2026-09-16 | S11≈0 dB 且 S21≈-40 dB（数值"太漂亮"，物理上错） | 未设背景延伸，端口被吸到延伸后的计算域边界外，模式算不出来 | 端口前必须 `set_background_vacuum()` | 同一模型重跑，S11 回到 -20 dB 量级 |
| 2026-09-16 | 导出文件里是上一条曲线（路径写错也不报错） | `SelectTreeItem` 对错误路径静默失败，ASCIIExport 导出上一次选中项 | `export_result(..., must_contain="S1,1")` 校验表头 | 故意传错路径，函数返回 False |
| 2026-09-16 | 远场 `ASCIIExport` 报 `No plot data available` | 远场不能走结果树导出，树里没有对应的选中项 | 改用 `export_farfield_csv()`（FarfieldPlot 列表 API） | 导出文件非空且首行有角度列 |
| 2026-09-16 | `GetProjectPath()` 报缺参数 | CST 2025 该 API 签名变了，需要参数 | 改用 `project.filename()` | 工程建完立刻取路径成功 |
| 2026-09-16 | `de.active_project` 拿不到对象（返回方法而非工程） | 它是**方法**，不是属性 | 调用 `active_project()`（runner 已修） | `connect_existing()` 能拿到 `model3d` |
| 2026-09-16 | 参数按名读取报 `bad lexical cast` | 按名称解析参数在 2025 版不可靠 | 用 `get_parameters()` 按索引（0 起）读 | 读出的值与 GUI 参数表一致 |
| 2026-09-16 | 优化器参数数为 0，扫参扫不动 | 参数列表未初始化，`SelectParameter` 无处可挂 | 先 `Optimizer.InitParameterList` 再 `SelectParameter` | `GetNumberOfParameters` 非 0 |
| 2026-08-29 | 重开工程弹两窗：`The ASCII export option is not available for the current view (0)` + `Inconsistent model information` | history 里残留 `ASCIIExport` 条目，重开时回放失败 | 导出后立即 `_ResizeHistory` 裁掉末条（`export_result` 已内置） | 批量修 13 个模型后逐个重开，无弹窗 |
| 2026-07-25 | `start_solver()` 只抛 `Unknown error`（真实原因被吞） | 异步启动在 solver pre-dispatch 阶段就失败，异常被丢掉 | 用同步 `run_solver()`，它会抛真实错误（如 `No valid excitation sources defined`） | 缺端口的模型能报出真实原因 |