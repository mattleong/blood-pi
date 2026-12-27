"""External measurements. Only inspect the benchmark's own process tree."""
import ctypes
import os
import subprocess
import sys
from pathlib import Path


if sys.platform == "darwin":
    # SDK sys/resource.h, rusage_info_v1. CPU counters are Mach absolute ticks.
    class Usage(ctypes.Structure):
        _fields_ = [("uuid", ctypes.c_ubyte * 16)] + [
            (field, ctypes.c_uint64)
            for field in ("user", "system", "idle_wakeups", "interrupts", "pageins",
                          "wired", "resident", "footprint", "start", "exit", "children_user",
                          "children_system", "child_idle", "child_interrupts", "child_pageins", "child_elapsed")
        ]

    lib = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    lib.proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    timebase = (ctypes.c_uint32 * 2)()
    if ctypes.CDLL(None).mach_timebase_info(timebase):
        raise OSError("mach_timebase_info failed")
    ns_per_tick = timebase[0] / timebase[1]

    def usage(pid):
        row = Usage()
        if lib.proc_pid_rusage(pid, 1, ctypes.byref(row)):
            raise ProcessLookupError(ctypes.get_errno(), "proc_pid_rusage", pid)
        return row.resident, row.footprint, (row.user + row.system + row.children_user + row.children_system) * ns_per_tick

else:
    ticks = os.sysconf("SC_CLK_TCK")
    page = os.sysconf("SC_PAGE_SIZE")

    def usage(pid):
        stat = Path("/proc", str(pid), "stat").read_text().rsplit(")", 1)[1].split()
        return int(stat[21]) * page, None, sum(map(int, stat[11:15])) * 1e9 / ticks


if sys.platform == "darwin":
    TREE_SOURCE = "proc_listchildpids"
    lib.proc_listchildpids.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_int]

    def child_pids(pid):
        # The capacity is in bytes, the return value is in pids.
        size = 32
        while size <= 1 << 20:
            ids = (ctypes.c_int * size)()
            count = lib.proc_listchildpids(pid, ids, ctypes.sizeof(ids))
            if count < 0:
                raise OSError(ctypes.get_errno(), "proc_listchildpids", pid)
            if count < size:
                return ids[:count]
            size *= 2
        raise RuntimeError("child list did not stabilize")

elif Path(f"/proc/self/task/{os.getpid()}/children").exists():
    TREE_SOURCE = "procfs-children"

    def child_pids(pid):
        # A child can belong to any thread in the process.
        result = []
        for task in Path("/proc", str(pid), "task").iterdir():
            try:
                result.extend(map(int, (task / "children").read_text().split()))
            except (FileNotFoundError, ProcessLookupError):
                continue
        return result

else:
    TREE_SOURCE = "ps"

    def child_pids(pid):
        listing = subprocess.check_output(["ps", "-axo", "pid=,ppid="], text=True)
        pairs = (line.split() for line in listing.splitlines())
        return [int(child) for child, parent in pairs if int(parent) == pid]


def sample(pid):
    queue = [pid]
    seen = set()
    rss, footprint, cpu, count = 0, 0, 0, 0
    while queue:
        child = queue.pop()
        if child in seen:
            continue
        seen.add(child)
        try:
            queue.extend(child_pids(child))
            resident, physical, consumed = usage(child)
        except (FileNotFoundError, ProcessLookupError):
            if child == pid:
                raise
            continue
        count += 1
        rss += resident
        footprint += physical or 0
        cpu += consumed
    return dict(processes=count, rss_mb=rss / 1e6, footprint_mb=footprint / 1e6, cpu_ns=cpu)


def threads(pid):
    """Current OS thread count in one benchmark process, including idle workers."""
    if sys.platform != "darwin":
        return len(list(Path("/proc", str(pid), "task").iterdir()))

    # sys/proc_info.h PROC_PIDTASKINFO and struct proc_taskinfo.
    class TaskInfo(ctypes.Structure):
        _fields_ = [("sizes_and_times", ctypes.c_uint64 * 6), ("counters", ctypes.c_int32 * 9),
                    ("thread_count", ctypes.c_int32), ("running", ctypes.c_int32), ("priority", ctypes.c_int32)]

    lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
    info = TaskInfo()
    if lib.proc_pidinfo(pid, 4, 0, ctypes.byref(info), ctypes.sizeof(info)) != ctypes.sizeof(info):
        raise ProcessLookupError(ctypes.get_errno(), "proc_pidinfo", pid)
    return info.thread_count


def heap_usage(pid):
    """Optional Darwin heap census, taken between stages outside the timers."""
    if sys.platform != "darwin":
        raise RuntimeError("The optional heap census requires macOS heap(1)")
    import re
    text = subprocess.check_output(["heap", "--noContent", str(pid)], text=True, timeout=30,
                                   env={**os.environ, "LC_ALL": "C"})
    summary = re.search(r"^All zones: ([0-9,]+) nodes \(([0-9,]+) bytes\)", text, re.M)
    if not summary:
        raise RuntimeError("heap(1) did not produce the expected live allocation count")
    nodes, size = (int(s.replace(",", "")) for s in summary.groups())
    return {"nodes": nodes, "allocated_mb": size / 1e6}


def descriptors(pid):
    """Count open descriptors by type, ignoring descriptor number reuse."""
    from collections import Counter
    if sys.platform == "darwin":
        # sys/proc_info.h PROC_PIDLISTFDS and struct proc_fdinfo.
        class Descriptor(ctypes.Structure):
            _fields_ = [("fd", ctypes.c_int32), ("kind", ctypes.c_uint32)]

        lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
        capacity = 128
        while capacity <= 1 << 20:
            info = (Descriptor * capacity)()
            size = lib.proc_pidinfo(pid, 1, 0, ctypes.byref(info), ctypes.sizeof(info))
            if size <= 0:
                raise ProcessLookupError(ctypes.get_errno(), "proc_pidinfo", pid)
            if size < ctypes.sizeof(info):
                return Counter(item.kind for item in info[:size // ctypes.sizeof(Descriptor)])
            capacity *= 2
        raise RuntimeError("descriptor list did not stabilize")
    import stat
    counts = Counter()
    for entry in Path("/proc", str(pid), "fd").iterdir():
        try:
            counts[stat.S_IFMT(entry.stat().st_mode)] += 1
        except FileNotFoundError:
            pass
    if not counts:
        raise RuntimeError("no open descriptors")
    return counts
