"""Exercises the QuickJS worker using the same CLI and agent loop as real sessions."""

import json
import os
import sys
from unittest.mock import patch
import time
import unittest
from pathlib import Path
from cli import Harness, ROOT


class CodeMode(Harness):
    pi_compat = True

    def script(self, code, *args, error=False):
        self.tool = ("codemode", {"code": code})
        result = self.cli("--mode", "json", "--tools", "+codemode", *args, "run the script")
        self.events = [json.loads(line) for line in result.stdout.splitlines()]
        outer = next(item for item in self.events if item["type"] == "tool_execution_end"
                     and item["toolName"] == "codemode")
        self.assertEqual(outer["isError"], error, outer)
        self.details = outer["result"].get("details", {})
        return "\n".join(part.get("text", "") for part in outer["result"]["content"])

    def test_script_output_and_nested_records(self):
        text = self.script("""text("one"); console.log("hiya", 42); store("x", {foo:1});
                             return await tools.read({path:"note.txt"})""")
        self.assertIn("==> text 1/2 <==\none\n==> text 2/2 <==\na note\n<console_output>\nhiya 42\n</console_output>", text)
        stored = next(e["entry"] for e in self.events if e["type"] == "entry_appended")
        self.assertEqual(stored["customType"], "codemode-store")
        self.assertEqual(stored["data"], {"set": {"x": {"foo": 1}}, "delete": []})
        record = next(e["message"] for e in self.events if e["type"] == "message_end"
                      and e["message"]["role"] == "toolResult")
        nested = record["nestedCalls"]["calls"][0]
        self.assertEqual((nested["name"], nested["status"], nested["arguments"]), ("read", "ok", {"path": "note.txt"}))
        child = next(e for e in self.events if e.get("parentToolCallId"))
        self.assertEqual((child["toolCallId"], child["parentToolCallId"]), ("call_one/1", "call_one"))
        self.assertIn("Codemode:", self.requests[0][2]["tools"][0]["function"]["description"])
        self.assertNotIn("/Users/", self.requests[0][2]["tools"][-1]["function"]["description"].split("When a script")[0])

    def test_display_outputs_are_bounded_and_separate_from_model_content(self):
        (self.cwd / "private.txt").write_text("password=never-display-this")
        (self.cwd / "large.txt").write_text("display-only " + "🌊" * 3000)
        text = self.script("""
            await tools.read({path:"private.txt"});
            for (let n = 0; n < 10; n++) await tools.read({path:"large.txt"});
            text("script result");
        """, "--plugin", "code-previews")
        private, *large = self.details["calls"]
        self.assertEqual(private["outputPreview"], "[REDACTED]")
        previews = [row.get("outputPreview", "") for row in large]
        self.assertTrue(previews[0].startswith("display-only "))
        self.assertTrue(previews[0].endswith("[Output truncated]"))
        self.assertNotIn("�", previews[0])
        self.assertTrue(all(len(p.encode()) <= 8192 for p in previews))
        self.assertLessEqual(sum(len(p.encode()) for p in previews), 65536)
        self.assertIn("script result", text)
        for data in [text, json.dumps(self.requests)]:
            self.assertNotIn("display-only", data)
            self.assertNotIn("never-display-this", data)

    def test_previews_are_bounded_without_losing_nested_arguments_or_errors(self):
        arg = "🌊" * 139 + " example"
        self.script('return tools.write({path:"line.txt",content:' + json.dumps(arg) + '})')
        record = next(e["message"] for e in self.events if e["type"] == "message_end"
                      and e["message"]["role"] == "toolResult")
        nested, = record["nestedCalls"]["calls"]
        row, = record["details"]["calls"]
        self.assertEqual(nested["arguments"]["content"], arg)
        self.assertEqual(row["id"], nested["id"])
        self.assertTrue(row["args"].endswith("..."))
        self.assertLessEqual(len(row["args"].encode("utf-16-le")) // 2, 200)
        self.assertEqual((self.cwd / "line.txt").read_text(), arg)

        text = self.script('return (await tools.agent_start({agents:[{profile:"worker",task:"edit"}]})).outcome', "--plugin", "subagents")
        self.assertIn("failed", text)
        row, = self.details["calls"]
        self.assertEqual(row["status"], "error")
        self.assertIn("scripted_writer_not_supported", row["error"])
        self.assertLessEqual(len(row["error"].encode("utf-16-le")) // 2, 500)
        record = next(e["message"] for e in self.events if e["type"] == "message_end"
                      and e["message"]["role"] == "toolResult")
        self.assertEqual(record["nestedCalls"]["calls"][0]["status"], "error")
        self.assertFalse(record["isError"])

    def test_globals_discovery_and_store_success_only(self):
        self.assertIn('"undefined","undefined","undefined","undefined"', self.script(
            'return [typeof process,typeof std,typeof require,typeof fetch]'))
        self.assertIn("tools.read(args:", self.script('return await api("read")'))
        self.assertIn('["read","bash","edit","write"]', self.script("return ALL_TOOLS.map(t=>t.name)"))
        self.assertIn("Only me", self.script("store('note','Only me'); return load('note')"))
        session = max((self.agent / "sessions").rglob("*.jsonl"), key=lambda p: p.stat().st_mtime_ns)
        self.assertIn("broken", self.script("store('note','leak'); throw Error('broken')", "--session", session, error=True))
        self.assertIn("Only me", self.script("return load('note')", "--session", session))
        self.script("store('note',undefined); exit();", "--session", session)
        self.assertIn("deleted", self.script("return load('note') ?? 'deleted'", "--session", session))
        self.assertIn("never settle", self.script("await new Promise(() => {})", error=True))
        self.assertIn("SyntaxError", self.script("return await", error=True))

    @unittest.skipUnless(os.getenv("VAMPYRE_REFERENCE_BINARY"), "set VAMPYRE_REFERENCE_BINARY for Pi comparisons")
    def test_prompt_and_tool_declarations_match_pi(self):
        def capture():
            with self.rpc("--no-session", "--tools", "+codemode") as rpc:
                rpc.call("prompt", message="ready")
                rpc.until(lambda e: e["type"] == "agent_settled")
                initial = rpc.call("get_messages")["messages"][0]
                sections = initial["sections"]
                declarations = [tool for tool in initial["toolsAdded"] if tool["name"] != "codemode"]
                return {key: sections.get(key) for key in ("rules", "tools", "codemode")}, declarations
        for mode in ("on", "only"):
            with self.subTest(mode=mode):
                self.settings({"codemode": {"mode": mode}})
                actual = capture()
                with patch("cli.BIN", os.environ["VAMPYRE_REFERENCE_BINARY"]):
                    self.assertEqual(actual, capture())

    def test_only_mode_permissions_and_tool_errors(self):
        self.settings({"codemode": {"mode": "only"}})
        text = self.script("return await tools.bash({command:'echo ok; exit 2'})")
        self.assertIn('"exit_code":2', text)
        self.assertEqual([t["function"]["name"] for t in self.requests[0][2]["tools"]], ["codemode"])
        self.assertIn("declare const tools: { bash(args:", self.requests[0][2]["messages"][0]["content"])
        self.assertIn("write", self.script(
            "return await tools.write({path:'note.txt',content:'bad'})",
            "--exclude-tools", "write", error=True))
        self.assertEqual((self.cwd / "note.txt").read_text(), "a note\n")
        names = self.script("return ALL_TOOLS.map(t=>t.name)", "--exclude-tools", "bash,write")
        self.assertIn('["read","edit"]', names)

    def test_timeout_cancels_script_and_nested_command(self):
        for body in ("while(true) {}", "await tools.bash({command:'sleep 10'})"):
            start = time.monotonic()
            text = self.script('// @options: {"timeout_ms":120}\n' + body, error=True)
            self.assertLess(time.monotonic() - start, 3)
            self.assertIn("timed out", text.lower())
        self.assertIn("must be the first", self.script("text(1);\n// @options: {}\nreturn 2", error=True))
        text = self.script('// @options: {"max_output_tokens":2}\nreturn "testing".repeat(45)')
        self.assertIn("test…77 tokens truncated…ting", text)
        full = Path(self.details["fullOutputPath"])
        self.assertEqual(full.read_text(), "testing" * 45)
        self.assertEqual(full.stat().st_mode & 0o777, 0o600)

    def test_model_catalog(self):
        self.assertIn('"provider":"lab"', self.script("return await models.getModelOfType('chat','lab','demo')"))
        text = self.script("return (await models.getAvailableOfType('chat','lab')).map(m=>m.id)")
        self.assertIn('["demo","demo-alpha"]', text)

    def test_mcp_namespace_and_structured_content(self):
        config = {"mcpServers": {"demo-server": {"command": sys.executable,
                   "args": [str(ROOT / "tests/fixtures/mcp_stdio.py"), str(self.dir / "log")],
                   "toolExposure": {"secret": "hidden"}}}}
        (self.agent / "mcp.json").write_text(json.dumps(config))
        text = self.script("""let ns=await describeNamespace('demo-server');
            text(ns.tools);
            return await tools.mcp.demo_server.get_one({key:"name"})""")
        self.assertIn("mcp__demo_server__get_one", text)
        self.assertNotIn("secret", text)
        self.assertIn('"structuredContent":{"yes":true}', text)


if __name__ == "__main__":
    unittest.main()
