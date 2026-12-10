# 贡献指南

## 报告问题

用仓库的 issue 模板（`.github/ISSUE_TEMPLATE/`）。一个好的 CST 问题报告至少包含：

- CST 版本与 `python scripts\selfcheck.py` 的输出；
- 最小可复现脚本（能缩到 20 行以内最好）；
- 现象与期望的差别，以及**实测读数**（谐振频率、\min |S11|、点数、耗时）；
- 如果是求解器报错，附 `Export\` 下对应文件和 `references/solver-troubleshooting.md` 里要求的信息。

## 改代码

1. 改 `scripts/` 前先看 `docs/ARCHITECTURE.md` 的分层与三条不变量；新能力要说明它挂在哪一层。
2. 新建模原语：在 `CSTRunner` 加 `add_*`，内部只走 `add_to_history`，并同步更新
   `references/cst-interface-guide.md` 的语法与实测状态。
3. 新算法：加到 `cst_opt.py`，保持**不 import CST**，这样能离线测。
4. 每个改动都要在 `tests/` 里有对应断言（优先用假对象，不启动 CST）。

## 提交前检查

```powershell
python -m py_compile scripts\*.py tests\*.py
python tests\test_compat.py
python tests\test_lock.py
python tests\test_idempotent_sweep.py
python tests\test_opt.py
python tests\test_study.py
python examples\00_offline_demo.py
python scripts\check_repo.py
python scripts\selfcheck.py
```

全部通过再提交。破坏性变更（改公开方法签名、改账本 schema）必须写进 `CHANGELOG.md`。

## 记录新坑

踩到新的 CST 行为，**先**往 `references/lessons.md` 追加一行（现象 / 根因 / 改了哪处 / 怎么验证），
再改代码。这张表是 append-only 的，别删旧行——旧行是下一次排查的线索。

## 文档

- 用户向：`README.md`（能跑什么）、`docs/REPRODUCIBILITY.md`（怎么跑）
- 专家向：`docs/VALIDATION.md`（实测读数）、`docs/ARCHITECTURE.md`（为什么这样设计）
- agent 向：`SKILL.md`（触发词与工作流）、`references/*.md`（速查）

## 许可

提交即表示同意以 MIT 许可证发布你的贡献。移植自第三方的内容必须写进 `THIRD_PARTY_NOTICES.md`。
