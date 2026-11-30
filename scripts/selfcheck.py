#!/usr/bin/env python
"""cst-automation 环境自检（只读，不启动 CST、不动任何工程）。

检查项：
  1. Python 版本与位数（需 3.10，且与 CST 位数一致）
  2. 定位 CST Studio Suite 安装根（CST_ROOT 或自动探测）
  3. CST 的 python 库文件是否存在（cst 包 + _cst_interface pyd）
  4. import cst.interface 是否成功
  5. 当前生效的环境变量
最后一行输出 RESULT: OK / RESULT: FAIL，退出码 0 / 1。
"""
import glob
import os
import struct
import sys
from pathlib import Path

OK, WARN, FAIL, INFO = "[ OK ]", "[WARN]", "[FAIL]", "[INFO]"


def line(tag: str, msg: str) -> None:
    print(f"{tag} {msg}")


def find_cst_roots() -> list:
    found = []
    env = os.environ.get("CST_ROOT") or os.environ.get("CST_STUDIO_ROOT")
    if env:
        p = Path(env)
        found.append(p) if p.is_dir() else line(FAIL, f"CST_ROOT={env} 不是目录")
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), "C:\\", "D:\\"):
        if not base:
            continue
        for hit in sorted(glob.glob(os.path.join(base, "CST Studio Suite*"))):
            p = Path(hit)
            if p.is_dir() and p not in found:
                found.append(p)
    return found


def main() -> int:
    failed = False

    print("== Python ==")
    bits = struct.calcsize("P") * 8
    ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    line(OK, f"Python {ver} ({bits}-bit) @ {sys.executable}")
    if sys.version_info[:2] != (3, 10):
        failed = True
        line(FAIL, f"需要 Python 3.10（`_cst_interface` 是 cp310 pyd），当前 {ver}")
    if bits != 64:
        failed = True
        line(FAIL, "需要 64 位 Python（与 64 位 CST 一致）")

    print("\n== CST 安装 ==")
    roots = find_cst_roots()
    if not roots:
        failed = True
        line(FAIL, "没找到 CST Studio Suite：装好 CST，或设 CST_ROOT=<安装根目录>")
    usable = []
    for root in roots:
        lib = root / "AMD64" / "python_cst_libraries" / "cst"
        pyds = glob.glob(str(root / "AMD64" / "_cst_interface*.pyd"))
        if lib.is_dir() and pyds:
            line(OK, f"{root}（cst 包 + {Path(pyds[0]).name}）")
            usable.append(root)
        else:
            line(WARN, f"{root} 缺 cst 包或 _cst_interface pyd，跳过")
    if roots and not usable:
        failed = True
        line(FAIL, "找到 CST 目录但没有可用的 python 库（检查是否为 64 位安装）")

    print("\n== 导入 cst.interface ==")
    for root in usable:
        for p in (root / "AMD64" / "python_cst_libraries", root / "AMD64"):
            if str(p) not in sys.path:
                sys.path.insert(0, str(p))
    if usable:
        try:
            from cst import interface  # noqa: F401

            line(OK, f"import 成功：{interface.__file__}")
            try:
                des = interface.running_design_environments()
                line(OK, f"当前运行中的 CST DE：{len(des)} 个（>0 时注意单实例锁）")
            except Exception as e:  # 没有 CST 在跑时某些环境会抛，不算失败
                line(WARN, f"查询运行中 DE 失败（通常无害）：{type(e).__name__}: {e}")
        except Exception as e:
            failed = True
            line(FAIL, f"import cst.interface 失败：{type(e).__name__}: {e}")
            line(WARN, "常见原因：Python 位数/版本与 CST 不匹配，或 CST 没装完整（缺 Python 库组件）")
    else:
        line(WARN, "跳过（没有可用的 CST python 库）")

    print("\n== 环境变量 ==")
    for name, default in (
        ("CST_ROOT", "（自动探测）"),
        ("CST_OUTPUT_ROOT", str(Path.home() / "CST" / "output")),
        ("CST_RUNNER_LOCK", os.path.join(os.environ.get("TEMP", ""), "cst_runner.lock")),
        ("CST_IDEMPOTENT", "1"),
        ("CST_LOCK", "1"),
        ("CST_SWEEP_RESUME", "1"),
    ):
        cur = os.environ.get(name)
        line(OK if cur else INFO, f"{name} = {cur if cur else default + '（默认）'}")

    print("\nRESULT: " + ("FAIL" if failed else "OK"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
