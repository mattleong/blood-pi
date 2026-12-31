"""MCP discovery, trust, sessions, progress, cancellation and tool results."""

import json
import subprocess
import sys
import time
import unittest
from pathlib import Path
from cli import BIN, Harness

TOOL = "mcp__demo_server__get_one"
SERVER = "demo-server"
FIXTURE = Path(__file__).parent / "fixtures" / "mcp_stdio.py"


def declarations(request):
    return [tool["function"]["name"] for tool in request[2].get("tools", [])]


class McpTests(Harness):
    def setUp(self):
        super().setUp()
        self.log = self.dir / "peer.log"
        self.cmd = [sys.executable, str(FIXTURE.resolve()), str(self.log)]
        self.path = self.agent / "mcp.json"
        self.env["LOCAL_TEXT"] = "Note ✓"
        self.tool = (TOOL, {"key": "note.txt"})

    def manage(self, *args, status=0):
        run = subprocess.run([BIN, "mcp", *args], input="", env=self.env, cwd=self.cwd,
                             text=True, capture_output=True, timeout=10)
        self.assertEqual(run.returncode, status, run.stdout + run.stderr)
        return run

    def setup_server(self, exposure="direct"):
        self.path.write_text(json.dumps({"mcpServers": {SERVER: {
            "command": self.cmd[0], "args": self.cmd[1:], "env": {"NOTE": "${LOCAL_TEXT}"},
            "exposure": exposure, "toolExposure": {"secret": "hidden"},
        }}}))

    def records(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def result(self):
        events = [json.loads(line) for line in self.cli("--mode", "json", "go").stdout.splitlines()]
        return next(e for e in events if e["type"] == "tool_execution_end")

    def test_cli_configuration_and_project_trust(self):
        self.manage("add", SERVER, "-l", "--exposure", "direct", "--", *self.cmd)
        report = json.loads(self.manage("list", "--json", "--no-approve").stdout)
        self.assertIn("ignored", report["note"])
        self.assertEqual(report["servers"], [])
        self.assertFalse(self.log.exists())
        report = json.loads(self.manage("list", "--json", "--approve").stdout)
        self.assertEqual(report["servers"][0]["tools"], ["get-one", "secret"])
        self.assertTrue(report["servers"][0]["resources"])
        self.assertEqual(self.records()[3]["params"], {"cursor": "next"})
        self.manage("remove", SERVER, "-l")
        self.assertEqual(json.loads((self.cwd / ".blood-pi" / "mcp.json").read_text())["mcpServers"], {})

    def test_noisy_server_is_silent_on_success_and_keeps_a_bounded_failure_tail(self):
        self.setup_server()
        self.env["MCP_TEST_NOISE"] = "flood"
        ok = self.manage("list", "--json", "--approve")
        self.assertEqual(json.loads(ok.stdout)["servers"][0]["tools"], ["get-one", "secret"])
        self.assertEqual(len(ok.stderr), 0, "stdio peer leaked diagnostics to client stderr")
        self.env["MCP_TEST_NOISE"] = "fail"
        failed = self.manage("list", "--json", "--approve", status=1)
        error = json.loads(failed.stdout)["servers"][0]["error"]
        self.assertIn("failed to bind ✓", error)
        self.assertNotIn("first-diagnostic", error)
        self.assertNotIn("unwanted title", error)
        self.assertNotIn("\x1b", error)
        self.assertLess(len(error), 2100)
        self.assertFalse(failed.stderr)

    def test_idle_server_can_log_more_than_a_pipe_before_its_next_call(self):
        self.setup_server()
        self.env["MCP_TEST_NOISE"] = "idle"
        with self.rpc("--approve") as rpc:
            rpc.call("get_state")
            drained = Path(str(self.log) + ".drained")
            end = time.monotonic() + 4
            while not drained.exists() and time.monotonic() < end:
                time.sleep(.02)
            self.assertTrue(drained.exists(), "a full stderr pipe stalled an idle server")
            rpc.call("prompt", message="look up a note")
            event = rpc.until(lambda e: e["type"] == "tool_execution_end")
            self.assertEqual(event["result"]["content"][0]["text"], "Note ✓")
            rpc.until(lambda e: e["type"] == "agent_settled")

    def test_stdio_progress_context_and_limits(self):
        self.setup_server()
        with self.rpc() as rpc:
            rpc.call("prompt", message="get it")
            update = rpc.until(lambda e: e["type"] == "tool_execution_update")
            self.assertEqual(update["partialResult"]["content"][0]["text"], "Reading")
            self.assertEqual(update["partialResult"]["details"], {"server": SERVER, "tool": "get-one"})
            event = rpc.until(lambda e: e["type"] == "tool_execution_end")
            rpc.until(lambda e: e["type"] == "agent_settled")
            self.assertFalse(event["isError"])
            output = event["result"]
            self.assertEqual(output["structuredContent"]["structuredContent"], {"yes": True})
            self.assertEqual(output["details"], {"server": SERVER, "tool": "get-one"})
            self.assertEqual(output["content"][0]["text"], "Note ✓")
            self.assertNotIn("mcp__demo_server__secret", declarations(self.requests[0]))
            self.assertEqual(self.requests[1][2]["messages"][-1]["content"], "Note ✓")
        requests = self.records()
        self.assertEqual(requests[0]["params"]["protocolVersion"], "2025-11-25")
        self.assertEqual(requests[4]["params"]["arguments"], {"key": "note.txt"})
        self.assertEqual(requests[5]["result"]["roots"][0]["uri"], self.cwd.as_uri())
        self.tool = (TOOL, {"key": "long"})
        output = self.result()["result"]
        self.assertIn("truncated", output["content"][0]["text"])
        full = Path(output["details"]["fullOutputPath"])
        self.assertEqual(full.read_text(), "Note ✓" * 4000)
        self.assertEqual(full.stat().st_mode & 0o777, 0o600)

    def test_deferred_tools_belong_to_branch(self):
        self.setup_server("deferred")
        self.tool = ("tool_search", {"query": "get-one", "limit": 1})
        with self.rpc() as rpc:
            rpc.call("prompt", message="find this")
            event = rpc.until(lambda e: e["type"] == "tool_execution_end")
            self.assertEqual(event["result"]["details"]["loaded"], [TOOL])
            rpc.until(lambda e: e["type"] == "agent_settled")
            self.assertNotIn(TOOL, declarations(self.requests[0]))
            self.assertIn(TOOL, declarations(self.requests[1]))
            entry = next(e for e in rpc.call("get_entries")["entries"] if e.get("message", {}).get("role") == "user")
            session = rpc.call("get_state")["sessionFile"]
            rpc.call("fork", entryId=entry["id"])
            self.tool = None
            rpc.call("prompt", message="new branch")
            rpc.until(lambda e: e["type"] == "agent_settled")
            self.assertNotIn(TOOL, declarations(self.requests[-1]))
        with self.rpc("--session", session) as rpc:
            rpc.call("prompt", message="resume")
            rpc.until(lambda e: e["type"] == "agent_settled")
            self.assertIn(TOOL, declarations(self.requests[-1]))

    def test_indirect_allowlist_and_exclusions(self):
        for exposure, args, allowed in [
            ("codemode", ["--tools", "codemode"], True),
            ("codemode", ["--tools", "codemode,mcp__other__*"], False),
            ("codemode", ["--tools", "codemode,mcp__demo_server__*"], True),
            ("codemode", ["--tools", "codemode", "--exclude-tools", "mcp__*__get*"], False),
            ("direct", ["--tools", "codemode"], False),
            ("direct", ["--tools", "codemode,mcp__demo_server__*"], True),
        ]:
            with self.subTest(exposure=exposure, args=args):
                self.log.unlink(missing_ok=True)
                self.setup_server(exposure)
                self.tool = ("codemode", {"code": 'return await tools.mcp.demo_server.get_one({key:"note"})'})
                self.cli("--no-session", *args, "-p", "lookup")
                calls = [r for r in self.records() if r.get("method") == "tools/call"]
                self.assertEqual(len(calls), int(allowed))
                self.assertEqual("Note ✓" in str(self.requests[-1][2]["messages"][-1]), allowed)

    def test_search_excludes_servers_and_resource_tools(self):
        self.setup_server("deferred")
        self.tool = ("tool_search", {"query": "get-one"})
        self.cli("--no-session", "--tools", "tool_search,mcp__other__*", "-p", "search")
        self.assertNotIn(TOOL, declarations(self.requests[-1]))
        self.assertIn("No matching tools", str(self.requests[-1][2]["messages"][-1]))
        self.tool = ("tool_search", {"query": "resources"})
        self.cli("--no-session", "--exclude-tools", "*resource*", "-p", "search")
        self.assertFalse(any("resource" in name for name in declarations(self.requests[-1])))
        self.tool = ("tool_search", {"query": "get-one"})
        self.cli("--no-session", "--tools", "tool_search", "-p", "search")
        self.assertIn(TOOL, declarations(self.requests[-1]))

    def test_reconnect_after_pipe_failure_without_replaying_the_failed_call(self):
        self.setup_server()
        with self.rpc() as rpc:
            for key in ("drop", "next"):
                self.tool = (TOOL, {"key": key})
                rpc.call("prompt", message=key)
                result = rpc.until(lambda e: e["type"] == "tool_execution_end")
                rpc.until(lambda e: e["type"] == "agent_settled")
                self.assertEqual(result["isError"], key == "drop")
        self.assertIn("Note ✓", str(self.requests[-1][2]["messages"][-1]))
        self.assertEqual(sum(q.get("method") == "initialize" for q in self.records()), 2)
        self.assertEqual([q["params"]["arguments"]["key"] for q in self.records() if q.get("method") == "tools/call"],
                         ["drop", "next"])

    def test_cancellation_and_resources(self):
        self.setup_server()
        self.tool = (TOOL, {"key": "hang"})
        with self.rpc() as rpc:
            rpc.call("prompt", message="wait")
            rpc.until(lambda e: e["type"] == "tool_execution_update")
            self.assertTrue(rpc.call("get_state")["isStreaming"])
            rpc.abort_turn()
        self.assertIn("notifications/cancelled", [e.get("method") for e in self.records()])
        self.tool = ("list_mcp_resources", {})
        self.assertEqual(self.result()["result"]["structuredContent"]["resources"],
                         [{"server": SERVER, "uri": "file:///demo", "name": "Demo"}])
        self.tool = ("read_mcp_resource", {"server": SERVER, "uri": "file:///demo"})
        self.assertEqual(self.result()["result"]["content"][0]["text"], "Local resource")

    def paged_servers(self):
        self.path.write_text(json.dumps({"mcpServers": {
            name: {"command": self.cmd[0], "args": self.cmd[1:], "env": {"PAGES": name}, "exposure": "direct"}
            for name in ("zeta", "broken", "alpha")
        }}))

    def test_aggregate_pages_keep_only_complete_servers_and_include_receipts(self):
        self.paged_servers()
        for tool, key in (("list_mcp_resources", "resources"), ("list_mcp_resource_templates", "resourceTemplates")):
            self.tool = (tool, {})
            event = self.result()
            self.assertFalse(event["isError"], event)
            result = event["result"]
            self.assertEqual(result["details"], {"server": "", "tool": tool})
            data = result["structuredContent"]
            self.assertEqual(json.loads(result["content"][0]["text"]), data)
            self.assertEqual([x["name"] for x in data[key]], ["alpha-1", "alpha-2", "zeta-1", "zeta-2"])
            self.assertTrue(all("icons" not in item and "_meta" not in item for item in data[key]))
            self.assertEqual(data["errors"], [{"server": "broken", "error": "Page unavailable"}])
            self.tool = (tool, {"server": "alpha"})
            selected = self.result()["result"]
            self.assertEqual(selected["details"], {"server": "alpha", "tool": tool})
            payload = selected["structuredContent"]
            self.assertEqual(payload["nextCursor"], "page-2")
            self.assertEqual([item["name"] for item in payload[key]], ["alpha-1"])

    def test_multi_resource_uri_labels_and_empty_receipts(self):
        self.paged_servers()
        self.tool = ("read_mcp_resource", {"server": "alpha", "uri": "docs://list"})
        value = self.result()["result"]
        self.assertEqual(value["details"], {"server": "alpha", "tool": "read_mcp_resource"})
        self.assertEqual([item["text"] for item in value["content"]], ["docs://item/1:", "part 1", "docs://item/2:", "part 2"])
        self.assertNotIn("_meta", json.dumps(value))
        self.tool = ("read_mcp_resource", {"server": "alpha", "uri": "docs://empty"})
        self.assertEqual(self.result()["result"]["content"][0]["text"], "Resource docs://empty is empty.")

    def test_codemode_waits_only_for_the_named_namespace(self):
        self.setup_server("codemode")
        cfg = json.loads(self.path.read_text())
        servers = cfg["mcpServers"]
        servers["stalled"] = {**servers[SERVER], "env": {"PAUSE_INIT": "1"}}
        servers[SERVER]["env"]["DELAY_INIT"] = "0.2"
        self.path.write_text(json.dumps(cfg))
        for direct in (True, False):
            with self.subTest(direct=direct):
                expression = ('await tools.mcp.demo_server.get_one({key:"target"})' if direct
                              else 'await api("mcp__demo_server")')
                self.tool = ("codemode", {"code": "// @options: {\"timeout_ms\":1500}\nreturn " + expression})
                self.cli("--no-session", "-p", "query")
                output = self.requests[-1][2]["messages"][-1]["content"]
                self.assertIn("true" if direct else "get_one", output)

    def test_abort_during_direct_and_deferred_handshakes(self):
        self.env["PAUSE_INIT"] = "1"
        for exposure in ("direct", "deferred"):
            with self.subTest(exposure=exposure):
                self.setup_server(exposure)
                self.requests.clear()
                self.tool = ("tool_search", {"query": "note"}) if exposure == "deferred" else None
                with self.rpc("--no-session") as rpc:
                    rpc.call("prompt", message="Wait for the tool")
                    if exposure == "deferred":
                        rpc.until(lambda e: e["type"] == "tool_execution_start", 2)
                    rpc.send("get_state")
                    state = rpc.until(lambda e: e.get("command") == "get_state", 2)
                    self.assertTrue(state["data"]["isStreaming"])
                    rpc.abort_turn()
                    self.assertFalse(rpc.call("get_state")["isStreaming"])
                    if exposure == "direct":
                        self.assertFalse(self.requests)
                        self.assertTrue(any(e["type"] == "message_end" and
                                            e["message"].get("stopReason") == "aborted" for e in rpc.events))
                    else:
                        self.assertEqual(len(self.requests), 1)

    def test_background_handshake_does_not_block_rpc_or_shutdown(self):
        self.env["PAUSE_INIT"] = "1"
        self.setup_server("deferred")
        self.tool = None
        with self.rpc("--no-session") as rpc:
            rpc.send("get_state")
            self.assertTrue(rpc.until(lambda e: e.get("command") == "get_state", 2)["success"])
            rpc.call("prompt", message="Do not call any tools.")
            rpc.until(lambda e: e["type"] == "agent_settled", 2)
            self.assertIn("tool_search", declarations(self.requests[0]))
            self.assertNotIn(TOOL, declarations(self.requests[0]))

    def test_commands_report_status_and_resolve_ambiguous_servers(self):
        self.setup_server()
        config = json.loads(self.path.read_text())
        servers = config["mcpServers"]
        servers["other"] = servers[SERVER]
        self.path.write_text(json.dumps(config))
        with self.rpc("--no-session") as rpc:
            rpc.call("prompt", message="/mcp")
            self.assertTrue(any(e.get("message") == "demo-server: connected, 2 tools (direct)\nother: connected, 2 tools (direct)"
                                for e in rpc.events))
            rpc.send("prompt", message="/mcp reconnect")
            menu = rpc.until(lambda e: e.get("method") == "select")
            self.assertEqual(menu["options"], ["demo-server", "other"])
            rpc.send("extension_ui_response", id=menu["id"], value="other")
            self.assertEqual(rpc.response("prompt")["disposition"], "handled")
            self.assertTrue(any('Reconnected to MCP server "other"' in e.get("message", "") for e in rpc.events))
            rpc.call("prompt", message="/mcp reconnect missing")
            self.assertTrue(any('No MCP server named "missing".' in e.get("message", "") for e in rpc.events))
            rpc.call("prompt", message="/mcp wrong")
            self.assertTrue(any("Usage: /mcp," in e.get("message", "") for e in rpc.events))

    def test_script_exposure_requests_a_provider_but_cannot_enable_or_grant_it(self):
        self.setup_server("codemode")
        self.tool = None
        for plugins, flags, expected in [
            ("mcp,codemode", [], ["codemode"]),
            ("mcp", [], []),
            ("codemode", [], []),
            ("mcp,codemode", ["--exclude-tools", "codemode"], []),
            ("mcp,codemode", ["--tools", "read"], ["read"]),
        ]:
            with self.subTest(plugins=plugins, flags=flags):
                self.cli("--no-session", "--no-builtin-tools", "--plugins", plugins, *flags, "-p", "hello")
                self.assertEqual(declarations(self.requests[-1]), expected)

    def test_inaccessible_mcp_tools_warn_once_and_respect_opt_out(self):
        self.setup_server("codemode")
        self.tool = None
        data = json.loads(self.path.read_text())
        self.path.write_text(json.dumps({**data, "autoEnableCodemode": False}))
        with self.rpc("--no-session") as rpc:
            for i in range(2):
                rpc.call("prompt", message=f"test {i}")
                rpc.until(lambda e: e["type"] == "agent_settled")
                self.assertNotIn("codemode", declarations(self.requests[-1]))
            warnings = [e for e in rpc.events if "autoEnableCodemode is false" in e.get("message", "")]
            self.assertEqual(len(warnings), 1)
        with self.rpc("--no-session", "--tools", "+codemode") as rpc:
            rpc.call("prompt", message="test")
            rpc.until(lambda e: e["type"] == "agent_settled")
            self.assertIn("codemode", declarations(self.requests[-1]))
            self.assertFalse(any("autoEnableCodemode is false" in e.get("message", "") for e in rpc.events))

    def test_disable_and_project_override(self):
        self.setup_server()
        self.cli("--no-mcp", "-p", "hello")
        self.assertFalse(self.log.exists())
        (self.cwd / ".blood-pi").mkdir()
        (self.cwd / ".blood-pi" / "mcp.json").write_text(json.dumps({"mcpServers": {SERVER: {"enabled": False}}}))
        self.cli("--approve", "-p", "hello")
        self.assertFalse(self.log.exists())
        self.cli("--no-approve", "-p", "hello")
        self.assertTrue(self.log.exists())


if __name__ == "__main__":
    unittest.main()
