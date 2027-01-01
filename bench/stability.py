"""Deterministic endurance workloads. All processes belong to disposable profiles."""

import json
import os
from pathlib import Path
import threading
import time

from native import driver, groups, verify
from processes import descriptors, heap_usage, sample, threads, usage
from pty_session import CLOCK


def census(pid, heap):
    state = sample(pid)
    if heap:
        state.update(heap_usage(pid))
    return state


def pressure_snapshot(pid, heap, stage):
    # Intercom's portable fallback can still be running ps when the driver
    # first reports ready. Never extend a parked or cleanup checkpoint.
    deadline = time.monotonic() + 2 if stage == "cold" else None
    state = census(pid, heap)
    while state["processes"] > 1 and deadline is not None and time.monotonic() < deadline:
        time.sleep(.005)
        state = census(pid, heap)
    verify(state.pop("processes") == 1, f"surviving helper at {stage}")
    return state


def delta(prefix, first, last):
    result = {}
    for k in ("rss_mb", "footprint_mb", "allocated_mb", "nodes"):
        if k in first:
            result[f"{prefix}.start.{k}"] = first[k]
            result[f"{prefix}.end.{k}"] = last[k]
            result[f"{prefix}.delta.{k}"] = last[k] - first[k]
    return result


def branches(path, count, rows, heap):
    """Fork successive leaves and verify the exact history on both turns."""
    verify(count > 1 and rows, "need at least two leaves and a nonempty prefix")
    prefix = f"branches.{count}.{rows}"
    with driver(path) as host:
        pid = host.child.pid
        host.seed(rows)
        start = census(pid, heap)
        pending = {}
        elapsed = []
        for i in range(count):
            if i:
                host.seed(1)
            admitted, ids = host.start(1, "fork", "idle")
            elapsed.append(admitted)
            pending.update(ids)
            host.until(ids, lambda r: r["state"] == "waiting_for_parent")
        verify(len(pending) == count, "duplicate run identifier")
        before = census(pid, heap)
        # Neither the other children nor the parent's next prompt may change a fork.
        host.seed(1)
        for run in reversed(pending):
            host.reply(run)
        host.wait(pending)
        verify(host.server.completed == set(pending.values()), "missing branch completion")
        host.reset()
        host.call("new-session")
        time.sleep(.25)
        end = census(pid, heap)
        return {**delta(prefix + ".parked", start, before),
                **delta(prefix + ".cleanup", start, end),
                prefix + ".admit.first.ms": elapsed[0],
                prefix + ".admit.followups.mean.ms": sum(elapsed[1:]) / (count - 1),
                prefix + ".verified": len(pending)}


def pressure(path, count, batches, rows, heap):
    """Return the same process to a clean session between repeated wide bursts."""
    verify(count and batches >= 2 and rows, "need two or more inherited batches")
    values = {}
    prefix = f"pressure.{count}x{batches}.{rows}"
    with driver(path) as host:
        pid = host.child.pid

        def capture(name):
            stats = pressure_snapshot(pid, heap, name)
            stats.pop("cpu_ns")
            stats["threads"] = threads(pid)
            for k, v in stats.items():
                values[f"{prefix}.{name}.{k}"] = v
            return stats

        base = capture("cold")
        expected = set()
        for index in range(1, batches + 1):
            host.seed(rows)
            pending = host.idle(count, "fork")
            time.sleep(.15)
            capture(f"parked.{index}")
            for run in pending:
                host.reply(run)
            host.wait(pending)
            expected.update(pending.values())
            verify(host.server.completed == expected, "incomplete inherited batch")
            host.reset()
            previous = host.call("new-session", inspect=True)
            host.history = 0
            if "usageEntries" in previous:
                verify(previous["usageEntries"] == 2 * count, "missing request usage")
                verify(previous["subagentTokens"] == 2 * count * 109, "invalid billed usage")
            verify(not host.call("snapshot"), "retained child across sessions")
            time.sleep(.25)
            end = capture(f"cleanup.{index}")
            if index == 1:
                warm = end
        for name, start in [("from_cold", base), ("after_warmup", warm)]:
            for k, value in end.items():
                values[f"{prefix}.{name}.delta.{k}"] = value - start[k]
        values[f"{prefix}.verified"] = len(expected)
        return values


