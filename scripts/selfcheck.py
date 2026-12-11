#!/usr/bin/env python
"""cst-automation 环境自检（只读：不启动 CST，不动任何工程）。

检查项：
  1. 宿主平台（CST 只有 Windows 版）
  2. Python 版本与位数（>= 3.10 64 位；3.10/3.11/3.12 均真机验证过）
  3. CST 安装根（`CST_ROOT` 或自动探测）
  4. CST 的 Python 库文件（`cst` 包 + `_cst_interface*.pyd`）
  5. `import cst.interface` 与在跑的 DE 数量
  6. 技能内文件完整性、运行配置、残留锁

最后一行输出 `RESULT: OK` / `RESULT: FAIL`，退出码 0 / 1。可在没有 CST 的机器上运行：
它会把缺的东西逐条说清楚，而不是抛 traceback。
"""
import os
import platform
import struct
import sys
from pathlib import Path

def _force_utf8_stdio() -> None:
    """Windows 控制台默认 cp1252，打印中文会 UnicodeEncodeError（CI 上实测）。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")     # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


_force_utf8_stdio()


OK, WARN, FAIL, INFO = "[ OK ]", "[WARN]", "[FAIL]", "[INFO]"
HERE = Path(__file__).resolve().parent
SKILL = HERE.parent

REQUIRED_FILES = (
    "SKILL.md",
    "LICENSE",
    "README.md",
    "scripts/cst_runner.py",
    "scripts/cst_opt.py",
    "references/cst-interface-guide.md",
    "references/evidence-and-validation.md",
    "references/lessons.md",
    "examples/_wr90.py",
)


def line(tag: str, msg: str) -> None:
    print(f"{tag} {msg}")


def find_cst_roots() -> list:
    """与 cst_runner._cst_roots 同一套规则：环境变量优先，其次常见的安装位置。"""
    import glob

    found = []
    for name in ("CST_ROOT", "CST_STUDIO_ROOT"):
        env = os.environ.get(name, "").strip()
        if not env:
            continue
        p = Path(env)
        if p.is_dir():
            if p not in found:
                found.append(p)
        else:
            line(WARN, f"{name}={env} 不是目录，已忽略")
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
    warned = False

    def fail(msg: str) -> None:
        nonlocal failed
        failed = True
        line(FAIL, msg)

    def warn(msg: str) -> None:
        nonlocal warned
        warned = True
        line(WARN, msg)

    print("== 宿主平台 ==")
    if platform.system() != "Windows":
        fail(f"CST Studio Suite 只有 Windows 版，当前是 {platform.system()}（离线测试仍可跑）")
    else:
        line(OK, f"{platform.system()} {platform.release()} ({platform.machine()})")

    print("\n== Python ==")
    bits = struct.calcsize("P") * 8
    ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    line(INFO, f"Python {ver} ({bits}-bit) @ {sys.executable}")
    if sys.version_info < (3, 10):
        fail(f"需要 Python >= 3.10（代码用了 PEP 604 的 `X | None` 注解），当前 {ver}")
    elif sys.version_info[:2] > (3, 12):
        line(WARN, f"Python {ver} 未实测；3.10/3.11/3.12 已在真机上跑过 golden 用例")
    elif sys.version_info[:2] == (3, 10):
        line(OK, f"Python {ver}（CST 2025 自带库的推荐版本）")
    else:
        line(OK, f"Python {ver}（实测可用：cst.interface / cst.results 均为纯 Python）")
    if bits != 64:
        fail("需要 64 位 Python（与 64 位 CST 一致）")

    print("\n== CST 安装 ==")
    roots = find_cst_roots()
    if not roots:
        fail("没找到 CST Studio Suite：装好 CST，或设 CST_ROOT=<安装根目录>")
    usable = []
    for root in roots:
        lib = root / "AMD64" / "python_cst_libraries" / "cst"
        pyds = sorted((root / "AMD64").glob("_cst_interface*.pyd"))
        if lib.is_dir() and pyds:
            line(OK, f"{root}（cst 包 + {pyds[0].name}）")
            usable.append(root)
        else:
            warn(f"{root} 缺 cst 包或 _cst_interface pyd，跳过（是否装了 Python 集成组件？）")
    if roots and not usable:
        fail("找到 CST 目录但没有可用的 Python 库（检查是否为 64 位安装）")

    print("\n== import cst.interface ==")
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
                warn(f"查询运行中 DE 失败（通常无害）：{type(e).__name__}: {e}")
        except Exception as e:
            fail(f"import cst.interface 失败：{type(e).__name__}: {e}")
            line(INFO, "常见原因：Python 位数/版本不匹配，或 CST 安装缺 Python 库组件")
    else:
        warn("跳过（没有可用的 CST Python 库）")

    print("\n== 技能文件完整性 ==")
    missing = [rel for rel in REQUIRED_FILES if not (SKILL / rel).is_file()]
    if missing:
        fail("缺文件：" + ", ".join(missing))
    else:
        line(OK, f"{SKILL} 内 {len(REQUIRED_FILES)} 个必需文件齐全")

    print("\n== 运行配置 ==")
    for name, default in (
        ("CST_ROOT", "（自动探测）"),
        ("CST_OUTPUT_ROOT", str(Path.home() / "CST" / "output")),
        ("CST_RUNNER_LOCK", os.path.join(os.environ.get("TEMP", ""), "cst_runner.lock")),
        ("CST_IDEMPOTENT", "1"),
        ("CST_LOCK", "1"),
        ("CST_SWEEP_RESUME", "1"),
    ):
        cur = os.environ.get(name)
        if cur:
            line(INFO, f"{name} = {cur}（覆盖默认）")
        else:
            line(INFO, f"{name} = {default}")
    lock = Path(os.environ.get("CST_RUNNER_LOCK") or (Path(os.environ.get("TEMP", ".")) / "cst_runner.lock"))
    if lock.is_file():
        try:
            text = lock.read_text(encoding="utf-8").strip()
            line(WARN if text else INFO, f"锁文件存在：{lock} 内容={text or '（空）'}")
        except OSError:
            pass

    print()
    if failed:
        print("RESULT: FAIL")
        return 1
    print("RESULT: OK" + ("（有警告）" if warned else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())

