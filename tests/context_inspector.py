"""The context inspector reads the projection, never private message text."""
import json
import unittest

from cli import Harness
from preview_cosmic_reference import fixture
import terminal


class ContextInspector(Harness):
    terminal = terminal.TerminalTests.terminal

    def test_usage_sources_and_scroll_return_to_the_draft(self):
        with self.terminal("--no-session", columns=38, rows=24, ready="demo") as tty:
            tty.send("/context\r")
            tty.wait("Estimate")
            tty.wait("By source")
            tty.wait("No older turns to summarize")
            tty.wait("Esc close")
            self.assertNotIn(b"/compact", tty.log[tty.start:])
            self.assertNotIn(b"q/Esc", tty.log[tty.start:])
            tty.send("qhello\r")
            tty.wait("Done ✓")
            tty.wait("100 in")
            tty.send("unfinished\x12")
            tty.wait("Command palette")
            tty.send("context\r")
            tty.wait("Context inspector")
            tty.wait("Provider · 109 / 128,000 tokens")
            tty.wait("Local estimate ·")
            tty.wait("About 4 characters per text token")
            tty.wait("Tool schemas (")
            tty.wait("Largest messages")
            tty.wait("Esc close")
            text = terminal.CONTROL.sub(b"", tty.log[tty.start:])
            self.assertRegex(text, rb"<1% used +127,891 free")
            self.assertNotIn(b"Provider +", text)
            tty.resize(38, 10)
            tty.wait("j/k scroll")
            tty.wait("gg/G ends")
            tty.send("G")
            tty.wait("Reserve 16,384")
            tty.send("gg")
            tty.wait("109 / 128,000 tokens")
            tty.send("h")
            tty.wait("unfinished")
            tty.send("\x03")
        self.assertEqual(len(self.requests), 1)

    def test_remapped_close_and_vim_dismissal_keep_the_draft(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"tui.select.cancel": "ctrl+y"}))
        with self.terminal("--no-session", columns=38, rows=24, ready="demo") as tty:
            tty.send("saved draft")
            tty.wait("saved draft")
            for key in ("\x19", "q", "h"):
                tty.send("\x12")
                tty.wait("Command palette")
                tty.send("context\r")
                tty.wait("Context inspector")
                tty.wait("Ctrl+Y close")
                self.assertNotIn(b"Esc close", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
                tty.send(key)
                tty.wait("saved draft")
            tty.send("\x03")
        self.assertFalse(self.requests)

    def test_hidden_tail_is_counted_but_never_displayed(self):
        log = fixture(self, [])
        rows = [json.loads(line) for line in log.read_text().splitlines()]
        reply = rows[-1]
        reply["message"]["usage"].update(input=95990, output=10, totalTokens=96000)
        rows.append(dict(type="custom_message", id="00000003", parentId=reply["id"],
                         timestamp=reply["timestamp"], customType="fixture", display=False,
                         content="PRIVATE_TAIL" * 8))
        log.write_text("".join(json.dumps(row) + "\n" for row in rows))
        with self.terminal("--session", str(log), columns=104, rows=28, ready="End of items") as tty:
            before = log.read_bytes()
            tty.send("/context\r")
            tty.wait("96,024 / 128,000 tokens")
            tty.wait("75% used")
            tty.wait("Provider + estimate")
            tty.wait("31,976 free")
            tty.wait("Largest messages")
            tty.wait("Esc close")
            self.assertNotIn(b"PRIVATE_TAIL", tty.log)
            tty.send("q")
            tty.wait_editor()
        self.assertFalse(self.requests)
        self.assertEqual(before, log.read_bytes())


if __name__ == "__main__":
    unittest.main()
