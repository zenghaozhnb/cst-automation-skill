import json
import os
import sys
import tempfile

LOCK = os.path.join(tempfile.mkdtemp(prefix="cst_lock_"), "locktest.lock")
os.environ["CST_RUNNER_LOCK"] = LOCK
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import _stub  # noqa: E402

_stub.install()

import cst_runner as R  # noqa: E402

R._de_pids = lambda: set()  # CI 上没有 powershell，别让进程快照白等

lock = R._LOCK_PATH
print("lock path ->", lock)
assert str(lock) == LOCK, "env override not honoured"


def drop():
    try:
        lock.unlink()
    except FileNotFoundError:
        pass


def write_raw(payload):
    lock.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


drop()
# A: 自己抢 -> 写盘，pid 是本进程
info = R.acquire_lock("demo")
assert lock.exists()
assert json.loads(lock.read_text(encoding="utf-8"))["pid"] == os.getpid()
print("A ok  自己抢锁成功，内容:", info["project"], info["started_at"])

# B: 重复抢自己的锁不算冲突
R.acquire_lock("demo2")
assert json.loads(lock.read_text(encoding="utf-8"))["project"] == "demo2"
print("B ok  自己的锁可重复抢")

# C: 被另一个活着的 pid 持有 -> 抛错，且不覆盖
ppid = os.getppid()
write_raw({"pid": ppid, "started_at": "2026-11-30 10:00:00", "project": "other-chain"})
try:
    R.acquire_lock("demo")
    print("C FAIL 没抛错")
    sys.exit(1)
except RuntimeError as e:
    first = str(e).splitlines()[0]
    assert str(ppid) in first, first
    print("C ok  活锁拦截:", first)
assert json.loads(lock.read_text(encoding="utf-8"))["project"] == "other-chain"
print("C ok  持有者的锁未被覆盖")

# D: 死 pid -> 自动接管
write_raw({"pid": 999999, "started_at": "x", "project": "dead-chain"})
R.acquire_lock("takeover")
assert json.loads(lock.read_text(encoding="utf-8"))["project"] == "takeover"
print("D ok  死锁自动接管")

# E: release 只删自己的
write_raw({"pid": ppid, "started_at": "x", "project": "other-chain"})
R.release_lock()
assert lock.exists()
print("E ok  别人的锁不被 release 删掉")
drop()
R.acquire_lock("mine")
R.release_lock()
assert not lock.exists()
print("E ok  自己的锁被 release 删掉")

# F/G: new_project 的门槛顺序（不打桩 CST 也会真启动，故把 new() 换成哨兵）
SENTINEL = RuntimeError("STUB_REACHED")
R.interface.DesignEnvironment.new = lambda *a, **k: (_ for _ in ()).throw(SENTINEL)

work = os.path.join(tempfile.mkdtemp(prefix="cst_lockgate_"), "p")
write_raw({"pid": ppid, "started_at": "x", "project": "other-chain"})
try:
    R.CSTRunner().new_project(work)
    print("F FAIL 没抛错")
    sys.exit(1)
except RuntimeError as e:
    assert e is not SENTINEL, "锁没拦住，已经去拉 CST 了"
    print("F ok  new_project 在拉起 CST 之前被锁拦住")

try:
    R.CSTRunner(force_lock=True).new_project(work)
    print("G FAIL 没走到桩")
    sys.exit(1)
except RuntimeError as e:
    assert e is SENTINEL
    print("G ok  force_lock=True 跳过锁，走到 CST 启动")

drop()
print("\nALL PASS")
