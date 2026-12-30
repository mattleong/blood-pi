"""Keyboard-only transcript selections with a private clipboard and loopback model."""

import json
import os
import unittest

import subagents
import terminal
from cli import Harness


def private_clipboard(case):
    target = case.dir / "pbcopy"
    target.write_text('#!/bin/sh\ncat > "$HOME/copied"\n')
    target.chmod(0o700)
    (case.dir / "wl-copy").symlink_to(target)
    case.env.update(PATH=str(case.dir) + os.pathsep + case.env["PATH"], WAYLAND_DISPLAY="fixture")
    return case.home / "copied"


class Visual(Harness):
    terminal = terminal.TerminalTests.terminal

    def serve_model(self, peer, request):
        peer.send_response(200)
        peer.send_header("Content-Type", "text/event-stream")
        peer.end_headers()
        if self.pause:
            peer.chunk({"role": "assistant", "content": "Partial"})
            self.release.wait(7)
            peer.chunk({"content": " answer"})
        else:
            peer.chunk({"role": "assistant", "content": "**Alpha**\nBeta 猫👩‍💻\n[Omega](https://example.org)"})
        peer.chunk({}, "stop")

    def test_copy_and_quote_uses_plain_text_in_transcript_order(self):
        copied = private_clipboard(self)
        with self.terminal("--no-session") as tty:
            tty.send("prompt\r")
            tty.wait("Omega")
            tty.send("draft\x1bnv")
            tty.wait("Normal › Select")
            tty.wait("Enter quote")
            tty.send("kkjy")
            tty.wait("Copied")
            self.assertEqual(copied.read_text(), "Beta 猫👩‍💻\nOmega (https://example.org)")
            tty.send("Gvkk\r\x1b[13;1:2u")  # A held Enter must not submit the freshly quoted draft.
            tty.wait("> Alpha")
            self.assertEqual(len(self.requests), 1)
            tty.send("follow-up\r")
            tty.until(lambda: len(self.requests) == 2, "quoted follow-up")
            tty.wait("Omega")
        self.assertEqual(self.requests[-1][2]["messages"][-1]["content"][0]["text"],
                         "draft\n> Alpha\n> Beta 猫👩‍💻\n> Omega (https://example.org)\nfollow-up")

    def test_narrow_guide_and_escape_preserve_draft(self):
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("prompt\r")
            tty.wait("Omega")
            tty.send("left right\x1b[D\x1bn?")
            tty.wait("v select")
            tty.send("v")
            for hint in ("Normal › Select", "y copy", "Enter quote", "j/k extend", "Esc Normal", "? more"):
                tty.wait(hint)
            tty.send("k")
            tty.wait("Enter quote 2 rows")
            tty.send("?")
            tty.wait("gg/G ends")
            tty.wait("Esc back")
            tty.wait("? less")
            tty.send("\x1b")
            tty.wait("Enter quote 2 rows")
            tty.send("\x1b[A\x1b[B\x17\x1b[200~replace\x1b[201~\x1b")
            tty.wait("NORMAL")
            self.assertEqual(len(self.requests), 1)
            tty.send("i!\r")
            tty.until(lambda: len(self.requests) == 2, "original draft")
            tty.wait("Omega")
        self.assertEqual(self.requests[-1][2]["messages"][-1]["content"][0]["text"], "left righ!t")

    def test_visual_edit_returns_to_original_caret_without_quoting(self):
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("prompt\r")
            tty.wait("Omega")
            tty.send("draft!\x1b[D\x1bnv")
            tty.wait("Esc Normal")
            tty.send("ki\x1b[13;1:2u kept")
            tty.wait("draft kept!")
            self.assertEqual(len(self.requests), 1)
            tty.send("\x15\x0b")

    def test_changing_stream_requires_reselection(self):
        with self.terminal("--no-session") as tty:
            self.pause = True
            tty.send("prompt\r")
            tty.wait("Partial")
            tty.send("draft\x1bnv")
            tty.wait("Normal › Select")
            tty.send("\x1b")
            tty.wait("NORMAL")
            tty.send("v")
            tty.wait("Normal › Select")
            self.release.set()
            tty.wait("Partial answer")
            tty.send("\r")
            tty.wait("Text changed")
            self.assertEqual(len(self.requests), 1)
            tty.send("v\r")
            tty.wait("> Partial answer")
            tty.send("\x03")


class AgentVisual(subagents.Tree):
    terminal = terminal.TerminalTests.terminal

    def test_copy_and_quote_into_subagent_reply(self):
        copied = private_clipboard(self)
        self.settings({"theme": "cosmic", "terminal": {"trueColor": True}})
        self.scripts = [subagents.start(subagents.launch(name="Inspector"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which branch?"}), None]
        with self.terminal("--no-session", "--approve", rows=52) as tty:
            tty.send("investigate\r")
            tty.wait("Which branch?")
            tty.send("/subagents\r")
            tty.wait("Inspector")
            tty.send("o")
            tty.wait("Enter reply")
            tty.send("draft\x1bnv")
            tty.wait("Normal › Select")
            tty.send("i\x1b[13;1:2u kept")
            tty.wait("draft kept")
            self.assertFalse(any("Parent reply:" in subagents.content(child) for child in self.children))
            tty.send("\x17\x7f\x1bnv")
            tty.wait("Normal › Select")
            tty.send("y")
            tty.wait("Copied")
            tty.wait("\x1b[0;1m\x1b[48;")
            text = copied.read_text()
            self.assertTrue(text.strip())
            self.assertNotIn("\x1b", text)
            tty.send("Gv\r")
            tty.wait("> " + text)
            self.assertEqual(len(self.children), 1)
            tty.send("trunk\r")
            tty.wait("completed")
            expected = json.dumps("Parent reply: draft\n> " + text + "\ntrunk", ensure_ascii=False)
            self.assertIn(expected[1:-1], subagents.content(self.children[-1]))
            tty.send("\x1b")
            tty.wait("Agents")
            tty.send("q")
            tty.wait("Done ✓")


if __name__ == "__main__":
    unittest.main(verbosity=2)
