"""Measure real native admissions, completions, resource use and delivery."""
import contextlib
import json
import math
import select
import subprocess
import tempfile
import time
import threading
from pathlib import Path

from mock import provider
from processes import heap_usage, sample, threads
from pty_session import CLOCK, environment

SIZES = (1, 4, 8, 16, 32, 64)


def groups(items, size):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def p95(values):
    if not values:
        raise AssertionError("No samples")
    return sorted(values)[math.ceil(.95 * len(values)) - 1]


def verify(condition, reason):
    if not condition:
        raise AssertionError(reason)


class Parent:
    def __init__(self, child, server):
        self.child = child
        self.server = server
        self.sequence = self.history = 0
        verify(self.recv()["ready"], "failed to start native driver")

    def recv(self, timeout=65):
        if not select.select([self.child.stdout], [], [], timeout)[0]:
            self.server.check()
            raise TimeoutError("benchmark driver did not respond")
        line = self.child.stdout.readline()
        if not line:
            self.server.check()
            raise RuntimeError("benchmark driver exited early")
        return json.loads(line)

    def call(self, op, **fields):
        self.child.stdin.write(json.dumps(dict(op=op, **fields)) + "\n")
        self.child.stdin.flush()
        return self.recv()

    def invoke(self, name, *inputs):
        return self.call(name, calls=inputs)

    def seed(self, size):
        lines = [f"History row {i}.\n" + "A stable paragraph of project notes. " * 6
                 for i in range(self.history, self.history + size)]
        self.call("seed", prompts=lines)
        self.history += size

    def reset(self):
        verify(self.call("reset")["sessions"] == 0, "agent session leaked on reset")

    def start(self, count, mode="fresh", kind="probe"):
        tokens = [str(i + self.sequence) for i in range(count)]
        self.sequence += count
        choices = [dict(profile="explorer", context=mode, task=f"bpi.{kind}.{t}") for t in tokens]
        self.server.expected_rows = self.history if mode == "fork" else 0
        self.server.history_by_token.update(dict.fromkeys(tokens, self.server.expected_rows))
        self.server.allow.clear()
        try:
            started = self.invoke("agent_start", *[dict(agents=chunk) for chunk in groups(choices, 32)])
        finally:
            self.server.allow.set()
        ids = []
        for receipt in started["results"]:
            verify(receipt["outcome"] == "started", str(receipt)[:500])
            for row in receipt["launches"]:
                verify(row["status"] == "started" and row["context"] == mode and
                       row["writeIntent"] == "read-only", row)
                ids.append(row["runId"])
        verify(len(ids) == len(set(ids)) == count, "missing or duplicate admission")
        return started["ns"] / 1e6, dict(zip(ids, tokens))

    def wait(self, pending, state="completed"):
        done = {}
        for group in groups(list(pending), 12):
            answer, = self.invoke("agent_await", dict(runIds=group, timeoutSeconds=40))["results"]
            self.server.check()
            verify(answer["outcome"] == "finished", str(answer)[:480])
            for row in answer["targets"]:
                verify(row["state"] == state and not row["warnings"], row)
                token = pending[row["runId"]]
                if state == "completed":
                    report = row["report"]
                    verify(report["status"] == "delivered" and report["complete"], row)
                    verify(Path(report["path"]).read_text().endswith("verified-" + token), "bad report")
                    verify(token in self.server.completed, "no completion on provider")
                done[row["runId"]] = token
        verify(done == pending, "wrong agents completed")
        verify(self.call("collect")["notices"] == 0, "report delivered twice")

    def until(self, ids, condition):
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            self.server.check()
            rows = [r for r in self.call("snapshot") if r["id"] in ids]
            if len(rows) == len(ids) and all(condition(r) for r in rows):
                return rows
            time.sleep(.002)
        raise TimeoutError(f"No expected state for {rows[:3]}")

    def idle(self, count, mode="fresh"):
        _, ids = self.start(count, mode, kind="idle")
        self.until(ids, lambda r: r["state"] == "waiting_for_parent")
        return ids

    def reply(self, run):
        sent = self.invoke("agent_send", {"to": run, "message": "continue"})
        receipt, = sent["results"]
        verify(receipt.get("disposition", receipt.get("delivery")) == "answered", sent)
        return sent["before"]


