"""Drive the native flipbook with a private terminal, local files and restored tools."""
import base64
import json
import re

import attachments
from cli import Harness
from interaction import click, drop, row_of
from preview_cosmic_reference import fixture
from questionnaires import request
import subagents
import terminal


class Comparison(Harness):
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        self.env["VAMPYRE_IMAGE_PROTOCOL"] = "kitty"
        self.a = self.cwd / "before 1.png"
        self.b = self.cwd / "after.bmp"
        self.a.write_bytes(attachments.tile())
        self.b.write_bytes(attachments.bitmap())
        self.command = '/compare "before 1.png" after.bmp'

    def test_press_release_pin_repeat_synchronized_zoom_and_mouse(self):
        self.settings({"reducedMotion": True})  # Keep welcome PNGs out of the Kitty transfer count.
        with self.terminal("--no-session", columns=104) as tty:
            tty.send(self.command + "\r")
            tty.wait("\x1b[>11u")
            tty.wait("Compare  after.bmp")
            tty.wait("64×32 → 1×1")
            tty.wait("2,048 pixels changed")
            tty.wait("\x1b_Ga=p")
            tty.send("\x1b[32;1:1u")
            tty.wait("Compare  before 1.png")
            tty.wait("Space held")
            tty.wait("Release to return to After")
            tty.wait("\x1b_Ga=p")
            tty.send("\x1b[32;1:2u\x1b[32;1:3u")
            tty.wait("Compare  after.bmp")
            tty.wait("Hold Space")
            tty.wait("\x1b_Ga=p")
            # One upload per side. Flips from here only swap placements.
            self.assertEqual(tty.log.count(b"\x1b_Ga=t,"), 2)
            tty.send("\x1b[<0;50;12M")
            tty.wait("Compare  before 1.png")
            tty.wait("Release to return to After")
            tty.send("\x1b[<0;1;1m")
            tty.wait("Compare  after.bmp")
            tty.send("h")
            tty.wait("Compare  before 1.png")
            tty.send("l")
            tty.wait("Compare  after.bmp")
            tty.send("+")
            tty.wait("2×")
            tty.wait("Drag, arrows or HJKL to pan")
            tty.send("H")
            # With the 1x1 image in the top left, both central crops are
            # transparent. The origin moves even when no upload is needed.
            tty.wait("x 10  y 8")
            tty.send("d")
            tty.wait("Diff [✓]")
            tty.send("0")
            tty.wait("Fit")
            tty.wait("\x1b_Ga=p")
            tty.send(" ")
            tty.wait("Compare  before 1.png")
            tty.wait("Space toggle")
            tty.send("\x1b[32;1:1u")
            tty.wait("Compare  after.bmp")
            tty.wait("Release to return to Before")
            tty.send("\x1b[O")
            tty.wait("Compare  before 1.png")
            tty.send(drop("unsent text") + "\x1b[32;1:3uq")
            tty.wait("\x1b[<u")
            tty.wait_editor()
            self.assertIn(b"a=d,d=I", tty.log[tty.start:])
            tty.send("fresh\r")
            tty.wait("Done ✓")
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.requests[0][2]["messages"][-1]["content"][0]["text"], "fresh")
        self.assertEqual(self.a.read_bytes(), attachments.tile())
        self.assertEqual(self.b.read_bytes(), attachments.bitmap())

    def test_dropped_pair_hit_target_on_phone_preserves_caret_and_originals(self):
        with self.terminal("--no-session", columns=38, rows=24, model="lab/demo-alpha") as tty:
            tty.send("check!" + "\x1b[D" + drop(f"'{self.a}' '{self.b}'"))
            tty.wait("Image 2")
            tty.send("\x1ba")
            y = row_of(tty, "c compare")
            tty.send(click(10, y))
            tty.wait("Compare  after.bmp")
            tty.wait("Space flip")
            tty.wait("pixels changed")
            tty.send("d")
            tty.wait("d Diff ✓")
            tty.send(click(2, 23))
            tty.wait("Compare  before 1.png")
            tty.resize(12, 4)
            tty.wait("Resize")
            tty.resize(90, 28)
            tty.wait("Compare  before 1.png")
            tty.send(click(89, 1))
            tty.wait("c compare")
            tty.send("c")
            tty.wait("Compare  after.bmp")
            tty.send("\x1b")
            tty.wait("c compare")
            self.assertFalse(self.requests)
            tty.send("i both\r")
            tty.wait("Done ✓")
        content = self.requests[0][2]["messages"][-1]["content"]
        self.assertEqual(content[0]["text"].splitlines()[0], "check both!")
        self.assertEqual(base64.b64decode(content[1]["image_url"]["url"].split(",")[1]), attachments.tile())
        self.assertEqual(self.requests[0][2]["messages"][-1]["role"], "user")

    def test_pair_navigation_recovers_from_corrupt_and_missing_files(self):
        (self.cwd / "bad.png").write_bytes(b"not a PNG")
        with self.terminal("--no-session") as tty:
            tty.send(self.command + ' bad.png after.bmp missing.png after.bmp "before 1.png" "before 1.png"\r')
            tty.wait("1/4")
            tty.send("j")
            tty.wait("Unable to decode")
            tty.send("j")
            tty.wait("Cannot read comparison")
            tty.send("j")
            tty.wait("Identical")
            tty.send("j")
            tty.wait("1/4")
            tty.send("k")
            tty.wait("4/4")
            tty.send("q")
            tty.wait_editor()
            tty.send("/compare after.bmp\r")
            tty.wait("Choose pairs")
            self.assertFalse(self.requests)

    def test_phone_change_count_keeps_flip_zoom_and_back_targets(self):
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send(self.command + "\r")
            tty.wait("Space flip   Esc back   h/l to pin")
            tty.wait("Before    After   d Diff")
            tty.wait("− Fit +")
            tty.wait("2,048 pixels changed")
            # Only the two shaded buttons on the last row act on taps.
            # Touching the keyboard hint must leave After pinned.
            tty.send(click(30, 24) + click(2, 23))
            tty.wait("Compare  before 1.png")
            tty.send(click(14, 23))
            tty.wait("Compare  after.bmp")
            tty.send(click(21, 23))
            tty.wait("d Diff ✓")
            tty.send(click(37, 23))
            tty.wait("2×")
            tty.wait("0 fit")
            tty.wait("Δ 2,048 px")
            tty.wait("Center")
            tty.wait("Space flip   Esc back  Drag or HJKL")
            # A stationary press peeks. Moving by half of the image's
            # 36 columns and four of its nine rows pans the pinned side.
            tty.send("\x1b[<0;28;14M")
            tty.wait("Compare  before 1.png")
            tty.wait("Release to return to After")
            tty.send("\x1b[<32;10;10M\x1b[<0;10;10m")
            tty.wait("Compare  after.bmp")
            tty.wait("x 32  y 15")
            tty.wait("Lower right")
            tty.send(click(32, 22))
            tty.wait("− Fit +")
            tty.send(click(37, 23))
            tty.wait("Center")
            tty.send(click(3, 24))
            tty.wait("Compare  before 1.png")
            tty.send("\x1b[32;1:1u")
            tty.wait("Release to return to Before")
            tty.send("\x1b[32;1:3u")
            tty.wait("Hold Space   Esc back")
            tty.wait("Δ 2,048 px")
            tty.send(click(31, 23))
            tty.wait("− Fit +")
            tty.wait("2,048 pixels changed")
            tty.send(click(16, 24))
            tty.wait_editor(24)
        self.assertFalse(self.requests)

    def test_phone_draft_zoom_click_pan_and_escape_keep_original_and_caret(self):
        with self.terminal("--no-session", columns=38, rows=24, model="lab/demo-alpha") as tty:
            tty.send("check!\x1b[D" + drop(f"'{self.a}'"))
            tty.wait("Image 1")
            tty.send("\x1ba")
            y = row_of(tty, "z zoom")
            tty.send(click(4, y))
            tty.wait("Preview  before 1.png")
            tty.wait("2×")
            tty.wait("Esc back  Drag or hjkl to pan  0 fit")
            tty.wait("Zoom  − 2×  +")
            tty.wait("0 fit")
            tty.wait("Upper left")
            tty.wait("━" * 18 + "┄" * 18)
            tty.wait("┃")
            tty.wait("┊")
            self.assertNotIn(b"\x1b[>11u", tty.log[tty.start:])
            tty.send("l")
            tty.wait("x 6  y 0")
            tty.wait("┄" * 3 + "━" * 18 + "┄" * 15)
            tty.send("\x1b[B")
            tty.wait("x 6  y 3")
            tty.wait("┃")
            tty.send("\x1b[<0;30;14M\x1b[<32;12;10M\x1b[<0;12;10m")
            tty.wait("x 22  y 10")
            # Tap the far left of the horizontal rail, then the bottom
            # of the vertical rail. Both are outside the raster.
            tty.send(click(2, 17))
            tty.wait("x 0  y 10")
            tty.send(click(38, 16))
            tty.wait("x 0  y 16")
            tty.wait("Lower left")
            tty.send("+")
            tty.wait("4×")
            tty.send(click(32, 24))
            tty.wait("− Fit +")
            tty.send(drop("ignored") + " dcx\r\x1b")
            tty.wait("z zoom")
            tty.wait("▼")
            tty.send("z")
            tty.wait("x 0  y 0")
            tty.send("\x1b")
            tty.wait("z zoom")
            self.assertFalse(self.requests)
            tty.send("i?\r")
            tty.wait("Done ✓")
        text, image = self.requests[0][2]["messages"][-1]["content"]
        self.assertEqual(text["text"], "check?!")
        self.assertEqual(base64.b64decode(image["image_url"]["url"].split(",")[1]), attachments.tile())

    def test_full_height_attachment_track_follows_pan_and_moves_back_on_resize(self):
        with self.terminal("--no-session", columns=38, rows=24, model="lab/demo-alpha") as tty:
            tty.send(drop(f"'{self.a}'"))
            tty.wait("Image 1")
            tty.send("\x1ba")
            tty.wait("z zoom")
            tty.send("z")
            tty.wait("━" * 18 + "┄" * 18)
            # Eight picture rows fill this window without a lower margin.
            tty.resize(38, 11)
            tty.wait("Upper left  ━━━━━┄┄┄┄┄ Zoom")
            tty.send("l")
            tty.wait("x 6  y 0")
            tty.wait("Upper left  ┄━━━━━┄┄┄┄ Zoom")
            tty.send(click(23, 10))
            tty.wait("x 32  y 0")
            tty.wait("Upper right ┄┄┄┄┄━━━━━ Zoom")
            tty.send("\x1b[<0;22;10M\x1b[<32;14;10M\x1b[<0;14;10m")
            tty.wait("x 0  y 0")
            tty.resize(38, 24)
            tty.wait("━" * 18 + "┄" * 18)
            tty.send(click(37, 23))
            tty.wait("4×")
            tty.send("\x1b")
            tty.wait("z zoom")
            tty.send("x")
        self.assertFalse(self.requests)

    def test_draft_zoom_preserves_remapped_cancel_and_skips_text_terminals(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"tui.select.cancel": "z"}))
        for protocol in ("iterm2", "none"):
            self.env["VAMPYRE_IMAGE_PROTOCOL"] = protocol
            with self.terminal("--no-session", columns=104, model="lab/demo-alpha") as tty:
                tty.send("draft" + drop(f"'{self.a}'"))
                tty.wait("Image 1")
                tty.send("\x1ba")
                tty.wait("x remove")
                if protocol == "iterm2":
                    tty.wait("+ zoom")
                    tty.send("+")
                    tty.wait("Preview  before 1.png")
                    tty.wait("File=inline=1")
                    tty.send("z")
                    tty.wait("+ zoom")
                else:
                    self.assertNotIn(b" zoom", tty.log[tty.start:])
                tty.send("z")
                tty.wait("Image 1")
                tty.send("\x03")
        self.assertFalse(self.requests)

    def test_remapped_back_and_emergency_escape_including_small_windows(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"tui.select.cancel": "ctrl+t"}))
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            for action in ("\x14", "\x1b", click(23, 24)):
                tty.send(self.command + "\r")
                tty.wait("Space flip   Ctrl+T back")
                if action == "\x14":
                    tty.resize(12, 4)
                    tty.wait("Resize")
                    tty.wait("Ctrl+T back")
                    tty.resize(38, 24)
                    tty.wait("Ctrl+T back")
                    tty.send("+")
                    tty.wait("Ctrl+T back   HJKL pan")
                tty.send(action)
                tty.wait_editor(24)
        self.assertFalse(self.requests)

    def test_restored_results_keep_occurrence_order_and_palette_keeps_draft(self):
        def result(data, mime):
            image = dict(type="image", mimeType=mime, data=base64.b64encode(data).decode("ascii"))
            return ("read", {"path": "demo"}, "Screenshot", None, False, image)

        a = result(attachments.tile(), "image/png")
        b = result(attachments.bitmap(), "image/bmp")
        log = fixture(self, [a, a, a, b])
        with self.terminal("--session", str(log), "--approve", ready="End of items") as tty:
            tty.send("draft\x1bnc")
            tty.wait("2/2")
            tty.wait("2,048 pixels changed")
            tty.send("k")
            tty.wait("Identical")
            tty.send("q")
            tty.wait_frame(" Normal   ")
            tty.send("i\x12compare")
            tty.wait("/compare")
            tty.send("\r")
            tty.wait("Compare  Result 2")
            tty.send("q")
            tty.wait("draft")
            tty.send("\x15")
        self.assertFalse(self.requests)

    def test_command_with_pending_images_is_local_and_does_not_drop_them(self):
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            tty.send(drop(f"'{self.a}' '{self.a}'"))
            tty.wait("Image 2")
            tty.send("/compare\r")
            tty.wait("Identical")
            tty.send("q")
            tty.wait("Image 2")
            self.assertFalse(self.requests)
            tty.send("keep both\r")
            tty.wait("Done ✓")
        text, a, b = self.requests[0][2]["messages"][-1]["content"]
        self.assertEqual(text["text"], "keep both")
        self.assertEqual(a, b)

    def test_clicking_an_earlier_screenshot_selects_its_pair_even_with_other_images_in_the_draft(self):
        def shot(path, mime):
            image = dict(type="image", mimeType=mime, data=base64.b64encode(path.read_bytes()).decode("ascii"))
            return "read", {"path": path.name}, "Shot", None, False, image

        self.settings({"terminal": {"imageWidthCells": 10}})
        original = shot(self.a, "image/png")
        different = shot(self.b, "image/bmp")
        log = fixture(self, [original, original, original, different])
        with self.terminal("--session", str(log), "--approve", rows=72, ready="End of items") as tty:
            tty.send("draft" + drop(f"'{self.a}'"))
            tty.wait("Image 1")
            # The same bitmap is placed three times. The third placement
            # belongs to a different pair than the first two.
            pattern = rb"\x1b\[(\d+);(\d+)H(?:\x1b_Ga=t,[^\x1b]+\x1b\\)?\x1b_Ga=p,i=\d+,p=(\d+),"
            positions = {int(n): (int(x), int(y)) for y, x, n in re.findall(pattern, tty.log)}
            self.assertIn(3, positions)
            tty.send(click(*positions[2]))
            tty.wait("1/2")
            tty.wait("Identical")
            tty.send("q")
            tty.wait("draft")
            tty.send(click(*positions[3]))
            tty.wait("2/2")
            tty.wait("2,048 pixels changed")
            tty.send("q")
            tty.wait("Image 1")
            tty.send("\x03")
        self.assertFalse(self.requests)

    def test_iterm_displays_one_image_and_non_image_terminals_give_local_guidance(self):
        self.env["VAMPYRE_IMAGE_PROTOCOL"] = "iterm2"
        with self.terminal("--no-session") as tty:
            tty.send(self.command + "\r")
            tty.wait("\x1b]1337;File=inline=1")
            tty.send("h")
            tty.wait("Compare  before 1.png")
            tty.wait("\x1b]1337;File=inline=1")
            self.assertFalse(re.search(rb"\x1b_Ga=", tty.log))
            tty.send("q")
            tty.wait_editor()
        self.env["VAMPYRE_IMAGE_PROTOCOL"] = "none"
        with self.terminal("--no-session") as tty:
            tty.send(self.command + "\r")
            tty.wait("Kitty or iTerm")
            self.assertNotIn(b"\x1b[>11u", tty.log)
        self.assertFalse(self.requests)


