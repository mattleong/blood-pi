"""Real background process batches with deterministic FIFO release."""
import contextlib
import os
import time

from native import driver, verify
from processes import sample
from pty_session import CLOCK


def batch(path, count, pause):
    with driver(path, tasks=count) as host, contextlib.ExitStack() as stack:
        gates, commands = [], []
        for i in range(count):
            fifo = host.project / f"gate-{i}"
            os.mkfifo(fifo, 0o600)
            gate = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
            stack.callback(os.close, gate)
            gates.append(gate)
            # Only shell builtins. One blocked shell per task, no polling,
            # and each command has a distinct start and completion marker.
            cmd = (f"printf 'ready-{i}\\n'; IFS= read -r value <gate-{i} && "
                   f"test \"$value\" = release && printf 'finished-{i}\\n'")
            commands.append(dict(action="start", command=cmd, name=f"load-{i}",
                                 notify="exit", timeoutSeconds=45))

        def tasks(*requests):
            return host.invoke("background_task", *requests)
        starting = tasks(*commands)
        ids = [r["task"]["id"] for r in starting["results"]]
        verify(len(set(ids)) == count, "missing background task")
        ready = tasks(*(dict(action="wait", id=key, until="output", contains=[f"ready-{i}"], waitSeconds=3)
                        for i, key in enumerate(ids)))
        verify(all(r["outcome"] == "matched" for r in ready["results"]), "process start lost")
        before = sample(host.child.pid)
        verify(before["processes"] == count + 1, f"unexpected tree {before['processes']}")
        begin = CLOCK()
        time.sleep(pause)
        idle = sample(host.child.pid)
        elapsed = CLOCK() - begin
        verify(idle["processes"] == count + 1, "task exited early")
        listing = tasks(dict(action="list", state="active"))
        verify({r["id"] for r in listing["results"][0]["tasks"]} == set(ids), "incorrect live process list")
        released = CLOCK()
        for fd in gates:
            os.write(fd, b"release\n")
        delivered = 0
        while delivered < count and CLOCK() - released < 10_000_000_000:
            delivered += host.call("collect")["notices"]
            if delivered < count:
                time.sleep(.001)
        wake = (CLOCK() - released) / 1e6
        verify(delivered == count and host.call("collect")["notices"] == 0, "notification loss or duplication")
        finished = tasks(*(dict(action="wait", id=key, until="exit", waitSeconds=1) for key in ids))
        histories = tasks(*(dict(action="logs", id=key) for key in ids))
        for i, (exit_record, history) in enumerate(zip(finished["results"], histories["results"])):
            verify(exit_record["task"]["exitCode"] == 0 and exit_record["outcome"] == "completed",
                   "background job failed")
            verify(history["output"].splitlines() == [f"ready-{i}", f"finished-{i}"], "log mismatch")
        verify(tasks(dict(action="clear"))["results"][0]["removed"] == count, "unexpected retention")
        final = sample(host.child.pid)
        verify(final["processes"] == 1, "background process leak")
        return {"start.ms": starting["ns"] / 1e6, "observe.ms": ready["ns"] / 1e6,
                "list.ms": listing["ns"] / 1e6, "notify.ms": wake, "notifications": delivered,
                "wait.ms": finished["ns"] / 1e6, "logs.ms": histories["ns"] / 1e6,
                "rss_mb": idle["rss_mb"], "idle.cpu_pct": (idle["cpu_ns"] - before["cpu_ns"]) * 100 / elapsed,
                "cleanup.rss_mb": final["rss_mb"], "cleanup.processes": final["processes"]}


def suite(path, sizes, idle):
    return {f"background.{n}.{key}": value for n in sizes for key, value in batch(path, n, idle).items()}
