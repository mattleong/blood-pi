"""Measure idle agents on a real PTY. Only loads over 32 need the widened driver."""
import json
import re
import tempfile
import threading
import time
from pathlib import Path

from mock import provider, readable
from native import verify
from processes import heap_usage, sample, usage
from pty_session import CLOCK, environment, terminal
from render import verify_reports, wait_for


class Questions:
    def __init__(self, server, count, batch_size=32):
        self.batch_size = batch_size
        self.server = server
        self.count = count
        self.turns = 0
        self.queries = 0
        self.ready = threading.Event()
        self.resume = threading.Event()
        self.parked = []
        server.parent = self.parent

    def parent(self, peer, body):
        self.turns += 1
        offset = (self.turns - 1) * self.batch_size
        if offset < self.count:
            choices = [dict(profile="explorer", context="fresh", task=f"vamp.idle.{i}")
                       for i in range(offset, min(self.count, offset + self.batch_size))]
            return peer.tool("agent_start", {"agents": choices})
        if not self.ready.is_set():
            # Confirm actual parked sessions by asking the public tool.
            listing = next((readable(m) for m in reversed(body["messages"])
                            if m["role"] == "tool" and "Agents in this session" in readable(m)), "")
            ids = re.findall(r'^- (agent-[^\s]+) .*?: waiting_for_parent\b', listing, re.M)
            if len(set(ids)) < self.count:
                self.queries += 1
                if self.queries > 70:
                    raise RuntimeError(f"Only {len(ids)} parked children: {listing[-256:]}")
                time.sleep(.075)
                return peer.tool("agent_read", {})
            verify(len(self.server.admitted) == self.count, "invalid admission count")
            self.parked = ids
            self.ready.set()
        if self.resume.is_set() and self.parked:
            return peer.tool("agent_send", {"to": self.parked.pop(), "message": "continue"})
        return peer.reply("idle-check")


def probe(binary, workspace, count, seconds, batch_size=32, *, catalog=None, heap=False):
    with tempfile.TemporaryDirectory(prefix="vamp-interactive-") as tmp, provider() as server:
        root = Path(tmp).resolve()
        project, env = environment(root, workspace, server.url)
        if count > 32:
            env["VAMPYRE_BENCH_TUI"] = "memory"
        elif count > 12:
            (root / "agent/subagents.json").write_text(json.dumps(
                {"version": 6, "nesting": {"maxDirectChildren": count, "maxActiveRuns": count}}))
        if catalog:
            import tool_catalog
            tools, exposure = catalog
            stamp = tool_catalog.configure(root, tools, exposure)
            server.verify_tools = lambda items: tool_catalog.verify(items, tools if exposure == "direct" else 0)
        state = Questions(server, count, batch_size)
        with terminal(binary, project, env, startup_timeout=120 if workspace else 30) as proc:
            proc.drain(.5)
            extra = {}
            if catalog:
                wait_for(proc, server, stamp.is_file, "Missing MCP listing")
                proc.drain(.2)
                extra["parent.rss_mb"] = usage(proc.pid)[0] / 1e6
                if heap:
                    extra["parent.allocated_mb"] = heap_usage(proc.pid)["allocated_mb"]
            proc.send(b"exercise parked sessions\r")
            wait_for(proc, server, state.ready.is_set, f"Could not verify {count} waiting agents",
                     timeout=120 if workspace else 30)
            proc.drain(1)
            turns = state.turns
            first = sample(proc.pid)
            before = CLOCK()
            proc.drain(seconds)
            last = sample(proc.pid)
            wall = CLOCK() - before
            verify(not server.completed and state.turns == turns, "models active during idle window")
            verify(first["processes"] == last["processes"] and first["cpu_ns"] <= last["cpu_ns"],
                   "unstable process tree")
            if catalog:
                verify(last["processes"] == 2, "expected one shared stdio peer")
                extra["parked.rss_mb"] = usage(proc.pid)[0] / 1e6
                if heap:
                    live = heap_usage(proc.pid)["allocated_mb"]
                    extra["parked.allocated_mb"] = live
                    extra["growth.allocated_mb"] = live - extra["parent.allocated_mb"]
            state.resume.set()
            proc.send(b"release parked sessions\r")
            verify_reports(root, count, proc, server)
            proc.drain(.45)
            result = {k: v for k, v in last.items() if k != "cpu_ns"}
            result.update(extra)
            result["cpu_pct"] = (last["cpu_ns"] - first["cpu_ns"]) * 100 / wall
            return result


def suite(binary, workspace, sizes, seconds, driver=None, batch_size=32):
    values = {}
    for count in sizes:
        if count <= (8 if workspace else 64):
            target = binary if count <= 32 else driver
            if not target:
                raise ValueError("The 64-child memory case requires the benchmark driver")
            for key, value in probe(target, workspace, count, seconds, batch_size).items():
                values[f"ui_idle.{count}.{key}"] = value
    return values