class InterruptedComparison(subagents.Tree):
    terminal = terminal.TerminalTests.terminal

    def test_a_form_can_consume_space_up_without_leaving_the_viewer_stuck(self):
        def ask(peer, req):
            self.arrived.set()
            self.release.wait(10)
            return "ask_user", request()

        self.scripts = [ask]
        self.env["VAMPYRE_IMAGE_PROTOCOL"] = "kitty"
        (self.cwd / "early.png").write_bytes(attachments.tile())
        (self.cwd / "late.bmp").write_bytes(attachments.bitmap())
        with self.terminal("--no-session", "--approve", columns=104) as tty:
            tty.send("ask about the branch\r")
            self.assertTrue(self.arrived.wait(3))
            tty.send("/compare early.png late.bmp\r")
            tty.wait("Compare  late.bmp")
            tty.send("+\x1b[32;1:1u")
            tty.wait("Compare  early.png")
            tty.wait("2×")
            self.release.set()
            tty.wait("Which branch?")
            tty.wait("\x1b[<u")
            tty.send("\x1b[32;1:3u2\r")
            tty.wait("Compare  late.bmp")
            tty.wait("2×")
            tty.wait("\x1b[>11u")
            tty.send("q")
            tty.wait("Done ✓")
            self.assertIn("dev (Dev)", subagents.content(self.roots[-1]))
            self.assertNotIn("/compare", subagents.content(self.roots[-1]))