@contextlib.contextmanager
def driver(path, tasks=0):
    with provider() as server, tempfile.TemporaryDirectory(prefix="bpi-native-") as tmp:
        project, env = environment(Path(tmp).resolve(), url=server.url)
        if tasks:
            preferences = Path(env["PI_CODING_AGENT_DIR"]) / "extensions/pi-background-task.json"
            preferences.parent.mkdir(exist_ok=True)
            preferences.write_text(json.dumps({"maxRunning": tasks, "maxRetained": tasks, "stopGraceMs": 60}))
        with subprocess.Popen([path], env=env, cwd=project, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True, bufsize=1) as child:
            try:
                host = Parent(child, server)
                host.project, host.env = project, env
                yield host
                child.stdin.close()
                verify(child.wait(timeout=10) == 0, "native teardown failed")
            finally:
                server.allow.set()
                if server.stream_start is not None:
                    server.stream_start.set()
                if server.before_finish is not None:
                    server.before_finish.set()
                if child.poll() is None:
                    child.stdin.close()
                    try:
                        child.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()


def admission(path, sizes=SIZES, history=False):
    values = {}
    for count in sizes:
        for mode in ("fresh", "fork"):
            with driver(path) as host:
                host.seed(1024 if history else 1)
                delay, pending = host.start(count, mode)
                host.wait(pending)
                name = "large" if history else "admit"
                values[f"{name}.{mode}.{count}.ms"] = delay
    return values


def streaming(path, sizes=SIZES, mode="fresh", rows=0):
    values = {}
    for count in sizes:
        with driver(path) as host:
            if rows:
                host.seed(rows)
            server = host.server
            server.chunks = 50
            server.delay = .003
            server.stream_start = threading.Event()
            begin = CLOCK()
            _, pending = host.start(count, mode, kind="stream")
            try:
                deadline = time.monotonic() + 30
                while server.active < count:
                    server.check()
                    if time.monotonic() > deadline:
                        raise TimeoutError(f"Only {server.active} of {count} streams opened")
                    time.sleep(.001)
                values[f"stream.{count}.ready.ms"] = (CLOCK() - begin) / 1e6
                released = CLOCK()
            finally:
                server.stream_start.set()
            host.wait(pending)
            values[f"stream.{count}.drain.ms"] = (CLOCK() - released) / 1e6
            values[f"stream.{count}.ms"] = (CLOCK() - begin) / 1e6
            values[f"stream.{count}.overlap"] = server.peak
            verify(server.peak == count, f"Only {server.peak} of {count} simultaneous streams")
    return values


def events(path, sizes=SIZES, chunks=50):
    """Read every numbered delta at the supervisor before MessageEnd clears the stream."""
    values = {}
    for count in sizes:
        with driver(path) as host:
            server = host.server
            server.chunks, server.delay = chunks, .002
            server.stream_start = threading.Event()
            server.before_finish = threading.Event()
            _, pending = host.start(count, kind="events")
            expected = {key: "".join(f"{token}:{i} " for i in range(chunks)) for key, token in pending.items()}
            verify(max(map(len, expected.values())) < 4096, "event probe exceeds the visible stream window")
            try:
                deadline = time.monotonic() + 24
                while server.active != count:
                    server.check()
                    if time.monotonic() >= deadline:
                        raise TimeoutError("incomplete stream barrier")
                    time.sleep(.002)
                server.stream_start.set()
                while len(server.ready_to_finish) != count:
                    server.check()
                    if time.monotonic() >= deadline:
                        raise TimeoutError("streams did not reach the final delta")
                    time.sleep(.002)
                while True:
                    seen = host.call("streams")
                    if seen == expected:
                        break
                    if time.monotonic() >= deadline:
                        bad = [k for k in expected if seen.get(k) != expected[k]]
                        raise AssertionError(f"Missing, duplicated or reordered text deltas in {bad}")
                    time.sleep(.005)
                verify(server.peak == server.active == count, "event streams were not simultaneous")
            finally:
                server.stream_start.set()
                server.before_finish.set()
            host.wait(pending)
            verify(server.completed == set(pending.values()), "missing verified terminal events")
            values[f"stream.{count}.events"] = count * chunks
            values[f"stream.{count}.dropped_events"] = 0
    return values


def memory(path, seconds, sizes=SIZES, mode="fresh", rows=0):
    values = {}
    for count in sizes:
        with driver(path) as host:
            if rows:
                host.seed(rows)
            pending = host.idle(count, mode)
            # These are real child sessions blocked on a parent question.
            # No HTTP worker or shell is left running. Count all descendants.
            time.sleep(.25)
            first = sample(host.child.pid)
            begin = CLOCK()
            time.sleep(seconds)
            last = sample(host.child.pid)
            wall = CLOCK() - begin
            for k, v in last.items():
                if k != "cpu_ns":
                    values[f"idle.{count}.{k}"] = v
            values[f"idle.{count}.cpu_pct"] = (last["cpu_ns"] - first["cpu_ns"]) * 100 / wall
            for run in pending:
                host.reply(run)
            host.wait(pending)
    return values


