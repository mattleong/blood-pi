"""Direct actions belong only to the visible, completed answer."""
from cli import Harness
from interaction import click, hover, label_cell
import terminal
import visual_select


class ReplyLinks(Harness):
    terminal = terminal.TerminalTests.terminal
    serve_model = visual_select.Visual.serve_model

    def test_quote_and_copy_the_visible_reply_without_sending_the_draft(self):
        clipboard = visual_select.private_clipboard(self)
        self.wrapped_reply = "One\n\n**Two**"
        for width in (38, 104):
            with self.subTest(width=width), self.terminal("--no-session", columns=width, rows=24) as tty:
                base = len(self.requests)
                tty.send("question\r")
                tty.wait_frame("Quote reply")
                quote = label_cell(tty, "Quote reply", history=True)
                copy = label_cell(tty, "Copy", history=True)
                self.assertEqual(quote[1], copy[1])
                self.assertGreater(copy[0], quote[0] + len("Quote reply"))
                tty.send("drft\x1b[D\x1b[D")
                tty.wait_frame("Esc browse")
                tty.send(hover(*quote))
                tty.wait("Insert the full Markdown")
                tty.send(click(*copy))
                tty.wait("Copied")
                self.assertEqual(clipboard.read_text(), self.wrapped_reply)
                tty.send(click(*quote))
                tty.wait_frame("> **Two**")
                self.assertIn("> One", tty.painted_rows())
                self.assertEqual(len(self.requests), base + 1)
                # One undo removes the complete insertion, retaining the caret.
                tty.send("\x1fa\r")
                tty.until(lambda: len(self.requests) == base + 2, "user submit after undo")
                self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"], "draft")
                tty.wait("Two")

    def test_links_yield_to_transcript_content_and_keyboard_quote_is_still_available(self):
        self.wrapped_reply = "\n".join(f"row {n}" for n in range(1, 13))
        with self.terminal("--no-session", columns=38, rows=32) as tty:
            tty.send("question\r")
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
            self.release.set()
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
