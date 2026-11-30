# 论文 → CST 模型（最小充分建模）

> 2026-11-30 增补。`cst_runner.py` 只保证「命令发出去能执行」，不保证「发出去的命令对应论文里那个结构」。
> 缺这一层时的典型症状：模型能跑、S 参数好看、汇报写得漂亮，但复现的是「我以为的论文」。

## 四条铁律

1. **首轮模型 ≠ 复现。** 默认状态是 `model-built-not-solved`；即使求解成功，也只说明「这个模型自洽」。
2. **每个进模型的数字都必须带状态**（`confirmed / estimated / assumed / missing`），没状态的不许写进 CST。
3. **先建模，再读细节。** 只读够建模的那几处；通读全文是信息收益最低的做法。
4. **不猜拓扑。** 结构或主尺度有歧义时停下来问人，不要用 `assumed` 蒙过去。

## 第一步：按需检索（不从头读论文）

| 要什么 | 去哪找 | 决定什么 |
|---|---|---|
| 目标指标、工作频段 | 摘要、图注、结论第一段 | 频段、端口数、监视器 |
| 结构拓扑 | 结构示意图 / 插图 | 几何顺序（加减谁先谁后） |
| 主尺度 | 参数表、图注里标出的 `mm` | `confirmed` 参数 |
| 材料 | 材料段、图注 | `set_material()` |
| 激励与边界 | 方法段、图注 | 端口类型、边界条件 |
| 数值设置（网格/收敛） | 方法段最后几句、补充材料 | 只在 E3 对齐时才有用 |
| 对比基准（曲线/表格） | 结果章 | 验证阶段用，**不用于建模** |

每读一段问一句：「这段能改变模型吗？」不能就跳过。**六项凑齐就动手**，剩下的用状态词顶上。

## 第二步：一页建模计划

写进 `work/` 下与脚本同目录，文件名 `<论文短名>_plan.md`：

```markdown
# <论文短名> 建模计划（YYYY-MM-DD）

目标：<一句话，要复现哪张图 / 哪个数>
基准：Fig. 5 / Table 2

## 参数
| 参数 | 值 | 单位 | 状态 | 来源 |
|---|---|---|---|---|
| L | 40 | mm | confirmed | 正文 §2 |
| r | 1.2 | mm | estimated | 图 3 按比例量得 |

## 结构（自上而下布尔顺序）
1. 外壳 (PEC) − 内腔 (PEC)
2. …

## CST 设置
频段 / 边界 / 背景延伸 / 端口 / 监视器 / 求解器 / 网格

## 假设（assumed 清单）
- t=0.5 mm：金属壁厚，论文未给，按常见 PCB 敷铜取

## 未决（missing，阻断建模的）
- 无

## 文件
- 脚本 work/xxx.py；工程 output/xxx/
```

状态词定义（别自创第五个）：

| 状态 | 判据 | 可信度 |
|---|---|---|
| `confirmed` | 原文数字，或图上可量的标注 | 高 |
| `estimated` | 按比例 / 相邻值推算 | 中，可能偏 5–20% |
| `assumed` | 文献惯例、同类结构默认值 | 低，可能整体错 |
| `missing` | 确实没有，且不阻断建模 | — |

**阻断型缺失**（拓扑、主尺度、端口类型、激励方式）不是 missing，是「停下来问人」。

状态说的是「这个数有多准」，还有第二维——**它从哪来**：

| 来源等级 | 出处 | 处理 |
|---|---|---|
| A | 论文原文（正文 / 参数表 / 图上标注） | 直接 `confirmed` |
| B | 二手：前次报告、复现笔记、综述转述 | 标 `confirmed`，汇报里注明 `[B]` |
| C | 从旧脚本 / 旧工程反推 | 一律降为 `estimated`，并写明「反推」 |

手头常常没有论文原文（只有上次的 report.md），这时所有 `confirmed` 实际是 B 级——不标注就会让下一个读者以为对照过原文。

## 第三步：落进 runner（命名即状态）

```python
r = CSTRunner().new_project("paper2016_fig5")

# 1) 先声明参数，再让几何引用表达式 —— 这样 get_parameters() 能证明值真进了模型
r.add_history("params", "\n".join([
    'MakeSureParameterExists "W", "63"',
    'MakeSureParameterExists "Dp", "37.8"',
    'MakeSureParameterExists "ass_gap", "1.0"',   # assumed：加 ass_ 前缀
]))

r.add_history("patch", (
    'With Brick\n .Reset\n .Name "patch"\n .Component "component1"\n .Material "PEC"\n'
    ' .Xrange "-W/2", "W/2"\n .Yrange "-W/2", "W/2"\n .Zrange "h", "h+t"\n'
    ' .Create\nEnd With'))
```

