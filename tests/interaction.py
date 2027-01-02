"""Terminal interaction checks with a private clipboard and loopback model."""
import base64
import json
import os
import re
import shlex
import sys
import unittest

import attachments
import clipboard
import terminal
from cli import Harness

ATTACHMENTS_KEY = "Option+A" if sys.platform == "darwin" else "Alt+A"


def label_cell(tty, label, *, history=False):
    """Locate a painted label. Picker control rows use single-cell characters."""
    if not history:
        tty.wait(label)
    paints = re.findall(rb"\x1b\[(\d+);1H\x1b\[2K(.*?)(?=\x1b\[\d+;\d+H|\x1b_G|$)", tty.log, re.S)
    for y, row in reversed(paints):
        before, match, _ = terminal.CONTROL.sub(b"", row).partition(label.encode())
        if match:
            return len(before.decode(errors="replace")) + 1, int(y)
    raise AssertionError(f"no painted row for {label}")


def row_of(tty, label, *, history=False):
    """Find the last absolute screen row painted with a given label."""
    return label_cell(tty, label, history=history)[1]


def click(x, y, button=0):
    return f"\x1b[<{button};{x};{y}M\x1b[<{button};{x};{y}m"


def hover(x, y):
    return f"\x1b[<35;{x};{y}M"


def drop(paths):
    return f"\x1b[200~{paths}\x1b[201~"


