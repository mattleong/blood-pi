"""Exercise first-response animation on the real terminal with a local provider."""

import re
import unittest

import terminal
from interaction import hover, row_of
from subagents import Tree, launch, start


# The bright tip is bold. Model names, inline code and other bold text
# cannot satisfy this match unless they consist entirely of border glyphs.
TIP = re.compile(r"\x1b\[1m([─│╭╮╰╯ ]+)\x1b\[22m")


def tips(tty):
    return "".join(TIP.findall(tty.log[tty.start:].decode("utf-8", "replace"))).replace(" ", "")


class ComposerPulse(Tree):
    terminal = terminal.TerminalTests.terminal

    def test_fast_completion_keeps_painting_after_the_model_is_done(self):
        for width in (38, 104):
            with self.subTest(columns=width), self.terminal(
                    "--no-session", "--use-theme", "cosmic", columns=width, rows=24) as tty:
                tty.send("answer\r")
                tty.wait("Done ✓")
                # No more tokens or keystrokes to wake the editor.
                tty.until(lambda: "│" in tips(tty) and "╰" in tips(tty), "pulse down the side and along the bottom")
                self.assertIn("╭", tips(tty))
                tty.send("draft")
                tty.wait("draft")
                tty.send("\x03")
                tty.wait_editor(24)

    def test_hovering_the_model_survives_color_changes_on_the_border(self):
        with self.terminal("--no-session", "--use-theme", "cosmic", columns=104) as tty:
            tty.send("answer\r")
            tty.wait("Done ✓")
            tty.send(hover(5, row_of(tty, "demo", history=True)))
            preview = row_of(tty, "Max output")
            tty.until(lambda: "╰" in tips(tty), "pulse passing the model tooltip")
            tty.send("\x1b")
            # The card must still be up for Escape to erase its last row.
            tty.wait(f"\x1b[{preview};1H\x1b[2K")
            self.assertNotIn(b"Max output", tty.log[tty.start:])

    def test_no_motion_without_color_or_a_visible_rounded_frame(self):
        for mode in ("reduced", "uncolored", "single"):
            self.settings({"reducedMotion": mode == "reduced"})
            if mode == "uncolored":
                self.env["NO_COLOR"] = "1"
            else:
                self.env.pop("NO_COLOR", None)
            self.configure("cosmic-ui", {"footer": {"layout": "single" if mode == "single" else "rounded"}})
            with self.subTest(mode=mode), self.terminal("--no-session", "--use-theme", "cosmic") as tty:
                tty.send("answer\r")
                tty.wait("Done ✓")
                tty.wait_editor()
                self.assertEqual(tips(tty), "")

    def test_fresh_subagent_reply_animates_in_its_open_viewer(self):
        self.wait_children = True
        self.scripts = [start(launch(name="Scout"))]
        with self.terminal("--no-session", "--approve", "--use-theme", "cosmic", columns=104) as tty:
            tty.send("launch\r")
            tty.wait("Done ✓")
            self.assertTrue(self.arrived.wait(3))
            tty.send("/subagents\r")
            tty.wait("Agents › Scout")
            tty.send("\r")
            tty.wait_frame("Esc Normal")
            self.assertNotIn("Enter send", tty.painted_rows())
            tty.start = len(tty.log)
            self.release.set()
            tty.wait("Enter resume")
            tty.until(lambda: "╭" in tips(tty) and "│" in tips(tty), "agent reply pulse")
            tty.send("\x1b")
            tty.wait_frame("Esc Agents")
            tty.send("\x1b")
            tty.wait("Enter open chat")
            tty.send("q")
            tty.wait_editor()


if __name__ == "__main__":
    unittest.main()