- 前缀不是洁癖：`get_parameters()` 和最终导出报告一眼就能看出「哪几个数是猜的」，评审/导师问起来不用翻笔记
- 每条几何一条 header，header 带出处：`r.add_history("fig3 walls", vba)`
- 固定顺序：材料 → 几何 → 布尔 → 背景 → 边界 → 频段 → 端口 → 监视器 → 网格 → 求解
  （背景必须在端口前，见 `SKILL.md` 坑清单第一条）

### 参数名三条硬规则（实测踩过）

1. **大小写不敏感。** 已声明 `D` 时再 `MakeSureParameterExists "d","16"` 会**静默无操作**（不报错、不新增、不改值）；
   而 `r.set_parameter("dp", 16)` 在已有 `Dp` 时会**静默覆盖**成 16 并沿用原名 `Dp`。两种都不会抛异常。
2. **别用单字母。** `d`/`t` 这类名字撞车概率极高（厚度 `t` 与铜箔 `t` 就是一次真实事故）；双字母起步：`Dp`、`Wp`、`ass_gap`。
3. **`set_parameter()` 会自动创建**（`StoreParameter`），不需要先 `MakeSureParameterExists`；但**表达式几何**里的参数仍建议显式声明，
   声明比隐式创建多一层「值真的进去了」的证据。

### 位置类参数一律注明基准（2026-11-30 实测）

论文写「feeding point d = 18 mm」，没说从中心量还是从边缘量——两种读法差 4.5 mm（63 mm 贴片上），
对应 |S11| −35 dB 与 −22 dB。凡是「偏移量 / 间距 / 高度」都按 `<参数>=<值> mm（从 <基准> 量起）` 记，
要么在参数名里体现（`y_feed_from_center`），要么在计划表的「来源」一栏写清楚。判据：**能量出两种读法并在 CST 里各建一次，
比在事后猜快得多**——两次仿真 90 s，比看两小时论文便宜。

## 第三步半：三项断言（不做就等于没验）

CST 的 VBA 执行**不保证**「命令失败就抛异常」。参数名冲突、表达式引用未定义参数，结果都是静默失效：
`add_history()` 不报错、`rebuild()` 正常、实体甚至还在——只是位置/尺寸错了。所以每次 build 完必查：

```python
bad = r.verify_model(
    params=["W", "Dp", "h", "t", "ass_gap"],
    solids=["ground", "substrate", "patch", "pin1", "pin2", "pin3", "pin4", "probe"],
)
# {"missing_params": [...], "missing_solids": [...]}；两个都空才continue
assert not (bad["missing_params"] or bad["missing_solids"]), bad
# 或者一步到位：r.assert_model(params=[...], solids=[...])   # 缺失即 RuntimeError

# 3) 端口两端要各落在一块导体上（落在空气里同样能求解成功，只是 S11 全带 ≈0 dB）
```

- `shape_exists("patch")` 传**裸名**；写成 `"component1:patch"` 会拼成双前缀而恒返回 False
- 第三项没有通用 API，做法是导出 S11 后看是否真出现谐振（判据见 `evidence-and-validation.md` 的「单端口缺口」）


## 必须停下来问人的五种情况

1. 拓扑有 ≥2 种合理解释，且会产出不同结构
2. 主尺度存在 ≥2 倍的差异（10 mm vs 100 mm）
3. 材料不明，且会改变 >3 dB 或改变谐振位置
4. 端口/激励方式（波导端口 / 离散端口 / 平面波）会改变结论
5. 论文自相矛盾（图与参数表不一致）——记录下来，选一边并**明确声明**选哪边、为什么

## 汇报模板

```
状态：model-built-not-solved    证据：E1
目标：Fig. 5 的 S11
参数：confirmed 8 / estimated 2 / assumed 3 / missing 1（来源 A 6 / B 5 / C 3）
断言：参数齐 / 实体齐 / 端口处有谐振
文件：work/xxx.py，output/xxx/xxx.cst
未验证：ass_* 三项、图 3 的 r
下一步：跑求解器，然后做 E2（无源性 + 网格收敛）
```

一句话原则：**不说「复现了论文」，说「建了这个模型、这几个数是猜的、下面打算怎么验」。**

## 反模式

- 通读全文一小时才开始建模（同样的信息，检索只要十分钟）
- 把 `estimated` 当 `confirmed` 写进参数表——下一个看代码的人无法分辨
- 用「和论文曲线看起来像」当验证（E3 要的是偏差数字，见 `evidence-and-validation.md`）
- 反复重建同一模型却不记录假设，每次都在同一个不确定处打转
- 首轮结果直接写成「复现成功」
- 看到 S11 全带 ≈0 dB 就开始调匹配网络——那是端口没接到结构，不是「匹配差」（真事，见 lessons 2026-11-30）