def messages(path, count, heap):
    with driver(path) as host:
        def exchange(n):
            pending = host.idle(1)
            receipt = host.call("messages", count=n)
            verify(receipt["received"] == n, "incomplete delivery")
            active = census(host.child.pid, heap)
            host.reply(next(iter(pending)))
            host.wait(pending)
            host.reset()
            host.call("new-session")
            time.sleep(.25)
            cleanup = census(host.child.pid, heap)
            verify(cleanup["processes"] == 1, "process left after clearing agent messages")
            return active, cleanup, receipt["ns"]

        warm, start, _ = exchange(120)
        current, end, duration = exchange(count)
        prefix = f"messages.{count}"
        return {f"{prefix}.seconds": duration / 1e9, **delta(prefix + ".parked", warm, current),
                **delta(prefix + ".cleanup", start, end)}


def stable_descriptors(pid):
    prev = descriptors(pid)
    for _ in range(25):
        time.sleep(.03)
        current = descriptors(pid)
        if current == prev:
            return current
        prev = current
    raise RuntimeError("no stable descriptor count after session replacement")


def active_session(host, session_id):
    """Require exactly the requested live publisher before sampling stable FDs."""
    folder = Path(host.env["VAMPYRE_AGENT_DIR"]) / "intercom/sessions"
    until = time.monotonic() + 5
    while time.monotonic() < until:
        files = list(folder.glob("*.json"))
        if len(files) == 1:
            try:
                record = json.loads(files[0].read_bytes())
                if (record["sessionId"] == session_id and record["pid"] == host.child.pid
                        and Path(record["socket"]).is_socket()):
                    return record
            except FileNotFoundError:
                pass  # The previous publisher retired between list and read.
        time.sleep(.001)
    raise RuntimeError("session switch did not settle to one live Intercom registration")


def switches(path, count):
    with driver(path) as host:
        ids = set()

        def switch():
            session = host.call("new-session")["id"]
            verify(session and session not in ids, "missing or reused session")
            ids.add(session)
            return session

        for _ in range(10):
            current = switch()
        original = active_session(host, current)
        pid = host.child.pid
        first = stable_descriptors(pid)
        high = sum(first.values())
        peak_threads = threads(pid)
        before = CLOCK()
        for i in range(count):
            current = switch()
            if (i + 1) % 50 == 0:
                high = max(high, sum(descriptors(pid).values()))
                peak_threads = max(peak_threads, threads(pid))
        end = CLOCK()
        seconds = (end - before) / 1e9
        latest = active_session(host, current)
        settled = (CLOCK() - end) / 1e6
        verify(all(latest[k] != original[k] for k in ("sessionId", "token", "instance", "socket")),
               "Intercom reused a session identity or credential")
        verify(not Path(original["socket"]).exists(), "retired session socket still exists")
        verify(not host.call("snapshot"), "stale agents after session changes")
        last = stable_descriptors(pid)
        prefix = f"sessions.{count}"
        return {f"{prefix}.seconds": seconds, f"{prefix}.start_fds": sum(first.values()),
                f"{prefix}.registration.ms": settled, f"{prefix}.peak_sample_threads": peak_threads,
                f"{prefix}.end_fds": sum(last.values()), f"{prefix}.peak_sample_fds": high,
                f"{prefix}.leaked_fds": sum((last - first).values())}


def exists(pid):
    verify(pid > 1, "invalid fixture PID")
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def survivors(pids, timeout=2):
    remaining = set(pids)
    end = time.monotonic() + timeout
    while remaining:
        remaining = {pid for pid in remaining if exists(pid)}
        if not remaining or time.monotonic() > end:
            break
        time.sleep(.01)
    return remaining


def cancellations(path, count):
    """Cancel a process group after its leader and sleep child are both live."""
    with driver(path, tasks=8) as host:
        def tasks(*calls):
            return host.invoke("background_task", *calls)["results"]

        before = CLOCK()
        orphans = 0
        observed = 0
        for chunk in groups(range(count), 8):
            calls = []
            for i in chunk:
                cmd = (f"sleep 45 & child=$!; printf '%s %s\\n' \"$$\" \"$child\" > pid-{i}; "
                       f"printf 'ready-{i}\\n'; wait \"$child\"")
                calls.append(dict(action="start", name=f"cancel-{i}", command=cmd, notify="failure", timeoutSeconds=50))
            ids = [r["task"]["id"] for r in tasks(*calls)]
            verify(len(set(ids)) == len(chunk), "cancellation launch mismatch")
            ready = tasks(*(dict(action="wait", id=key, until="output", contains=[f"ready-{i}"], waitSeconds=3)
                            for key, i in zip(ids, chunk)))
            verify(all(r["outcome"] == "matched" for r in ready), "command did not reach barrier")
            pids = [int(p) for i in chunk for p in (host.project / f"pid-{i}").read_text().split()]
            verify(len(set(pids)) == len(chunk) * 2 and all(map(exists, pids)), "incomplete process tree")
            stopped, = tasks(dict(action="stop_all"))
            verify({r["id"] for r in stopped["tasks"] if r["state"] == "stopped"} == set(ids),
                   "missing cancellation receipts")
            observed += len(pids)
            orphans += len(survivors(pids))
            host.call("collect")
            cleared, = tasks(dict(action="clear"))
            verify(cleared["removed"] == len(chunk), "cancellation did not settle")
        prefix = f"cancel.{count}"
        return {f"{prefix}.seconds": (CLOCK() - before) / 1e9, f"{prefix}.observed_pids": observed,
                f"{prefix}.orphans": orphans, f"{prefix}.remaining_processes": sample(host.child.pid)["processes"] - 1}