class Interaction(Harness):
    terminal = terminal.TerminalTests.terminal
    executable = clipboard.PasteTests.executable

    def setUp(self):
        super().setUp()
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        self.env.update(PATH=f"{self.bin}:/usr/bin:/bin", WAYLAND_DISPLAY="fixture", TERM_PROGRAM="Rex")
        self.executable("osascript", 'printf image:; /usr/bin/base64 < "$HOME/image" | tr -d "\\n"')
        self.executable("wl-paste", 'cat "$HOME/image"')
        for command in ("pbcopy", "wl-copy"):
            self.executable(command, 'cat > "$HOME/copied"')
        self.image = self.home / "image"
        self.image.write_bytes(attachments.tile())

    def content(self, index=0):
        return self.requests[index][2]["messages"][-1]["content"]

    def test_palette_manages_images_without_sending_or_removing_them(self):
        with self.terminal("--no-session", model="lab/demo-alpha", columns=38) as tty:
            tty.send("inspect\x16")
            tty.wait("Image 1")
            tty.send("\x12")
            tty.wait("Command palette")
            tty.send("manage attachments")
            tty.wait("Manage attachments")
            tty.send("\r")
            tty.wait("x remove")
            self.assertFalse(self.requests)
            tty.send("i more\r")
            tty.wait("Done ✓")
        text, image = self.content()
        self.assertIn("inspect more", text["text"])
        self.assertIn("data:image/png", image["image_url"]["url"])

    def test_image_only_submit_and_text_only_model_fallback(self):
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            tty.send("\x16\r")
            tty.wait("Done ✓")
        image = self.content()[-1]
        self.assertEqual(base64.b64decode(image["image_url"]["url"].split(",")[1]), attachments.tile())
        with self.terminal("--no-session") as tty:
            tty.send("inspect\x16")
            tty.wait("Sends as file path")
            self.assertFalse(list(self.dir.rglob("vampyre-clipboard-*")))
            tty.send("\r")
            tty.wait("Done ✓")
        path, = self.dir.rglob("vampyre-clipboard-*.png")
        self.assertEqual(self.content(1)[0]["text"], f"inspect\n{path}")
        self.assertEqual(path.read_bytes(), attachments.tile())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_repeated_paste_resize_keyboard_remove_and_restore_draft(self):
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            tty.send("check\x16")
            tty.wait("PNG 64×32")
            tty.wait("\x1b_Ga=p")
            self.image.write_bytes(attachments.bitmap())
            tty.send("\x16")
            tty.wait("Image 2")
            tty.wait("BMP 1×1")
            tty.send("\x1ba" + "h")
            tty.wait("x remove")
            tty.resize(34, 18)
            tty.wait("1/2")
            tty.wait("Esc edit")
            tty.send("\x1b[3~")
            tty.wait("\x1b_Ga=d")
            tty.send("\x1b")
            tty.wait(f"{ATTACHMENTS_KEY} preview")
            tty.send("\x12")
            tty.wait("Command palette")
            tty.send("\x1b")
            tty.wait("Image 1")
            tty.send(" this\r")
            tty.wait("Done ✓")
        text, image = self.content()
        self.assertIn("check this", text["text"])
        self.assertIn("image/bmp", text["text"])
        self.assertIn("data:image/png", image["image_url"]["url"])

    def test_click_remove_never_edits_or_sends_text(self):
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            tty.send("A界C\x16")
            y = row_of(tty, "Image 1")
            tty.wait("\x1b_Ga=p")
            tty.send(click(19, y))
            tty.wait("\x1b_Ga=d")
            self.assertFalse(self.requests)
            x = row_of(tty, "A界C", history=True)
            tty.send(click(9, x) + "B\r")
            tty.wait("Done ✓")
        self.assertEqual(self.content(), [{"type": "text", "text": "A界BC"}])

    def test_dropped_screenshot_previews_and_sends_the_original(self):
        screenshot = self.cwd / "Screenshot 2026-12-27 at 9.22.16\u202fPM (猫).PNG"
        screenshot.write_bytes(attachments.tile())
        escaped = re.sub(r"([ ()])", r"\\\1", str(screenshot))
        self.image.write_bytes(attachments.bitmap())  # A drop must not consult the clipboard.
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            tty.send("A界C\x1b[D" + drop(escaped + " "))
            row = row_of(tty, "Image 1")
            tty.wait("PNG 64×32")
            tty.send(click(8, row + 1))
            tty.wait("▼")
            self.assertFalse(self.requests)
            screenshot.unlink()
            tty.send("B\r")
            tty.wait("Done ✓")
        text, image = self.content()
        self.assertEqual(text["text"], "A界BC")
        self.assertEqual(base64.b64decode(image["image_url"]["url"].split(",")[1]), attachments.tile())

    def test_batch_drop_and_file_url_are_ordered_before_enter(self):
        first = self.cwd / "it's a screenshot.png"
        first.write_bytes(attachments.tile())
        second = self.cwd / "photo + #2.bmp"
        second.write_bytes(attachments.bitmap())
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            tty.send(drop(shlex.quote(str(first)) + " " + second.as_uri()) + "compare\r")
            tty.wait("Done ✓")
            tty.send(drop(str(first)) + drop(second.as_uri()))
            tty.wait("Image 2")
            tty.send("\x1ba\x1b[3~")
            tty.wait("x remove")
            tty.send("\x1b")
            tty.wait(f"{ATTACHMENTS_KEY} preview")
            tty.send("\r")
            tty.until(lambda: len(self.requests) == 2, "single remaining attachment")
            tty.wait("Done ✓")
        text, a, b = self.content()
        self.assertIn("compare", text["text"])
        self.assertNotIn("screenshot", text["text"])
        self.assertEqual(base64.b64decode(a["image_url"]["url"].split(",")[1]), attachments.tile())
        self.assertIn("data:image/png", b["image_url"]["url"])
        self.assertEqual(self.content(1), [a])

    def test_plain_drop_in_regular_mode_does_not_scan_typed_paths(self):
        pic = self.cwd / "drag me.png"
        pic.write_bytes(attachments.tile())
        with self.terminal("--no-session", mode="regular", columns=256, model="lab/demo-alpha") as tty:
            tty.send(str(pic).replace(" ", "\\ ") + " ")
            tty.wait("PNG 64×32")
            tty.send("review\r")
            tty.wait("Done ✓")
            tty.send("literally ")
            tty.wait("literally")
            tty.send(str(pic)[:-4])
            tty.wait("drag me")
            tty.send(".png\r")
            tty.until(lambda: len(self.requests) == 2, "typed path")
            tty.wait("Done ✓")
        self.assertEqual(len(self.content()), 2)
        self.assertEqual(self.content(1), [{"type": "text", "text": f"literally {pic}"}])

    def test_non_image_and_mixed_drops_preserve_the_original_text(self):
        pic = self.cwd / "tile.png"
        pic.write_bytes(attachments.tile())
        bad = self.cwd / "not a picture.png"
        bad.write_text("actually plain text")
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            for i, source in enumerate([f"{pic} {self.cwd}/note.txt", f"{pic}\n{bad.as_uri()}",
                                        f"see {pic}", f"{pic} and more", f"{pic} /missing.png",
                                        f"https://example.org{pic}", f"file://remote{pic}"]):
                tty.send("text " + drop(source) + "\r")
                tty.until(lambda: len(self.requests) > i, "text fallback")
                tty.wait("Done ✓")
                self.assertEqual(self.content(i), [{"type": "text", "text": "text " + source}])
            tty.send("!printf '%s' " + drop(str(pic)) + "\r")
            tty.wait("tile.png")
        self.assertNotIn(b"Image 1", tty.log)

    def test_drop_requires_regular_files_within_the_image_budget(self):
        fifo = self.cwd / "fifo.png"
        os.mkfifo(fifo)
        directory = self.cwd / "folder.png"
        directory.mkdir()
        large = self.cwd / "large.png"
        with large.open("wb") as file:
            file.write(attachments.tile())
            file.truncate(64 * 1024 * 1024 + 1)
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            for i, path in enumerate([fifo, directory, large]):
                tty.send("check " + drop(str(path)) + "\r")
                tty.until(lambda: len(self.requests) > i, "file fallback")
                tty.wait("Done ✓")
                self.assertEqual(self.content(i), [{"type": "text", "text": f"check {path}"}])

    def test_normal_mode_preserves_draft_and_search_edits(self):
        with self.terminal("--no-session") as tty:
            tty.send("jk/draft")
            tty.wait("jk/draft")
            tty.send("\x1bn")
            tty.wait_frame(" Normal   ")
            tty.send("?")
            tty.wait("h prev prompt")
            tty.wait("l next prompt")
            tty.send("?")
            tty.wait("Space actions")
            tty.send("ggGjkhl\x15\x04/")
            tty.wait_frame(" Find     Type to search")
            tty.send("jk")
            tty.wait("jk")
            tty.send("\x1b")
            tty.wait("\x1b[?2026l")
            tty.send("i done\r")
            tty.wait("Done ✓")
        self.assertEqual(self.content()[0]["text"], "jk/draft done")

    def test_context_splits_on_wide_screen_and_restores_draft(self):
        with self.terminal("--no-session", columns=146) as tty:
            tty.send("keep this\x12")
            tty.wait("Command palette")
            tty.send("context\r")
            tty.wait("Context inspector")
            tty.wait("│")
            tty.wait("keep this")
            tty.resize(44, 10)
            tty.wait("j/k scroll")
            tty.send("G")
            tty.wait("Reserve")
            tty.send("gg")
            tty.wait("tokens")
            tty.resize(146, 26)
            tty.wait("Context inspector")
            tty.send(click(4, 3))
            tty.wait("keep this")
            tty.send("\x03")
        self.assertFalse(self.requests)

    def test_quiet_start_palette_hint_uses_only_its_painted_cells_and_vanishes_on_input(self):
        self.settings({"quietStartup": True, "editorPaddingX": 0})
        (self.agent / "keybindings.json").write_text(json.dumps({"app.palette": "ctrl+w"}))
        hint = "Ctrl+W actions"
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows, ready=hint) as tty:
                y = row_of(tty, hint)
                # The rounded frame leaves three cells after the input area.
                last = columns - 3
                first = last - len(hint) + 1
                tty.send(click(first, y, 8))
                tty.wait("Find an action")
                for x in (first, last):
                    tty.send(click(x, y))
                    tty.wait("Command palette")
                    tty.send("\x1b")
                    tty.wait(hint)
                # A fresh edit can precede a click on the old label in the
                # same input batch. Only the editor may handle that click.
                tty.send(click(first - 1, y) + "keep" + click(last, y) + " this")
                tty.wait("keep this")
                current = terminal.CONTROL.sub(b"", tty.log[tty.start:])
                self.assertNotIn(b"Command palette", current)
                self.assertNotIn(hint.encode(), current.split(b"keep this", 1)[1])
                tty.send("\r")
                tty.wait("Done ✓")
                self.assertEqual(self.content(-1)[0]["text"], "keep this")
                self.assertNotIn(hint.encode(), terminal.CONTROL.sub(b"", tty.log[tty.start:]))
        (self.agent / "keybindings.json").write_text(json.dumps({"app.palette": []}))
        with self.terminal("--no-session", ready="demo") as tty:
            self.assertNotIn(b"actions", terminal.CONTROL.sub(b"", tty.log))

    def test_layout_hit_targets_follow_the_editor_and_provider(self):
        folder = self.agent / "extensions"
        folder.mkdir(exist_ok=True)
        for layout, provider_x in (("columns", 6), ("side", 57), ("single", 18)):
            with self.subTest(layout=layout):
                (folder / "cosmic-ui.json").write_text(json.dumps({"footer": {"layout": layout}}))
                with self.terminal("--no-session", model="lab/demo-alpha", columns=80) as tty:
                    tty.send("A\u754cC")
                    line = row_of(tty, "A\u754cC")
                    provider = row_of(tty, "lab ", history=True)
                    tty.send(click(provider_x, provider))
                    tty.wait("Text and images")
                    tty.send(click(8, line) + "B\r")
                    tty.wait("Done ✓")
                    self.assertEqual(self.content(-1)[0]["text"], "A\u754cBC")

    def test_drag_in_draft_highlights_and_copies_without_submitting(self):
        from visual_select import private_clipboard
        copied = private_clipboard(self)
        with self.terminal("--no-session") as tty:
            tty.send("left A界B right")
            tty.wait_draft("left A界B right")
            x, y = label_cell(tty, "A界B", history=True)
            tty.send(f"\x1b[<0;{x};{y}M\x1b[<32;{x+3};{y}M")
            tty.wait("\x1b[7m")
            self.assertFalse(copied.exists())
            tty.send(f"\x1b[<0;{x+3};{y}m")
            tty.wait("Copied")
            self.assertEqual(copied.read_text(), "A界B")
            tty.send("X")
            tty.wait_draft("left X right")
            tty.send("\x1f")
            tty.wait_draft("left A界B right")
            tty.send("\x03")
        self.assertFalse(self.requests)

    def test_drag_across_draft_rows_and_manual_copy(self):
        from visual_select import private_clipboard
        copied = private_clipboard(self)
        self.settings({"fullscreenCopyOnSelect": False})
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("\x1b[200~hello world\nnext line\x1b[201~")
            tty.wait_frame("next line")
            a, top = label_cell(tty, "world", history=True)
            b, bottom = label_cell(tty, "next", history=True)
            tty.send(f"\x1b[<0;{b+3};{bottom}M\x1b[<32;{a};{top}M\x1b[<0;{a};{top}m")
            tty.wait("\x1b[7m")
            self.assertFalse(copied.exists())
            tty.send("\x03")
            tty.wait("Copied")
            self.assertEqual(copied.read_text(), "world\nnext")
            tty.send("\x1b[200~new\x1b[201~")
            tty.wait_draft("hello new line")
            tty.send("\x03")
            tty.wait_editor(24)
        self.assertFalse(self.requests)

    def test_hover_does_not_open_details_and_click_stays_local(self):
        with self.terminal("--no-session", columns=120, rows=36) as tty:
            x, row = label_cell(tty, "Context ", history=True)
            tty.send(hover(x, row))
            with self.assertRaisesRegex(AssertionError, "Timed out"):
                tty.wait("Context window", timeout=.42)
            tty.send(click(x, row))
            tty.wait_frame("Context window")
            left, title = label_cell(tty, "Context window", history=True)
            self.assertLessEqual(left, x + 3)
            self.assertLess(x - left, 58)
            self.assertLess(row - title, 14)
            tty.send(hover(1, 1))
            tty.send("\x1b")
            tty.until(lambda: "Context window" not in tty.painted_rows(), "dismissal")
            tty.send("draft")
            tty.wait_draft("draft")
            tty.send("\x03")

    def test_click_uses_painted_footer_and_cancels_on_typing(self):
        folder = self.agent / "extensions"
        folder.mkdir(exist_ok=True)
        (folder / "cosmic-ui.json").write_text(json.dumps({"footer": {"density": "comfortable"}}))
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            row = row_of(tty, "demo-alpha")
            tty.send(click(5, row))
            tty.wait("Text and images")
            tty.wait("Max output")
            tty.send(click(83, row))
            tty.wait("Context window")
            tty.wait("Auto-compact")
            tty.send("hello\r")
            tty.wait("Done ✓")
            tokens = row_of(tty, "Tokens 100 in · 9 out")
            tty.send(click(*label_cell(tty, "100 in", history=True)))
            tty.wait_frame("Last turn")
            title = row_of(tty, "Session usage", history=True)
            # Protect the actions in the spare row directly above the composer.
            self.assertLess(title, row_of(tty, "Esc Normal", history=True))
            self.assertIn("Esc Normal", tty.painted_rows())
            tty.send("\x1b")
            tty.wait(f"\x1b[{title};1H\x1b[2K")
            tty.until(lambda: "Session usage" not in tty.painted_rows(), "tooltip dismissed")
            self.assertNotIn("Last turn", tty.painted_rows())
            self.assertEqual(row_of(tty, "Tokens 100 in · 9 out", history=True), tokens)
            self.assertNotIn(b"Session usage", tty.log[tty.start:])
        self.assertEqual(self.content()[0]["text"], "hello")

    def test_auto_usage_shows_desktop_tokens_and_keeps_the_context_details(self):
        for columns, rows, label in ((38, 24, "ctx "), (104, 28, "Context ")):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("hello\r")
                tty.wait_frame("Done ✓")
                tty.wait_draft("")
                self.assertEqual("100 in · 9 out" in tty.painted_rows(), columns == 104)
                if columns == 104:
                    tty.send(click(*label_cell(tty, "100 in", history=True)))
                    tty.wait_frame("Session usage")
                    tty.wait("Last turn")
                tty.send(click(*label_cell(tty, label, history=True)))
                tty.wait("Context window")
                tty.wait("100 in · 9 out")
                tty.wait("Last turn")
                tty.send("still typing")
                tty.wait_draft("still typing")
                self.assertNotIn("Context window", tty.painted_rows())
                tty.send("\x15")

    def test_file_preview_redacts_and_rejects_outside_links(self):
        source = self.cwd / "sample.ts"
        source.write_text("export const retries = 2;\nconst api_key = 'hidden';\n")
        outside = self.dir / "outside.ts"
        outside.write_text("outside_project_secret")
        (self.cwd / "alias.ts").symlink_to(outside)
        (self.cwd / ".private.ts").write_text("private_file_secret")
        with self.terminal("--no-session") as tty:
            tty.send("sample.ts alias.ts .private.ts\r")
            tty.wait("Done ✓")
            row = row_of(tty, "sample.ts", history=True)
            tty.send(click(7, row))
            tty.wait("export const retries")
            tty.wait("[REDACTED]")
            for x in (16, 26):
                tty.send(click(x, row))
                with self.assertRaisesRegex(AssertionError, "Timed out"):
                    tty.wait("secret", timeout=.42)
            tty.send("still here")
            tty.wait("still here")
            tty.send("\x03")
            for value in (b"hidden", b"outside_project_secret", b"private_file_secret"):
                self.assertNotIn(value, tty.log)

    def test_preview_requires_click_and_does_not_change_the_draft(self):
        self.settings({"reducedMotion": True})  # Keep welcome PNGs out of the Kitty transfer count.
        self.env["VAMPYRE_IMAGE_PROTOCOL"] = "kitty"
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            self.assertIn(b"\x1b[?1003h", tty.log)
            tty.send("Review\x16")
            row = row_of(tty, "Image 1")
            tty.wait("\x1b_Ga=p")
            tty.send(hover(5, row + 1) + hover(8, row + 2))
            with self.assertRaisesRegex(AssertionError, "Timed out"):
                tty.wait("▼", timeout=.4)
            tty.send(click(8, row + 2))
            tty.wait("▼")
            tty.wait(",p=2,q=2,C=1")
            self.assertNotIn(b"\x1b_Ga=t", tty.log[tty.start:])
            tty.send(hover(10, row + 3) + click(1, 1))
            tty.wait(",p=2,q=2;")
            tty.send(click(9, row + 2))
            tty.wait("▼")
            tty.send("\x1b")
            tty.wait(",p=2,q=2;")
            tty.send(click(11, row + 2))
            tty.wait("▼")
            tty.send(" this\r")
            tty.wait("Done ✓")
        text, image = self.content()
        self.assertEqual(text["text"], "Review this")
        self.assertEqual(image["type"], "image_url")

    def test_inspection_never_submits_with_a_separate_confirmation_binding(self):
        (self.agent / "keybindings.json").write_text(json.dumps({
            "tui.select.confirm": "ctrl+j", "app.attachments": "ctrl+y"
        }))
        self.env["VAMPYRE_IMAGE_PROTOCOL"] = "kitty"
        self.image.write_bytes(attachments.bitmap())
        with self.terminal("--no-session", model="lab/demo-alpha", columns=100, rows=26) as tty:
            tty.send("keep draft\x16")
            tty.wait("Ctrl+Y preview")
            for key in ("\r", "\x1b\r", "\x1b[106;5u"):
                tty.send("\x19")
                tty.wait("▼")
                tty.wait(",p=2,q=2,C=1")
                tty.resize(38, 24)
                tty.wait("▼")
                tty.resize(100, 26)
                tty.wait("▼")
                tty.send("\x1b[O\x1b[I" + key)
                tty.wait("Ctrl+Y preview")
                self.assertFalse(self.requests)
            tty.send(" intact\r")
            tty.wait("Done ✓")
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.content()[0]["text"].split("\n\n")[0], "keep draft intact")
        self.assertEqual(len(self.content()), 2)

    def test_keyboard_inspection_switches_previews_and_restores_draft(self):
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            tty.send("keep draft\x16")
            tty.wait("Image 1")
            tty.send("\x16")
            tty.wait("Image 2")
            tty.send("\x1ba")
            tty.wait("╭─ Image 2 ")
            tty.wait("▼")
            tty.send("\x1b[D")
            tty.wait("╭─ Image 1 ")
            tty.send("\x1b")
            tty.wait(f"{ATTACHMENTS_KEY} preview")
            tty.send(" intact\r")
            tty.wait("Done ✓")
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.content()[0]["text"], "keep draft intact")
        self.assertEqual(len(self.content()), 3)

    def test_single_card_inspection_reuses_the_upload_and_moves_the_close_target(self):
        self.env["VAMPYRE_IMAGE_PROTOCOL"] = "kitty"
        self.image.write_bytes(attachments.bitmap())
        with self.terminal("--no-session", model="lab/demo-alpha", columns=38, rows=24) as tty:
            def preview_height():
                tag = rb",p=2,q=2,C=1,c=\d+,r=(\d+);"
                tty.until(lambda: re.search(tag, tty.log[tty.start:]), "enlarged preview")
                return int(re.search(tag, tty.log[tty.start:])[1])

            tty.send("review 界\x16")
            card = row_of(tty, "Image 1")
            tty.wait(f"{ATTACHMENTS_KEY} preview")
            tty.wait(",p=1,q=2,C=1")
            tty.send(click(7, card + 1))
            clicked = preview_height()
            tty.wait(",p=1,q=2;")
            self.assertNotIn(b"\x1b_Ga=t", tty.log[tty.start:])
            tab = row_of(tty, "Image 1")
            self.assertGreater(tab, card)
            tty.send("\x1b")
            tty.wait(",p=2,q=2;")
            tty.wait(",p=1,q=2,C=1")
            tty.send("\x1ba")
            tty.wait("▼")
            tty.wait(",p=1,q=2;")
            self.assertEqual(preview_height(), clicked)
            self.assertNotIn(b"\x1b_Ga=t", tty.log[tty.start:])
            self.assertEqual(row_of(tty, "Image 1"), tab)
            tty.send("\x1b")
            tty.wait(",p=2,q=2;")
            tty.wait(",p=1,q=2,C=1")
            self.assertNotIn(b"\x1b_Ga=t", tty.log[tty.start:])
            self.assertEqual(row_of(tty, "Image 1"), card)
            tty.send(click(8, card))
            tty.wait("▼")
            tty.wait(",p=2,q=2,C=1")
            # The original close button is underneath the preview. Clicking
            # there should leave the preview open without removing or replacing it.
            tty.send(click(19, card))
            tty.send("\x1b")
            tty.wait(",p=2,q=2;")
            tty.send(click(8, card))
            tty.wait("x remove")
            self.assertEqual(row_of(tty, "Image 1"), tab)
            tty.send(click(19, tab))
            tty.wait("\x1b_Ga=d,d=I")
            self.assertFalse(self.requests)
            tty.send(" intact\r")
            tty.wait("Done ✓")
        self.assertEqual(self.content(), [{"type": "text", "text": "review 界 intact"}])

    def test_click_switches_cards_and_keeps_focus_on_resize(self):
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            tty.send("\x16")
            tty.wait("Image 1")
            self.image.write_bytes(attachments.bitmap())
            tty.send("\x16")
            row = row_of(tty, "Image 2")
            tty.send(click(9, row + 1))
            tty.wait("╭─ Image 1 ")
            tty.send(click(30, row + 1))
            tty.wait_frame("╭─ Image 2 ")
            tty.resize(38, 25)
            tty.wait_frame("2/2")
            tty.wait("▼")
            tab = row_of(tty, "Image 2")
            self.assertGreater(tab, row_of(tty, "▼", history=True))
            tty.send(hover(19, tab) + click(19, tab))
            tty.wait_frame("Image 1")
            self.assertFalse(self.requests)
            tty.send("\x1b[27u")
            tty.wait_editor(25)
            tty.send("\x03")
            tty.wait("\x1b_Ga=d")

    def test_iterm_preview_during_streaming_restores_updated_transcript(self):
        self.env["VAMPYRE_IMAGE_PROTOCOL"] = "iterm2"
        self.env["VAMPYRE_PROGRAM_STATUS"] = "1"
        self.pause = True
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            tty.send("first\r")
            tty.until(self.request_started.is_set, "stream request")
            tty.send("draft\x16")
            row = row_of(tty, "Image 1")
            tty.wait("File=inline=1;")
            tty.send(click(8, row + 1))
            tty.wait("▼")
            tty.wait("File=inline=1;")
            self.release.set()
            tty.wait("\x1b]7501;state=done:app=vamp")
            tty.send("\x1b")
            tty.wait("Done ✓")
            tty.send("\r")
            tty.until(lambda: len(self.requests) == 2, "draft with attachment")
            tty.wait("Done ✓")
        self.assertEqual(self.content(1)[0]["text"], "draft")
        self.assertEqual(len(self.content(1)), 2)

    def test_regular_and_fullscreen_preview_protocols(self):
        for mode in ("regular", "fullscreen"):
            for protocol in ("kitty", "iterm2", "none"):
                with self.subTest(mode=mode, protocol=protocol):
                    self.env["VAMPYRE_IMAGE_PROTOCOL"] = protocol
                    with self.terminal("--no-session", mode=mode, model="lab/demo-alpha") as tty:
                        tty.send("\x16")
                        tty.wait("Image 1")
                        verb = "preview" if mode == "fullscreen" and protocol != "none" else "manage"
                        tty.wait(f"{ATTACHMENTS_KEY} {verb}")
                        self.assertEqual(b"\x1b[?1003h" in tty.log,
                                         mode == "fullscreen")
                        if protocol == "kitty":
                            tty.wait("\x1b_Ga=p")
                        elif protocol == "iterm2":
                            tty.wait("\x1b]1337;File=inline=1;")
                        else:
                            self.assertNotIn(b"\x1b_Ga=", tty.log)
                            self.assertNotIn(b"File=inline", tty.log)
                        tty.send("\x03")
                        if protocol == "kitty":
                            tty.wait("\x1b_Ga=d")
                        tty.send("just text\r")
                        tty.wait("Done ✓")
                    self.assertEqual(len(self.content(-1)), 1)

    def test_palette_scroll_bounds_and_mouse_focus(self):
        with self.terminal("--no-session", rows=24) as tty:
            tty.send("keep\x12")
            tty.wait("Command palette")
            tty.send("demo")
            row = row_of(tty, "lab/demo-alpha")
            tty.send(click(6, row))
            tty.wait("› lab/demo-alpha")
            self.assertFalse(self.requests)
            tty.send("\x1b[1;5H")
            tty.wait("› lab/demo ")
            # Clear the filter so Ctrl+End exercises a full scrolling page
            # even when search finds only the two relevant models.
            tty.send("\x15")
            tty.wait("/context")
            tty.send("\x1b[1;5F")
            tty.until(lambda: re.search(rb"\((\d+)/\1\)", tty.log[tty.start:]), "last result")
            tty.send("\x1b")
            tty.wait("keep")
            tty.send("\r")
            tty.wait("Done ✓")
        self.assertEqual(self.content()[0]["text"], "keep")

    def test_right_click_link_and_quote(self):
        def serve(peer, req):
            peer.send_response(200)
            peer.send_header("Content-Type", "text/event-stream")
            peer.end_headers()
            peer.chunk({"role": "assistant", "content": "See 'note.txt:23' or https://example.org/a(b)."})
            peer.chunk({}, "stop")
        self.serve_model = serve
        with self.terminal("--no-session") as tty:
            tty.send("lookup\r")
            tty.wait_frame("example.org")
            file_x, row = label_cell(tty, "note.txt", history=True)
            tty.wait("\x1b]8;;file://")
            tty.wait("\x1b]8;;https://example.org/a(b)\x1b\\")
            tty.send("draft" + click(file_x, row, 2))
            tty.wait("Copy link")
            tty.send("\r")
            saved = self.home / "copied"
            tty.until(lambda: saved.exists() and saved.read_text().endswith("/note.txt"), "file link")
            tty.send(click(file_x, row, 2))
            quote = row_of(tty, "Quote in draft")
            tty.send(click(3, quote))
            tty.wait("> See")
            tty.send("\r")
            tty.until(lambda: len(self.requests) > 1, "second turn")
            tty.wait("example.org")
        self.assertIn("draft\n> See", self.content(1)[0]["text"])

    @unittest.skipUnless(sys.platform == "darwin", "Finder selections")
    def test_finder_images_and_mixed_selections(self):
        self.executable("osascript", 'cat "$HOME/finder"')
        first = self.cwd / "Screen Shot.PNG"
        first.write_bytes(attachments.tile())
        second = self.cwd / "logo.bmp"
        second.write_bytes(attachments.bitmap())
        selection = self.home / "finder"
        selection.write_text(json.dumps([str(first), str(second)]))
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            tty.send("compare\x16")
            tty.wait("Image 2")
            tty.send("\r")
            tty.wait_answers(1)
            selection.write_text(json.dumps([str(first), str(self.cwd / "note.txt")]))
            tty.send("review\x16\r")
            tty.wait_answers(2)
        text, a, b = self.content()
        self.assertIn("compare", text["text"])
        self.assertEqual(base64.b64decode(a["image_url"]["url"].split(",")[1]), attachments.tile())
        self.assertIn("data:image/png", b["image_url"]["url"])
        self.assertEqual(self.content(1)[0]["text"], f"review {first}\n{self.cwd}/note.txt")

    def test_attachment_focus_has_no_function_key_dependency(self):
        with self.terminal("--no-session", model="lab/demo-alpha", columns=38) as tty:
            tty.send("keep\x16")
            tty.wait("Image 1")
            tty.send("\x1bOQ typed")
            tty.wait("keep typed")
            self.assertNotIn(b"x remove", tty.log[tty.start:])
            tty.send("\x1bn")
            tty.wait_frame(" Normal   ")
            tty.send("\x1ba")
            tty.wait("x remove")
            tty.send("i here")
            tty.wait("keep typed here")
            tty.send("\x1ba" + "x\r")
            tty.wait("Done ✓")
        self.assertEqual(self.content(), [{"type": "text", "text": "keep typed here"}])

    def test_remapped_controls_and_cancel_preserve_the_draft(self):
        (self.agent / "keybindings.json").write_text(json.dumps({
            "app.attachments": "ctrl+y", "tui.select.cancel": "ctrl+t",
        }))
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            tty.send("draft\x16")
            tty.wait("Ctrl+Y preview")
            tty.send("\x19")
            tty.wait("Ctrl+T edit")
            tty.send("\x14")
            tty.wait("Ctrl+Y preview")
            tty.send("\x12")
            tty.wait("Ctrl+T draft")
            tty.send("\x14")
            tty.wait("Image 1")
            tty.send("\r")
            tty.wait("Done ✓")
        self.assertEqual(self.content()[0]["text"], "draft")
        self.assertEqual(len(self.content()), 2)

    def test_hovering_the_palette_never_changes_the_hidden_slash_selection(self):
        with self.terminal("--no-session", columns=104, rows=28) as tty:
            tty.send("/")
            tty.wait("› /palette")
            tty.send("\x12")
            tty.wait_frame("Command palette")
            # A slash suggestion with the same name can be at a different
            # height. Wait for the grouped palette to paint its own row.
            tty.send(hover(5, row_of(tty, "/tree")))
            tty.wait("› /tree")
            tty.send("\x1b")
            tty.wait("› /palette")
            tty.send("\t")
            tty.wait("/palette ")
            tty.send("\x03")
            tty.wait_editor()
        self.assertFalse(self.requests)

    def test_window_refocus_never_switches_settings_to_search(self):
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("/settings\r")
            tty.wait("› Auto-compact")
            tty.send("\x1b[O\x1b[Ij")
            tty.wait("› Subagent profiles")
            tty.send("?\x1b[O\x1b[I")
            tty.wait("gg/G first/last")
            tty.send("?q")
            tty.wait_editor(rows=24)

    def test_menu_dividers_keep_remapped_navigation_and_save_distinct(self):
        (self.agent / "keybindings.json").write_text(json.dumps({
            "tui.input.tab": "ctrl+g", "app.models.save": "ctrl+y"
        }))
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("/settings\r")
                heading = row_of(tty, "─◆ Settings · All")
                section = label_cell(tty, "Ctrl+G section")
                self.assertEqual(section[1], row_of(tty, "Quick access"))
                self.assertGreater(section[1], heading)
                self.assertGreater(row_of(tty, "Esc close"), section[1])
                tty.send(click(*section))
                tty.wait("Choose section")
                tty.send(click(*label_cell(tty, "Esc back")))
                tty.wait("› Auto-compact")
                tty.send(click(*label_cell(tty, "Esc close")))
                tty.wait_editor(rows)
                tty.send("/model\r")
                title = row_of(tty, "─◆ Models · /login")
                save = label_cell(tty, "Ctrl+Y set default")
                self.assertEqual(title == save[1], columns == 104)
                tty.send(click(*save) * 2 + click(*label_cell(tty, "? more")))
                tty.wait("? less")
                tty.send(click(*label_cell(tty, "Esc back")))
                tty.wait("? more")
                tty.send(click(*label_cell(tty, "Esc back", history=True)))
                tty.wait_editor(rows)
                self.assertNotIn("defaultModel", json.loads((self.agent / "settings.json").read_text()))
        self.assertFalse(self.requests)

    def test_menu_footer_taps_follow_the_section_and_restore_the_settings_filter(self):
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("/settings\r")
                tty.wait("› Auto-compact")
                x, y = label_cell(tty, "? more")
                toggle = label_cell(tty, "Enter turn")
                section = label_cell(tty, "Tab section")
                # Hover, secondary button, spacer and a double tap on the
                # immediate toggle label must all leave the picker unchanged.
                tty.send(hover(x, y) + click(x, y, 2) + click(x - 1, y) + click(*toggle) * 2 + click(*section))
                tty.wait("Choose section")
                tty.send(click(*label_cell(tty, "Esc back")))
                tty.wait("› Auto-compact")
                tty.send(click(*label_cell(tty, "? more")))
                tty.wait("gg/G first/last")
                tty.send(click(*label_cell(tty, "Esc back")))
                tty.wait("? more")
                tty.send("/image\x1b[B")
                tty.wait("› Image width")
                tty.send("\x1bn")
                tty.wait("/ image · i edit")
                tty.send("/theme")
                tty.wait_frame("/ theme▏")
                tty.send(click(*label_cell(tty, "Esc restore")))
                tty.wait("/ image · i edit")
                tty.wait("› Image width")
                tty.send(click(*label_cell(tty, "Esc close")))
                tty.wait_editor(rows)
                self.assertNotIn("compaction", json.loads((self.agent / "settings.json").read_text()))
        self.assertFalse(self.requests)

    def test_empty_workspace_keeps_actions_stable_within_each_content_sized_sheet(self):
        self.settings({"quietStartup": True})
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal(
                "--no-session", columns=columns, rows=rows, ready="Ctrl+R actions"
            ) as tty:
                tty.send("/settings\r")
                tty.wait_frame("› Auto-compact")
                origin = label_cell(tty, "Enter turn", history=True)
                query = label_cell(tty, "/ search", history=True)
                inset = 0 if columns == 38 else 2
                self.assertEqual(origin[0], query[0] + inset)
                self.assertLess(query[1], origin[1])
                self.assertLess(origin[1], rows)
                tty.send("/image protocol")
                tty.wait_frame("/ image protocol")
                self.assertEqual(query, label_cell(tty, "/ image protocol", history=True))
                self.assertEqual(origin, label_cell(tty, "Enter choose", history=True))
                tty.send("\x1b[27u")
                tty.wait_frame("› Auto-compact")
                tty.send("q")
                tty.wait_editor(rows)
                tty.send("/model\r")
                tty.wait_frame("Enter use now")
                model = label_cell(tty, "Enter use now", history=True)
                search = label_cell(tty, "/ ▏", history=True)
                self.assertLess(model[1] - search[1], origin[1] - query[1])
                self.assertEqual(model[0], search[0] + inset)
                tty.send(click(*label_cell(tty, "? more", history=True)))
                tty.wait_frame("? less")
                self.assertEqual(model, label_cell(tty, "Enter use now", history=True))
                self.assertEqual(search, label_cell(tty, "/ ▏", history=True))
                tty.send(click(*label_cell(tty, "? less", history=True)))
                tty.wait_frame("? more")
                tty.send(click(*label_cell(tty, "Esc back", history=True)))
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_picker_actions_keep_the_same_baseline_through_help_and_a_short_filter(self):
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("/settings\r")
                tty.wait_frame("› Auto-compact")
                action = label_cell(tty, "Enter turn", history=True)
                help_key = label_cell(tty, "? more", history=True)
                self.assertEqual(action[1], help_key[1])
                self.assertEqual(action[1], row_of(tty, "Esc close", history=True))
                tty.send(click(*help_key))
                tty.wait_frame("? less")
                self.assertEqual(action, label_cell(tty, "Enter turn", history=True))
                self.assertEqual(help_key, label_cell(tty, "? less", history=True))
                self.assertLess(row_of(tty, "h/l change", history=True), action[1])
                tty.send(click(*help_key))
                tty.wait_frame("? more")
                tty.send("/image")
                tty.wait_frame("/ image▏")
                self.assertIn("› Image protocol", tty.painted_rows())
                first = row_of(tty, "› Image protocol", history=True) - row_of(tty, "/ image▏", history=True)
                tty.send(" protocol")
                tty.wait_frame("/ image protocol")
                self.assertIn("› Image protocol", tty.painted_rows())
                # The shorter sheet gives rows back to the transcript.
                # Its own search, explanation and results stay together.
                self.assertEqual(first, row_of(tty, "› Image protocol", history=True) -
                                 row_of(tty, "/ image protocol", history=True))
                tty.send("\x1b[27u")
                tty.wait("› Auto-compact")
                tty.send("q")
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_menu_footer_taps_preserve_the_nested_palette_and_draft_caret(self):
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("kept drft\x1b[D\x1b[D\x12")
                tty.wait("Quick access")
                tty.send(click(*label_cell(tty, "Enter select")) + click(*label_cell(tty, "? more")))
                tty.send(click(*label_cell(tty, "? less")))
                tty.wait("? more")
                # The section control can share a divider on the phone.
                tty.send(click(*label_cell(tty, "Tab section", history=True)))
                tty.wait("› /new")
                tty.send("hotkeys\r")
                tty.wait("Shortcut reference")
                tty.send(click(*label_cell(tty, "Esc palette")))
                tty.wait("Command palette")
                tty.wait("/ hotkeys")
                tty.send(click(*label_cell(tty, "Esc draft")))
                tty.wait("kept drft")
                tty.send("a")
                tty.wait("kept draft")
                tty.send("\x03")
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_clicking_the_shared_filter_preserves_modes_draft_and_caret(self):
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("/settings\r")
                left, query = label_cell(tty, "/ search settings")
                tty.send("j")
                tty.wait("› Subagent profiles")
                tty.send(click(left + 3, query))
                tty.wait("/ ▏ Search settings")
                tty.send("ijk/l")
                tty.wait("/ ijk/l")
                tty.wait("Esc show all")
                tty.send("\x1b[27u")
                tty.wait("› Subagent profiles")
                tty.send("k")
                tty.wait("› Auto-compact")
                tty.send("q")
                tty.wait_editor(rows)
                tty.send("kept draft\x12")
                tty.wait("Command palette")
                tty.send("/thme")
                left, field = label_cell(tty, " /thme")
                tty.send(click(left + 4, field) + "e")
                tty.wait(" /theme")
                tty.wait("› Theme")
                tty.send("\x1b[27u")
                tty.wait("kept draft")
                tty.send("\x03")
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_replacing_a_settings_filter_can_restore_its_query_and_selection(self):
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("/settings\r")
                tty.wait("› Auto-compact")
                tty.send("/image\x1b[B")
                tty.wait("› Image width")
                tty.wait("Ctrl+U clear")
                tty.send("\x1bn")
                tty.wait("/ image · i edit")
                tty.send("/theme")
                tty.wait("/ theme▏")
                tty.wait("Esc restore")
                tty.send("\x1b[27u")
                tty.wait("/ image · i edit")
                tty.wait("› Image width")
                tty.send("i\x1b[D\x15")
                tty.wait("/ e")
                tty.send("\x1b[27u")
                tty.wait("/ image · i edit")
                tty.wait("› Image width")
                tty.send("q")
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_moonrise_animates_over_drafts_until_submit_and_rearms_on_new(self):
        self.env["VAMPYRE_IMAGE_PROTOCOL"] = "kitty"
        with self.terminal("--no-session") as tty:
            tty.wait_frame("/hotkeys")
            tty.wait("c=87,r=9;")
            self.assertEqual(row_of(tty, "█▄ ▄█", history=True), 10)
            tty.send("a\x1b[200~bc\x1b[201~")
            tty.wait_frame("› abc")
            start = len(tty.log)
            tty.until(lambda: tty.log[start:].count(b"c=87,r=9;") >= 2, "animation while drafting")
            self.assertEqual(set(re.findall(rb"c=\d+,r=\d+;", tty.log)), {b"c=87,r=9;"})
            self.assertIn("› abc", tty.painted_rows())
            tty.send("\r")
            tty.wait_frame("Done ✓")
            self.assertGreater(tty.log.rfind(b"\x1b_Ga=d,"), tty.log.rfind(b"\x1b_Ga=p,"))
            self.assertEqual(self.content()[0]["text"], "abc")
            tty.send("/new\r")
            tty.wait("c=87,r=9;")
            tty.send("x")
            tty.wait_frame("› x")
            tty.send("\x03")
            tty.wait_editor()
        self.assertEqual(len(self.requests), 1)

    def test_moonrise_returns_above_the_logo_after_the_shortcut_guide(self):
        self.env["VAMPYRE_IMAGE_PROTOCOL"] = "kitty"
        with self.terminal("--no-session", columns=104, rows=28) as tty:
            tty.wait("c=104,r=9;")
            tty.send("\x0f")
            tty.wait_frame("hide this guide")
            self.assertGreater(tty.log.rfind(b"\x1b_Ga=d,"), tty.log.rfind(b"\x1b_Ga=p,"))
            tty.send("\x0f")
            tty.wait("c=104,r=9;")
            self.assertEqual(row_of(tty, "█▄ ▄█", history=True), 10)

    def test_moonrise_survives_focus_changes_palette_and_temporary_small_window(self):
        self.env["VAMPYRE_IMAGE_PROTOCOL"] = "kitty"
        with self.terminal("--no-session", columns=104, rows=28) as tty:
            tty.wait("c=104,r=9;")
            tty.send("\x1b[O\x1b[I")
            tty.wait("c=104,r=9;", timeout=2)
            tty.send("\x12")
            tty.wait_frame("Command palette")
            tty.send("\x1b[27u")
            tty.wait("c=104,r=9;", timeout=2)
            tty.resize(38, 16)
            tty.wait_editor(16)
            tty.resize(180, 48)
            tty.wait("c=180,r=10;", timeout=2)
            self.assertEqual(row_of(tty, "█▄ ▄█", history=True), 11)

    def test_moonrise_survives_startup_warnings_and_passive_pointer_reports(self):
        # Use Rex autodetection, not the graphics override. The server can
        # fail either before the first frame or during the introduction.
        self.env.update(TERM_PROGRAM="rex", TERM="xterm-256color", COLORTERM="truecolor")
        server = {"command": str(self.dir / "missing-peer"), "exposure": "direct"}
        (self.agent / "mcp.json").write_text(json.dumps({"mcpServers": {"offline": server}}))
        with self.terminal("--approve", columns=104, rows=28) as tty:
            tty.wait_frame("MCP disconnected")
            tty.send("\x1b[<0;4;3m" + hover(5, 28))
            tty.until(lambda: tty.log[tty.start:].count(b"c=104,r=9;") >= 8,
                      "banner animation after startup reports")
            self.assertIn("MCP disconnected", tty.painted_rows())
            tty.send("draft")
            tty.wait_frame("› draft")
            tty.send("\x03")
            tty.wait_editor()

    def test_moonrise_banner_resizes_without_covering_shortcuts_or_editor(self):
        self.env["VAMPYRE_IMAGE_PROTOCOL"] = "kitty"
        with self.terminal("--no-session", columns=104, rows=28) as tty:
            tty.wait("c=104,r=9;")
            self.assertEqual(row_of(tty, "█▄ ▄█", history=True), 10)
            self.assertGreater(row_of(tty, "/hotkeys", history=True), 10)
            self.assertGreater(row_of(tty, "›", history=True), 10)
            tty.resize(38, 24)
            tty.wait("c=38,r=7;")
            self.assertEqual(row_of(tty, "█▄ ▄█", history=True), 8)
            self.assertGreater(row_of(tty, "/hotkeys", history=True), 8)
            self.assertGreater(row_of(tty, "›", history=True), 8)
            tty.send("narrow")
            tty.wait_frame("› narrow")
            tty.wait("c=38,r=7;", timeout=1)
            tty.send("\x03")
            tty.wait_editor(24)

    def test_moonrise_skips_resume_and_regular_scrollback(self):
        self.env["VAMPYRE_IMAGE_PROTOCOL"] = "kitty"
        self.cli("--session-id", "reopen", "remember this")
        with self.terminal("--session", "reopen") as tty:
            tty.wait_frame("remember this")
            self.assertNotIn(b"\x1b_Ga=t,", tty.log)
        with self.terminal("--no-session", mode="regular", ready="/hotkeys") as tty:
            self.assertNotIn(b"\x1b_Ga=t,", tty.log)

    def test_moonrise_respects_static_welcome_preferences(self):
        self.env["VAMPYRE_IMAGE_PROTOCOL"] = "kitty"
        for settings in ({"reducedMotion": True}, {"quietStartup": True}):
            self.settings(settings)
            with self.subTest(settings=settings), self.terminal("--no-session") as tty:
                tty.wait_frame("demo")
                self.assertNotIn(b"\x1b_Ga=", tty.log)
                self.assertEqual(b"/hotkeys" in tty.log, "quietStartup" not in settings)

    def test_welcome_routes_and_the_compact_guide_preserve_an_unsent_draft(self):
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.wait_frame("/hotkeys")
                actions = label_cell(tty, "Actions" if columns == 38 else "Find actions", history=True)
                shortcuts = label_cell(tty, "Shortcuts" if columns == 38 else "Search all shortcuts", history=True)
                self.assertEqual(shortcuts[1], actions[1])
                self.assertGreater(shortcuts[0], actions[0])
                tty.send("my drft\x1b[D\x1b[D")
                tty.wait_frame("my drft")
                tty.send(click(*shortcuts))
                tty.wait_frame("Tab → Agents")
                self.assertIn("Esc draft", tty.painted_rows())
                tty.send(click(*label_cell(tty, "Tab → Agents", history=True)))
                tty.wait_frame("Agents 2/8")
                tty.send("quote")
                tty.wait_frame("Copy or quote lines")
                self.assertNotIn("Tab →", tty.painted_rows())
                tty.send("\x1b[27ua")
                tty.wait_frame("my draft")
                tty.send(click(*actions))
                tty.wait_frame("Command palette")
                tty.send("\x1b[27u")
                tty.wait_frame("my draft")
                tty.send("\x0f")
                tty.wait_frame("hide this guide")
                tty.send(click(*label_cell(tty, "/hotkeys", history=True)))
                tty.wait_frame("Shortcut reference")
                tty.send("\x1b[27u")
                tty.wait_frame("my draft")
                self.assertIn("hide this guide", tty.painted_rows())
                tty.send("\x03")
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_startup_warning_shares_the_welcome_until_the_first_turn(self):
        server = {"command": str(self.dir / "missing-peer"), "exposure": "direct"}
        (self.agent / "mcp.json").write_text(json.dumps({"mcpServers": {"offline": server}}))
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", "--approve",
                    columns=columns, rows=rows, ready="MCP disconnected") as tty:
                tty.wait_frame("Dismiss")
                screen = tty.painted_rows()
                for label in ("█▄ ▄█", "v0.0.1", "/hotkeys", "MCP disconnected", "Reconnect", "Dismiss"):
                    self.assertIn(label, screen)
                tty.send(click(*label_cell(tty, "/hotkeys", history=True)))
                tty.wait_frame("Shortcut reference")
                tty.send("\x1b[27u")
                tty.wait_frame("MCP disconnected")
                tty.send("\x0f")
                tty.wait_frame("hide this guide")
                tty.send("\x0f")
                tty.wait_frame("v0.0.1")
                tty.send(click(*label_cell(tty, "Dismiss", history=True)))
                # A narrow terminal ellipsizes the end of the receipt.
                tty.wait_frame("·  MCP disconnected")
                self.assertNotIn("Reconnect", tty.painted_rows())
                self.assertIn("/hotkeys", tty.painted_rows())
                tty.send("check\r")
                tty.wait_frame("Done ✓")
                self.assertNotIn("/hotkeys", tty.painted_rows())
                self.assertNotIn("█▄ ▄█", tty.painted_rows())
        self.assertEqual(len(self.requests), 2)

    def test_welcome_targets_retire_after_the_first_turn(self):
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.wait_frame("/hotkeys")
            actions = label_cell(tty, "Actions", history=True)
            shortcuts = label_cell(tty, "Shortcuts", history=True)
            tty.send("question\r")
            tty.wait("Done ✓")
            tty.send("kept")
            tty.wait_draft("kept")
            self.assertNotIn("/hotkeys", tty.painted_rows())
            tty.send(click(*shortcuts) + click(*actions) + " draft")
            tty.wait_frame("› kept draft")
            tty.send("\x03")
            tty.wait_editor(24)
        self.assertEqual(len(self.requests), 1)

    def test_clear_target_keeps_the_nested_reference_and_returns_to_the_filtered_palette(self):
        for columns, rows in ((38, 24), (80, 26), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("kept draft\x12")
                tty.wait("Command palette")
                tty.send("hotkeys\r")
                tty.wait_frame("Esc palette")
                self.assertIn("Type to search keys", tty.painted_rows())
                self.assertEqual(row_of(tty, "Draft  kept draft", history=True), rows - 1)
                query = row_of(tty, "Type to search keys")
                first = row_of(tty, "› Open command palette")
                controls = ("Esc palette", "? more", "Draft  kept draft")
                positions = [label_cell(tty, name, history=True) for name in controls]
                if columns == 38:
                    heading = row_of(tty, "Shortcut reference")
                    # Keep at least eleven transcript rows above the reference.
                    self.assertGreaterEqual(heading, 12)
                    self.assertEqual(query, heading + 1)
                    essentials = row_of(tty, "Essentials")
                    copy = row_of(tty, "Copy last reply")
                    self.assertEqual(copy, essentials + 5)
                    tty.send(click(6, essentials) + click(6, copy))
                    self.assertEqual(row_of(tty, "› Copy last reply"), copy)
                    tty.send("\x1b[B" * 2)
                    tty.wait_frame("› Interrupt")
                    tty.wait("Stop the active response")
                    tty.wait("command.")
                    self.assertEqual(row_of(tty, "Shortcut reference", history=True), heading)
                tty.send("quote")
                tty.wait_frame("/ quote▏")
                self.assertEqual(row_of(tty, "/ quote▏"), query)
                self.assertEqual(row_of(tty, "› Copy or quote lines"), first)
                self.assertEqual([label_cell(tty, name, history=True) for name in controls], positions)
                if columns == 38:
                    tty.wait("j/k extend · y copy · Enter quote")
                tty.send("zzzz")
                tty.wait_frame("No matches")
                self.assertEqual(row_of(tty, "No matches"), first)
                self.assertEqual(row_of(tty, "/ quotezzzz▏"), query)
                self.assertEqual([label_cell(tty, name, history=True) for name in controls], positions)
                tty.send(click(*label_cell(tty, "Ctrl+U clear", history=True)))
                tty.wait_frame("Type to search keys")
                self.assertEqual(row_of(tty, "Type to search keys"), query)
                self.assertEqual(row_of(tty, "› Open command palette"), first)
                self.assertEqual([label_cell(tty, name, history=True) for name in controls], positions)
                tty.wait("Tab → Agents")
                tty.send("quote")
                tty.wait("Copy or quote lines")
                tty.send("\x1b[27u")
                tty.wait("Command palette")
                tty.wait("/ hotkeys")
                tty.send("\x1b[27u")
                tty.wait("kept draft")
                tty.send("\x03")
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_footer_filter_click_returns_to_the_original_group(self):
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("/cosmic-ui settings\r")
            query = row_of(tty, "/ search")
            tty.send("j")
            tty.wait("› Footer density")
            tty.send(click(6, query) + "visible:git")
            tty.wait("/ visible:git")
            tty.wait("Enter reveal")
            tty.send("\r")
            tty.wait("Workspace")
            tty.wait("› Git changes")
            tty.send("\x1b[27u")
            tty.wait("/ visible:git")
            tty.send("\x1b[27u")
            tty.wait("› Footer density")
            tty.wait("Esc close")
            tty.send("q")
            tty.wait_editor(24)
        self.assertFalse((self.agent / "extensions/cosmic-ui.json").exists())

    def test_shortcut_reference_keeps_key_and_verb_on_one_line(self):
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("/hotkeys quote\r")
                tty.wait("Copy or quote lines")
                extend = row_of(tty, "j/k extend")
                self.assertEqual(row_of(tty, "y copy · Enter quote"), extend)
                tty.wait("Esc draft · ? more")
                tty.send("\x1b[27u")
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_docked_settings_detail_tracks_focus_without_becoming_a_choice(self):
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("/settings\r")
            detail = row_of(tty, "│ Global · Saves now.")
            quick = row_of(tty, "Quick access")
            first = row_of(tty, "› Auto-compact")
            self.assertEqual(detail + 3, quick)
            self.assertEqual(quick + 1, first)
            tty.wait_frame("Quick access 1/")
            self.assertEqual(row_of(tty, "Theme"), row_of(tty, "Saved profiles") + 2)
            self.assertNotRegex(tty.painted_rows(), r"Settings · All.*\(1/\d+\)")
            gap = row_of(tty, "Theme") - 1
            tty.send(click(6, detail) * 2 + click(6, gap) * 2 + "j")
            self.assertEqual(row_of(tty, "› Subagent profiles"), first + 1)
            self.assertEqual(row_of(tty, "Quick access 2/"), quick)
            tty.send("k")
            self.assertEqual(row_of(tty, "│ Global · Saves now."), detail)
            tty.send("/image")
            tty.wait("/ image")
            selected = row_of(tty, "› Image protocol")
            description = row_of(tty, "│ Global · Choose how to show")
            self.assertEqual(description + 3, selected)
            tty.send(hover(6, selected + 1))
            self.assertEqual(row_of(tty, "│ Global · Maximum width"), description)
            self.assertEqual(row_of(tty, "› Image width"), selected + 1)
            tty.send("\x1b[27u")
            tty.wait("› Auto-compact")
            tty.send("q")
            tty.wait_editor(24)
        self.assertNotIn("compaction", json.loads((self.agent / "settings.json").read_text()))
        self.assertFalse(self.requests)

    def test_empty_chat_balances_settings_without_moving_search_as_results_shrink(self):
        self.settings({"quietStartup": True})
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal(
                "--no-session", columns=columns, rows=rows, ready="Ctrl+R actions"
            ) as tty:
                tty.send("/settings\r")
                tty.wait_frame("› Auto-compact")
                query = row_of(tty, "/ search", history=True)
                tty.send("/image")
                tty.wait_frame("› Image protocol")
                self.assertEqual(row_of(tty, "/ image"), query)
                tty.send(" protocol")
                tty.wait_frame("/ image protocol")
                self.assertEqual(row_of(tty, "/ image protocol"), query)
                tty.send("\x1b[27u")
                tty.wait("› Auto-compact")
                tty.send("q")
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_picker_hit_areas_follow_the_workspace_gutter_after_resizing(self):
        self.settings({"quietStartup": True})
        with self.terminal("--no-session", columns=128, rows=28, ready="Ctrl+R actions") as tty:
            tty.send("/settings\r")
            for columns, rows in ((128, 28), (38, 24), (104, 28)):
                if columns != 128:
                    tty.resize(columns, rows)
                tty.wait_frame("› Auto-compact")
                x, y = label_cell(tty, "Subagent profiles")
                if columns > 38:
                    self.assertGreater(x, 6)
                    tty.send(click(2, y) * 2 + "j")
                else:
                    self.assertLessEqual(x, 6)
                    tty.send(hover(x, y))
                tty.wait_frame("› Subagent profiles")
                tty.send("k")
                tty.wait_frame("› Auto-compact")
            tty.send(click(*label_cell(tty, "Esc close", history=True)))
            tty.wait_editor()
        self.assertFalse(self.requests)

    def test_empty_palette_centers_once_and_browse_search_restores_the_previous_choice(self):
        self.settings({"quietStartup": True})
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal(
                "--no-session", columns=columns, rows=rows, ready="Ctrl+R actions"
            ) as tty:
                tty.send("\x12")
                query = row_of(tty, "▏ Type to search")
                self.assertGreater(query, 2)
                self.assertLess(query, rows // 2)
                tty.send("theme\x1b[B")
                tty.wait_frame("› Syntax theme")
                self.assertEqual(row_of(tty, "/ theme▏"), query)
                tty.send("\x1bn")
                tty.wait("Normal")
                tty.wait("/ theme · i edit")
                tty.send("/model")
                tty.wait_frame(" /model▏")
                tty.send(click(*label_cell(tty, "Esc restore")))
                tty.wait_frame("› Syntax theme")
                self.assertEqual(row_of(tty, "/ theme · i edit"), query)
                tty.send("i")
                tty.wait_frame("/ theme▏")
                self.assertIn("Esc restore", tty.painted_rows())
                tty.send("z")
                tty.wait("/ themez▏")
                tty.send("\x1b[27u")
                tty.wait_frame("› Syntax theme")
                self.assertIn("/ theme · i edit", tty.painted_rows())
                tty.send("\x1b[27u")
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_settings_filter_and_guide_keep_the_search_and_first_choice_in_place(self):
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("/settings\r")
                query = row_of(tty, "/ search")
                self.assertEqual(row_of(tty, "j/k move"), query)
                first = row_of(tty, "› Auto-compact")
                tty.wait("? more")
                tty.send("?")
                tty.wait("gg/G first/last")
                if columns == 38:
                    tty.wait("h/l change · Tab section")
                tty.wait("Esc back")
                self.assertEqual(row_of(tty, "› Auto-compact", history=True), first)
                tty.send("?/")
                self.assertEqual(row_of(tty, "/ ▏ Search settings"), query)
                tty.send("image")
                filtered = row_of(tty, "/ image")
                self.assertGreaterEqual(filtered, query)
                first_match = row_of(tty, "› Image protocol")
                self.assertEqual(first_match, filtered + (5 if columns == 38 else 2))
                tty.wait("Esc show all")
                tty.send(hover(5, first_match + 1))
                tty.wait("› Image width")
                tty.send(" prot")
                compact = row_of(tty, "/ image prot")
                self.assertGreaterEqual(compact, filtered + 4)
                tty.send("ocol")
                self.assertEqual(row_of(tty, "/ image protocol"), compact)
                self.assertEqual(row_of(tty, "› Image protocol", history=True), compact + (5 if columns == 38 else 2))
                tty.send("\x1b[27u")
                tty.wait("› Auto-compact")
                tty.send("q")
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_short_palette_keeps_the_last_reply_visible_and_the_guide_on_the_same_rows(self):
        for columns, rows in ((38, 24), (80, 26), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("reply here\r")
                tty.wait("Done ✓")
                tty.send("draft")
                tty.wait_draft("draft")
                tty.send("\x12")
                opened = row_of(tty, "Command palette")
                tty.wait_frame("Quick access")
                query = row_of(tty, "▏ Type to search")
                first = row_of(tty, "› Quote last reply")
                controls = ("Esc draft", "? more", "Draft  draft")
                positions = [label_cell(tty, name, history=True) for name in controls]
                action = label_cell(tty, "Enter quote")
                if columns == 38:
                    # Four direct actions and a caption leave at least
                    # thirteen transcript rows above the draft and menu.
                    self.assertGreaterEqual(opened, 14)
                    self.assertEqual(row_of(tty, "▏ Type to search actions"), opened + 1)
                    rule = row_of(tty, "Tab → Quick access")
                    self.assertEqual(row_of(tty, "In this chat"), opened)
                    self.assertEqual(row_of(tty, "Quick access"), rule)
                    self.assertEqual(row_of(tty, "Quote last reply"), opened + 2)
                    self.assertEqual(row_of(tty, "╰ Insert full Markdown at cursor"), opened + 3)
                    self.assertEqual(row_of(tty, "Find in chat"), opened + 5)
                    target = row_of(tty, "Copy or quote lines")
                    self.assertEqual(target, opened + 4)
                    self.assertLess(target, rule)
                    tty.send(hover(5, target))
                    self.assertEqual(row_of(tty, "› Copy or quote lines"), target - 1)
                    self.assertEqual(row_of(tty, "╰ Select rendered lines"), target)
                    self.assertEqual(row_of(tty, "In this chat", history=True), opened)
                tty.send("quote lin")
                short = row_of(tty, "/ quote lin")
                self.assertEqual(short, query)
                tty.send("es")
                tty.wait_frame("/ quote lines")
                self.assertEqual(row_of(tty, "/ quote lines"), short)
                self.assertEqual(row_of(tty, "› Copy or quote lines", history=True), first)
                self.assertEqual(label_cell(tty, "Enter select", history=True), action)
                self.assertEqual([label_cell(tty, name, history=True) for name in controls], positions)
                if columns == 38:
                    self.assertEqual(row_of(tty, "╰ Select rendered lines", history=True), first + 1)
                tty.send("?")
                tty.wait("Esc back")
                self.assertEqual(row_of(tty, "/ quote lines", history=True), short)
                tty.send("\x1b[27u")
                tty.wait("? more")
                # Force a full paint. A stale reply from before the picker
                # opened cannot satisfy the assertion after a resize.
                tty.resize(columns + 1, rows)
                tty.wait("Copy or quote lines")
                tty.resize(columns, rows)
                self.assertLess(row_of(tty, "Done ✓"), row_of(tty, "Command palette"))
                self.assertEqual(row_of(tty, "› Copy or quote lines"), first)
                tty.send("zzzz")
                tty.wait_frame("No matches")
                self.assertEqual(row_of(tty, "No matches"), first)
                self.assertEqual(row_of(tty, "Ctrl+U clear", history=True), query)
                self.assertEqual([label_cell(tty, name, history=True) for name in controls], positions)
                self.assertNotIn("Enter select", tty.painted_rows())
                tty.send("\x15")
                tty.wait_frame("› Quote last reply")
                self.assertEqual(row_of(tty, "› Quote last reply"), first)
                self.assertEqual(row_of(tty, "▏ Type to search"), query)
                self.assertEqual(label_cell(tty, "Enter quote"), action)
                self.assertEqual([label_cell(tty, name, history=True) for name in controls], positions)
                tty.send("\x1b[27u")
                tty.wait("draft")
                tty.send("\x03")
                tty.wait_editor(rows)
        self.assertEqual(len(self.requests), 3)

    def test_phone_palette_destination_and_search_slash_follow_their_keys(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"tui.input.tab": "ctrl+g"}))
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("reply here\r")
            tty.wait("Done ✓")
            tty.send("saved draft")
            tty.wait_draft("saved draft")
            tty.send("\x12")
            x, y = label_cell(tty, "Ctrl+G → Quick access")
            tty.send(click(x + len("Ctrl+G → "), y))
            tty.wait("› /context")
            tty.wait("Ctrl+G → Sessions")
            tty.send("\x07")
            tty.wait("› /resume")
            progress = row_of(tty, "1–4 of 11")
            self.assertEqual(progress, row_of(tty, "Ctrl+G → Agents & tools"))
            tty.send("\x1b[B" * 4)
            self.assertEqual(row_of(tty, "2–5 of 11"), progress)
            self.assertEqual(row_of(tty, "Ctrl+G → Agents & tools"), progress)
            tty.send(click(*label_cell(tty, "▏ Type to search actions", history=True)) + "/")
            tty.wait("/ ▏ Search actions")
            tty.send("quote lines")
            tty.wait("› Copy or quote lines")
            tty.send("\x1b[27u")
            tty.wait("saved draft")
            tty.send("\x03")
            tty.wait_editor(24)
        self.assertEqual(len(self.requests), 1)

    def test_phone_palette_keeps_the_pointer_on_the_highlight_and_explains_long_matches(self):
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("\x12")
            tty.wait("▏ Type to search actions")
            tty.send("theme")
            query = row_of(tty, "/ theme▏")
            first = row_of(tty, "› Theme")
            self.assertEqual(row_of(tty, "│ Terminal color theme"), first - 2)
            self.assertEqual(row_of(tty, "Syntax theme"), first + 1)
            self.assertEqual(row_of(tty, "/reload"), first + 2)
            tty.send(hover(5, first + 2))
            tty.wait_frame("› /reload")
            self.assertEqual(row_of(tty, "› /reload"), first + 2)
            self.assertEqual(row_of(tty, "│ Reload keys, skills, prompts"), first - 3)
            self.assertEqual(row_of(tty, "/ theme▏", history=True), query)
            tty.send("?")
            tty.wait_frame("? less")
            self.assertIn("themes and context", tty.painted_rows())
            tty.send("\x1b[27u")
            tty.wait("? more")
            tty.send("\x1b[27u")
            tty.wait_editor(24)
        self.assertFalse(self.requests)

    def test_footer_layout_explains_stacking_at_the_actual_preview_width(self):
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("/cosmic-ui settings\r")
            tty.wait("Footer layout")
            tty.send("jj\rj")
            tty.wait("›   Three columns")
            tty.wait("Below 72 columns")
            tty.wait("compact · stacked")
            tty.resize(104, 28)
            tty.wait("Model, workspace and usage")
            tty.wait("comfortable · 104 columns")
            tty.send("j")
            tty.wait("Model and context beside")
            tty.resize(38, 24)
            tty.wait("Below 72 columns")
            tty.send("\x1b[27uq")
            tty.wait_editor(24)
        self.assertFalse((self.agent / "extensions/cosmic-ui.json").exists())

    def test_suggestions_anchor_the_editor_and_disambiguate_matching_files(self):
        (self.cwd / "token.ts").write_text("root")
        nested = self.cwd / "src"
        nested.mkdir(exist_ok=True)
        (nested / "token.ts").write_text("nested")
        for i, width in enumerate((38, 104)):
            with self.subTest(columns=width), self.terminal("--no-session", rows=24, columns=width) as tty:
                tty.send("Review 界")
                anchor = row_of(tty, "Review 界")
                tty.send(" @tok")
                path = row_of(tty, "src/token.ts")
                self.assertLess(path, anchor)
                self.assertEqual(row_of(tty, "Review 界", history=True), anchor)
                tty.send(click(6, path))
                tty.wait("Review 界 src/token.ts ")
                self.assertEqual(len(self.requests), i)
                tty.send("\r")
                tty.wait("Done ✓")
                self.assertEqual(self.content(i)[0]["text"], "Review 界 src/token.ts")

    def test_autocomplete_never_labels_clear_draft_as_a_dismiss_shortcut(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"tui.select.cancel": "ctrl+c"}))
        (self.cwd / "token.txt").write_text("nothing")
        with self.terminal("--no-session", model="lab/demo-alpha", columns=104, rows=28) as tty:
            tty.send("\x16")
            tty.wait("Image 1")
            tty.send("Review @tok")
            tty.wait("token.txt")
            tty.wait("Esc close")
            self.assertNotIn(b"Ctrl+C close", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\x1b")
            tty.wait("\x1b[?7h")
            tty.send(" later\r")
            tty.wait("Done ✓")
        self.assertEqual(self.content()[0]["text"], "Review @tok later")
        self.assertEqual(len(self.content()), 2)

    def test_narrow_slash_completion_explains_the_focus_and_uses_resolved_keys(self):
        (self.agent / "keybindings.json").write_text(json.dumps({
            "tui.input.tab": "ctrl+y", "tui.select.confirm": "ctrl+j"
        }))
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("/")
            tty.wait("Ctrl+Y fill")
            tty.wait("Ctrl+J run")
            tty.wait("Find commands, settings and models")
            tty.send("\x1b[B")
            tty.wait("Inspect token use and compaction")
            tty.send("\x19")
            tty.wait("/context ")
            self.assertFalse(self.requests)
            tty.send("\x03")
            tty.wait_editor(rows=24)

    def test_clicking_command_completion_only_fills_the_draft(self):
        with self.terminal("--no-session") as tty:
            tty.send("/sett")
            y = row_of(tty, "settings")
            tty.send(click(6, y))
            tty.wait("/settings ")
            self.assertFalse(self.requests)
            tty.send("\x03continue\r")
            tty.wait("Done ✓")
        self.assertEqual(self.content()[0]["text"], "continue")

    def test_pasted_command_keeps_the_draft_and_attached_image(self):
        command = "!echo marker > guard-check # " + "x" * 1200
        marker = self.cwd / "guard-check"
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            tty.send("\x16")
            tty.wait("Image 1")
            tty.send(drop(command) + "\r")
            tty.until(lambda: marker.exists() or b"Remove attached images" in tty.log,
                      "pasted command rejected")
            self.assertFalse(marker.exists())
            tty.send("\x01explain \r")
            tty.wait("Done ✓")
        text, image = self.content()
        self.assertEqual(text["text"], "explain " + command)
        self.assertEqual(image["type"], "image_url")

    def test_backspace_focus_and_commands_do_not_discard_images(self):
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            tty.send("\x16")
            tty.wait("Image 1")
            tty.send("\x7f")
            tty.wait("x remove")
            tty.send("\r")
            tty.wait(f"{ATTACHMENTS_KEY} preview")
            tty.send("!echo test\r")
            tty.wait("Remove attached images")
            self.assertFalse(self.requests)
            tty.send("\x15describe\r")
            tty.wait("Done ✓")
        text, image = self.content()
        self.assertEqual(text["text"], "describe")
        self.assertEqual(image["type"], "image_url")

    def test_footer_filter_and_syntax_sample_keep_search_and_help_distinct(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"app.menu.help": "ctrl+y"}))
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("/cosmic-ui settings\r")
            tty.wait("OpenAI auto")
            tty.send("?")
            tty.wait("gg/G first/last")
            tty.send("?iGit changes")
            tty.wait("› Git changes")
            tty.wait("Ctrl+Y more")
            tty.send("\x19")
            tty.wait("Esc back")
            tty.send("\x1b")
            tty.wait("Ctrl+Y more")
            tty.send("\r")
            tty.wait("Workspace")
            tty.wait("› Git changes")
            tty.send("q")
            tty.wait_editor(24)
            self.assertFalse((self.agent / "extensions/cosmic-ui.json").exists())
            tty.send("/settings\r")
            tty.wait("Auto-compact")
            tty.send("/syntax theme\r")
            tty.wait("src/main.blood")
            tty.wait("✓ terminal")
            tty.send("?")
            tty.wait("gg/G first/last")
            tty.send("?/dracula")
            tty.wait("Ctrl+Y more")
            tty.wait("src/main.blood")
            tty.send("\x19")
            tty.wait("Esc back")
            tty.send("\x1b")
            tty.wait("Ctrl+Y more")
            tty.send("\x1b")
            tty.wait("✓ terminal")
            tty.send("q")
            tty.wait("Settings · All")
            tty.wait("/ syntax theme")
            tty.wait("› Syntax theme")
            self.assertFalse((self.agent / "code-previews.json").exists())
            tty.send("q")
            tty.wait_editor(24)

    def test_plugin_picker_hints_follow_remapped_actions(self):
        (self.agent / "keybindings.json").write_text(json.dumps({
            "tui.select.confirm": "ctrl+y", "tui.select.cancel": "ctrl+t",
        }))
        with self.terminal("--no-session", "--approve", rows=35) as tty:
            tty.send("/code-previews settings\r")
            tty.wait("Code Previews settings")
            tty.wait("Ctrl+Y choose")
            tty.wait("Ctrl+T back")
            tty.send("\x14")
            tty.wait_editor(35)
            tty.send("/cosmic-ui settings\r")
            tty.wait("Cosmic UI settings · Global")
            tty.wait("Ctrl+Y turn off")
            tty.wait("Ctrl+T close")
            tty.send("\x14")
            tty.wait_editor(35)
