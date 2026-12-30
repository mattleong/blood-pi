"""Exercise the visible and pre-reveal paths through a real terminal."""
import json
import os
import time

from cli import Harness
from interaction import click, label_cell
from preview_cosmic_reference import fixture
import terminal

ESC = "\x1b[27u"
SIZES = [(38, 24), (104, 28)]


def collect(tty, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if tty.ready(max(0, end - time.monotonic()))[0]:
            data = os.read(tty.fd, 65536)
            if not data:
                raise AssertionError("input closed while a prefix was pending")
            tty.log += data


def wait_closed(tty, text="Esc close"):
    tty.until(lambda: text not in tty.painted_rows(), f"dismissal of {text}")


class Leader(Harness):
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        self.session = fixture(self, [])

    def chat(self, width, height):
        return self.terminal("--approve", "--session", str(self.session), columns=width,
                             rows=height, ready="End of items")

    def restore(self, tty, height):
        tty.send("ia")
        tty.wait_frame("kept draft")
        tty.send("\x03")
        tty.wait_editor(height)
        self.assertFalse(self.requests)

    def test_same_batch_shortcuts_do_not_flash_or_change_the_caret(self):
        for width, height in SIZES:
            for escape in [ESC, "\x1b"]:
                with self.subTest(width=width, raw=escape != ESC), self.chat(width, height) as tty:
                    tty.send("kept drft\x1b[D\x1b[D")
                    tty.wait_frame("kept drft")
                    tty.send(escape + " ap")
                    tty.wait_frame("Subagent profiles")
                    collect(tty, .26)
                    stream = terminal.CONTROL.sub(b"", tty.log[tty.start:])
                    self.assertNotIn(b"Esc close", stream)
                    self.assertNotIn(b"Esc back", stream.split(b"Subagent profiles")[0])
                    self.assertNotIn("All actions", tty.painted_rows())
                    tty.send(ESC)
                    tty.wait_frame("Space actions")
                    self.restore(tty, height)

    def test_backtracking_and_taps_leave_the_draft_intact(self):
        for width, height in SIZES:
            with self.subTest(width=width), self.chat(width, height) as tty:
                tty.send("kept drft\x1b[D\x1b[D" + ESC)
                tty.wait_frame("Space actions")
                before = tty.painted_rows().splitlines()
                # The PTY only reports painted rows. Count from the parked
                # draft while the menu fills otherwise blank transcript space.
                row = next(i for i, line in enumerate(before) if "Space actions" in line) - len(before)
                position = label_cell(tty, "Normal", history=True)
                tty.send(" ")
                tty.wait_frame("Esc close")
                root = tty.painted_rows()
                self.assertEqual(root.splitlines()[row].strip(), "Normal")
                self.assertEqual(label_cell(tty, "Normal", history=True), position)
                self.assertEqual(root.splitlines()[row + 1:], before[row + 1:])
                self.assertIn("Conversation", root)
                self.assertIn("kept drft", root)
                self.assertEqual(any("Agents" in s and "Sessions" in s for s in root.splitlines()), width == 104)
                tty.send(click(*label_cell(tty, "Agents", history=True)))
                tty.wait_frame("Esc back")
                self.assertIn("Dashboard", tty.painted_rows())
                self.assertEqual(tty.painted_rows().splitlines()[row].strip(), "Normal")
                tty.send(ESC)
                tty.wait_frame("Esc close")
                self.assertEqual(tty.painted_rows(), root)
                tty.send(click(*label_cell(tty, "Esc close", history=True)))
                wait_closed(tty)
                self.assertEqual(tty.painted_rows().splitlines()[row:], before[row:])
                self.restore(tty, height)

    def test_no_stale_timer_or_input_after_early_cancel(self):
        for width, height in SIZES:
            with self.subTest(width=width), self.chat(width, height) as tty:
                tty.send("kept drft\x1b[D\x1b[D" + ESC)
                tty.wait_frame("Space actions")
                tty.send(" a" + ESC + ESC + " " + ESC + " \x1b[200~aa \x1b[201~")
                collect(tty, .34)
                stream = terminal.CONTROL.sub(b"", tty.log[tty.start:])
                self.assertNotIn(b"Esc back", stream)
                self.assertNotIn(b"Esc close", stream)
                self.assertIn("Space actions", tty.painted_rows())
                self.restore(tty, height)

    def test_the_menu_snapshot_honors_disabled_and_overlapping_selectors(self):
        (self.agent / "keybindings.json").write_text(json.dumps({
            "leader.agents": "p", "leader.agents.profiles": "z", "leader.agents.work": [],
            "leader.agents.settings": "z", "leader.conversation": [],
        }))
        with self.chat(38, 24) as tty:
            tty.send("kept drft\x1b[D\x1b[D" + ESC + " ")
            tty.wait_frame("Esc close")
            for missing in ["Conversation", "All actions"]:
                self.assertNotIn(missing, tty.painted_rows())
            tty.send("p")
            tty.wait_frame("Esc back")
            self.assertIn("z  Profiles", tty.painted_rows())
            self.assertNotIn("All work", tty.painted_rows())
            self.assertNotIn("Agent settings", tty.painted_rows())
            tty.send("z")
            tty.wait_frame("Subagent profiles")
            tty.send(ESC)
            tty.wait_frame("Space actions")
            self.restore(tty, 24)

    def test_picker_space_only_belongs_to_a_list_in_normal(self):
        for width, height in SIZES:
            with self.subTest(width=width), self.chat(width, height) as tty:
                tty.send("kept drft\x1b[D\x1b[D" + ESC + " ,")
                tty.wait_frame("Auto-compact")
                tty.send(" ")
                tty.wait_frame("Search list")
                self.assertNotIn("Dashboard", tty.painted_rows())
                tty.send("/image width")
                tty.wait_frame("image width")
                self.assertNotIn("Search list", tty.painted_rows())
                tty.send(ESC)
                tty.wait_frame("Auto-compact")
                tty.send(ESC)
                tty.wait_frame("Space actions")
                self.restore(tty, height)
