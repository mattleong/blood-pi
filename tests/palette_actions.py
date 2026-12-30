"""Exercise contextual actions and verify they do not send the draft."""
import json
import sys

import terminal
import visual_select
from cli import Harness


class PaletteActions(Harness):
    terminal = terminal.TerminalTests.terminal
    serve_model = visual_select.Visual.serve_model

    def test_visible_actions_preserve_draft_and_respect_remaps(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"app.navigation": "alt+u"}))
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=24) as tty:
                tty.send("question\r")
                tty.wait("Omega")
                tty.send("draft\x12")
                tty.wait("Command palette")
                tty.send("\t")
                tty.wait("In this chat")
                tty.wait("Find in chat")
                tty.send("quote lines")
                tty.wait("Copy or quote lines")
                tty.wait(("Option" if sys.platform == "darwin" else "Alt") + "+U then v")
                tty.send("\r")
                tty.wait("VISUAL")
                tty.send("kk\r")
                tty.wait("> Alpha")
                tty.wait("draft")
                tty.send("\x12")
                tty.wait("Recent")
                tty.send("jump file")
                tty.wait("Jump to a visible item")
                tty.send("\r")
                tty.wait("Type label")
                tty.send("q")
                tty.wait("NORMAL")
                tty.send("i")
                tty.wait("draft")
                tty.send("\x03")
                tty.wait_editor(24)
        self.assertEqual(len(self.requests), 2)

    def test_search_during_stream_is_immediate_and_preserves_caret(self):
        self.pause = True
        with self.terminal("--no-session") as tty:
            tty.send("question\r")
            tty.wait("Partial")
            tty.send("drft\x1b[D\x1b[D\x12")
            tty.wait("Command palette")
            tty.send("/find in chat\r")
            tty.wait("Find in transcript")
            self.assertFalse(self.release.is_set())
            tty.send("Partial")
            tty.wait("1/1")
            tty.send("\x1b[27u")
            tty.send("a")
            tty.wait("draft")
            self.release.set()
            tty.wait("Partial answer")
            tty.send("\x03")
            tty.wait_editor()
            self.assertNotIn(b"Queued find", tty.log)
        self.assertEqual(len(self.requests), 1)

    def test_shortcut_lookup_during_a_turn_is_read_only_and_preserves_caret(self):
        self.pause = True
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("question\r")
            tty.wait("Partial")
            tty.send("drft\x1b[D\x1b[D\x12")
            tty.wait("Command palette")
            tty.send("hotkeys\r")
            tty.wait("Keyboard Shortcuts")
            tty.send("model selector")
            tty.wait("Open model selector")
            tty.send("\r")
            tty.wait("Command palette")
            tty.wait("hotkeys")
            self.assertFalse(self.release.is_set())
            tty.send("\x1b[27ua")
            tty.wait("draft")
            self.release.set()
            tty.wait("Partial answer")
            tty.send("\x03")
            tty.wait_editor(24)
            self.assertNotIn(b"Queued hotkeys", tty.log)
            self.assertNotIn(b"/login to add providers", tty.log)
        self.assertEqual(len(self.requests), 1)

    def test_no_transcript_actions_for_empty_or_regular_chat(self):
        for mode in ("fullscreen", "regular"):
            with self.subTest(mode=mode), self.terminal("--no-session", mode=mode) as tty:
                if mode == "regular":
                    tty.send("question\r")
                    tty.wait("Omega")
                tty.send("\x12")
                tty.wait("Command palette")
                tty.send("quote lines")
                tty.wait("No matches")
                tty.send("\x1b[27u")
                tty.send("/quit\r")
                tty.shutdown()
        self.assertEqual(len(self.requests), 1)
