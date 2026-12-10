# FAQ：按报错原文查

每条都是实测遇到过的（时间、现象、原因、处理）。没有列出的报错，先跑
`python scripts\selfcheck.py`，再看 [`../references/lessons.md`](../references/lessons.md)。

---

## 安装/导入

### `ModuleNotFoundError: No module named 'cst'`

CST 的 Python 库没被找到。runner 会依次查 `CST_ROOT` / `CST_STUDIO_ROOT`、`Program Files`、
`C:\`、`D:\` 下的 `CST Studio Suite*`；都没找到就报这个。

```powershell
$env:CST_ROOT = "E:\Apps\CST Studio Suite 2025"   # 指向含 AMD64 子目录的那一层
python scripts\selfcheck.py
```

还不行就检查 `CST_ROOT\AMD64\python_cst_libraries\cst` 是否存在（安装时没勾 Python 集成组件
就会缺）。

### `ImportError: ... _cst_interface` / `DLL load failed`

Python 版本或位数不对。CST 2025 的 `_cst_interface` 是 **cp310 64-bit** pyd：

```powershell
py -0p                    # 看有哪些解释器
py -3.10 -c "import struct; print(struct.calcsize('P')*8)"   # 要输出 64
```

用 `py -3.10` 或改 PATH 让 3.10 优先；32 位 Python 一律不行。

### `ImportError` 里写“导入 CST 的 Python 接口失败”，但机器上确实装了 CST

先看它打印的“已搜索的安装根”。若为空，说明 CST 装在非常规路径，按上面的方式设 `CST_ROOT`；
若有候选但 import 仍失败，多半是位数/版本（见上一条），或安装不完整。

---

## 运行期

### `[idempotent] 警告: 读不到 history，幂等检查退化为进程内`

**正常，不是错误。** 它出现在"工程里还没有任何 history 条目"或 CST 的 history 接口暂时不可读时，
本进程内仍会拦截重复命令，只是跨进程的去重失效。继续跑即可。

### `This name already exists, please choose a unique name`

同一条几何被创建第二次。两种可能：

1. 幂等被关了（`CST_IDEMPOTENT=0`）或换了进程重新跑 —— 用 `new_project()` 重开工程，别复用旧工程；
2. 确实想再建一个同名实体 —— 换名字（第二个参数是实体名）。

### `RuntimeError: CST 正被另一个进程占用` / 锁文件残留

上次的 CST 崩了没来得及删 `%TEMP%\cst_runner.lock`。确认没有 CST 在跑之后：

```powershell
Remove-Item "$env:TEMP\cst_runner.lock" -Force
```

要临时绕过锁（仅限你确定只有一个进程在用）：`$env:CST_LOCK = "0"`。

### `Error during construction of pre-conditioner. Not enough memory.`

内存不够。按 [`../references/lessons.md`](../references/lessons.md) 的降网格配方做：
减监视器数量、`set_mesh_cells_per_wavelength` 调小、缩小计算域，或先做无监视器的最小模型。

### 求解卡住、CST 窗口停在 "Quiet/Scripting mode is active"

API 启动的 DE 处于 quiet 模式，这个通知框本身是正常的；卡住通常是：

- 后台运行且 stdout 被重定向（PowerShell 管道）导致 DE 不退出 —— 改前景运行，或用 `-u`；
- 弹了模态对话框（例如重叠几何的警告）等你点 —— 看屏幕上有没有对话框；
- 求解本身没结束 —— `run_time_domain_solver(timeout=...)` 超时会抛，不会永远等。

### `verify_export` 报“点数不一致”

导出的文件不完整，或 tree 路径指向了另一条曲线：

- 点数是 1001 vs 1xx → 大概率 `tree_item` 写错（例如 `S1,1` 写成了 `S2,1`）；
- 点数是 598 vs 1001 → 文件被截断（导出没做完/CST 崩溃），删掉重导。

### PowerShell 里中文乱码

```powershell
chcp 65001
$env:PYTHONIOENCODING = "utf-8"
```

仓库里的脚本已经强制把 stdout 转 UTF-8；乱码通常来自控制台代码页而不是脚本。

---

## 结果口径

### 仿真 `|S11|` 比论文深/浅很多

先看 [`VALIDATION.md`](VALIDATION.md) §1–§3 的口径：论文读数是仿真 + 实测两条曲线，通常
"谐振点偏几十 MHz、深度差 10 dB 以上"是正常的（馈电位置、损耗角、离散误差都不是论文里
能完全复刻的）。判定"复现成功"用的是谐振频率与带宽，不是深度。

### 主平面与 E 面/H 面对不上

见 [`VALIDATION.md`](VALIDATION.md) §3 的"主平面切面对齐"：窄波束所在平面由馈电轴决定，
换馈电轴后 E/H 会精确互换。先确认你的坐标系与论文一致，再谈对错。

### 优化/扫参结果不可复现

- 优化：`pattern_search` / `differential_evolution` 都接收 `seed`/固定顺序，结果可复现；
  CST 内置优化器（TRF/PSO）不保证，且它的收敛与脚本无关。
- 扫参：账本里的 `status` 只认 `ok`；`failed` 的点会被续跑重试，`missing` 表示文件在但没解出来。
