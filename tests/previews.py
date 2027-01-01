"""Exercise execution, saved receipts and actual terminal frame composition."""

import json
import os
from pathlib import Path
import sys
import threading
import unittest

import terminal
from mcp import FIXTURE, SERVER, TOOL
from subagents import Tree, content, tools


def shown(tty, since=0):
    return terminal.CONTROL.sub(b"", tty.log[since:]).decode("utf-8", "replace")


def edited(text):
    return "write", {"path": "note.txt", "content": text}


class Previews(Tree):
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        self.file = self.agent / "code-previews.json"

    def config(self, **options):
        self.file.write_text(json.dumps(options))

    def server(self, mode):
        log = self.dir / "peer.log"
        data = {"mcpServers": {SERVER: {
            "command": sys.executable, "args": [str(FIXTURE.resolve()), str(log)],
            "exposure": mode, "toolExposure": {"secret": "hidden"},
        }}}
        (self.agent / "mcp.json").write_text(json.dumps(data))
        return log

    def test_settings_precedence_and_tool_availability(self):
        self.settings({"codePreview": {"readCollapsedLines": 3, "pathIcons": "off"}})
        local = self.cwd / ".vampyre"
        local.mkdir(exist_ok=True)
        (local / "settings.json").write_text(json.dumps({"codePreview": {"readCollapsedLines": 7, "wordEmphasis": "smart"}}))
        self.config(untouched={"x": 9}, toolCallTiming=False, readCollapsedLines=0)
        self.scripts = [("read", {"path": "note.txt"}), None]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("/code-previews health\r")
            tty.wait("invalid readCollapsedLines")
            tty.send("/code-previews settings status\r")
            tty.wait("readCollapsedLines  7")
            tty.send("/code-previews settings tool:read off\r")
            tty.wait("Saved tool:read · off")
            tty.send("read a note\r")
            tty.wait("Done ✓")
            self.assertIn("read", tools(self.roots[0]))
            self.assertIn("a note", content(self.roots[-1]))
            self.assertNotIn("│ a note", shown(tty))
        saved = json.loads(self.file.read_text())
        self.assertNotIn("read", saved["tools"])
        self.assertEqual(saved["untouched"], {"x": 9})
        with self.terminal("--no-session", "--no-approve") as tty:
            tty.send("/code-previews settings status\r")
            tty.wait("readCollapsedLines  3")
        self.assertEqual(len(self.roots), 2)

    def test_settings_sample_and_choose(self):
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("/code-previews settings\r")
            tty.wait("Code Previews settings")
            tty.send("\r")
            tty.wait("Appearance")
            tty.send("jj\r")
            tty.wait("src/main.blood")
            tty.send("j")
            tty.wait("✓ read")
            self.assertFalse(self.file.exists())
            tty.send("\r")
            tty.wait("Appearance")
            tty.send("q")
            tty.wait("All settings")
            tty.send("q/code-previews health\r")
            tty.wait("native renderers")
        self.assertEqual(json.loads(self.file.read_text())["toolCallCollapsedStyle"], "compact")
        self.assertFalse(self.roots)

    def test_overwrite_evidence_preserves_inode_and_stays_out_of_history(self):
        name = self.cwd / "note.txt"
        name.write_text("previous value 23\n")
        other = self.cwd / "same"
        os.link(name, other)
        name.unlink()
        name.symlink_to(other)
        self.scripts = [edited("updated value 42\n"), edited("final value 34\n")]
        with open(other) as stream, self.terminal("--approve") as tty:
            tty.send("update twice\r")
            tty.wait("Done ✓")
            text = shown(tty)
            self.assertIn("-1 │ previous value 23", text)
            self.assertIn("-1 │ updated value 42", text)
            self.assertIn("+1 │ final value 34", text)
            self.assertTrue(name.is_symlink())
            self.assertEqual(stream.read(), "final value 34\n")
        self.assertNotIn("previous value 23", content(self.roots[-1]))
        session, = list((self.agent / "sessions").rglob("*.jsonl"))
        self.assertNotIn("previous value 23", session.read_text())
        name.write_text("unrelated later contents")
        count = len(self.roots)
        with self.terminal("--approve", "--session", str(session), rows=50) as tty:
            tty.wait("final value 34")
            self.assertNotIn("unrelated later contents", shown(tty))
            self.assertNotIn("previous value 23", shown(tty))
        self.assertEqual(len(self.roots), count)

    def test_compact_issues_and_expanded_calls(self):
        self.config(toolCallTiming=False, toolCallCollapsedStyle="compact")
        self.scripts = [("read", {"path": "note.txt"}),
                        ("bash", {"command": "printf 'ghp_12345678901234567890'"})]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("start\r")
            tty.wait("Done ✓")
            tty.wait("May contain a GitHub token")
            current = shown(tty)
            self.assertIn("✓ read note.txt", current)
            self.assertNotIn("│ a note", current)
            self.assertNotIn("ghp_12345678901234567890", current)
            tty.send("\x0f")
            tty.wait("│ a note")
            tty.wait("Command")
            tty.wait("Output")

    def test_phone_read_fits_an_assignment_in_two_rows_without_changing_the_source(self):
        code = "export const shouldRetry = (status: number) => status >= 500;"
        source = code + "\n  retry();\n"
        path = self.cwd / "retry.ts"
        path.write_text(source)
        self.config(toolCallTiming=False, readLineNumbers=True)
        self.scripts = [("read", {"path": path.name}), None]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("inspect retry logic\r")
            tty.wait("Done ✓")
            tty.send("\x0f")
            tty.wait("1 export const shouldRetry =")
            tty.wait("↳ (status: number) => status >= 500;")
            tty.wait("2   retry();")
            tty.resize(104, 28)
            tty.wait("1 │ " + code)
            tty.resize(38, 24)
            tty.wait("↳ (status: number) => status >= 500;")
        self.assertEqual(path.read_text(), source)
        self.assertIn(code, content(self.roots[-1]))
        self.assertNotIn("↳", content(self.roots[-1]))

    def test_inline_calls_measure_changes_and_replay_independent_outputs_without_disk_access(self):
        self.config(toolCallTiming=False, toolCallCollapsedStyle="compact")
        original = self.cwd / "old.txt"
        original.write_text("private previous value\n")
        self.scripts = [("codemode", {"code": """
            await tools.bash({command:"wc -l note.txt"});
            await tools.read({path:"note.txt"});
            await tools.edit({path:"note.txt",edits:[{oldText:"a note",newText:"updated"}]});
            await tools.write({path:"old.txt",content:"new line\\n"});
            await tools.write({path:"new.txt",content:"a\\nb\\n"});
            await tools.bash({command:"wc -l new.txt"});
        """})]
        with self.terminal("--approve", "--tools", "+codemode", columns=38) as tty:
            tty.send("start\r")
            tty.wait_frame("Done ✓")
            self.assertIn("✓ codemode 6 calls · +4 −2", tty.painted_rows())
            self.assertNotIn("wc -l note.txt", tty.painted_rows())
            tty.send("draft\x1bnJ\r")
            tty.wait_frame("wc -l new.txt")
            self.assertNotIn("Program", tty.painted_rows())
            self.assertNotIn("a note", tty.painted_rows())
            tty.send("JJ\r")
            tty.wait_frame("a note")
            self.assertIn("✓ read", tty.painted_rows())
            tty.send("i")
            tty.wait("draft")
            tty.send("\x15")
            tty.wait_draft("")
        session, = (self.agent / "sessions").rglob("*.jsonl")
        self.assertNotIn("private previous value", session.read_text())
        for filename in ("note.txt", "new.txt", "old.txt"):
            (self.cwd / filename).unlink()
        before = len(self.requests)
        with self.terminal("--session", session, "--approve", "--tools", "+codemode",
                           columns=104, rows=55, ready="Done ✓") as tty:
            from interaction import click, row_of
            tty.wait_frame("✓ codemode 1 read · 1 edit · 2 writes · 2 commands · +4 −2")
            self.assertNotIn("wc -l note.txt", tty.painted_rows())
            tty.send(click(3, row_of(tty, "✓ codemode", history=True)))
            tty.wait_frame("wc -l new.txt")
            self.assertIn("wc -l note.txt", tty.painted_rows())
            tty.send(click(5, row_of(tty, "✓ read", history=True)))
            tty.wait_frame("a note")
            tty.send(click(5, row_of(tty, "✓ edit", history=True)))
            tty.wait_frame("updated")
            self.assertIn("✓ read", tty.painted_rows())
            self.assertIn("✓ edit", tty.painted_rows())
            tty.send(click(3, row_of(tty, "✓ codemode", history=True)))
            tty.wait_frame("✓ codemode")
            self.assertNotIn("a note", tty.painted_rows())
            tty.send("\x0f")
            tty.wait_frame("Program")
            self.assertIn("old.txt", tty.painted_rows())
            self.assertIn("new.txt", tty.painted_rows())
            tty.send("\x0f")
            tty.wait_frame("✓ codemode")
        self.assertEqual(before, len(self.requests))
        self.assertFalse(original.exists())

    def test_inline_script_output_and_keyboard_focus_are_independent(self):
        self.config(toolCallTiming=False, toolCallCollapsedStyle="compact")
        self.scripts = [("codemode", {"code": 'await tools.read({path:"note.txt"}); text("summary only");'})]
        with self.terminal("--no-session", "--approve", "--tools", "+codemode", columns=80) as tty:
            tty.send("start\r")
            tty.wait_frame("Done ✓")
            tty.send("\x1bnJ\r")
            tty.wait_frame("✓ Script output")
            self.assertNotIn("summary only", tty.painted_rows())
            tty.send("J\r")
            tty.wait_frame("a note")
            self.assertIn("Enter collapse", tty.painted_rows())
            tty.send("J\r")
            tty.wait_frame("summary only")
            self.assertIn("a note", tty.painted_rows())
            tty.send("K\x1b")
            tty.wait_frame("Enter expand")
            self.assertNotIn("a note", tty.painted_rows())
            self.assertIn("summary only", tty.painted_rows())
            self.assertIn("Enter expand", tty.painted_rows())
            tty.send("\x1b")
            tty.wait_frame("Enter collapse")
            tty.send("\r")
            tty.wait_frame("✓ codemode")
            self.assertNotIn("summary only", tty.painted_rows())
            tty.send("i")
            tty.wait_editor()

    def test_codemode_source_streams_before_execution(self):
        self.config(toolCallCollapsedStyle="compact")
        next_fragment = threading.Event()
        respond = self.serve_model

        def stream(peer, request):
            if len(self.requests) != 1:
                return respond(peer, request)
            peer.send_response(200)
            peer.send_header("Content-Type", "text/event-stream")
            peer.end_headers()
            peer.chunk({"role": "assistant", "content": ""})
            code = 'const filename = "note.txt";\nreturn await tools.read({path: filename})'
            args = json.dumps({"code": code})
            cut = args.index("return")
            peer.chunk({"tool_calls": [{"index": 0, "id": "script", "type": "function",
                                         "function": {"name": "codemode", "arguments": args[:cut]}}]})
            next_fragment.wait(12)
            peer.chunk({"tool_calls": [{"index": 0, "function": {"arguments": args[cut:-4]}}]})
            self.release.wait(12)
            peer.chunk({"tool_calls": [{"index": 0, "function": {"arguments": args[-4:]}}]})
            peer.chunk({}, "tool_calls")
            peer.wfile.write(b"data: [DONE]\r\n\r\n")

        self.serve_model = stream
        with self.terminal("--no-session", "--approve", "--tools", "+codemode") as tty:
            tty.send("run a script\r")
            try:
                tty.wait('const filename = "note.txt"')
                next_fragment.set()
                tty.wait("return await tools.read")
                self.assertNotIn("Call details are unavailable", shown(tty))
                self.assertNotIn("read note.txt", shown(tty))
            finally:
                next_fragment.set()
                self.release.set()
            tty.wait_frame("Done ✓")
            self.assertIn("✓ codemode 1 read", tty.painted_rows())
            self.assertNotIn("read note.txt", tty.painted_rows())
            tty.send("\x0f")
            tty.wait("✓ read")
            tty.wait("a note")
            self.assertNotIn("Call details are unavailable", shown(tty))

    def test_direct_and_nested_mcp_call_with_progress(self):
        log = self.server("direct")
        self.scripts = [(TOOL, {"key": "note.txt"}),
                        ("codemode", {"code": 'text(await tools.mcp__demo_server__get_one({key:"nested"}))'})]
        with self.terminal("--approve", "--tools", "+codemode", rows=50) as tty:
            tty.send("start\r")
            tty.wait("Done ✓")
            current = shown(tty)
            self.assertIn('⇄ demo_server/get_one key="note.txt"', current)
            self.assertIn("✓ MCP call demo_server / get_one", current)
            self.assertIn("The content", current)
            tty.send("\x0f")
            tty.wait("Arguments")
            tty.wait("nested")
        data = [json.loads(x) for x in log.read_text().splitlines()]
        self.assertEqual(sum(r.get("method") == "tools/call" for r in data), 2)

    def test_replayed_program_cannot_activate_search_or_run(self):
        self.scripts = [("codemode", {"code": 'text(await tools.read({path:"note.txt"})); throw Error("sample failure")'})]
        with self.terminal("--approve", "--tools", "+codemode", rows=50) as tty:
            tty.send("start\r")
            tty.wait("Done ✓")
            self.assertIn("✓ read note.txt", shown(tty))
            self.assertIn("sample failure", shown(tty))
        session, = list((self.agent / "sessions").rglob("*.jsonl"))
        before = len(self.roots)
        (self.cwd / "note.txt").unlink()
        with self.terminal("--approve", "--session", str(session), "--tools", "+codemode") as tty:
            tty.wait("✓ read note.txt")
            tty.send("\x0f")
            tty.wait("Program")
            tty.wait("└─ ✓ read note.txt")
            self.assertNotIn("Tool calls before the error", shown(tty))
            self.assertNotIn("No such file", shown(tty))
        self.assertEqual(len(self.roots), before)


if __name__ == "__main__":
    unittest.main()