def inherited(path, sizes, seconds):
    """Expose the combined cost of a long branch and concurrent live agents."""
    data = streaming(path, sizes, mode="fork", rows=1024)
    data.update(memory(path, seconds, sizes, mode="fork", rows=1024))
    return {f"inherited.{key}": value for key, value in data.items()}


def sharing(path, sizes=SIZES, heap=False, settle=0):
    """Compare equal parents, varying only what each child inherits."""
    values = {}
    for count in sizes:
        for mode in ("fresh", "fork"):
            with driver(path) as host:
                def capture(stage):
                    stats = sample(host.child.pid)
                    verify(stats.pop("processes") == 1, f"provider still running at {stage}")
                    stats.pop("cpu_ns")
                    stats["threads"] = threads(host.child.pid)
                    if heap:
                        stats.update(heap_usage(host.child.pid))
                    for key, value in stats.items():
                        values[f"sharing.{mode}.{count}.{stage}.{key}"] = value
                    return stats

                host.seed(1024)
                base = capture("parent")
                pending = host.idle(count, mode)
                time.sleep(.25)
                parked = capture("parked")
                for run in pending:
                    host.reply(run)
                host.wait(pending)
                verify(host.server.completed == set(pending.values()), "incomplete sharing fixture")
                host.reset()
                time.sleep(.25)
                cleaned = capture("cleanup")
                if settle:
                    time.sleep(settle)
                    rested = capture("rested")
                for key in base:
                    prefix = f"sharing.{mode}.{count}"
                    values[f"{prefix}.delta.{key}"] = parked[key] - base[key]
                    values[f"{prefix}.cleanup.delta.{key}"] = cleaned[key] - base[key]
                    if settle:
                        values[f"{prefix}.rested.delta.{key}"] = rested[key] - base[key]
                    if mode == "fork":
                        control = values[f"sharing.fresh.{count}.delta.{key}"]
                        values[f"sharing.extra.{count}.{key}"] = parked[key] - base[key] - control
    return values


def delivery(path, count=128):
    times = []
    cancel = []
    cleanup = []
    with driver(path) as host:
        for _ in range(math.ceil(count / 16)):
            ids = host.idle(16)
            for run in ids:
                sent = host.reply(run)
                received, = host.until({run}, lambda row: row["acceptedNs"] > 0)
                times.append((received["acceptedNs"] - sent) / 1000)
            host.wait(ids)
            host.reset()
            ids = host.idle(16)
            for run in ids:
                stop = host.invoke("agent_lifecycle", dict(action="stop", runIds=[run]))
                verify(stop["results"][0]["outcome"] == "succeeded", stop)
                ack, = host.until({run}, lambda row: row["cancelNs"] > 0)
                cancel.append((ack["cancelNs"] - stop["before"]) / 1e6)
            before = CLOCK()
            host.wait(ids, "stopped")
            cleanup.append((CLOCK() - before) / 1e6)
            host.reset()
    verify(min(cancel) >= 0 and min(times) >= 0, "invalid monotonic timestamp")
    return {"message.p95.us": p95(times), "message.samples": len(times), "cancel.ms": p95(cancel),
            "cancel.samples": len(cancel), "cancel.drain.p95.ms": p95(cleanup)}


