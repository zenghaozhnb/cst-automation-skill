"""CST Studio Suite 2025 自动化执行器（基于 cst.interface）。

封装了在本机实测验证过的连接/建模/求解/导出模式。
所有几何创建走 model3d.add_to_history(VBA 字符串) + full_history_rebuild()，
因为 model3d 的 Solid/Port/Boundary 对象只暴露 Get 查询方法，创建一律用 history VBA 命令。

依赖：系统 Python 3.10+ 即可（本文件已内置两处 sys.path 引导，无需 CST 自带 Python）。
参考：references/cst-interface-guide.md（VBA 命令语法来源与本机验证记录）。

典型用法::

    from cst_runner import CSTRunner
    r = CSTRunner()
    r.new_project(r"D:/CST_Projects/demo")
    r.add_brick("wall", (-2,-1,0), (2,1,4), material="PEC")
    r.set_background_vacuum()
    r.set_boundary(sides="all_open")
    r.set_frequency_range(23.7, 26.4)
    r.add_waveguide_port(1, (-4.3,-2.15,-5), (4.3,2.15,-5), orientation="zmin", modes=2)
    r.add_standard_monitors([25.0, 23.8, 26.2])   # 场可视化硬约定：远场+E场+H场(含表面电流)
    ok = r.run_time_domain_solver()
    r.export_result("1D Results\\S-Parameters\\S1,1", r.export_dir / "s11.txt")
    tree = r.list_3d_results()                    # 拿 3D 场结果真名（带 [N] 运行号后缀）
    # 例: tree["2D/3D Results"]["E-Field"] -> ["e-field (f=25) [1]", ...]
    r.export_field_ascii("2D/3D Results\\E-Field\\e-field (f=25) [1]",
                         r.export_dir / "efield_cloud_1mm.txt", step_mm=1.0)
    r.save()
"""

# ---------------------------------------------------------------------------
# Ported from Neil2DP/cst-paper-sim-skills
#   (skills/cst-em-sim/scripts/cst_runner.py)
# License: MIT. Original copyright (c) Neil2DP.
# Modifications for this workspace (2026-09-16, verified on CST 2025):
#   - sys.path bootstrap for system Python 3.10 (no CST-bundled Python needed)
#   - project.filename() instead of GetProjectPath() (needs args in 2025)
#   - active_project() must be called (it is a method)
#   - list_3d_results() handles full-path names returned by CST 2025
# ---------------------------------------------------------------------------

from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import time
import warnings
from pathlib import Path
from typing import Sequence, Tuple

import cst_opt

def _cst_roots() -> "list[Path]":
    """CST 安装根候选：`CST_ROOT` / `CST_STUDIO_ROOT` 优先，其次常见安装位置。

    同一台机器上可能装着多个 CST 版本，所以返回列表而不是单个路径；
    调用方按顺序尝试，第一个能 import 的胜出。
    """
    import glob

    found: "list[Path]" = []
    for name in ("CST_ROOT", "CST_STUDIO_ROOT"):
        env = os.environ.get(name, "").strip()
        if env:
            p = Path(env)
            if p.is_dir() and p not in found:
                found.append(p)
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), "C:\\", "D:\\"):
        if not base:
            continue
        for hit in sorted(glob.glob(os.path.join(base, "CST Studio Suite*"))):
            p = Path(hit)
            if p.is_dir() and p not in found:
                found.append(p)
    return found


def _load_interface():
    """定位 CST 安装并把它的 Python 库放进 sys.path，然后导入 `cst.interface`。

    失败时抛出带排查步骤的 ``ImportError``，而不是一句 `No module named 'cst'`
    ——后者会让第一次用的人完全不知道下一步该干什么。
    """
    roots = _cst_roots()
    for root in roots:
        for sub in ("AMD64/python_cst_libraries", "AMD64"):
            p = root / sub
            if p.is_dir() and str(p) not in sys.path:
                sys.path.insert(0, str(p))
    try:
        from cst import interface

        return interface
    except Exception as exc:  # noqa: BLE001 - 统一转成可操作的 ImportError
        searched = "；".join(str(r) for r in roots) or "（没找到任何 CST Studio Suite* 目录）"
        raise ImportError(
            "导入 CST 的 Python 接口（cst.interface）失败。\n"
            f"  已搜索的安装根：{searched}\n"
            "  逐条排查：\n"
            "    1) CST Studio Suite 必须是 64 位安装（含 Python 集成组件）；\n"
            "    2) Python 必须是 3.10.x 64 位（CST 的 _cst_interface 是 cp310 pyd）；\n"
            "    3) CST 装在非常规位置时，设环境变量 CST_ROOT=<安装根目录>，例如\n"
            '       set CST_ROOT=C:\\Program Files\\CST Studio Suite 2025\n'
            "    4) 只跑离线测试时不需要 CST：先 import tests/_stub 再 import 本模块。\n"
            f"  原始错误：{type(exc).__name__}: {exc}"
        ) from exc


interface = _load_interface()

# CST 默认单位：Length=mm, Frequency=GHz（新建 MWS 工程即如此），建模坐标直接用 mm。
COMPONENT = "component1"

# 工程输出根：可用环境变量 CST_OUTPUT_ROOT 覆盖，默认仍是本机工作区路径。
DEFAULT_OUTPUT_ROOT = Path(os.environ.get("CST_OUTPUT_ROOT", str(Path.home() / "CST" / "output")))

# 本进程通过 new_project() 新建的 DE 进程 pid（新建前后快照做差集），供 cleanup_cst() 精准收尾。
_OWNED_PIDS: set[int] = set()

# --------------------------------------------------------------------------- #
# 单实例锁：同一时刻只允许一条自动化链操作 CST。
# CST 双开会互相破坏结果，但"靠自觉"从来不管用——把它做成开工程的门槛。
# 锁文件默认 <tempdir>\cst_runner.lock，可用 CST_RUNNER_LOCK 覆盖。
# ⚠️ 注意 tempdir 可能被沙箱按会话隔离（DSH 把 TEMP 指到 ...\Temp\dsh-XXXX），
#    那种情况下锁只能挡住同一会话内的并发；要跨会话/跨进程互斥，
#    把 CST_RUNNER_LOCK 显式指到两边都能写的同一路径。
# --------------------------------------------------------------------------- #
_LOCK_PATH = Path(os.environ.get("CST_RUNNER_LOCK", str(Path(tempfile.gettempdir()) / "cst_runner.lock")))


# --------------------------------------------------------------------------- #
# 旧脚本兼容开关（2026-11-30 合版）。
# 2026-09 的早期版本是无锁、无幂等、无账本的全自动行为：
# 新机制默认全开，但每一个都能用环境变量单独关掉，老脚本一行不用改就能回到旧语义。
# --------------------------------------------------------------------------- #
def _env_on(name: str, default: bool = True) -> bool:
    """读环境变量开关：未设置或空串 → default；0/false/no/off → 关。"""
    v = os.environ.get(name)
    if v is None or not v.strip():
        return default
    return v.strip().lower() not in ("0", "false", "no", "off")


_IDEMPOTENT_ENABLED = _env_on("CST_IDEMPOTENT")      # 0 → add_history 无条件追加（旧版）
_LOCK_ENABLED = _env_on("CST_LOCK")                  # 0 → 不抢单实例锁（旧版，双开自负）
_SWEEP_RESUME_DEFAULT = _env_on("CST_SWEEP_RESUME")  # 0 → sweep_parameter 默认全量重跑（旧版）


def _pid_alive(pid: int) -> bool:
    """pid 是否仍存活（Windows 用 OpenProcess；查询失败一律按死进程处理）。"""
    if pid <= 0:
        return False
    try:
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        ctypes.windll.kernel32.CloseHandle(handle)
        return True
    except Exception:
        return False


