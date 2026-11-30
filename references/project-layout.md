# CST 2025 工程目录结构

> 基于 Windows 实测工程验证（CST 2025.2, ACIS 34.0.1）。
>
> 来源：Neil2DP/cst-paper-sim-skills（skills/cst-em-sim/references/），MIT License，原文版权归原作者。

## .cst 文件本质

`.cst` 是 **CST 私有 `DE` 容器**（前两字节 magic = `44 45` = "DE"），**不是 zip**（zip 是 `50 4B`）。无法用 `unzip` 解包，必须由 CST 本身创建/打开（COM API 或 GUI）。

## 工程目录布局（打开后自动生成）

打开 `<name>.cst` 后，同目录生成 `<name>/`：

```
<name>/
├── Model/              ← 源: 几何/材料/求解器/边界定义 (版本控制核心)
│   ├── 3D/
│   │   ├── Model.mod          文本头(单位/版本/频率范围)
│   │   ├── ModelHistory.json  建模历史索引 (CST 2025 新格式)
│   │   └── Model.hid          历史对象 ID 表
│   ├── DS/
│   │   └── Model.dib          几何实体(二进制 ACIS, 真实几何载体)
│   ├── Model.prj              工程元信息(Author/Solver/Problem Type/版本)
│   ├── Parameters.json        参数列表
│   └── simulationproperties.docstore
├── ModelCache/         ← 缓存(可删, CST 重建): 各模块序列化快照
├── Result/             ← 产物: 仿真结果 (Storage.sdb / Model.res / MS/3D结果)
├── Export/             ← 产物: 导出的远场/动画/S参数 (脚本输出到此)
├── SP/                 ← 产物: 参数扫描/优化的子工程
└── Temp/               ← 临时(ThreadInfo.txt等), 可删
```

## 源 vs 产物

| 角色 | 路径 |
|---|---|
| **源**（版本控制/修改） | `Model/`（尤其 `Model/3D/ModelHistory.json`、`Model/DS/Model.dib`、`Model/Model.prj`） |
| **产物**（可清空重建） | `Result/`、`Export/`、`SP/`、`Temp/`、`ModelCache/` |

## 关键变化（CST 2025 vs 旧版）

- **废弃** `.his` / `.mcs` / `.mcr` 建模历史文件。新格式在 `Model/3D/ModelHistory.json`（JSON）。引用旧教程里 `history/` 文件夹的脚本会找不到。
- 几何实体真实载体是 `Model/DS/Model.dib`（二进制 ACIS），**不可文本编辑**；只能通过 COM/VBA API 修改。
- 工程版本标记在 `Model.prj` 的 `ProjectVersion`，如 `'CST 2025.2, ACIS 34.0.1, build 20241216'`。

## 自动化脚本的工作流含义

- **不要**手动操作 `.cst`/`.dib`，全部通过 `model3d` API（`add_to_history` + `SaveAs`）。
- 脚本导出结果统一写到 `Export/` 子目录，便于区分源与产物。
- 求解结果在 `Result/Storage.sdb`，用 `proj.result1d(...)` / ASCIIExport 读取，不直接解析 `.sdb`。
