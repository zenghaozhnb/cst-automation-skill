"""测试用的最小 cst 假包：让 cst_runner 在没装 CST 的机器上也能 import。

只实现 cst_runner 真正触到的那几个入口，而且一律抛错 —— 一旦测试不小心
真的去建工程，会立刻炸出「需要打桩」而不是悄悄连上一台不存在的 CST。

另外在非 Windows 上补一个假的 ``ctypes.windll.kernel32``，让 ``_pid_alive()``
可以按「进程是否存在」正常工作（POSIX 用 ``os.kill(pid, 0)`` 探活）。
"""
import ctypes
import os
import sys
import types


def force_utf8_stdio() -> None:
    """把 stdout/stderr 切到 UTF-8。

    GitHub 的 windows-latest runner 控制台是 cp1252，本机 zh-CN 是 cp936，
    测试里的中文和 √/× 会直接抛 ``UnicodeEncodeError``（CI 上表现为
    ``charmap codec can't encode`` 而非断言失败）。统一转 utf-8 后，
    输出仍是纯文本，Linux/macOS 上本来就没问题。
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # 被重定向成非 TextIOWrapper 时忽略
            pass


class DesignEnvironment:
    """与 ``cst.interface.DesignEnvironment`` 同名的占位类。"""

    @staticmethod
    def new():
        raise RuntimeError("cst stub: DesignEnvironment.new() 需要测试自己打桩")

    @staticmethod
    def connect_to_any():
        raise RuntimeError("cst stub: DesignEnvironment.connect_to_any() 需要测试自己打桩")


def running_design_environments():
    return []


def _install_windll():
    if os.name == "nt" or hasattr(ctypes, "windll"):
        return

    class _Kernel32:
        @staticmethod
        def OpenProcess(access, inherit, pid):  # noqa: N802 - 跟随 Win32 命名
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return 0
            except PermissionError:
                return 1
            except OSError:
                return 0
            return 1

        @staticmethod
        def CloseHandle(handle):  # noqa: N802
            return 1

    ctypes.windll = types.SimpleNamespace(kernel32=_Kernel32())


def install():
    """把假的 cst / cst.interface 装进 sys.modules（幂等）。"""
    if "cst" in sys.modules:
        return
    cst = types.ModuleType("cst")
    iface = types.ModuleType("cst.interface")
    iface.DesignEnvironment = DesignEnvironment
    iface.running_design_environments = running_design_environments
    cst.interface = iface
    cst.__path__ = []
    sys.modules["cst"] = cst
    sys.modules["cst.interface"] = iface
    _install_windll()
    force_utf8_stdio()


force_utf8_stdio()
