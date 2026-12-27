"""Measure PTY editor feedback under real streaming work.

Only the alternate native benchmark entry records internal frame cost.
The external input measurement uses the same PTY markers for all clients.
"""
import json
import tempfile
import threading
import time
from pathlib import Path

from mock import provider
from native import groups, p95, verify
import keystrokes
from pty_session import environment, terminal


class Workload:
    def __init__(self, server, count, batch_size=32):
        self.server = server
        self.batches = iter(groups([dict(profile="explorer", context="fresh",
                                        task=f"bpi.stream.{i}") for i in range(count)], batch_size))
        self.started = threading.Event()
        self.finished = threading.Event()
        self.parent_chunks = 0
        server.delay = .025
        server.stream_stop = threading.Event()
        server.parent = self.reply

    def reply(self, peer, _body):
        batch = next(self.batches, None)
        if batch:
            return peer.tool("agent_start", {"agents": batch})
        if not self.started.is_set():
            # The foreground model also streams while the user edits.
            self.started.set()
            while not self.server.stream_stop.is_set():
                peer.chunk({"content": "row "})
                self.parent_chunks += 1
                self.server.stream_stop.wait(.004)
        peer.reply("render-complete")
        self.finished.set()


def wait_for(proc, server, condition, message, timeout=30):
    deadline = time.monotonic() + timeout
    tail = b""
    while not condition():
        server.check()
        if time.monotonic() > deadline or proc.done:
            raise AssertionError(f"{message}: {len(server.admitted)} admitted, {server.active} active, "
                                 f"{len(server.completed)} completed. {tail[-380:]!r}")
        tail = tail[-480:] + proc.read(.005)


def verify_reports(root, count, proc, server):
    reports = root / "agent/subagents/reports"
    expected = {str(i) for i in range(count)}

    def done():
        files = list(reports.rglob("*.md"))
        if len(files) != count:
            return False
        bodies = [p.read_text().strip() for p in files]
        if any(not body for body in bodies):
            return False  # Node may still be between open and write.
        actual = {body.rsplit("verified-", 1)[-1] for body in bodies if "verified-" in body}
        verify(actual == expected, f"Bad reports {sorted(b[-56:] for b in bodies)}")
        return True

    wait_for(proc, server, done, "Missing completed subagent reports")
    verify(server.completed == expected, "missing model completion")


def sample(binary, workspace, count, strokes, timed=False, preset=None, batch_size=32):
    with tempfile.TemporaryDirectory(prefix="bpi-render-") as tmp, provider() as server:
        root = Path(tmp).resolve()
        project, env = environment(root, workspace, server.url, preset)
        if timed:
            env["BPI_BENCH_TUI"] = "1"
        load = Workload(server, count, batch_size)
        with terminal(binary, project, env, startup_timeout=120 if workspace else 30) as proc:
            try:
                # Pi negotiates keyboard support just after first paint.
                proc.drain(.5)
                proc.send(b"exercise streaming\r")
                wait_for(proc, server, lambda: load.started.is_set() and server.active == count,
                         f"Not all {count} agents reached the concurrent stream", timeout=120 if workspace else 30)
                proc.drain(.08)
                server.check()
                verify(server.active == count, "stream ended before the test")
                latencies = keystrokes.measure(proc, strokes)
                verify(server.active == count and server.peak == count, "invalid overlap")
                verify(load.parent_chunks >= 5, "no foreground stream")
            finally:
                server.stream_stop.set()
            proc.send(b"\x15")  # clear the unsubmitted editor draft
            wait_for(proc, server, lambda: load.finished.is_set() and len(server.completed) == count,
                     "Renders finished but a provider did not")
            if count:
                verify_reports(root, count, proc, server)
            # Let the foreground consume the final notice(s) before exit.
            proc.drain(.25)
        result = {"input.p95.ms": p95(latencies), "input.samples": len(latencies),
                  "input.max.ms": max(latencies), "overlap": server.peak}
        if timed:
            samples = json.loads((root / "agent/timings.json").read_text())
            # Drop initial paint and teardown. Restrict the window to visible
            # edits made while the foreground and all children were streaming.
            indices = [i for i, s in enumerate(samples) if s["streaming"] and 0 < s["keys"] <= strokes]
            verify(indices, f"Expected timed editing frames in {len(samples)} samples")
            begin = next(i for i in indices if samples[i]["keys"] == 1)
            end = next(i for i in indices if samples[i]["keys"] == strokes)
            window = samples[begin:end + 1]
            verify({s["keys"] for s in window} == set(range(1, strokes + 1)), "missing editing frame")
            frames = [s["ns"] / 1e6 for s in window]
            result.update({"frame.p95.ms": p95(frames), "frame.samples": len(frames),
                           "frame.max.ms": max(frames)})
        return result


def suite(binary, workspace, sizes, strokes, timed, preset=None, batch_size=32):
    values = {}
    # The upstream plugin has a twelve-child policy out of the box.
    # Keep its standard scale points so we exercise the original runtime.
    children = sizes if timed else [n for n in sizes if workspace and n <= 8]
    for count in [0, *children]:
        data = sample(binary, workspace, count, strokes, timed, preset, batch_size)
        for metric, value in data.items():
            values[f"tui.{count}.{metric}"] = value
            if count and metric in ("input.p95.ms", "frame.p95.ms"):
                # A good small case must not hide a laggy large session.
                values[metric] = max(value, values.get(metric, 0))
    return values
