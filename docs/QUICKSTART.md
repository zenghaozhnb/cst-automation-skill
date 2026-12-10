# 15 分钟上手

面向"从 GitHub 下载下来、想确认它能用"的人。全部命令在 Windows PowerShell 里跑。

## 0. 你会得到什么

```
你的技能目录/cst-automation/
├── SKILL.md      ← agent 读的入口（触发词、工作流、坑清单）
├── scripts/      ← 执行库（cst_runner）+ 算法库（cst_opt）+ 体检/卫生检查
├── references/   ← 按需查阅的知识库（VBA 速查、论文→模型、证据、排障）
├── docs/         ← 架构、验证报告、复现指南、本文件、FAQ
├── examples/     ← 00 离线演示 + 01/02/03 真机例子
└── tests/        ← 五个离线测试（不需要 CST）
```

## 1. 前置条件（缺一不可）

| 条件 | 要求 | 不满足会怎样 |
|---|---|---|
| 操作系统 | Windows 10/11 x64 | CST 本身没有 Linux/macOS 版 |
| CST | **Studio Suite 2025**（含 Python 集成组件） | import `cst.interface` 失败；2024 及更早**未验证** |
| Python | **3.10.x 64 位**（不是 3.9，也不必是 3.11/3.12） | CST 的 `_cst_interface` 是 cp310 pyd，版本不对 import 不了 |
| 第三方包 | 无 | 只用标准库 + CST 自带库 |
| 内存 | ≥ 2 GB 可用 | 网格大一点就报 `Not enough memory` |
| agent | 任何支持 skill 的（Claude Code / OpenCode / DeepSeek Harness） | 没有 agent 也能当命令行库用 |

只跑离线测试和 `examples/00_offline_demo.py` 的话，**不需要 CST**，只需要 Python 3.10+。

## 2. 安装（选一种）

```powershell
# 方式 A：克隆成用户级技能（所有项目可见；路径按你的 agent 改）
git clone https://github.com/zenghaozhnb/cst-automation-skill.git "$env:USERPROFILE\.dsh\skills\cst-automation"

# 方式 B：项目级技能（只在这个项目里可见）
git clone https://github.com/zenghaozhnb/cst-automation-skill.git ".\.dsh\skills\cst-automation"

# 方式 C：已经下载了 zip
Expand-Archive cst-automation-skill-main.zip -DestinationPath "$env:USERPROFILE\.dsh\skills\cst-automation"
```

DeepSeek Harness 放 `~/.dsh/skills/`，Claude Code 放 `~/.claude/skills/`，OpenCode 放
`.opencode/skills/`。目录名建议保持 `cst-automation`（它必须含 `SKILL.md`）。

## 3. 五分钟验证（不启动 CST）

```powershell
cd "$env:USERPROFILE\.dsh\skills\cst-automation"

python examples\00_offline_demo.py     # 算法层 + 取数层，几秒
python tests\test_compat.py            # 语法/幂等/校验
python tests\test_lock.py              # 单实例锁
python tests\test_idempotent_sweep.py  # 扫参账本
python tests\test_opt.py               # 优化器
python tests\test_study.py             # study 编排
python scripts\check_repo.py           # 仓库卫生（链接/版本/绝对路径）
```

预期：六个脚本都以 `ALL PASS` 或 `DEMO OK` 结尾，`check_repo.py` 以 `RESULT: OK` 结尾。

## 4. 环境体检（需要 CST，只读）

```powershell
python scripts\selfcheck.py
```

它会逐项报告：Python 版本/位数、CST 安装根、`cst` 包与 `_cst_interface` pyd、能否 import、
在跑的 DE 数量、环境变量、技能文件完整性、残留锁。最后一行 `RESULT: OK` 才算就绪。

若 CST 装在非常规位置：

```powershell
$env:CST_ROOT = "E:\Apps\CST Studio Suite 2025"
python scripts\selfcheck.py
```

## 5. 第一次真机运行（约 2.5 分钟）

```powershell
python examples\01_wr90_golden.py
```

它建一条 WR-90 两端口直通线并求解，最后打印：

```
GOLDEN OK
  mesh cells = ...
  worst |S11| = -102.9...  dB (ceiling -30.0)
  |S21| range = [-0.00x, 0.000] dB (flat +-0.1)
```

这三行就是"链路通了"的证据：端口、求解器、导出、回读校验都走了一遍。读数与
[`VALIDATION.md`](VALIDATION.md) 的差异应在网格离散误差量级内；差异很大说明
CST 版本/求解器设置与验证时不同。

接着可以跑 `examples\02_study.py`（扫参 + 账本，约 11 分钟）和
`examples\03_optimize.py`（真机优化，约 9 分钟）。

## 6. 让 agent 用起来

新开一个会话，问一句"用 CST 建一条 WR-90 直通线并导出 S11"。agent 会读到 `SKILL.md`，
按里面的工作流做：先 `new_project` → 建模 → `set_background_vacuum()` → 边界/端口 →
监视器 → `rebuild()` → 求解 → `export_result` → `verify_export`。

在对话里可以随时要求：扫参（`run_study`）、优化（`optimize`）、离线读曲线
（`analyze_curve`）、只读检查（`selfcheck`）。

## 7. 出问题

先看 [`FAQ.md`](FAQ.md)（按报错原文查），再看
[`../references/solver-troubleshooting.md`](../references/solver-troubleshooting.md) 与
[`../references/lessons.md`](../references/lessons.md)。仍然不行就开 issue，附上
`python scripts\selfcheck.py` 的输出（它不含任何工程数据）。
