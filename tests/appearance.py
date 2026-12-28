"""Automatic theme selection and settings reload with an actual terminal."""
import json
import unittest

import terminal
from cli import Harness


class Appearance(Harness):
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        self.env["COLORFGBG"] = "0;7"
        self.settings({"terminal": {"trueColor": True}, "theme": "dawn/dusk"})
        themes = self.agent / "themes"
        themes.mkdir()
        for name, color in (("dawn", "#765432"), ("dusk", "#123456")):
            (themes / f"{name}.json").write_text(json.dumps({
                "name": name, "colors": {"accent": color, "userMessageBg": color, "thinkingMedium": color}
            }))

    def test_auto_color_reports_repaint_without_typing(self):
        with self.terminal("--no-session", rows=52, columns=112) as tty:
            tty.wait("38;2;118;84;50m")
            self.assertIn(b"\x1b]4;15;?\x07", tty.log)
            self.assertIn(b"\x1b[?2031h", tty.log)
            tty.send("first input\r")
            tty.wait("Done ✓")
            tty.wait("48;2;118;84;50m")
            tty.send("\x1b]11;rgb:0000/8080/0000\x1b\\")
            tty.wait("48;2;18;52;86m")
            tty.send("\x1b[?997;2n")
            tty.wait("\x1b]11;?\x07")
            tty.wait("48;2;118;84;50m")
            tty.send("\x1b]10;#ffffff\x07\x1b]11;#000000\x07\x1b]4;4;rgb:ff/00/00\x1b\\")
            tty.wait("48;2;18;52;86m")
            tty.send("next input\r")
            tty.wait("Done ✓")
        self.assertIn(b"\x1b[?2031l", tty.log)
        self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"], [{"type": "text", "text": "next input"}])

    def test_header_repaints_on_palette_change_while_a_draft_is_open(self):
        with self.terminal("--no-session", rows=52, columns=112) as tty:
            tty.wait("38;2;118;84;50m█")
            tty.send("retain this")
            tty.wait("retain this")
            tty.send("\x1b]11;#000000\x07")
            tty.wait("38;2;18;52;86m█")
            tty.send("\x1b]11;#ffffff\x07")
            tty.wait("38;2;118;84;50m█")
            tty.send(" draft\r")
            tty.wait("Done ✓")
        sent = self.requests[-1][-1]["messages"][-1]["content"]
        self.assertEqual(sent, [{"type": "text", "text": "retain this draft"}])

    def test_explicit_theme_ignores_background_change(self):
        with self.terminal("--no-session", "--use-theme", "dawn") as tty:
            tty.send("\x1b]11;#000000\x07hello\r")
            tty.wait("Done ✓")
            self.assertIn(b"48;2;118;84;50m", tty.log)
            self.assertNotIn(b"48;2;18;52;86m", tty.log)
        self.assertEqual(json.loads((self.agent / "settings.json").read_text())["theme"], "dawn/dusk")

    def test_tool_targets_and_shortcuts_can_override_inline_code(self):
        (self.agent / "themes" / "paper.json").write_text(json.dumps({
            "name": "paper",
            "colors": {"mdCode": "#aabbcc", "toolTarget": "#bbccdd", "uiValue": "#ccddee"},
        }))
        self.tool = ("read", {"path": "note.txt"})
        with self.terminal("--no-session", "--use-theme", "paper", "--approve") as tty:
            tty.send("open `note.txt`\r")
            tty.wait("Done ✓")
            self.assertIn(b"\x1b[38;2;204;221;238mctrl+c/ctrl+d", tty.log)
            self.assertIn(b"\x1b[38;2;170;187;204mnote.txt", tty.log)
            self.assertIn(b"\x1b[38;2;187;204;221mnote.txt", tty.log)

    def test_no_color_keeps_transcript_and_tool_details_readable(self):
        self.env["NO_COLOR"] = "1"
        self.tool = ("read", {"path": "note.txt"})
        with self.terminal("--no-session", "--use-theme", "cosmic", "--approve") as tty:
            tty.send("open **one** file\r")
            tty.wait("Done ✓")
            self.assertIn(b"note.txt", tty.log)
            self.assertNotRegex(tty.log, rb"\x1b\[(?:38|48);")

    def test_code_preview_tracks_theme_unless_syntax_is_explicit(self):
        (self.agent / "themes" / "paper.json").write_text(json.dumps({
            "name": "paper", "appearance": "light", "colors": {"syntaxNumber": "#123456"},
        }))
        (self.cwd / "limits.ts").write_text("const limit = 3600;\n")
        self.tool = ("read", {"path": "limits.ts"})
        for settings, ink in (({}, "18;52;86"), ({"shikiTheme": "github-light"}, "5;80;174")):
            with self.subTest(settings=settings):
                (self.agent / "code-previews.json").write_text(json.dumps(settings))
                with self.terminal("--no-session", "--use-theme", "paper", "--approve") as tty:
                    tty.send("read limits\r")
                    tty.wait("Done ✓")
                    self.assertIn(f"\x1b[38;2;{ink}m3600".encode(), tty.log)

    def test_unavailable_theme_falls_back_and_handles_late_colors(self):
        with self.terminal("--no-session", "--use-theme", "missing", rows=40) as tty:
            tty.wait("Fell back to the system theme")
            tty.send("\x1b]10;#fbf7ea\x07\x1b]11;#101010\x07")
            tty.wait("38;2;161;144;213m")

    def test_invalid_reload_preserves_last_good_settings(self):
        with self.terminal("--no-session", rows=58, columns=112) as tty:
            bad = self.agent / "settings.json"
            bad.write_text("{")
            tty.send("/reload\r")
            tty.wait("settings.json")
            tty.wait("Reloaded skills")
            tty.send("still in dawn\r")
            tty.wait("Done ✓")
            tty.wait("48;2;118;84;50m")
            self.assertEqual(bad.read_text(), "{")
            self.settings({"terminal": {"trueColor": True}, "theme": "dusk"})
            tty.send("/reload\r")
            tty.wait("Reloaded skills")
            tty.wait("48;2;18;52;86m")

    def test_timeouts_and_home_shell(self):
        for key, bad in (("httpIdleTimeoutMs", -1), ("websocketConnectTimeoutMs", "inf")):
            self.settings({key: bad})
            result = self.cli("--no-session", "-p", "hello", ok=False)
            self.assertIn(f"Invalid {key} setting", result.stderr)
        self.assertEqual(self.requests, [])
        shell = self.home / "my shell"
        shell.write_text('#!/bin/bash\necho custom-shell\nexec /bin/bash "$@"\n')
        shell.chmod(0o700)
        self.settings({"httpIdleTimeoutMs": "disabled", "websocketConnectTimeoutMs": "500",
                       "shellPath": "~/my shell"})
        with self.rpc("--no-session") as proc:
            result = proc.call("bash", command="echo here")
            self.assertIn("custom-shell\nhere", result["output"])


if __name__ == "__main__":
    unittest.main()
