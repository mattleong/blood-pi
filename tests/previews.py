"""Exercise execution, saved receipts and actual terminal frame composition."""

import json
import os
from pathlib import Path
import sys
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
        local = self.cwd / ".blood-pi"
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
