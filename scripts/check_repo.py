#!/usr/bin/env python
"""仓库卫生检查（纯离线，不 import CST，不启动 CST）。

检查一个"要被别人下载去用"的仓库最容易烂掉的几处：

1. 必备文件是否齐全（许可证、引用、贡献、安全策略、入口、测试、示例）
2. 相对链接是否都能解析（README/docs/references 指向的文件真实存在）
3. 是否混入了本机绝对路径或令牌
4. 版本号是否在所有声明处一致（`cst_runner.__version__` / CHANGELOG / CITATION.cff）
5. `SKILL.md` 的 frontmatter 是否有 `name` / `description` / `license`
6. CI 是否覆盖了每个测试文件

用法::

    python scripts/check_repo.py          # 在仓库根目录
    python scripts/check_repo.py --root . # 指定根目录

最后一行输出 `RESULT: OK` / `RESULT: FAIL`，退出码 0 / 1。
"""
from __future__ import annotations

import argparse
import re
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


OK, FAIL, INFO = "[ OK ]", "[FAIL]", "[INFO]"

REQUIRED = (
    "SKILL.md",
    "README.md",
    "LICENSE",
    "CITATION.cff",
    "CONTRIBUTING.md",
    "SECURITY.md",
    "CHANGELOG.md",
    "THIRD_PARTY_NOTICES.md",
    "scripts/cst_runner.py",
    "scripts/cst_opt.py",
    "scripts/selfcheck.py",
    "references/cst-interface-guide.md",
    "references/lessons.md",
    "examples/01_wr90_golden.py",
    "tests/test_compat.py",
)

SECRET_PATTERNS = (
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"x-access" + r"-token:[^@\s]{8,}@"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
)

ABS_PATH_PATTERNS = (
    re.compile(r"[A-Za-z]:\\Users\\[A-Za-z0-9_.-]+\\"),
    re.compile(r"D:\\DeepSeekHarness"),
    re.compile(r"D:\\OpenCode"),
    re.compile(r"D:\\CST Studio Suite"),
)


def _repo_files(root: Path) -> "list[Path]":
    skip = {".git", "__pycache__", "_out", "_dist"}
    out = []
    for p in root.rglob("*"):
        if p.is_file() and not any(part in skip for part in p.relative_to(root).parts):
            out.append(p)
    return out


def check_required(root: Path, fail) -> None:
    missing = [rel for rel in REQUIRED if not (root / rel).is_file()]
    if missing:
        fail("缺必备文件: " + ", ".join(missing))
    else:
        print(f"{OK} 必备文件齐全（{len(REQUIRED)} 项）")


def check_links(root: Path, fail) -> None:
    link_re = re.compile(r"\[[^\]]*\]\(([^)\s#]+)")
    checked = broken = 0
    for md in _repo_files(root):
        if md.suffix.lower() not in (".md", ".cff"):
            continue
        text = md.read_text(encoding="utf-8", errors="replace")
        for target in link_re.findall(text):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            checked += 1
            resolved = (md.parent / target.split("#")[0]).resolve()
            if not resolved.exists():
                fail(f"{md.relative_to(root)}: 链接指向不存在的文件 {target}")
                broken += 1
    if broken == 0:
        print(f"{OK} 相对链接全部可解析（{checked} 条）")


def check_hygiene(root: Path, fail) -> None:
    bad = 0
    for path in _repo_files(root):
        if path.suffix.lower() not in (".py", ".md", ".cff", ".yml", ".yaml", ".toml", ".txt"):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        rel = path.relative_to(root)
        for pat in SECRET_PATTERNS:
            if pat.search(text):
                fail(f"{rel}: 疑似令牌 {pat.pattern}")
                bad += 1
        for pat in ABS_PATH_PATTERNS:
            for m in pat.finditer(text):
                line = text[: m.start()].count("\n") + 1
                fail(f"{rel}:{line}: 混入本机绝对路径 {m.group(0)!r}")
                bad += 1
    if bad == 0:
        print(f"{OK} 无令牌、无本机绝对路径（{len(_repo_files(root))} 个文件）")


def check_versions(root: Path, fail) -> None:
    runner = (root / "scripts" / "cst_runner.py").read_text(encoding="utf-8")
    m = re.search(r'^__version__\s*=\s*"([^"]+)"', runner, re.M)
    if not m:
        fail("scripts/cst_runner.py 里找不到 __version__")
        return
    version = m.group(1)
    ok = True
    changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    m2 = re.search(r"^## \[([^\]]+)\]", changelog, re.M)
    if not m2:
        fail("CHANGELOG.md 里找不到 [x.y.z] 版本节")
        ok = False
    elif m2.group(1) != version:
        fail(f"版本不一致：cst_runner={version}，CHANGELOG 最新={m2.group(1)}")
        ok = False
    citation = (root / "CITATION.cff").read_text(encoding="utf-8")
    m3 = re.search(r'^version:\s*"?([^"\n]+)"?', citation, re.M)
    if m3 and m3.group(1).strip().strip('"') != version:
        fail(f"版本不一致：cst_runner={version}，CITATION.cff={m3.group(1)}")
        ok = False
    if ok:
        print(f"{OK} 版本 {version}（runner / CHANGELOG / CITATION 一致）")


def check_skill_frontmatter(root: Path, fail) -> None:
    text = (root / "SKILL.md").read_text(encoding="utf-8")
    if not text.startswith("---"):
        fail("SKILL.md 缺 frontmatter")
        return
    block = text.split("---", 2)[1]
    keys = {line.split(":", 1)[0].strip() for line in block.splitlines() if ":" in line}
    missing = {"name", "description", "license"} - keys
    if missing:
        fail("SKILL.md frontmatter 缺: " + ", ".join(sorted(missing)))
    else:
        print(f"{OK} SKILL.md frontmatter 含 name / description / license")


def check_ci(root: Path, fail) -> None:
    ci = root / ".github" / "workflows" / "ci.yml"
    if not ci.is_file():
        print(f"{INFO} 没有 .github/workflows/ci.yml（发布副本才有），跳过 CI 覆盖检查")
        return
    text = ci.read_text(encoding="utf-8")
    tests = sorted(p.name for p in (root / "tests").glob("test_*.py"))
    missing = [t for t in tests if t not in text]
    if missing:
        fail("CI 未覆盖测试: " + ", ".join(missing))
    else:
        print(f"{OK} CI 覆盖全部 {len(tests)} 个测试脚本")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", default=".", help="仓库根目录（默认当前目录）")
    args = ap.parse_args()
    root = Path(args.root).resolve()

    failures: "list[str]" = []

    def fail(msg: str) -> None:
        failures.append(msg)
        print(f"{FAIL} {msg}")

    for fn in (check_required, check_links, check_hygiene, check_versions,
               check_skill_frontmatter, check_ci):
        try:
            fn(root, fail)
        except Exception as e:  # 检查器自身出错也要算失败，不能静默通过
            fail(f"{fn.__name__} 自身异常：{type(e).__name__}: {e}")

    print()
    if failures:
        print("RESULT: FAIL")
        return 1
    print("RESULT: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