def output(path, size):
    """Feed an exact byte count through ordinary pipes without an on-disk gigabyte."""
    with driver(path, tasks=1) as host:
        def task(**call):
            return host.invoke("background_task", call)["results"][0]

        pid = host.child.pid
        baseline = sample(pid)
        peak = baseline["rss_mb"]
        samples = 0
        errors = []
        done = threading.Event()

        def watch():
            nonlocal samples, peak
            try:
                while not done.is_set():
                    peak = max(peak, usage(pid)[0] / 1e6)
                    samples += 1
                    done.wait(.003)
            except Exception as exc:
                errors.append(exc)

        monitor = threading.Thread(target=watch)
        monitor.start()
        marker = "\nEND-vamp\n"
        line = "0123456789" * 8
        command = f"yes {line} | head -c {size - len(marker)}; printf '\\nEND-vamp\\n'"
        start = CLOCK()
        try:
            key = task(action="start", command=command, timeoutSeconds=300, notify="exit")["task"]["id"]
            for _ in range(32):
                receipt = task(action="wait", id=key, until="exit", waitSeconds=10)
                if receipt["outcome"] == "completed":
                    break
            seconds = (CLOCK() - start) / 1e9
        finally:
            done.set()
            monitor.join()
        if errors:
            raise errors[0]
        verify(samples and receipt["outcome"] == "completed" and receipt["task"]["exitCode"] == 0,
               "output task did not finish")
        logs = task(action="logs", id=key, tailLines=3)
        dropped = logs["droppedBytes"]
        verify(size - 262144 <= dropped < size and logs["output"].endswith(marker),
               f"stream volume or tail mismatch ({dropped} dropped)")
        host.call("collect")
        verify(task(action="clear")["removed"] == 1, "output not released")
        end = sample(pid)
        verify(end["processes"] == 1, "producer left running")
        prefix = f"output.{size}"
        return {f"{prefix}.seconds": seconds, f"{prefix}.start.rss_mb": baseline["rss_mb"],
                f"{prefix}.peak.rss_mb": peak, f"{prefix}.peak_delta.rss_mb": peak - baseline["rss_mb"],
                f"{prefix}.cleanup.rss_mb": end["rss_mb"], f"{prefix}.rss_samples": samples,
                f"{prefix}.dropped_bytes": dropped}


def soak(binary, seconds, interval, heap, checkpoint):
    """Keep a single idle, uninstrumented PTY open and save partial observations."""
    import tempfile
    from pathlib import Path
    from pty_session import environment, terminal
    with tempfile.TemporaryDirectory(prefix="vamp-idle-") as tmp:
        project, env = environment(Path(tmp).resolve())
        with terminal(binary, project, env) as app:
            app.drain(1)
            before = census(app.pid, heap)
            fds = descriptors(app.pid)
            start, wall = CLOCK(), time.time()
            first = sample(app.pid)
            verify(first["processes"] == 1, "unexpected process before idle")
            peak = first["rss_mb"]
            end = start + seconds * 1_000_000_000
            while True:
                remaining = (end - CLOCK()) / 1e9
                if remaining <= 0:
                    break
                app.drain(min(interval, remaining))
                now = sample(app.pid)
                verify(now["processes"] == 1, "idle started a process")
                peak = max(peak, now["rss_mb"])
                elapsed = CLOCK() - start
                checkpoint(dict(seconds=elapsed / 1e9, rss_mb=now["rss_mb"],
                                footprint_mb=now["footprint_mb"], fds=sum(descriptors(app.pid).values()),
                                cpu_pct=100 * (now["cpu_ns"] - first["cpu_ns"]) / elapsed))
            duration = (CLOCK() - start) / 1e9
            after = census(app.pid, heap)
            prefix = f"soak.{seconds}"
            return {**delta(prefix, before, after), f"{prefix}.seconds": duration,
                    f"{prefix}.wall_seconds": time.time() - wall, f"{prefix}.peak_sample.rss_mb": peak,
                    f"{prefix}.leaked_fds": sum((descriptors(app.pid) - fds).values())}
