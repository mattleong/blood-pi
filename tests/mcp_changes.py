"""Live MCP catalog updates between prompts on a single connection."""

from pathlib import Path
import json
import sys
import time
import unittest

from cli import Harness
from mcp import declarations


class Changes(Harness):
    def wait_for(self, event):
        end = time.monotonic() + 3
        while time.monotonic() < end:
            if self.log.exists() and event in self.log.read_text().splitlines():
                return
            time.sleep(.01)
        self.fail(f"Did not observe {event}. Received {self.log.read_text() if self.log.exists() else 'nothing'}")

    def change(self, name):
        new = self.dir / "next"
        new.write_text(name)
        new.replace(self.control)
        self.wait_for("list " + name)
        # Let the last tools/list response cross the pipe.
        time.sleep(.06)

    def configure(self, exposure, protocol):
        self.log = self.dir / "changes.log"
        self.control = self.dir / "control"
        self.control.write_text("one")
        peer = Path(__file__).parent / "fixtures" / "mcp_changes.py"
        spec = {"command": sys.executable, "args": [str(peer.resolve()), str(self.dir)],
                "exposure": exposure, "protocol": protocol}
        (self.agent / "mcp.json").write_text(json.dumps({"mcpServers": {"changing": spec}}))

    def prompt(self, rpc):
        rpc.call("prompt", message="go")
        rpc.until(lambda e: e["type"] == "agent_settled")

    def test_refresh_during_idle_and_recover_from_transient_failure(self):
        self.configure("direct", "auto")
        with self.rpc() as rpc:
            self.prompt(rpc)
            self.assertIn("mcp__changing__one", declarations(self.requests[-1]))
            self.change("two")
            self.prompt(rpc)
            self.assertIn("mcp__changing__two", declarations(self.requests[-1]))
            self.assertNotIn("mcp__changing__one", declarations(self.requests[-1]))
            self.change("fail")
            self.tool = ("mcp__changing__two", {})
            self.prompt(rpc)
            self.assertIn("got two", str(self.requests[-1][2]["messages"][-1]))
            self.tool = None
            self.change("restored")
            self.prompt(rpc)
            self.assertIn("mcp__changing__restored", declarations(self.requests[-1]))
            self.change("stall")
            self.tool = ("mcp__changing__restored", {})
            self.prompt(rpc)
            self.assertIn("got restored", str(self.requests[-1][2]["messages"][-1]))
        self.assertEqual(self.log.read_text().count("notifications/initialized"), 1)

    def test_unambiguous_reconnect_restores_watch(self):
        self.configure("direct", "auto")
        with self.rpc() as rpc:
            self.assertEqual(rpc.call("prompt", message="/mcp reconnect")["disposition"], "handled")
            self.assertTrue(any('Reconnected to MCP server "changing" (connected · 1 tool)' in e.get("message", "")
                                for e in rpc.events))
            self.change("after")
            self.prompt(rpc)
            self.assertIn("mcp__changing__after", declarations(self.requests[-1]))
        self.assertEqual(self.log.read_text().count("notifications/initialized"), 2)

    def test_subscribed_tools_are_callable_and_removed_from_scripts(self):
        self.configure("codemode", "2026-07-28")
        with self.rpc() as rpc:
            self.wait_for("watch")
            self.change("two")
            self.tool = ("codemode", {"code": "return await tools.mcp.changing.two({})"})
            self.prompt(rpc)
            self.assertIn("got two", str(self.requests[-1][2]["messages"][-1]))
            self.change("three")
            self.tool = ("codemode", {"code": 'return await api("mcp__changing")'})
            self.prompt(rpc)
            text = str(self.requests[-1][2]["messages"][-1])
            self.assertIn("three", text)
            self.assertNotIn("two(", text)
        self.assertEqual(self.log.read_text().count("watch"), 1)


if __name__ == "__main__":
    unittest.main()