def recovery(path, count=1000, heap=False):
    checkpoints = {}
    with driver(path) as host:
        def capture(stage):
            values = sample(host.child.pid)
            if heap:
                for key, value in heap_usage(host.child.pid).items():
                    checkpoints[f"lifecycle.{stage}.{key}"] = value
            return values

        _, warmup = host.start(8)
        host.wait(warmup)
        host.reset()
        time.sleep(.15)
        start = capture("start")
        peak = start["rss_mb"]
        sampling = 0
        before = CLOCK()
        for chunk in groups(range(count), 8):
            _, pending = host.start(len(chunk))
            host.wait(pending)
            verify(len(host.call("snapshot")) <= 50, "completed leaf bound exceeded")
            sampling_start = CLOCK()
            current = sample(host.child.pid)
            sampling += CLOCK() - sampling_start
            peak = max(peak, current["rss_mb"])
            end = chunk[-1] + 1
            if end % 128 == 0 or end == count:
                checkpoints[f"lifecycle.after.{end}.rss_mb"] = current["rss_mb"]
                checkpoints[f"lifecycle.after.{end}.footprint_mb"] = current["footprint_mb"]
        elapsed = (CLOCK() - before) / 1e9
        retained = capture("retained")
        host.reset()
        time.sleep(.5)
        recovered = capture("recovered")
        # Keep the live process but move off its session too. This drops
        # billed usage records still required by the originating session.
        retained_session = host.call("new-session", inspect=True)
        if "usageEntries" in retained_session:
            verify(retained_session["usageEntries"] == count + 8, "lost or duplicated per-turn usage")
            verify(retained_session["subagentTokens"] == (count + 8) * 109, "incomplete accounting")
            checkpoints.update({
                "lifecycle.session.usage_entries": retained_session["usageEntries"],
                "lifecycle.session.entries": retained_session["entries"],
                "lifecycle.session.entry_bytes": retained_session["entryBytes"],
                "lifecycle.session.entry_storage_mb": retained_session["capacity"] * retained_session["entryBytes"] / 1e6,
                "lifecycle.agent_bytes": retained_session["agentBytes"],
            })
        verify(not host.call("snapshot"), "old session visible after replacement")
        time.sleep(.5)
        replaced = capture("new_session")
        verify(recovered["processes"] == replaced["processes"] == 1, "surviving helper process")
        verify(host.server.completed == {str(i) for i in range(count + 8)}, "lifecycle loss")
        if heap:
            for stage in ("recovered", "new_session"):
                for field in ("nodes", "allocated_mb"):
                    checkpoints[f"lifecycle.{stage}.delta.{field}"] = (
                        checkpoints[f"lifecycle.{stage}.{field}"] - checkpoints[f"lifecycle.start.{field}"])
            checkpoints[f"lifecycle.{count}.cleanup.delta.allocated_mb"] = checkpoints["lifecycle.new_session.delta.allocated_mb"]
        return {**checkpoints, "lifecycle.count": count, "lifecycle.seconds": elapsed,
                f"lifecycle.{count}.seconds": elapsed,
                f"lifecycle.{count}.sampling.seconds": sampling / 1e9,
                "lifecycle.start.rss_mb": start["rss_mb"],
                "lifecycle.peak_sample.rss_mb": peak, "lifecycle.retained.rss_mb": retained["rss_mb"],
                "lifecycle.recovered.rss_mb": recovered["rss_mb"],
                "lifecycle.start.footprint_mb": start["footprint_mb"],
                "lifecycle.recovered.footprint_mb": recovered["footprint_mb"],
                "lifecycle.new_session.rss_mb": replaced["rss_mb"],
                "lifecycle.new_session.footprint_mb": replaced["footprint_mb"],
                "lifecycle.new_session.delta.rss_mb": replaced["rss_mb"] - start["rss_mb"],
                "lifecycle.new_session.delta.footprint_mb": replaced["footprint_mb"] - start["footprint_mb"],
                "lifecycle.delta.rss_mb": recovered["rss_mb"] - start["rss_mb"],
                "lifecycle.delta.footprint_mb": recovered["footprint_mb"] - start["footprint_mb"]}


def worktree(path):
    """Time one real isolated writer. Never operate on the project checkout."""
    with driver(path) as host:
        def git(*args):
            return subprocess.check_output(["git", "-c", "user.name=Benchmark", "-c",
                                            "user.email=bpi@example.invalid", "-c",
                                            "core.hooksPath=/dev/null", *args], text=True,
                                           env=host.env, cwd=host.project)

        git("init", "-q")
        tracked = host.project / "source.txt"
        tracked.write_text("one\n")
        git("add", "source.txt")
        git("commit", "-qm", "fixture")
        tracked.write_text("pending change\n")
        host.server.allow.clear()
        try:
            result = host.invoke("agent_start", {"agents": [
                dict(profile="worker", isolation="worktree", context="fresh", task="bpi.probe.0")]})
            row, = result["results"][0]["launches"]
            verify(row["status"] == "started" and row["writeIntent"] == "writer", row)
            # Only the supervisor and the detailed UI receipt carry workspace
            # identifiers. The model sees the short agent_start schema.
            status, = host.call("snapshot")
            verify(status["id"] == row["runId"] and status.get("workspaceId"), status)
            private = Path(host.env["PI_CODING_AGENT_DIR"]) / "subagent-worktrees" / status["workspaceId"] / "worker"
            verify((private / "source.txt").read_text() == tracked.read_text(), "wrong worktree base")
            before = CLOCK()
        finally:
            host.server.allow.set()
        host.wait({row["runId"]: "0"})
        drain = (CLOCK() - before) / 1e6
        verify(not private.exists(), "clean worktree retained")
        verify(tracked.read_text() == "pending change\n" and git("show", ":source.txt") == "one\n",
               "source tree changed during benchmark")
        return {"worktree.launch.ms": result["ns"] / 1e6, "worktree.drain.ms": drain}
