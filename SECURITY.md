# 安全说明

这个技能会启动本机 CST 进程、写工程目录、执行 VBA 命令，属于"能改动本机文件"的工具。使用前请了解：

## 它会做什么

- 通过 `cst.interface` 启动或连接 CST Studio Suite 的 Design Environment；
- 向工程 history 追加 VBA（几何、材料、边界、端口、监视器、求解、导出）；
- 在 `CST_OUTPUT_ROOT`（默认 `~/CST/output`）下建工程目录、写 `Export/*.txt|.json`；
- 结束时关闭**本进程新建/接管**的 CST 进程（`cleanup_cst(only_owned=True)`）。

## 它不会做什么

- 不联网、不上传工程或结果；
- 不改 CST 安装目录；
- 不关闭用户手动打开的 CST 窗口（除非显式 `cleanup_cst(only_owned=False)`，那会杀掉本机所有 DE）。

## 值得注意的风险

- **VBA 是强能力**：`add_history()` 接受任意 VBA 字符串。只运行你信任来源的脚本；从 issue/PR 里拷来的代码先读一遍。
- **锁文件**：`%TEMP%\cst_runner.lock` 记录 pid 与工程名；`CST_RUNNER_LOCK` 指到共享盘时注意多机竞争。
- **工程覆盖**：`new_project(<已存在目录>)` 会复用该目录；对既有工程做自动化前先备份（`save()` 之后工程里会保留 history）。
- **长任务**：求解可能跑几十分钟；脚本用同步 `run_solver()`，被中断时按 `try/finally` 清理。

## 报告漏洞

如果发现路径穿越、命令注入（例如参数值被拼进 VBA 字符串）一类问题，请开一个**不含利用细节**的 issue，
或直接联系仓库维护者。修复前请不要公开细节。
