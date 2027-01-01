"""Exercise the terminal clipboard path without touching the user's general pasteboard."""
import base64
import json
import os
import time
import subprocess
import sys
import unittest

from cli import ROOT, Harness
import terminal


DARWIN = sys.platform == "darwin"


class PasteTests(Harness):
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        self.env.update(PATH=f"{self.bin}:/usr/bin:/bin", WAYLAND_DISPLAY="fixture")
        self.native = self.home / "response"
        self.plain = self.home / "text"
        self.native.write_text("[]")
        self.plain.write_text("simple paste")
        # Keep all reads and writes inside the test profile.
        self.executable("osascript", 'cat "$HOME/response"')
        self.executable("pbpaste", 'cat "$HOME/text"')
        self.executable("wl-paste", 'case $1 in --no-newline) cat "$HOME/text" ;; *) exit 1 ;; esac')
        for binary in ("pbcopy", "wl-copy"):
            self.executable(binary, 'pwd > "$HOME/location"; cat > "$HOME/copied"')

    def executable(self, name, body):
        program = self.bin / name
        program.write_text(f"#!/bin/sh\n{body}\n")
        program.chmod(0o700)

    def message(self, i=0):
        return self.requests[i][2]["messages"][-1]["content"][0]["text"]

    def test_text_and_right_click_in_order(self):
        self.plain.write_text("日本語 · café\r\nsecond")
        with self.terminal("--no-session") as tty:
            tty.send("A\x16B\r")
            tty.wait_answers(1)
            self.native.write_text(json.dumps(["/tmp/ignore-me"]))
            self.plain.write_text("right click")
            # A blank transcript row pastes plain text. A message row
            # opens the copy/quote menu, and the editor accepts files.
            tty.send("X\x1b[<2;5;12M\x1b[<2;5;12mY\r")
            tty.wait_answers(2)
        self.assertEqual(self.message(), "A日本語 · café\nsecondB")
        self.assertEqual(self.message(1), "Xright clickY")

    @unittest.skipUnless(DARWIN, "macOS file selection")
    def test_file_paths_prevent_image_or_text_fallback(self):
        self.native.write_text(json.dumps(["/tmp/Folder A/猫.txt", "/tmp/$(touch hacked).png"]))
        self.executable("osascript", 'sleep 0.08; cat "$HOME/response"')
        with self.terminal("--no-session") as tty:
            tty.send("確認:END\x1b[D\x1b[D\x1b[D\x16\r")
            tty.wait("Done ✓")
            tty.send("!printf '%s\\n'\x16\r")
            tty.wait("/tmp/Folder A/猫.txt")
            tty.wait("$(touch hacked)")
        self.assertEqual(self.message(), "確認: /tmp/Folder A/猫.txt\n/tmp/$(touch hacked).png END")
        self.assertFalse((self.cwd / "hacked").exists())

    @unittest.skipUnless(DARWIN, "macOS file selection")
    def test_invalid_paths_and_native_errors_never_fall_through(self):
        self.native.write_text(json.dumps(["/tmp/plain", "/tmp/demo\x1b]0;injected\x07"]))
        with self.terminal("--no-session") as tty:
            tty.send("\x16")
            tty.wait("contains control characters")
            self.executable("osascript", "exit 1")
            tty.send("\x16")
            tty.wait("Native clipboard file read failed")
            tty.send("unchanged\r")
            tty.wait("Done ✓")
        self.assertEqual(self.message(), "unchanged")
        self.assertNotIn(b"\x1b]0;injected", tty.log)

    def test_cancel_ends_blocking_helper_and_preserves_next_input(self):
        helper = "osascript" if DARWIN else "wl-paste"
        pid = self.home / "helper"
        self.executable(helper, 'echo $$ > "$HOME/helper"; exec sleep 20')
        with self.terminal("--no-session") as tty:
            tty.send("discard\x16")
            end = time.monotonic() + 3
            while not pid.exists() or not pid.read_text().strip():
                self.assertLess(time.monotonic(), end)
                time.sleep(.01)
            child = int(pid.read_text().strip())
            tty.send("\x03continue\r")
            tty.wait("Done ✓", 2)
            while True:
                try:
                    os.kill(child, 0)
                except ProcessLookupError:
                    break
                self.assertLess(time.monotonic(), end)
                time.sleep(.01)
        self.assertEqual(self.message(), "continue")

    @unittest.skipUnless(DARWIN, "AppKit pasteboard")
    def test_platform_bridge_on_private_named_board(self):
        source = (ROOT / "src/interactive/clipboard/finder.blood").read_text()
        script = source.split('r##"', 1)[1].split('return contentOf(current application', 1)[0]
        self.assertNotIn("generalPasteboard", script)
        script += """
set board to current application's NSPasteboard's pasteboardWithUniqueName()
set absent to contentOf(board)
set bits to current application's NSData's alloc()'s initWithBase64EncodedString:"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=" options:0
board's setData:bits forType:"public.png"
set pix to contentOf(board)
board's clearContents()
set rep to current application's NSBitmapImageRep's imageRepWithData:bits
board's setData:(rep's TIFFRepresentation()) forType:"public.tiff"
set conv to contentOf(board)
board's clearContents()
set fileA to current application's NSURL's fileURLWithPath:"/tmp/Space Oddity ✨.md"
set fileB to current application's NSURL's fileURLWithPath:"/tmp/$()foo.txt"
board's writeObjects:{fileA, fileB}
set found to contentOf(board)
board's releaseGlobally()
return absent & linefeed & pix & linefeed & conv & linefeed & found
"""
        result = subprocess.run(["/usr/bin/osascript"], input=script, text=True, cwd=self.cwd,
                                capture_output=True, check=True, timeout=10)
        empty, png, converted, paths = result.stdout.splitlines()
        self.assertEqual(json.loads(empty), [])
        for image in png, converted:
            self.assertTrue(base64.b64decode(image.removeprefix("image:")).startswith(b"\x89PNG"))
        self.assertEqual(json.loads(paths), ["/tmp/Space Oddity ✨.md", "/tmp/$()foo.txt"])

    def test_remote_copy_emits_exact_payload_and_normal_copy_does_not(self):
        for remote in (False, True):
            with self.subTest(remote=remote):
                self.env["VAMPYRE_CLIPBOARD_OSC52"] = str(int(remote))
                with self.terminal("--no-session") as tty:
                    tty.send("test\r")
                    tty.wait("Done ✓")
                    tty.send("\x18")
                    tty.wait("Copied")
                self.assertEqual((self.home / "copied").read_text(), "Done ✓")
                self.assertEqual((self.home / "location").read_text().strip(), "/")
                encoded = base64.b64encode("Done ✓".encode())
                self.assertEqual(b"\x1b]52;c;" + encoded + b"\x07" in tty.log, remote)

    def test_copy_highlights_only_a_successful_write_then_restores_the_reply(self):
        emphasis = b"\x1b[0;1m\x1b[48;"
        for reduced, fail in ((False, False), (True, False), (False, True)):
            with self.subTest(reduced=reduced, fail=fail):
                self.settings({"theme": "cosmic", "terminal": {"trueColor": True}, "reducedMotion": reduced})
                if fail:
                    for writer in ("pbcopy", "wl-copy"):
                        self.executable(writer, "exit 1")
                with self.terminal("--no-session", "--no-approve") as tty:
                    tty.send("test\r")
                    tty.wait("Done ✓")
                    tty.send("\x18")
                    tty.wait("Clipboard unavailable" if fail else "Copied")
                    if reduced or fail:
                        self.assertNotIn(emphasis, tty.log[tty.start:])
                        continue

                    # A synchronized paint may span several PTY reads. Wait
                    # for the clean repaint without sending another key.
                    def restored():
                        seen = False
                        for frame in tty.log[tty.start:].split(b"\x1b[?2026l")[:-1]:
                            if b"Done" in frame:
                                if emphasis in frame:
                                    seen = True
                                elif seen:
                                    return True
                        return False

                    tty.until(restored, "copy feedback to clear")


if __name__ == "__main__":
    unittest.main(verbosity=2)