def lock_holder() -> dict | None:
    """读锁内容；无锁或文件损坏返回 None。"""
    try:
        data = json.loads(_LOCK_PATH.read_text(encoding="utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def acquire_lock(project: str) -> dict:
    """抢占单实例锁。被活着的其它进程持有时抛 RuntimeError，不静默等待。"""
    info = {
        "pid": os.getpid(),
        "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "project": str(project),
    }
    cur = lock_holder()
    if cur:
        try:
            pid = int(cur.get("pid", -1))
        except (TypeError, ValueError):
            pid = -1
        if pid != os.getpid() and _pid_alive(pid):
            raise RuntimeError(
                "CST 自动化锁被占用：pid={pid}，{started_at} 开始，工程 {project}。\n"
                "  等它跑完再试；确认它已死（任务管理器里没有该 pid）就删除 {lock} 再重试。\n"
                "  CST 双开会让两个实例互相破坏结果——确需强跑用 CSTRunner(force_lock=True)。".format(
                    lock=_LOCK_PATH,
                    pid=cur.get("pid", "?"),
                    started_at=cur.get("started_at", "?"),
                    project=cur.get("project", "?"),
                )
            )
    try:
        _LOCK_PATH.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    except OSError as e:
        raise RuntimeError(f"无法写入 CST 单实例锁 {_LOCK_PATH}：{e}") from e
    return info


def release_lock() -> None:
    """释放锁——只删自己持有的那一把，别人的锁绝不动。"""
    cur = lock_holder()
    if not cur:
        return
    try:
        if int(cur.get("pid", -1)) != os.getpid():
            return
    except (TypeError, ValueError):
        return
    try:
        _LOCK_PATH.unlink()
    except OSError:
        pass



def _norm(text) -> str:
    """把 VBA/头部规范化成可比较的键：忽略空白与换行差异。"""
    return "".join(str(text).split())


def _write_json_atomic(path: Path, data) -> None:
    """原子写 JSON（先写 .tmp 再 os.replace），崩在中途也不会留半个账本。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _parse_ascii_1d(path: Path) -> "tuple[list[float], list[float]]":
    """解析 CST 的 ASCIIExport 1D 文件（两行表头 + 每行 `freq value ...`）。

    只取每行前两个数字，遇到表头/分隔线就跳过——这样 dB 曲线与线性幅度曲线都能读。
    """
    freqs: list[float] = []
    vals: list[float] = []
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return freqs, vals
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        try:
            f = float(parts[0])
            v = float(parts[1])
        except ValueError:
            continue
        freqs.append(f)
        vals.append(v)
    return freqs, vals


def _to_complex_list(y) -> "list[complex]":
    """把 cst.results 的 ydata 归一成复数列表（可能是 {real, imag} 也可能是 complex 列表）。"""
    if isinstance(y, dict):
        reals = y.get("real") or []
        imags = y.get("imag") or []
        return [complex(float(r), float(i)) for r, i in zip(reals, imags)]
    out: list[complex] = []
    for v in y:
        out.append(v if isinstance(v, complex) else complex(float(v), 0.0))
    return out


# --------------------------------------------------------------------------- #
# provenance and result scoring (used by run_study / manifest)
# --------------------------------------------------------------------------- #
__version__ = "0.6.1"
SKILL_NAME = "cst-automation"


def cst_version_string() -> str:
    """Best-effort CST version string: ``CST_VERSION`` env, else ``<root>/version.txt``.

    Empty string when unknown — a manifest with ``""`` is honest, a guessed
    version number is not.
    """
    env = os.environ.get("CST_VERSION", "").strip()
    if env:
        return env
    root = os.environ.get("CST_ROOT", "").strip()
    if not root:
        try:
            roots = _cst_roots()
        except Exception:
            roots = []
        root = str(roots[0]) if roots else ""
    if not root:
        return ""
    for name in ("version.txt", "Version.txt", "VERSION.txt"):
        p = Path(root) / name
        try:
            if p.exists():
                return p.read_text(encoding="utf-8", errors="replace").strip().splitlines()[0]
        except OSError:
            continue
    # 安装目录名本身形如 "CST Studio Suite 2025"；这是路径事实，不是猜版本号
    import re

    m = re.search(r"CST Studio Suite (\d{4})", Path(root).name)
    if m:
        return f"{m.group(1)}（由安装目录名推断）"
    return ""


def parse_export(path: str | os.PathLike) -> "tuple[list[float], list[float], bool]":
    """Parse an exported 1D ASCII file into ``(freqs, values, is_db)``.

    ``is_db`` is decided by the two header lines (CST writes ``dB`` for
    magnitude curves and ``Re``/``Im`` or nothing for complex ones), so a caller
    does not have to know which column type it exported.
    """
    p = Path(path)
    freqs, vals = _parse_ascii_1d(p)
    is_db = False
    try:
        head = p.read_text(encoding="utf-8", errors="replace")[:2048].splitlines()[:2]
        is_db = any("dB" in h for h in head)
    except OSError:
        pass
    return freqs, vals, is_db


def score_export(path: str | os.PathLike, goal) -> float:
    """Score an exported curve with a ``cst_opt.Goal`` (or any ``fn(freqs, values)``).

    Goals see dB values for magnitude curves and linear magnitude for complex
    exports, which matches what ``cst_opt``'s factories document.
    """
    freqs, vals, is_db = parse_export(path)
    if not freqs:
        raise ValueError(f"导出文件里没有可解析的数据行: {path}")
    values = vals if is_db else [20.0 * math.log10(max(abs(v), 1e-12)) for v in vals]
    if hasattr(goal, "evaluate"):
        return float(goal.evaluate(freqs, values))
    return float(goal(freqs, values))


def analyze_curve(
    path: str | os.PathLike,
    *,
    ref_db: float = -10.0,
    band: "tuple[float, float] | None" = None,
) -> dict:
    """从一个导出的 1D 曲线里算谐振点与相对带宽（纯离线，不需要 CST）。

    这是天线/滤波器工作里最常见的三个数：谐振频率、回波损耗最优点、相对带宽。
    以前每次都要在别处写一遍插值，现在放在库里，连"导出的到底是不是 dB"都由
    :func:`parse_export` 判断（复杂曲线会先转 dB）。

    参数
    ----
    path
        导出的 ASCII 文件（`export_result` 的产物）。
    ref_db
        参考门限，默认 −10 dB（|S11| 低于它的频段视为"工作带内"）。
    band
        只在 ``(lo, hi)`` GHz 内找谐振点与门限交叉；默认全频段。

    返回
    ----
    dict
        ``points`` 是导出文件里的采样点数；``f_res_ghz`` 是最小值所在频率；
        ``min_db`` 是最小值；``band`` 是按线性插值得到的一对参考门限交叉点（没有
        交叉时为 ``None``）；``bandwidth_mhz`` 与 ``center_ghz`` 由它派生。
        数据不足以判定的字段是 ``None``，不是 0 或猜测值。
    """
    freqs, vals, is_db = parse_export(path)
    points = len(freqs)
    if band is not None:
        lo, hi = band
        if lo > hi:
            raise ValueError(f"band 下界大于上界: {band}")
        pairs = [(f, v) for f, v in zip(freqs, vals) if lo <= f <= hi]
    else:
        pairs = list(zip(freqs, vals))
    out = {
        "points": points,
        "ref_db": float(ref_db),
        "min_db": None,
        "f_res_ghz": None,
        "band": None,
        "bandwidth_mhz": None,
        "center_ghz": None,
    }
    if not pairs:
        return out
    pairs.sort(key=lambda p: p[0])
    fs, vs = [], []
    for f, v in pairs:                      # 同频率只留第一个采样，避免插值除零
        if fs and f == fs[-1]:
            continue
        fs.append(float(f))
        vs.append(float(v) if is_db else 20.0 * math.log10(max(abs(v), 1e-12)))
    # 取原始采样点上的最小值（不做抛物线细化），这样 f_res_ghz 与 min_db 是同一个
    # 点上的读数；要更平滑的谐振估计时用 cst_opt.find_resonance()。
    i = min(range(len(vs)), key=lambda k: vs[k])
    out["f_res_ghz"] = fs[i]
    out["min_db"] = vs[i]
    bw = cst_opt.bandwidth_below(fs, vs, ref_db)
    if bw is not None:
        width, lo, hi = bw
        out["band"] = (lo, hi)
        out["bandwidth_mhz"] = width * 1000.0
        out["center_ghz"] = (lo + hi) / 2.0
    return out


def default_project_dir(name: str) -> Path:
    """默认工程目录：<CST_OUTPUT_ROOT>/<name>（默认 ~/CST/output/<name>）。"""
    return DEFAULT_OUTPUT_ROOT / name


def _de_pids() -> "set[int] | None":
    """当前所有 'CST DESIGN*' 进程的 pid 集合；查询失败返回 None（与空集合区分开）。"""
    import re
    import subprocess
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-Process | Where-Object { $_.Name -like 'CST DESIGN*' } | ForEach-Object { $_.Id }"],
            capture_output=True, text=True, timeout=30,
        )
    except Exception:
        return None
    return {int(x) for x in re.findall(r"\d+", out.stdout or "")}


def cleanup_cst(only_owned: bool = True, timeout_s: int = 30) -> None:
    """关闭 CST DESIGN ENVIRONMENT 进程（收尾纪律）。

    默认 **只关本进程用 new_project() 新建的实例**（pid 由新建前后快照差集得到），
    不会误杀用户手动打开的 CST 窗口；本进程没建过实例时直接跳过。
    归属快照失败的那次新建会打印告警——此时请手动确认，而不是自动全杀。

    only_owned=False 是旧的暴力行为：关闭所有 'CST DESIGN*' 进程（含用户窗口），
    仅在本机由自动化独占时使用。
    """
    import subprocess
    if only_owned:
        if not _OWNED_PIDS:
            print("    [cleanup] 本进程未创建 CST 实例，跳过（用户窗口不受影响）")
            release_lock()
            return
        ids = sorted(int(p) for p in _OWNED_PIDS)
        script = "Stop-Process -Id {0} -Force -ErrorAction SilentlyContinue".format(
            ",".join(str(i) for i in ids))
    else:
        ids = None
        script = (
            "Get-Process | Where-Object { $_.Name -like 'CST DESIGN*' } | "
            "Stop-Process -Force -ErrorAction SilentlyContinue"
        )
    subprocess.run(["powershell", "-NoProfile", "-Command", script],
                   capture_output=True, timeout=timeout_s)
    if ids is not None:
        for p in ids:
            _OWNED_PIDS.discard(p)
    release_lock()


def running_des():
    """返回正在运行的 DE 进程列表（归属判定用；无则空列表）。"""
    try:
        return list(interface.running_design_environments())
    except Exception:
        return []


def _fmt_pt(p: Sequence[float]) -> str:
    """把 (x,y,z) 格式化成 VBA 参数 '(x, y, z)'。"""
    return "({0}, {1}, {2})".format(*p)


class CSTRunner:
    """CST 自动化的高层封装。所有方法返回 self 以便链式调用（除非另有返回值）。"""

    def __init__(self, force_lock: bool = False):
        self.de = None          # DesignEnvironment
        self.project = None     # Project
        self.m = None           # model3d
        self.project_dir: Path | None = None
        self.export_dir: Path | None = None
        self._owned_pids: set = set()   # 本次 new_project() 归属的 DE 进程 pid
        self.force_lock = bool(force_lock)   # True = 跳过单实例锁（CST 双开有风险）
        self._applied: set = set()      # 本进程已写入的 (header, vba) 规范键
        self.duplicates_skipped: list = []   # 幂等拦下来的 history 头部，便于汇报
        self._hist_warned = False

    # ------------------------------------------------------------------ 连接
    def new_project(self, project_dir: str | os.PathLike) -> "CSTRunner":
        """新建一个 MWS（高频）工程。

        project_dir 可以是纯名称（自动放到 <CST_OUTPUT_ROOT>/<名称>，默认 ~/CST/output/<名称>）
        或目录路径（不存在则创建）。

        会先抢 `%TEMP%\\cst_runner.lock`：另一条活着的链正在跑时直接抛 RuntimeError，
        避免两个 CST 实例互相破坏结果。CSTRunner(force_lock=True) 可跳过（不推荐）。
        """
        s = str(project_dir)
        if not Path(s).is_absolute() and "/" not in s and "\\" not in s:
            self.project_dir = default_project_dir(s)
        else:
            self.project_dir = Path(s)
        if not self.force_lock and _LOCK_ENABLED:
            acquire_lock(self.project_dir.name)
        self.project_dir.mkdir(parents=True, exist_ok=True)
        self.export_dir = self.project_dir / "Export"
        self.export_dir.mkdir(exist_ok=True)
        before = _de_pids()
        self.de = interface.DesignEnvironment.new()
        after = _de_pids()
        if before is not None and after is not None:
            self._owned_pids = after - before
            _OWNED_PIDS.update(self._owned_pids)
        else:
            self._owned_pids = set()
            print("    [cleanup] 警告: 无法快照 CST 进程，本次实例不会被 cleanup_cst() 自动关闭")
        self.project = self.de.new_mws()
        self.m = self.project.model3d
        self._applied.clear()             # 全新工程，history 是空的
        self.duplicates_skipped.clear()
        return self

    def connect_existing(self, adopt: bool = True) -> "CSTRunner":
        """连接到已在运行的 CST 实例（复用，不新开）。若无实例则抛错。

        adopt=True（默认，与早期版本收尾语义一致）：把连接时正在运行的 DE 进程记进归属集合，
        `cleanup_cst()` 会一并关掉它们——脚本跑完不留残进程（旧版 cleanup 本来就是把 CST 全清掉）。
        不想动用户手动打开的窗口就 `connect_existing(adopt=False)`，此时收尾跳过、不杀任何进程。
        """
        self.de = interface.DesignEnvironment.connect_to_any()
        if not self.force_lock and _LOCK_ENABLED:
            acquire_lock("connect_existing")
        ap = self.de.active_project
        self.project = ap() if callable(ap) else ap
        self.m = self.project.model3d
        self.project_dir = Path(self.project.filename()).parent
        self.export_dir = self.project_dir / "Export"
        if adopt:
            pids = _de_pids()
            if pids:
                self._owned_pids = set(pids)
                _OWNED_PIDS.update(pids)
                print("    [cleanup] 已接管运行中的 CST 实例 pid={0}：cleanup_cst() 会关闭它；"
                      "要保留用户窗口用 connect_existing(adopt=False)".format(sorted(pids)))
            else:
                print("    [cleanup] 警告: 取不到 CST 进程 pid，收尾不会关闭已连接的实例")
        self._applied.clear()             # 换成另一个工程的历史视图
        self.duplicates_skipped.clear()
        return self

    @property
    def cst_path(self) -> str:
        return self.project.filename()

    # ------------------------------------------------------------------ 历史
    def history_items(self) -> list:
        """读当前工程的 history 条目列表（[{name, contents, ...}]）；读不到返回 []。"""
        return self._history_raw() or []

    def _history_raw(self) -> "list | None":
        """history 条目列表；读失败返回 None（与「工程刚建、history 本来就是空的」区分开）。"""
        try:
            return list(self.m._GetHistory()["list"])
        except Exception:
            return None

    def _history_has(self, header: str, vba_code: str) -> bool:
        """这条 (header, code) 是否已经在工程 history 里（忽略空白差异）。"""
        key = (_norm(header), _norm(vba_code))
        if key in self._applied:
            return True
        items = self._history_raw()
        if items is None:
            if not self._hist_warned:
                print("    [idempotent] 警告: 读不到 history，幂等检查退化为进程内")
                self._hist_warned = True
            return False
        for it in items:
            if _norm(it.get("name", "")) != key[0]:
                continue
            body = _norm(it.get("contents", ""))
            if key[1] in body or (body and body in key[1]):
                return True
        return False

    def add_history(self, header: str, vba_code: str, rebuild: bool = False,
                    shape: str | None = None,
                    on_duplicate: str = "skip") -> "CSTRunner":
        """追加一段 VBA 命令到建模历史（**幂等** — 重跑脚本不会叠出双份几何）。

        on_duplicate:
          "skip"  （默认）同一条 (header, code) 已在 history 里，或 shape 已存在 → 跳过，
                  并记进 self.duplicates_skipped；
          "warn"  同 skip，另加一条 warnings.warn；
          "allow" 旧行为：无条件追加（确实要叠两份时才用）。
        设环境变量 CST_IDEMPOTENT=0 可整体回到旧版「无条件追加」（老脚本不改代码的逃生舱）。
        shape: 传了就在 history 之外再做一次几何存在性检查（形状已建好但 history 被清过）。
        为什么要这样：重跑一段建模脚本时 history 会再长一遍，同一个 .Name 的 Create
        执行两次 → 模型里多一份实体，而 shape_exists 仍返回 True，看起来一切正常，
        算出来的 S 参数却是错的。跳过比事后发现便宜得多。
        """
        if on_duplicate not in ("skip", "warn", "allow"):
            raise ValueError(f'on_duplicate 只能是 "skip"/"warn"/"allow"，收到 {on_duplicate!r}')
        if on_duplicate == "skip" and not _IDEMPOTENT_ENABLED:
            on_duplicate = "allow"   # CST_IDEMPOTENT=0：旧版行为，同一条 history 照旧再追加一次
        key = (_norm(header), _norm(vba_code))
        why = None
        if on_duplicate != "allow":
            if self._history_has(header, vba_code):
                why = "history 里已有同一条"
            elif shape and self.shape_exists(shape):
                why = f"几何 {shape} 已存在"
        if why:
            self.duplicates_skipped.append(f"{header}（{why}）")
            msg = f"跳过重复 history: {header} —— {why}"
            if on_duplicate == "warn":
                warnings.warn(msg, stacklevel=2)
            print(f"    [idempotent] {msg}")
            if rebuild:
                self.m.full_history_rebuild()
            return self
        self.m.add_to_history(header, vba_code)
        self._applied.add(key)
        if rebuild:
            self.m.full_history_rebuild()
        return self

    def rebuild(self) -> "CSTRunner":
        """触发完整历史重建，让所有几何/设置真正生效。"""
        self.m.full_history_rebuild()
        return self

    # ------------------------------------------------------------------ 参数
    def set_parameter(self, name: str, value) -> "CSTRunner":
        """写入工程参数（值可为数字或表达式字符串）。"""
        self.m.StoreParameter(str(name), str(value))
        return self

    def parameter_exists(self, name: str) -> bool:
        return bool(self.m.DoesParameterExist(str(name)))

    def get_parameters(self) -> dict:
        """返回 {参数名: 值字符串}。

        ⚠️ 本机实测：CST 2025 的 GetParameterName/GetParameterSValue 按**索引（0 起）**
        取值，没有按名读取；按名调用 GetParameterSValue 会报 bad lexical cast。"""
        out = {}
        for i in range(self.m.GetNumberOfParameters()):
            out[self.m.GetParameterName(i)] = self.m.GetParameterSValue(i)
        return out

    # ------------------------------------------------------------------ 建模
    def add_brick(
        self,
        name: str,
        p_min: Tuple[float, float, float],
        p_max: Tuple[float, float, float],
        material: str = "PEC",
        component: str = COMPONENT,
        rebuild: bool = False,
    ) -> "CSTRunner":
        """建一个轴对齐长方体（brick）。坐标单位 mm。"""
        vba = (
            "With Brick\n"
            f" .Reset\n"
            f" .Name (\"{name}\")\n"
            f" .Component (\"{component}\")\n"
            f" .Material (\"{material}\")\n"
            f" .Xrange ({p_min[0]}, {p_max[0]})\n"
            f" .Yrange ({p_min[1]}, {p_max[1]})\n"
            f" .Zrange ({p_min[2]}, {p_max[2]})\n"
            f" .Create\n"
            "End With"
        )
        return self.add_history(f"Add brick {name}", vba, rebuild=rebuild, shape=name)

    def add_cylinder(
        self,
        name: str,
        center: Tuple[float, float, float],
        radius: float,
        height: float,
        axis: str = "z",
        material: str = "PEC",
        component: str = COMPONENT,
        rebuild: bool = False,
    ) -> "CSTRunner":
        """建一个圆柱。axis ∈ {'x','y','z'}。
        ⚠️ CST 2025 关键：圆柱中心必须用 Xcenter/Ycenter/Zcenter 设置，
        Xrange/Yrange/Zrange 只定义"沿轴方向的范围"（仅轴方向那个有效）。
        旧写法用 Xrange(cx,cx) 会被忽略，圆柱建在原点！"""
        cx, cy, cz = center
        # 沿轴方向的范围（仅轴方向那个 range 有效，其余被忽略，靠 *center 定位）
        if axis == "z":
            axrange = f"({cz}, {cz + height})"  # Zrange 有效
        elif axis == "y":
            axrange = f"({cy}, {cy + height})"  # Yrange 有效
        else:  # x
            axrange = f"({cx}, {cx + height})"  # Xrange 有效
        vba = (
            "With Cylinder\n"
            f" .Reset\n"
            f" .Name (\"{name}\")\n"
            f" .Component (\"{component}\")\n"
            f" .Material (\"{material}\")\n"
            f" .OuterRadius ({radius})\n"
            f" .InnerRadius (0)\n"
            f" .Xcenter ({cx})\n"
            f" .Ycenter ({cy})\n"
            f" .Zcenter ({cz})\n"
            + (f" .Zrange {axrange}\n" if axis == "z" else
               f" .Yrange {axrange}\n" if axis == "y" else
               f" .Xrange {axrange}\n")
            + f" .Axis (\"{axis}\")\n"
            f" .Segments (0)\n"
            f" .Create\n"
            "End With"
        )
        return self.add_history(f"Add cylinder {name}", vba, rebuild=rebuild, shape=name)

    def add_polygon_extrude(
        self,
        name: str,
        points: Sequence[Tuple[float, float, float]],
        thickness: float,
        material: str = "PEC",
        component: str = COMPONENT,
        rebuild: bool = False,
    ) -> "CSTRunner":
        """任意多边形金属/介质体：Polygon3D 闭合折线 + ExtrudeCurve 沿法向拉伸（实测）。

        points 为 3D 点列（mm）。**CST 要求曲线闭合**，这里会自动补闭合点：
        首尾不同则在末尾追加首点（实测 2026-12-11：只给 4 个角点会报
        "The specified curve is not closed and planar"，补成 5 点即成）。
        至少 3 个不共线点；共面是硬要求（ExtrudeCurve 只接受平面曲线）。
        圆弧边用 ~13 段折线逼近即可（视觉与电气精度均够用）。
        thickness 为拉伸厚度（mm），负值向法向反侧拉伸。
        ⚠️ 镜像对称的两个多边形（如左右偶极子臂）同点序下法向相反，
           第二个的 thickness 符号要翻转才能对称拉伸。
        ⚠️ 曲线+拉伸必须批量追加、最后一次 rebuild()：中途 rebuild 会全量重放
           历史，ExtrudeCurve 二次消费曲线导致 DE 崩溃（本机实测）。
        """
        pts = [(float(x), float(y), float(z)) for x, y, z in points]
        if len(pts) < 3:
            raise ValueError(
                f"add_polygon_extrude({name!r}): 至少需要 3 个不共线点, 收到 {len(pts)} 个"
            )
        if pts[0] != pts[-1]:
            pts = pts + [pts[0]]
        curve, poly = f"{name}_curve", f"{name}_poly"
        lines = [
            f'Curve.NewCurve "{curve}"',
            "With Polygon3D",
            " .Reset",
            f' .Name ("{poly}")',
            f' .Curve ("{curve}")',
        ]
        for x, y, z in pts:
            lines.append(' .Point ("%.6f", "%.6f", "%.6f")' % (x, y, z))
        lines += [" .Create", "End With"]
        self.add_history(f"Add polygon {name}", "\n".join(lines), shape=name)
        vba = (
            "With ExtrudeCurve\n"
            " .Reset\n"
            f' .Name ("{name}")\n'
            f' .Component ("{component}")\n'
            f' .Material ("{material}")\n'
            f' .Thickness ("{thickness}")\n'
            ' .Twistangle ("0.0")\n'
            ' .Taperangle ("0.0")\n'
            f' .Curve ("{curve}:{poly}")\n'
            " .Create\n"
            "End With"
        )
        return self.add_history(f"Extrude polygon {name}", vba, rebuild=rebuild, shape=name)

    def subtract(self, tool: str, target: str, component: str = COMPONENT) -> "CSTRunner":
        """从 target 中减去 tool（target = target - tool）。二者均用裸名字，自动加组件前缀。"""
        vba = f'Solid.Subtract ("{component}:{target}", "{component}:{tool}")'
        return self.add_history(f"Subtract {tool} from {target}", vba)

    def add_shapes(self, a: str, b: str, component: str = COMPONENT) -> "CSTRunner":
        """合并 a 与 b（结果存于 a，b 被删）。"""
        vba = f'Solid.Add ("{component}:{a}", "{component}:{b}")'
        return self.add_history(f"Add {b} into {a}", vba)

    def shape_exists(self, name: str, component: str = COMPONENT) -> bool:
        """查询某几何体是否存在。name 传**裸名**（如 "patch"），不要带 "component:" 前缀。"""
        return self.m.Solid.DoesExist(f"{component}:{name}")

    def num_shapes(self) -> int:
        return self.m.Solid.GetNumberOfShapes()

    # -------------------------------------------------------------- 建模自检（E1 前置）
    def verify_model(self, params=(), solids=()) -> dict:
        """检查声明的参数与几何体是否真的建出来了。

        CST 的 VBA 失败不一定抛异常：参数名大小写冲突（已有 "D" 时再建 "d"）、
        表达式引用了不存在的参数，都会静默失效 —— 实体仍在、求解仍成功，只是位置错了。
        所以「add_history 没报错」不等于模型对了。返回 {"missing_params": [...], "missing_solids": [...]}，
        两个列表都空才算完整。参数名大小写不敏感，这里也按小写匹配。
        """
        have = self.get_parameters()
        lower = {str(k).lower() for k in have}
        missing_p = [p for p in params if str(p).lower() not in lower]
        missing_s = [s for s in solids if not self.shape_exists(s)]
        return {"missing_params": missing_p, "missing_solids": missing_s}

    def assert_model(self, params=(), solids=()) -> "CSTRunner":
        """verify_model 的抛错版：缺参数或实体直接 RuntimeError，别带着坏模型去求解。"""
        bad = self.verify_model(params, solids)
        if bad["missing_params"] or bad["missing_solids"]:
            raise RuntimeError(
                "模型不完整: 缺参数 %s, 缺实体 %s —— 多半是 VBA 静默失败，"
                "检查参数名大小写冲突（见 references/paper-to-model.md 第三步半）"
                % (bad["missing_params"], bad["missing_solids"]))
        return self

    # ------------------------------------------------------------------ 物理设置
    def set_background_vacuum(self, spacing=None, **sides) -> "CSTRunner":
        """背景材料设为真空（Type=normal, Epsilon=Mu=1）。

        spacing: 统一各方向延伸量(mm)。或用 sides 指定各方向:
            set_background_vacuum(x=5, y=5, zmin=0, zmax=10)
        天线辐射四周/上方需 >0 的 spacing 让 open 边界远离结构。
        波导馈电的 zmin(端口侧)通常设 0(端口贴底)。"""
        if spacing is not None:
            s = {k: spacing for k in ('xmin','xmax','ymin','ymax','zmin','zmax')}
        else:
            s = {'xmin':0,'xmax':0,'ymin':0,'ymax':0,'zmin':0,'zmax':0}
            s.update(sides)
        vba = (
            "With Background\n"
            " .Reset\n"
            " .Type (\"normal\")\n"
            " .Epsilon (1.0)\n"
            " .Mu (1.0)\n"
            f" .XminSpace ({s['xmin']})\n .XmaxSpace ({s['xmax']})\n"
            f" .YminSpace ({s['ymin']})\n .YmaxSpace ({s['ymax']})\n"
            f" .ZminSpace ({s['zmin']})\n .ZmaxSpace ({s['zmax']})\n"
            "End With"
        )
        return self.add_history("Background vacuum", vba)

    def set_boundary(
        self,
        xmin="open", xmax="open",
        ymin="open", ymax="open",
        zmin="electric", zmax="open",
    ) -> "CSTRunner":
        """设置六面边界。可选值: open / expanded open / electric / magnetic / periodic / conducting wall。
        天线辐射典型: 四周 open, 底面 electric(接地)。HF 默认六面全 electric。"""
        vba = (
            "With Boundary\n"
            f" .Xmin (\"{xmin}\")\n .Xmax (\"{xmax}\")\n"
            f" .Ymin (\"{ymin}\")\n .Ymax (\"{ymax}\")\n"
            f" .Zmin (\"{zmin}\")\n .Zmax (\"{zmax}\")\n"
            "End With"
        )
        return self.add_history("Boundary conditions", vba)

    def set_frequency_range(self, fmin_ghz: float, fmax_ghz: float) -> "CSTRunner":
        vba = (
            "With Solver\n"
            " .Reset\n"
            f" .FrequencyRange ({fmin_ghz}, {fmax_ghz})\n"
            "End With"
        )
        return self.add_history("Frequency range", vba)

    def set_mesh_cells_per_wavelength(self, cells: int = 10, min_lines: int = 10) -> "CSTRunner":
        """⚠️ 2026-08-28 实测：本方法无效（保留只为兼容旧调用）。

        `With Mesh / .LinesPerWavelength` 经 add_to_history 在 CST 2025 COM 自动化通道
        **静默失效**（进历史不报错，Mesh.Update 后单元数不变；十三轮探针实锤，
        详见 cst-em-sim SKILL.md 坑 2）。裸语句/带引号/带括号/MinimumStepNumber/
        AddAutomeshFixpoint 全部同样无效。

        网格密度唯一可控通道 = 求解频率范围 Fmax（λ@Fmax 驱动自动网格）：
        - 加密 -> set_frequency_range(fmin, 更高的 fmax)，S 参数取关心子段即可
        - 缩规模 -> 压低 Fmax（单元数 ~ (fmax_new/fmax_old)^3）
        验证密度档位用 update_mesh() 返回的单元数，不要信设置命令。"""
        vba = (
            "With Mesh\n"
            f" .LinesPerWavelength \"{cells}\"\n"
            f" .MinimumLineNumber \"{min_lines}\"\n"
            "End With"
        )
        try:
            self.add_history("Mesh lines-per-wavelength", vba)
        except RuntimeError as e:
            print(f"    [提示] 网格精度设置被 CST 拒绝({str(e)[:50]}), 使用默认网格")
        print(f"    [警告] set_mesh_cells_per_wavelength 在 CST 2025 自动化通道无效, "
              f"请用 set_frequency_range 的 Fmax 控制密度 (SKILL.md 坑 2)")
        return self

    # ------------------------------------------------------------------ 端口与监视器
    def add_waveguide_port(
        self,
        port_number: int,
        p_min: Tuple[float, float, float],
        p_max: Tuple[float, float, float],
        orientation: str = "zmin",
        modes: int = 2,
        port_on_bound: bool = True,
        component: str = COMPONENT,
    ) -> "CSTRunner":
        """建波导端口。port_number 端口号(从1起)；p_min/p_max 端口矩形角点(mm)；
        orientation 端口朝向 {xmin,xmax,ymin,ymax,zmin,zmax}；modes 模式数(WR-34 取2)。
        port_on_bound: 端口是否吸附到边界(True, 推荐——求解器要求端口贴边)。"""
        # orientation 决定哪个坐标是端口平面法向（取 p_min 的那个轴的值，两端相等）
        pob = "True" if port_on_bound else "False"
        vba = (
            "With Port\n"
            " .Reset\n"
            f" .PortNumber ({port_number})\n"
            f" .NumberOfModes ({modes})\n"
            " .AdjustPolarization (False)\n"
            " .PolarizationAngle (0.0)\n"
            " .Coordinates (\"Free\")\n"
            f" .Orientation (\"{orientation}\")\n"
            f" .PortOnBound ({pob})\n"
            " .ClipPickedPortToBound (False)\n"
            f" .Xrange ({p_min[0]}, {p_max[0]})\n"
            f" .Yrange ({p_min[1]}, {p_max[1]})\n"
            f" .Zrange ({p_min[2]}, {p_max[2]})\n"
            " .Create\n"
            "End With"
        )
        return self.add_history(f"Waveguide port {port_number}", vba)

    def add_farfield_monitor(self, name: str, freq_ghz: float) -> "CSTRunner":
        """加远场监视器（在该频率生成远场方向图结果）。"""
        vba = (
            "With Monitor\n"
            " .Reset\n"
            f" .Name (\"{name}\")\n"
            " .FieldType (\"Farfield\")\n"
            " .Domain (\"Frequency\")\n"
            f" .Frequency ({freq_ghz})\n"
            " .Create\n"
            "End With"
        )
        return self.add_history(f"Farfield monitor {name}@{freq_ghz}GHz", vba)

    # -------- 场监视器套件（2026-09-02 硬约定：仿真必须保留 2D/3D 场分析图） --------
    # FieldType 合法值（官方文档 VBA_3D/special_vbamonitors_monitor_object.htm）：
    #   Efield / Hfield / Powerflow / Current / Powerloss / Eenergy / Farfield
    # ⚠️ Hfield 结果同时含磁场与表面电流（CST 由切向 H 导出表面电流）——
    #   要看金属表面电流分布，加 Hfield 监视器即可，没有单独的 "SurfaceCurrent" 类型。

    def add_field_monitor(
        self,
        name: str,
        freq_ghz: float,
        field_type: str = "Efield",
        dimension: str = "Volume",
    ) -> "CSTRunner":
        """加体场监视器（Efield/Hfield/Powerflow/Current/Powerloss/Eenergy）。

        ⚠️ 必须在求解前定义，求解后不可追加（CST 限制——忘加监视器 = 该批无场图，只能重跑）。
        dimension: Volume=体分布（默认，出 2D 切面/3D 分布图的原料）；
                   Surface/Line 按需（谐振腔壁、沿轴线）。
        命名建议带频率（如 "e-field (f=2.45)"），结果树路径可预测。
        实测来源：With 块 / 裸语句两种写法等价。"""
        vba = (
            "With Monitor\n"
            " .Reset\n"
            f" .Name (\"{name}\")\n"
            f" .Dimension (\"{dimension}\")\n"
            " .Domain (\"Frequency\")\n"
            f" .FieldType (\"{field_type}\")\n"
            f" .Frequency ({freq_ghz})\n"
            " .Create\n"
            "End With"
        )
        return self.add_history(f"Field monitor {name}({field_type})@{freq_ghz}GHz", vba)

    def add_standard_monitors(
        self,
        freqs_ghz: Sequence[float],
        kinds: Sequence[str] = ("farfield", "efield", "hfield"),
    ) -> "CSTRunner":
        """一键标准监视器套件（场可视化硬约定的缺省实现）。

        freqs_ghz: 关心频点列表（典型 = 中心频点 + 带边/谐振点，≤3 个为宜——
                   每个频点每个 kind 都会存一整份场数据，多了工程膨胀）。
        kinds:
            farfield = 远场方向图（原有能力）
            efield   = E 场体分布（2D 切面 + 3D 分布 + 击穿/热点分析的原料）
            hfield   = H 场体分布 + 表面电流（看金属表面电流走向）
            powerflow= 坡印廷矢量（可选：看功率流向，HPM/馈电链路推荐）
        监视器名按 CST 惯例 "e-field (f=2.45)" 命名，结果树路径可预测。"""
        for f in freqs_ghz:
            fs = f"{f:g}"
            for kind in kinds:
                if kind == "farfield":
                    self.add_farfield_monitor(f"farfield (f={fs})", f)
                elif kind == "efield":
                    self.add_field_monitor(f"e-field (f={fs})", f, "Efield")
                elif kind == "hfield":
                    self.add_field_monitor(f"h-field (f={fs})", f, "Hfield")
                elif kind == "powerflow":
                    self.add_field_monitor(f"powerflow (f={fs})", f, "Powerflow")
                else:
                    raise ValueError(f"未知监视器类型 {kind}（合法: farfield/efield/hfield/powerflow）")
        return self

    def list_3d_results(self) -> dict:
        """枚举求解后 '2D/3D Results' 与 'Farfields' 结果树中所有可导出的叶子全路径。

        返回 {根: [叶子全路径, ...]}，每个路径可直接用于 SelectTreeItem / 导出。
        ⚠️ 本机实测（CST 2025）：ResultTree 的 GetFirstChildName/GetNextItemName
        返回的**可能已是全路径**（如 '2D/3D Results\\E-Field'），也可能在别的版本
        是相对名——此处两者兼容：含 '\\' 视为全路径，否则拼接父路径。
        ⚠️ 叶子名带运行号后缀（如 'e-field (f=10) [1]'），**必须枚举拿真名**。
        ⚠️ cst.results.ProjectFile.get_tree_items 只支持 '0D/1D' 过滤器，
        3D 树枚举只能走本方法的 ResultTree 遍历。"""
        rt = self.m.ResultTree
        try:
            rt.RefreshView()
        except Exception:
            pass

        def children(parent):
            out, child = [], rt.GetFirstChildName(parent)
            while child:
                out.append(child)
                child = rt.GetNextItemName(child)
            return out

        def full(parent, name):
            return name if "\\" in name else parent + "\\" + name

        res = {}
        for root in ("2D/3D Results", "Farfields"):
            leaves = []
            stack = [full(root, c) for c in children(root)]
            while stack:
                item = stack.pop()
                kids = [full(item, c) for c in children(item)]
                if kids:
                    stack.extend(kids)
                else:
                    leaves.append(item)
            res[root] = leaves
        return res

    def export_field_ascii(
        self,
        tree_item: str,
        out_file: str | os.PathLike,
        step_mm: float,
        timeout_s: int = 600,
    ) -> bool:
        """3D 场监视器结果 → ASCII 点云（实测路线，quiet 模式可导）。

        tree_item: '2D/3D Results\\\\E-Field\\\\e-field (f=11.424) [1]'——先 list_3d_results() 拿真名。
        step_mm: 采样步宽(mm)。⚠️ 必填——**缺 .Step 是导出零数据的根因**
            （v1→v4 排障实锤：文件只有表头 2 行；天线全域 1mm、转接段 0.25mm 实测可用）。
        输出 9 列定宽: x y z ExRe ExIm EyRe EyIm EzRe EzIm（mm/V/m；H 场为 Hx/Hy/Hz）。
        走 _execute_vba_code 的 Sub Main 原子块（坑13 同款），不走 history；
        3D 场数据走结果树不走绘图引擎，**quiet 模式可导**（与坑14 远场 plot 类不同）。
        大点云（数十万~百万行）写入需数十秒：内部轮询文件尺寸写稳后返回；
        返回 False = 超时/只有表头零数据。
        点云→2D/3D 场图：matplotlib 切片剖面/热图/直方图三件套。"""
        import time as _t
        out_path = Path(out_file)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if out_path.exists():
            out_path.unlink()
        vba = (
            "Sub Main()\n"
            f'SelectTreeItem "{tree_item}"\n'
            "With ASCIIExport\n"
            " .Reset\n"
            f" .FileName (\"{out_path.as_posix()}\")\n"
            " .Mode (\"FixedWidth\")\n"
            f" .Step ({step_mm})\n"
            " .SetFileType (\"ascii\")\n"
            " .ExportCoordinatesInMeter (\"False\")\n"
            " .Execute\n"
            "End With\n"
            "End Sub"
        )
        try:
            self.m._execute_vba_code(vba)
        except RuntimeError as e:
            print(f"    [场导出] VBA 失败: {str(e)[:200]}")
            return False
        t0 = _t.time()
        while _t.time() - t0 < timeout_s:
            _t.sleep(5)
            if out_path.exists():
                sz = out_path.stat().st_size
                _t.sleep(5)
                if out_path.stat().st_size == sz:  # 尺寸写稳
                    nlines = sum(
                        buf.count(b"\n") for buf in open(out_path, "rb")
                    )
                    if nlines <= 2:  # 表头+分隔线 = 零数据
                        print(f"    [场导出] 只有表头{nlines}行 = 零数据（查监视器名/树路径）")
                        return False
                    print(f"    [场导出] {nlines - 2} 数据行 -> {out_path.name}")
                    return True
        print(f"    [场导出] 超时 {timeout_s}s 无产出")
        return False

    def export_farfield_csv(
        self,
        farfield_name: str,
        out_file: str | os.PathLike,
        theta_step: float = 5.0,
        phi: float = 0.0,
        plot_mode: str = "efield",
        timeout_s: int = 300,
    ) -> bool:
        """导出远场 θ 切面到 CSV（列: theta,phi,th_re,th_im,ph_re,ph_im）。

        ⚠️ 本机实测：远场**不能**走 SelectTreeItem+ASCIIExport（报
        "No plot data available"）；正确路线是 FarfieldPlot 列表 API
        （取自官方 GRASP 导出宏）：AddListItem → CalculateList → GetListItem。
        farfield_name 用裸名（不含 'Farfields\\' 前缀），先用 list_3d_results()
        的 'Farfields' 叶子去掉前缀。plot_mode: efield / Gain / Directivity 等。
        """
        out_path = Path(out_file)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if out_path.exists():
            out_path.unlink()
        vba = (
            "Sub Main()\n"
            "Dim fn As Long, i As Long\n"
            "Dim th As Double\n"
            f'SelectTreeItem "Farfields\\{farfield_name}"\n'
            "With FarfieldPlot\n"
            " .Reset\n"
            f' .SetPlotMode "{plot_mode}"\n'
            ' .SetScaleLinear "True"\n'
            ' .Origin "bbox"\n'
            ' .AlignToMainLobe "False"\n'
            ' .UseFarfieldApproximation "True"\n'
            "End With\n"
            f"For th = 0 To 180 Step {theta_step}\n"
            f"  FarfieldPlot.AddListItem(th, {phi}, 0)\n"
            "Next th\n"
            f'FarfieldPlot.CalculateList("{farfield_name}")\n'
            "fn = FreeFile\n"
            f'Open "{out_path}" For Output As #fn\n'
            'Print #fn, "theta,phi,th_re,th_im,ph_re,ph_im"\n'
            "i = 0\n"
            f"For th = 0 To 180 Step {theta_step}\n"
            f'  Print #fn, CStr(th) & "," & CStr({phi}) & "," & '
            'CStr(FarfieldPlot.GetListItem(i, "th_re")) & "," & '
            'CStr(FarfieldPlot.GetListItem(i, "th_im")) & "," & '
            'CStr(FarfieldPlot.GetListItem(i, "ph_re")) & "," & '
            'CStr(FarfieldPlot.GetListItem(i, "ph_im"))\n'
            "  i = i + 1\n"
            "Next th\n"
            "Close #fn\n"
            "End Sub"
        )
        try:
            self.m._execute_vba_code(vba)
        except RuntimeError as e:
            print(f"    [远场导出] VBA 失败: {str(e)[:200]}")
            return False
        import time as _t
        t0 = _t.time()
        while _t.time() - t0 < timeout_s:
            _t.sleep(2)
            if out_path.exists():
                s1 = out_path.stat().st_size
                _t.sleep(1)
                if out_path.stat().st_size == s1 and s1 > 0:
                    return True
        print(f"    [远场导出] 超时 {timeout_s}s 无产出")
        return False

    # ------------------------------------------------------------------ 求解
    def update_mesh(self) -> int:
        """生成/更新六面体网格（求解前必须）。返回网格单元数。

        ⚠️ 2026-11-30 实测：**同一工程内**先 `update_mesh()`、再改 `set_frequency_range()`
        后再次调用，返回的单元数不变（`Mesh.Update` 复用已生成的网格；CST 2025 也没有
        `Mesh.Reset` 可用，调用会抛 `Method or property not found`）。
        要真正换网格密度做收敛对照，只能开**两个工程**各按自己的 fmax 从头建一遍：
        同一模型 fmax 3.0 → 75,600 单元，fmax 3.2 → 79,920 单元。"""
        self.m.add_to_history("Update mesh", "Mesh.Update")
        self.m.full_history_rebuild()
        return self.m.Mesh.GetNumberOfMeshCells()

    def run_time_domain_solver(self, accuracy_db: float = -30, timeout: int = 480) -> int:
        """启动时域求解器并阻塞等待完成。返回 1=完成, 0=失败/超时。

        ⚠️ 关键经验(2026-07-25 本机实测, 极重要, 已纠正旧文档):
           1. 求解前必须 Mesh.Update 生成网格, 否则报错。
           2. **必须用同步的 run_solver() 而非异步的 start_solver()**。
              start_solver() 在求解器 pre-dispatch 失败时会吞掉真实错误, 只抛
              "Unknown error"; run_solver() 会抛出真实错误 (最常见:
              "No valid excitation sources defined" —— 模型缺端口/平面波)。
              详见 references/solver-troubleshooting.md。
           3. 模型必须有至少一个激励源 (Waveguide Port / Discrete Port / Plane Wave),
              否则报 "No valid excitation sources defined"。
           4. 波导端口必须有 PEC 壁(外PEC块布尔减内Vacuum块), 不能只靠背景真空——
              否则端口无法计算模式, 求解失败。
        accuracy_db 已废弃: CST 2025 的时域精度属性名对版本敏感, runner 不写该属性;
            传非默认值会发 UserWarning, 需要更严结果请改 CST 工程内的 Solver 设置。"""
        if accuracy_db != -30:
            import warnings
            warnings.warn(
                "accuracy_db 未生效（runner 不写 CST 求解器精度属性），本次仍使用工程当前设置",
                UserWarning, stacklevel=2,
            )
        n = self.update_mesh()
        print(f"    网格单元数: {n}")
        if n == 0:
            print("    [错误] 网格为空, 无法求解")
            return 0

        # 用同步 run_solver() (会抛真实错误), 不用 start_solver() (吞错误为 "Unknown error")
        import time as _t
        t0 = _t.time()
        try:
            self.m.run_solver()
            print(f"    求解完成, 用时 {_t.time()-t0:.0f}s")
            return 1
        except RuntimeError as e:
            msg = str(e)
            # run_solver 抛的是求解器真实错误, 直接报告 (不再当 COM 时序问题重试)
            print(f"    求解失败: {msg[:300]}")
            # 常见真实错误:
            #   "No valid excitation sources defined" -> 模型缺端口/平面波
            #   "Unable to generate mesh lines"       -> 几何/材料/边界问题
            #   "ports defined outside the calculation domain" -> 端口超出背景范围
            return 0

    def sweep_parameter(
        self,
        name: str,
        values,
        export_tree: str,
        out_pattern: str,
        solve_timeout: int = 1200,
        must_contain: str | None = None,
        manifest: str | os.PathLike | None = None,
        resume: bool | None = None,
    ) -> list:
        """参数扫描：逐点 写参数→rebuild→求解→导出，**账本落盘、可断点续跑**。

        out_pattern 用 {value} 占位（如 r"...\\s11_L{value}.txt"）。
        manifest: 进度账本，默认 <export_dir>/_sweep_<参数名>.json。
          - 每点开始写 status="running"，跑完改成 "ok"/"failed"（原子替换）；
            中途崩掉也不会丢「哪个参数值对应哪个文件」——这条映射以前只活在 stdout 里；
          - resume=True 时跳过账本里已 ok 且文件仍在的点，崩在 17/20 后重跑只补剩下 3 个；
            resume=None（默认）跟随环境变量 CST_SWEEP_RESUME（默认开；置 0 = 旧版全量重跑）。
        返回 [(value, out_file 或 None, ok), ...]；单点失败不中断后续点，
        但异常会先把当前点记成 failed 再抛出（账本不留 running 悬案）。
        """
        if resume is None:
            resume = _SWEEP_RESUME_DEFAULT
        values = list(values)
        total = len(values)
        man_path = Path(manifest) if manifest is not None else (self.export_dir / f"_sweep_{name}.json")
        state = {
            "parameter": name,
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "points": [],
        }
        if resume and man_path.exists():
            try:
                prev = json.loads(man_path.read_text(encoding="utf-8"))
            except Exception:
                prev = None
            if isinstance(prev, dict) and prev.get("parameter") == name and isinstance(prev.get("points"), list):
                state["points"] = prev["points"]
                print(f"[sweep] 载入账本 {man_path}（已有 {len(state['points'])} 条）")
        done = {}
        for p in state["points"]:
            if p.get("status") == "ok" and p.get("out_file") and Path(p["out_file"]).exists():
                done[str(p.get("value"))] = p
        results = []
        for i, v in enumerate(values, 1):
            key = str(v)
            out_file = str(out_pattern).format(value=v)
            if resume and key in done:
                print(f"[sweep] {i}/{total} {name}={v} 已完成，跳过（账本）")
                results.append((v, done[key]["out_file"], True))
                continue
            rec = {"value": key, "out_file": out_file, "status": "running",
                   "at": time.strftime("%Y-%m-%d %H:%M:%S")}
            state["points"] = [p for p in state["points"] if str(p.get("value")) != key] + [rec]
            state["updated_at"] = rec["at"]
            _write_json_atomic(man_path, state)
            try:
                self.set_parameter(name, v)
                self.rebuild()
                solved = bool(self.run_time_domain_solver(timeout=solve_timeout))
                exported = bool(self.export_result(export_tree, out_file, must_contain=must_contain)) if solved else False
            except BaseException as e:
                rec.update(status="failed", error=f"{type(e).__name__}: {e}",
                           updated_at=time.strftime("%Y-%m-%d %H:%M:%S"))
                state["updated_at"] = rec["updated_at"]
                _write_json_atomic(man_path, state)
                raise
            ok = solved and exported
            rec.update(status="ok" if ok else "failed", solved=solved, exported=exported,
                       updated_at=time.strftime("%Y-%m-%d %H:%M:%S"))
            state["updated_at"] = rec["updated_at"]
            _write_json_atomic(man_path, state)
            print(f"[sweep] {i}/{total} {name}={v} {'ok' if ok else 'fail'} -> {out_file}")
            results.append((v, out_file if ok else None, ok))
        return results

    # ------------------------------------------------------------------ 结果导出
    def export_result(self, tree_item: str, out_file: str | os.PathLike,
                      must_contain: str | None = None) -> bool:
        """把指定结果树项导出为 ASCII（实测路线：删旧文件→选中→导出→验证产出）。

        tree_item 形如 '1D Results\\S-Parameters\\S1,1'。
        ⚠️ 多条导出必须逐条调用本方法——每条内部立即 select+rebuild 出文件；
           不要把多条 ASCIIExport 攒进 history 后一次 rebuild，回放时全部跟随
           最后一次选中项，文件会全变成同一条曲线（本机实测）。
        ⚠️ 导出完成后立即把该 ASCIIExport 条目从 history 裁掉：history 里残留
           导出语句会让下次打开项目时重放失败——弹 "The ASCII export option is
           not available for the current view (0)" + "Inconsistent model
           information" 两个弹窗（2026-08-29 批量修复 13 个模型实测踩坑，
           花了一轮 _ResizeHistory 批量清理）。
        must_contain：导出后校验文件头包含该文本。⚠️ 本机实测 SelectTreeItem 对
           错误路径静默失败，ASCIIExport 会导出上次选中项（假阳性）——务必传入
           期望表头（如 "S1,1"）。
        返回是否真的产出了文件（False = 结果未生成/树路径不对/导出失败/校验不匹配）。
        """
        out_path = Path(out_file)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if out_path.exists():
            out_path.unlink()  # 删旧文件，避免把陈旧文件误判为本次导出成功
        if not self.m.SelectTreeItem(tree_item):
            return False
        out = out_path.as_posix()
        vba = (
            "With ASCIIExport\n"
            " .Reset\n"
            f" .FileName (\"{out}\")\n"
            " .Mode (\"FixedNumber\")\n"
            " .Execute\n"
            "End With"
        )
        self.m.add_to_history(f"Export {out_path.name}", vba)
        self.m.full_history_rebuild()
        ok = out_path.exists()
        if ok and must_contain:
            try:
                head = out_path.read_text(encoding="utf-8", errors="replace")[:4096]
                ok = must_contain in head
            except OSError:
                ok = False
        try:  # 裁掉刚加的导出条目（此刻必是 history 最后一条），防重开弹窗
            items = self.m._GetHistory()["list"]
            if items and "ASCIIExport" in items[-1].get("contents", ""):
                self.m._ResizeHistory(len(items) - 1)
                self.m.full_history_rebuild()
        except Exception:
            pass  # 裁剪失败不影响导出结果本身
        return ok

    def get_result_1d(self, tree_item: str):
        """直接取 1D 结果对象（含 x/y 数组），不落盘。返回 cst.results Result1D 或 None。"""
        try:
            return self.project.result1d(tree_item)
        except Exception:
            try:
                return self.m.Result1D(tree_item)
            except Exception:
                return None

    # ------------------------------------------------- 离线读结果 / 导出读回校验
    def _results_file(self, project=None) -> Path | None:
        """定位已存盘的 .cst（离线读结果要求 unpacked 且未加密）。

        ``project`` 可给 ``.cst`` 文件或工程目录；缺省用当前打开的工程。
        显式给路径时**不需要**打开工程，这让离线读可以脱离 DE 单独使用。
        """
        if project is not None:
            p = Path(project)
            if p.suffix.lower() == ".cst":
                return p if p.exists() else None
            if p.is_dir():
                cand = p / f"{p.name}.cst"
                if cand.exists():
                    return cand
                found = sorted(p.glob("*.cst"))
                return found[0] if found else None
            return p if p.exists() else None
        if not self.project_dir:
            return None
        d = Path(self.project_dir)
        cand = d / f"{d.name}.cst"
        if cand.exists():
            return cand
        found = sorted(d.glob("*.cst"))
        return found[0] if found else None

    def read_result_offline(self, tree_item: str, run_id: int = 0, project=None):
        """用 `cst.results.ProjectFile` 离线读 1D 结果——**不启动 Design Environment**。

        实测（2026-11-30，CST 2025）：读一个 1001 点的 S 参数耗时 0.04 s，数值与 VBA
        ASCIIExport 的结果逐点一致。前提是工程已经 `save()` 成 .cst。
        ``project`` 给 .cst 路径或工程目录时直接读该工程（无需先 open/new）；
        缺省读当前打开的工程。
        返回 (freqs: list[float], values: list[complex])。
        """
        from cst import results as _results  # 延迟导入：无 CST 的环境不该因为 import 失败

        cst_path = self._results_file(project)
        if cst_path is None:
            raise FileNotFoundError("工程还没存成 .cst —— 离线读结果需要先 save()")
        try:
            # allow_interactive: 工程可能正被本进程的 DE 打开着（quiet 模式也算），
            # 不带这个参数会抛 「Project is opened in CST Studio Suite」。
            pf = _results.ProjectFile(str(cst_path), allow_interactive=True)
        except TypeError:  # 老版本签名没有 allow_interactive
            pf = _results.ProjectFile(str(cst_path))
        module = pf.get_3d()
        try:
            item = module.get_result_item(tree_item, run_id=run_id)
        except TypeError:  # 老版本没有 run_id 关键字
            item = module.get_result_item(tree_item)
        x = item.get_xdata()
        y = item.get_ydata()
        freqs = list(x.value) if hasattr(x, "value") else list(x)
        values = _to_complex_list(y.value if hasattr(y, "value") else y)
        return [float(f) for f in freqs], values

    def verify_export(self, out_file: str | os.PathLike, tree_item: str,
                      atol_db: float = 0.05, atol_ghz: float = 1e-4) -> dict:
        """导出后**读回校验**：把 ASCII 文件与 `cst.results` 离线读到的原始数据逐点比对。

        这是补上「导出只写不读」的那一环：`must_contain` 只能证明表头对，防不了截断、
        列错位、单位错、以及「导出成了上一条曲线」。本方法不需要 DE、不重算，0.1 s 级。

        - `tree_item`：源结果树路径，如 `1D Results\\S-Parameters\\S1,1`
        - `atol_db`：允许的最大逐点 dB 偏差（默认 0.05，比画图精度还严）
        - `atol_ghz`：允许的最大频率轴偏差

        返回 dict：`ok`、`points_file`、`points_result`、`max_db_diff`、`max_ghz_diff`、
        `min_db_file`、`min_db_result`、`reason`（失败时）。
        """
        out_path = Path(out_file)
        res = {"ok": False, "file": str(out_path), "tree_item": tree_item}
        if not out_path.exists():
            res["reason"] = "导出文件不存在"
            return res
        freqs_f, vals_f = _parse_ascii_1d(out_path)
        if not vals_f:
            res["reason"] = "导出文件里没有可解析的数据行"
            return res
        try:
            freqs_r, vals_r = self.read_result_offline(tree_item)
        except Exception as e:  # 工程未存盘 / 版本不支持 / 结果项不存在
            res["reason"] = f"离线读结果失败: {type(e).__name__}: {e}"
            return res
        res["points_file"] = len(vals_f)
        res["points_result"] = len(vals_r)
        if len(vals_f) != len(vals_r):
            res["reason"] = (f"点数不一致: 文件 {len(vals_f)} vs 结果 {len(vals_r)}"
                             "（截断或导错曲线）")
            return res
        n = len(vals_f)
        db_r = [20 * math.log10(max(abs(v), 1e-12)) for v in vals_r[:n]]
        # 文件里是 dB 还是线性幅度，由表头决定
        header = out_path.read_text(encoding="utf-8", errors="replace")[:2048].splitlines()[:2]
        is_db = any("dB" in h for h in header)
        db_f = list(vals_f[:n]) if is_db else [20 * math.log10(max(abs(v), 1e-12)) for v in vals_f[:n]]
        res["max_db_diff"] = round(max(abs(a - b) for a, b in zip(db_f, db_r)), 4)
        res["max_ghz_diff"] = round(max(abs(a - b) for a, b in zip(freqs_f[:n], freqs_r[:n])), 6)
        res["min_db_file"] = round(min(db_f), 2)
        res["min_db_result"] = round(min(db_r), 2)
        if res["max_db_diff"] > atol_db:
            res["reason"] = f"曲线不一致: 逐点最大差 {res['max_db_diff']} dB > {atol_db}"
            return res
        if res["max_ghz_diff"] > atol_ghz:
            res["reason"] = f"频率轴不一致: 最大差 {res['max_ghz_diff']} GHz > {atol_ghz}"
            return res
        res["ok"] = True
        return res

    # ---------------------------------------------------------- 溯源 / 研究流程
    def evaluate_design(self, design, goal, export_tree: str, out_file: str | os.PathLike,
                        *, solve_timeout: int = 1200, must_contain: str | None = None) -> dict:
        """Single design point: set params → rebuild → solve → export → score.

        Returns ``{"ok": True, "score": float, "out_file": str, "params": {...}}``
        or ``{"ok": False, "error": str, ...}``.  Never raises for a solver or
        export failure — the caller decides whether a failed point is "worst
        possible" or fatal.
        """
        params = {k: float(v) for k, v in design.items()}
        rec = {"params": params, "out_file": str(out_file)}
        try:
            for k, v in params.items():
                self.set_parameter(k, v)
            self.rebuild()
            if not self.run_time_domain_solver(timeout=solve_timeout):
                return dict(rec, ok=False, error="solver returned 0")
            if not self.export_result(export_tree, out_file, must_contain=must_contain):
                return dict(rec, ok=False, error="export failed or header mismatch")
            return dict(rec, ok=True, score=round(score_export(out_file, goal), 6))
        except Exception as e:                      # noqa: BLE001 - reported, not swallowed
            return dict(rec, ok=False, error=f"{type(e).__name__}: {e}")

    def optimize(
        self,
        start,
        deltas,
        goal,
        export_tree: str,
        out_pattern: str,
        *,
        bounds=None,
        max_evals: int = 24,
        step_floor: float = 0.2,
        method: str = "pattern",
        popsize: int = 4,
        seed: int = 0,
        solve_timeout: int = 1200,
        must_contain: str | None = None,
        fail_soft: bool = True,
        manifest: str | os.PathLike | None = None,
    ) -> dict:
        """Derivative-free optimization loop: pattern search driven by real solves.

        Why our own loop instead of CST's built-in optimizer: CST's optimizer is
        configured through result **templates** inside the project, and its VBA
        interface has no Python surface (`cst.interface` only starts the current
        solver).  A pattern search over parameters needs nothing beyond
        `set_parameter` + solver + export, so it works on every version and every
        project we can already run (see `references/optimization.md` for the
        built-in-optimizer recipe when you want it).

        - ``method``: ``"pattern"`` (compass search, needs ``deltas``) or
          ``"de"`` (differential evolution, needs ``bounds`` for every parameter;
          better on narrow rotated valleys, pays for a population)
        - ``popsize``/``seed``: DE only; the seed makes a search reproducible
        - ``start``/``deltas``/``bounds``: dicts of parameter name → value/step/(lo, hi)
        - ``out_pattern``: path template with parameter names and ``{i}``
        - ``fail_soft``: a failed solve scores as ``1e9`` (worst) and the search
          continues; set ``False`` to abort on the first failure
        - writes ``<export_dir>/_optimization.json``: every evaluation with its
          parameters, score and file, plus provenance — re-runnable and auditable
        """
        from cst_opt import differential_evolution, pattern_search

        man_path = Path(manifest) if manifest is not None else (self.export_dir / "_optimization.json")
        goal_name = getattr(goal, "name", getattr(goal, "__name__", "score"))
        records: list = []
        state = {
            "schema": 1,
            "method": method,
            "goal": goal_name,
            "goal_description": getattr(goal, "description", ""),
            "start": {k: float(v) for k, v in start.items()},
            "deltas": {k: float(v) for k, v in deltas.items()},
            "bounds": {k: list(map(float, v)) for k, v in (bounds or {}).items()},
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "evaluations": records,
        }
        cache: dict = {}

        def evaluate(p: dict) -> float:
            out_file = str(out_pattern).format(i=len(records) + 1, **p)
            res = self.evaluate_design(p, goal, export_tree, out_file,
                                       solve_timeout=solve_timeout, must_contain=must_contain)
            rec = dict(res, at=time.strftime("%Y-%m-%d %H:%M:%S"))
            records.append(rec)
            state["evaluations"] = records
            state["updated_at"] = rec["at"]
            _write_json_atomic(man_path, state)
            if res["ok"]:
                print(f"[optimize] {len(records)} {p} score={res['score']}")
                return float(res["score"])
            print(f"[optimize] {len(records)} {p} FAILED: {res['error']}")
            if not fail_soft:
                raise RuntimeError(f"设计点失败: {p} -> {res['error']}")
            return 1e9

        if method == "de":
            if not bounds:
                raise ValueError("method='de' 需要 bounds（每个参数一个 (lo, hi)）")
            result = differential_evolution(
                evaluate, bounds, popsize=popsize, max_evals=max_evals,
                seed=seed, cache=cache,
            )
        elif method == "pattern":
            result = pattern_search(
                evaluate, start, deltas, bounds=bounds,
                max_evals=max_evals, step_floor=step_floor, cache=cache,
            )
        else:
            raise ValueError(f"未知 method: {method!r}（可选 'pattern' / 'de'）")
        state.update(
            updated_at=time.strftime("%Y-%m-%d %H:%M:%S"),
            best={"params": result["x"], "score": result["score"]},
            evals=result["evals"],
            converged=result["converged"],
        )
        _write_json_atomic(man_path, state)
        return dict(result, manifest=str(man_path), evaluations=records)

    def manifest(self, path: str | os.PathLike | None = None) -> dict:
        """写出本次运行的 provenance（`_run_manifest.json`），返回该 dict。

        科研里「结果对不对」之前先要「这份结果是哪个版本、在哪台机器、哪个 CST、
        哪些开关下跑出来的」。缺这一份，半年后没人能复现，包括你自己。
        写盘位置默认 `<export_dir>/_run_manifest.json`。
        """
        import platform
        import struct

        try:
            roots = _cst_roots()
        except Exception:
            roots = []
        root = os.environ.get("CST_ROOT") or (str(roots[0]) if roots else "")
        data = {
            "schema": 1,
            "skill": {"name": SKILL_NAME, "version": __version__},
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "python": {
                "version": platform.python_version(),
                "bits": 8 * struct.calcsize("P"),
                "executable": sys.executable,
            },
            "platform": platform.platform(),
            "cst": {"root": root, "version": cst_version_string()},
            "env": {k: v for k, v in sorted(os.environ.items()) if k.startswith("CST_")},
            "project_dir": str(self.project_dir),
            "project_file": str(self._results_file() or ""),
        }
        out = Path(path) if path is not None else (self.export_dir / "_run_manifest.json")
        _write_json_atomic(out, data)
        return data

    def run_study(
        self,
        designs,
        goal,
        export_tree: str,
        out_pattern: str,
        *,
        solve_timeout: int = 1200,
        must_contain: str | None = None,
        manifest: str | os.PathLike | None = None,
        resume: bool = True,
    ) -> dict:
        """跑一组设计点（DOE 结果），每点求解→导出→打分，账本落盘、可续跑。

        designs: ``[{"Lp": 12.0, "d": 16.0}, ...]``，参数名必须是 CST 里已存在的。
        goal: ``cst_opt.Goal``（或 ``fn(freqs, values)->float``，值越小越好）。
        out_pattern: 导出路径模板，可用参数名与 ``{i}``，如
            ``r"...\\s11_L{Lp:.2f}_d{d:.1f}.txt"``。
        账本默认 ``<export_dir>/_study.json``；同一个设计点（参数全等）已 ok 且文件
        仍在就跳过。返回 ``{"manifest": str, "records": [...], "best": {...},
        "n_ok": int, "goal": str}``。

        这是把「扫一个参数」升级成「比若干设计」的那一层：DOE（`cst_opt.latin_hypercube`
        / `full_factorial`）产生 designs，这里负责跑、打分、留证据。
        """
        designs = [dict(d) for d in designs]
        if not designs:
            raise ValueError("designs 不能为空")
        keys = sorted({k for d in designs for k in d})
        man_path = Path(manifest) if manifest is not None else (self.export_dir / "_study.json")
        goal_name = getattr(goal, "name", getattr(goal, "__name__", "score"))
        state = {
            "schema": 1,
            "goal": goal_name,
            "goal_description": getattr(goal, "description", ""),
            "parameters": keys,
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "records": [],
        }
        if resume and man_path.exists():
            try:
                prev = json.loads(man_path.read_text(encoding="utf-8"))
            except Exception:
                prev = None
            if isinstance(prev, dict) and isinstance(prev.get("records"), list) and prev.get("parameters") == keys:
                state["records"] = prev["records"]
                print(f"[study] 载入账本 {man_path}（已有 {len(state['records'])} 条）")

        def _key(p: dict) -> str:
            return json.dumps({k: round(float(p[k]), 12) for k in keys}, sort_keys=True)

        done = {
            _key(r["params"]): r
            for r in state["records"]
            if r.get("status") == "ok" and r.get("out_file") and Path(r["out_file"]).exists()
        }
        records = []
        for i, design in enumerate(designs, 1):
            missing = [k for k in keys if k not in design]
            if missing:
                raise ValueError(f"第 {i} 个设计点缺参数: {missing}")
            params = {k: float(design[k]) for k in keys}
            key = _key(params)
            if resume and key in done:
                print(f"[study] {i}/{len(designs)} 已完成，跳过（账本）")
                records.append(done[key])
                continue
            out_file = str(out_pattern).format(i=i, **params)
            rec = {
                "i": i,
                "params": params,
                "out_file": out_file,
                "status": "running",
                "at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            state["records"] = [r for r in state["records"] if _key(r.get("params", {})) != key] + [rec]
            state["updated_at"] = rec["at"]
            _write_json_atomic(man_path, state)
            try:
                for k, v in params.items():
                    self.set_parameter(k, v)
                self.rebuild()
                if not self.run_time_domain_solver(timeout=solve_timeout):
                    rec["status"] = "failed"
                    rec["error"] = "solver returned 0"
                elif not self.export_result(export_tree, out_file, must_contain=must_contain):
                    rec["status"] = "failed"
                    rec["error"] = "export failed or header mismatch"
                else:
                    rec["score"] = round(score_export(out_file, goal), 6)
                    rec["status"] = "ok"
            except BaseException as e:
                rec.update(status="failed", error=f"{type(e).__name__}: {e}")
                rec["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                state["updated_at"] = rec["updated_at"]
                _write_json_atomic(man_path, state)
                raise
            rec["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            state["updated_at"] = rec["updated_at"]
            _write_json_atomic(man_path, state)
            print(f"[study] {i}/{len(designs)} {params} {'ok' if rec['status'] == 'ok' else 'fail'} "
                  f"score={rec.get('score')}")
            records.append(rec)

        ok = [r for r in records if r.get("status") == "ok"]
        best = min(ok, key=lambda r: float(r["score"])) if ok else None
        return {
            "manifest": str(man_path),
            "goal": goal_name,
            "records": records,
            "best": best,
            "n_ok": len(ok),
            "n_total": len(records),
        }

    # ------------------------------------------------------------------ 存盘
    def save(self, filename: str | None = None) -> "CSTRunner":
        """保存工程。filename 给定则另存为 <project_dir>/<filename>.cst，否则存为目录同名 .cst。
        CST 的 SaveAs 需要 (path, overwrite) 两个参数。"""
        if filename is None:
            name = self.project_dir.name
            target = str(self.project_dir / f"{name}.cst")
        else:
            target = filename if filename.lower().endswith(".cst") else str(self.project_dir / f"{filename}.cst")
        # SaveAs(path, overwrite: bool) — overwrite=True 覆盖已存在文件
        self.m.SaveAs(target, True)
        return self

    def close(self):
        if self.project is not None:
            try:
                self.project.close()
            except Exception:
                pass

    def __enter__(self) -> "CSTRunner":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        """with 退出时收尾：关工程 -> 关本进程拥有的 DE -> 放锁；异常继续上抛。

        与文档里的 `try: ... finally: cleanup_cst(); release_lock()` 等价，
        只是少写两行。注意它不会替你 `save()`——需要存盘就显式调用。
        """
        try:
            self.close()
        finally:
            cleanup_cst()
            release_lock()
        return False

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


if __name__ == "__main__":
    # 自检：连一个临时工程，建一个 brick，确认 API 链路通。
    import tempfile, sys
    r = CSTRunner().new_project(tempfile.mkdtemp(prefix="cst_selftest_"))
    r.add_brick("test", (0, 0, 0), (2, 2, 2), material="PEC", rebuild=True)
    ok = r.shape_exists("test")
    print("selftest: brick exists ->", ok, "| total shapes:", r.num_shapes())
    r.close()
    sys.exit(0 if ok else 1)
