"""Direct actions belong only to the visible, completed answer."""
import json

from cli import Harness
from interaction import click, hover, label_cell
import terminal
import visual_select


class ReplyLinks(Harness):
    terminal = terminal.TerminalTests.terminal
    serve_model = visual_select.Visual.serve_model

    def reveal(self, tty, answer):
        tty.until(lambda: "Esc interrupt" not in tty.painted_rows(), "finished answer")
        self.assertNotIn("Quote reply", tty.painted_rows())
        tty.send(hover(*label_cell(tty, answer, history=True)))
        tty.wait_frame("Quote reply")

    def test_completed_reply_and_first_shortcuts_are_tappable_without_hover(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"app.palette": "ctrl+w"}))
        self.wrapped_reply = "An answer"
        for width in (38, 104):
            with self.subTest(width=width), self.terminal("--no-session", columns=width, rows=24) as tty:
                base = len(self.requests)
                tty.send("question\r")
                tty.wait_frame("Ctrl+W actions")
                self.assertIn("Quote reply · Copy · Select lines", tty.painted_rows())
                self.assertNotIn("Insert", tty.painted_rows())
                self.assertNotIn("Ctrl+R actions", tty.painted_rows())
                hint = "Esc Normal" if width == 38 else "Ctrl+W actions"
                tty.send(click(*label_cell(tty, hint, history=True)))
                tty.wait_frame("Space actions" if width == 38 else "Command palette")
                tty.send("i" if width == 38 else "\x1b[27u")
                tty.wait_frame("Quote reply")
                self.assertNotIn("Esc Normal", tty.painted_rows())
                tty.send(click(*label_cell(tty, "Select lines", history=True)))
                tty.wait_frame(" Select   ")
                self.assertIn("Esc draft", tty.painted_rows())
                self.assertNotIn("Quote reply", tty.painted_rows())
                tty.send("\x1b[27u")
                tty.wait_frame("Quote reply")
                self.assertEqual(len(self.requests), base + 1)

    def test_edit_retires_first_hint_and_ignores_stale_taps_in_same_packet(self):
        self.wrapped_reply = "First reply"
        for label in ("Esc Normal", "Quote reply"):
            with self.subTest(label=label), self.terminal("--no-session", columns=38, rows=24) as tty:
                base = len(self.requests)
                tty.send("question\r")
                tty.wait_frame("Esc Normal")
                x, y = label_cell(tty, label, history=True)
                tty.send("a" + click(x, y) + "bc")
                tty.wait_draft("abc")
                self.assertNotIn("Esc Normal", tty.painted_rows())
                self.assertNotIn("Quote reply", tty.painted_rows())
                self.assertNotIn("> First reply", tty.painted_rows())
                tty.send("\r")
                tty.wait_frame("Quote reply")
                self.assertNotIn("Esc Normal", tty.painted_rows())
                self.assertEqual(len(self.requests), base + 2)
                self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"], "abc")

    def test_select_lines_then_tap_a_wrapped_endpoint_without_entering_browse(self):
        self.wrapped_reply = "Check the operation can be repeated before a retry.\nBeta\nOmega"
        for width in (38, 104):
            with self.subTest(width=width), self.terminal("--no-session", columns=width, rows=24) as tty:
                base = len(self.requests)
                tty.send("question\r")
                tty.wait_frame("Omega")
                tty.send("drft\x1b[D\x1b[D")
                tty.wait_draft("drft")
                self.reveal(tty, "Omega")
                lines = label_cell(tty, "Select lines", history=True)
                self.assertEqual(lines[1], label_cell(tty, "Quote reply", history=True)[1])
                tty.send(click(lines[0] + 11, lines[1]))
                tty.wait_frame(" Select   ")
                self.assertIn("Esc draft", tty.painted_rows())
                self.assertIn("1 line", tty.painted_rows())
                self.assertNotIn("j/k extend", tty.painted_rows())
                self.assertNotIn("Select lines", tty.painted_rows())
                tty.send(click(*label_cell(tty, "retry.", history=True)))
                tty.wait_frame(" 3 lines ")
                tty.send(click(*label_cell(tty, "Beta", history=True)))
                tty.wait_frame(" 2 lines ")
                key = "↵ quote" if width == 38 else "Enter quote"
                tty.send(click(*label_cell(tty, key, history=True)) + "\x1b[13;1:2u")
                tty.wait_frame("> Omega")
                self.assertIn("> Beta", tty.painted_rows())
                self.assertNotIn("> Check", tty.painted_rows())
                self.assertEqual(len(self.requests), base + 1)
                tty.send("\x1fa\r")
                tty.until(lambda: len(self.requests) == base + 2, "explicit submit after one undo")
                self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"], "draft")
                tty.wait("Omega")

    def test_quote_and_copy_the_visible_reply_without_sending_the_draft(self):
        clipboard = visual_select.private_clipboard(self)
        self.wrapped_reply = "One\n\n**Two**"
        for width in (38, 104):
            with self.subTest(width=width), self.terminal("--no-session", columns=width, rows=24) as tty:
                base = len(self.requests)
                tty.send("question\r")
                tty.wait_frame("Two")
                tty.wait_frame("Quote reply")
                quote = label_cell(tty, "Quote reply", history=True)
                copy = label_cell(tty, "Copy", history=True)
                self.assertEqual(quote[1], copy[1])
                self.assertGreater(copy[0], quote[0] + len("Quote reply"))
                tty.send("drft\x1b[D\x1b[D")
                tty.wait_draft("drft")
                self.assertNotIn("Copy · Select lines", tty.painted_rows())
                tty.send(hover(*quote))
                tty.wait_frame("Quote reply")
                tty.send(click(*quote, 8))
                tty.wait("Insert the full Markdown")
                tty.send(click(*copy))
                tty.wait("Copied")
                self.assertEqual(clipboard.read_text(), self.wrapped_reply)
                tty.send(hover(*quote))
                tty.wait_frame("Quote reply")
                tty.send(click(*quote))
                tty.wait_frame("> **Two**")
                self.assertIn("> One", tty.painted_rows())
                self.assertEqual(len(self.requests), base + 1)
                # One undo removes the complete insertion, retaining the caret.
                tty.send("\x1fa\r")
                tty.until(lambda: len(self.requests) == base + 2, "user submit after undo")
                self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"], "draft")
                tty.wait("Two")

    def test_copy_receipt_retires_the_links_and_restores_touch_targets_without_pointer_motion(self):
        clipboard = visual_select.private_clipboard(self)
        self.wrapped_reply = "A short reply"
        for width, reduced in ((38, True), (104, False)):
            self.settings({"reducedMotion": reduced})
            with self.subTest(width=width), self.terminal("--no-session", columns=width, rows=24) as tty:
                base = len(self.requests)
                tty.send("question\r")
                tty.wait_frame("Quote reply")
                quote = label_cell(tty, "Quote reply", history=True)
                tty.send(click(*label_cell(tty, "Copy ·", history=True)))
                tty.wait_frame("Copied")
                self.assertNotIn("Quote reply", tty.painted_rows())
                self.assertEqual(clipboard.read_text(), self.wrapped_reply)
                tty.send(click(*quote))
                tty.until(lambda: "Quote reply" in tty.painted_rows() and "Copied" not in tty.painted_rows(),
                          "reply actions returned after the receipt", timeout=5)
                self.assertNotIn("> A short reply", tty.painted_rows())
                self.assertEqual(quote, label_cell(tty, "Quote reply", history=True))
                tty.send(click(*quote))
                tty.wait_frame("> A short reply")
                self.assertNotIn("Quote reply", tty.painted_rows())
                tty.send("\x1f")
                tty.wait_frame("Quote reply")
                self.assertEqual(len(self.requests), base + 1)

    def test_links_yield_to_transcript_content_and_keyboard_quote_is_still_available(self):
        self.wrapped_reply = "\n".join(f"row {n}" for n in range(1, 13))
        with self.terminal("--no-session", columns=38, rows=32) as tty:
            tty.send("question\r")
            tty.wait_frame("row 12")
            tty.wait_frame("Quote reply")
            tty.send("still editing")
            tty.wait_frame("still editing")
            tty.resize(38, 14)
            tty.until(lambda: "row 12" in tty.painted_rows() and "Quote reply" not in tty.painted_rows(),
                      "last line remains visible when actions no longer fit")
            tty.send("\x12")
            tty.wait_frame("› Quote last reply")
            tty.send("\r")
            tty.wait_frame("> row 12")
            tty.send("\x1f")
            tty.wait_frame("still editing")
            self.assertEqual(len(self.requests), 1)
            tty.send("\x15\x0b")

    def test_incomplete_and_command_drafts_hide_the_action_and_clear_the_hit_target(self):
        self.pause = True
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("question\r")
            tty.wait_frame("Partial")
            self.assertNotIn("Quote reply", tty.painted_rows())
            self.assertNotIn("Select lines", tty.painted_rows())
            self.release.set()
            tty.wait_frame("Partial answer")
            tty.wait_frame("Quote reply")
            target = label_cell(tty, "Quote reply", history=True)
            tty.send("!echo")
            tty.wait_frame("!echo")
            self.assertNotIn("Quote reply", tty.painted_rows())
            tty.send(click(*target) + " safe")
            tty.wait_frame("!echo safe")
            self.assertNotIn("> Partial", tty.painted_rows())
            self.assertEqual(len(self.requests), 1)
            tty.send("\x03")
