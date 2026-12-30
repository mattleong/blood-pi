"""Leader shortcuts in Normal mode, with an unsent draft and a real PTY."""
import json
import unittest

from cli import Harness
from preview_cosmic_reference import fixture
import terminal


ESC = "\x1b[27u"
NORMAL = " Normal   "


class LeaderBindings(Harness):
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        self.bindings = self.agent / "keybindings.json"
        self.session = fixture(self, [])

    def reader(self, settings, width=38):
        self.bindings.write_text(json.dumps(settings))
        return self.terminal("--approve", "--session", str(self.session), columns=width,
                             rows=24 if width == 38 else 28, ready="End of items")

    def test_resolved_leader_is_literal_in_drafts_and_search_and_uses_local_selector_keys(self):
        for width, key, trigger, label in (
            (38, None, " ", "Space actions"),
            (38, ",", ",", ", actions"),
            (104, "ctrl+space", "\x00", "Ctrl+Space actions"),
            (104, "ctrl+space", "\x1b[32;5u", "Ctrl+Space actions"),
        ):
            settings = {"leader.agents": "?", "leader.shortcuts": "h"}
            if key is not None:
                settings["app.leader"] = key
            with self.subTest(width=width, trigger=trigger), self.reader(settings, width) as tty:
                tty.send("kept, drft\x1b[D\x1b[D")
                tty.wait_frame("› kept, drft")
                tty.send("\x1bn")
                tty.wait_frame(NORMAL)
                self.assertIn(label, tty.painted_rows())
                tty.send("/look, here")
                tty.wait_frame("look, here")
                tty.send(ESC)
                tty.wait_frame(NORMAL)
                tty.send(trigger)
                tty.wait_frame("Esc close")
                self.assertNotIn(label, tty.painted_rows())
                for action in ("Agents", "Conversation", "Settings", "Shortcuts"):
                    self.assertIn(action, tty.painted_rows())
                # The Normal help key becomes a direct group selector.
                tty.send("?")
                tty.wait_frame("Esc back")
                self.assertNotIn(label, tty.painted_rows())
                for action in ("Dashboard", "Profiles", "All work"):
                    self.assertIn(action, tty.painted_rows())
                tty.send("\x7f")
                tty.wait_frame("Esc close")
                tty.send(ESC)
                tty.until(lambda: "Esc close" not in tty.painted_rows(), "leader dismissed")
                self.assertIn(NORMAL, tty.painted_rows())
                self.assertIn(label, tty.painted_rows())
                tty.send("ia")
                tty.wait_frame("› kept, draft")
                tty.send("\x03")
                tty.wait_editor(24 if width == 38 else 28)
        self.assertFalse(self.requests)

    def test_disabled_or_conflicting_leader_never_displaces_a_normal_action(self):
        for binding in ([], "i", "ctrl+space"):
            settings = {"app.leader": binding, "app.palette": "ctrl+space"}
            with self.subTest(binding=binding), self.reader(settings) as tty:
                tty.send("drft\x1b[D\x1b[D\x1bn")
                tty.wait_frame(NORMAL)
                self.assertNotIn("Space actions", tty.painted_rows())
                tty.send("\x1b[32;5u")
                tty.wait_frame("Command palette")
                tty.send(ESC)
                tty.wait_frame(NORMAL)
                tty.send(" ia")
                tty.wait_frame("› draft")
                tty.send("\x03")
                tty.wait_editor(24)
        self.assertFalse(self.requests)


if __name__ == "__main__":
    unittest.main()
