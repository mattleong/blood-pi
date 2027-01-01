"""Normal-mode jumps use only a private clipboard, browser stub and loopback model."""
import unittest

import clipboard
import terminal
from cli import Harness
from interaction import click, hover, label_cell, row_of
from preview_cosmic_reference import fixture
from subagents import Tree, content, launch, start


class JumpTests(Harness):
    terminal = terminal.TerminalTests.terminal
    executable = clipboard.PasteTests.executable

    def setUp(self):
        super().setUp()
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        self.env.update(PATH=f"{self.bin}:/usr/bin:/bin", WAYLAND_DISPLAY="fixture", TERM_PROGRAM="Rex")
        self.copied = self.home / "copied"
        self.opened = self.home / "opened"
        for command in ("pbcopy", "wl-copy"):
            self.executable(command, 'cat > "$HOME/copied"')
        for command in ("open", "xdg-open"):
            self.executable(command, 'printf "%s" "$1" > "$HOME/opened"')

    def linked_reply(self, text):
        def serve(response, *_):
            response.send_response(200)
            response.send_header("Content-Type", "text/event-stream")
            response.end_headers()
            response.chunk({"role": "assistant", "content": text})
            response.chunk({}, "stop")
            response.wfile.write(b"data: [DONE]\r\n\r\n")

        self.serve_model = serve
        self.settings({"terminal": {"hyperlinks": True}})

    def test_file_find_is_literal_and_selection_copies_visible_source_without_losing_position(self):
        path = self.cwd / "focus.py"
        self.linked_reply("Read focus.py:2.")
        for columns in (38, 104):
            lines = [f"row_{i} = {i}" for i in range(58)]
            lines[1] = f"first_{columns} = 'i  mode?'"
            lines[2] = "password=hidden_from_reader"
            lines[39] = "other = 'i mode?'"
            lines[44] = "second = 'i  mode?'"
            path.write_text("\n".join(lines))
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=24) as tty:
                tty.send("inspect\r")
                tty.wait("\x1b]8;;" + path.resolve().as_uri())
                tty.send("drft\x1b[D\x1b[D\x1bnsa")
                tty.wait_frame(lines[1])
                path.write_text("changed_after_open")
                tty.send("/i  mode?")
                tty.wait_frame("1/2")
                self.assertIn("Esc file", tty.painted_rows())
                tty.send("\r")
                tty.wait_frame("Esc Normal")
                tty.send("n")
                tty.wait_frame(lines[44])
                tty.send("/first_")
                tty.wait_frame(lines[1])
                tty.send("\x1b[27u")
                tty.wait_frame(lines[44])
                tty.send("N")
                tty.wait_frame(lines[1])
                tty.send("vj")
                tty.wait_frame("2 lines")
                self.assertIn("Esc file", tty.painted_rows())
                tty.send("y")
                tty.wait_frame("Esc Normal")
                expected = lines[1] + "\n[REDACTED]"
                tty.until(lambda: self.copied.exists() and self.copied.read_text() == expected, "source selection")
                self.assertNotIn(b"changed_after_open", tty.log)
                self.assertNotIn(b"hidden_from_reader", tty.log)
                tty.send("\x1b[27u")
                tty.wait_frame("Space actions")
                tty.send("ia")
                tty.wait_draft("draft")
                tty.send("\x03")
        self.assertEqual(len(self.requests), 2)

    def test_file_help_offers_only_applicable_search_and_selection_taps(self):
        path = self.cwd / "guide.py"
        lines = [f"row_{i} = {i}" for i in range(64)]
        lines[0], lines[39], lines[55] = "first = 'Aim'", "second = 'Aim'", "third = 'aim'"
        path.write_text("\n".join(lines))
        self.linked_reply("Read guide.py:1.")
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=24) as tty:
                tty.send("inspect\r")
                tty.wait("\x1b]8;;" + path.resolve().as_uri())
                tty.send("drft\x1b[D\x1b[D\x1bnsa")
                tty.wait_frame("On disk")
                self.assertNotIn("/ find text", tty.painted_rows())
                tty.send("?")
                tty.wait_frame("/ find text")
                self.assertNotIn("n/N matches", tty.painted_rows())
                tty.send(click(*label_cell(tty, "/ find text", history=True)))
                tty.wait_frame("Preview only · case-sensitive")
                tty.send("Aim")
                tty.wait_frame("1/2")
                tty.send("\r?")
                tty.wait_frame("n/N matches")
                tty.send(click(*label_cell(tty, "n/N matches", history=True)))
                tty.wait_frame(lines[39])
                tty.send("?")
                tty.wait_frame("n/N matches")
                x, y = label_cell(tty, "n/N matches", history=True)
                tty.send(click(x + 2, y))
                tty.wait_frame(lines[0])
                tty.send("?")
                tty.wait_frame("v select")
                tty.send(click(*label_cell(tty, "v select", history=True)))
                tty.wait_frame("Esc file")
                tty.send("y")
                tty.until(lambda: self.copied.exists() and self.copied.read_text() == lines[0], "selected line")
                tty.wait_frame("Esc Normal")
                tty.send("ia")
                tty.wait_draft("draft")
                tty.send("\x03")
        self.assertEqual(len(self.requests), 2)

    def test_snapshot_search_and_select_unwind_to_the_recorded_file_before_the_draft(self):
        for columns in (38, 104):
            line = f"const retry = {columns};"
            log = fixture(self, [("read", {"path": "a.ts"}, "const version = 1;"),
                                 ("read", {"path": "b.ts"}, line + "\npassword=hidden_in_snapshot")])
            (self.cwd / "b.ts").write_text("live_file_unrelated")
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=24, ready="End of items") as tty:
                tty.send("draft!\x1b[D\x0f")
                tty.wait_frame("read b.ts")
                viewer_start = len(tty.log)
                tty.send(click(*label_cell(tty, "read b.ts", history=True)))
                tty.wait_frame("Snapshot · b.ts")
                tty.send(" /")
                tty.wait_frame("Preview only · case-sensitive")
                tty.send("retry\r")
                tty.wait_frame("Esc draft")
                tty.send("v")
                tty.wait_frame("Esc file")
                tty.send(click(*label_cell(tty, "Esc file", history=True)))
                tty.wait_frame("Esc draft")
                tty.send("vjy")
                expected = line + "\n[REDACTED]"
                tty.until(lambda: self.copied.exists() and self.copied.read_text() == expected, "snapshot selection")
                self.assertNotIn(b"live_file_unrelated", tty.log[viewer_start:])
                self.assertNotIn(b"hidden_in_snapshot", tty.log[viewer_start:])
                tty.send("ix")
                tty.wait_draft("draftx!")
                tty.send("\x03")
        self.assertFalse(self.requests)

    def test_file_leader_only_offers_actions_for_the_opened_source(self):
        path = self.cwd / "focus.py"
        path.write_text("active_item = 1\n")
        self.linked_reply("Read focus.py:1.")
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=24) as tty:
                tty.send("inspect\r")
                tty.wait("\x1b]8;;" + path.resolve().as_uri())
                tty.send("drft\x1b[D\x1b[D\x1bnsa")
                tty.wait_frame("active_item = 1")
                tty.send(" ")
                tty.wait_frame("Copy path")
                self.assertIn("Show labels", tty.painted_rows())
                self.assertNotIn("Unwrap lines", tty.painted_rows())
                self.assertNotIn("Last line", tty.painted_rows())
                tty.send(click(*label_cell(tty, "Copy path", history=True)))
                tty.wait("Copied")
                self.assertEqual(self.copied.read_text(), "focus.py:1")
                tty.send("ia")
                tty.wait_draft("draft")
                tty.send("\x03")
        self.assertEqual(len(self.requests), 2)
        self.assertFalse(self.opened.exists())

    def test_palette_opens_visible_sources_and_returns_to_the_original_reader_or_draft(self):
        first = self.cwd / "session.ts"
        first.write_text("first_line\nselected_line\npassword=never_in_palette\n")
        (self.cwd / "retry.ts").write_text("retry_code\n")
        self.linked_reply("See session.ts:2 and retry.ts:1.")
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=24) as tty:
                tty.send("inspect\r")
                tty.wait("\x1b]8;;" + first.resolve().as_uri())
                tty.send("draft!\x1b[D")
                tty.wait("draft!")
                tty.send("\x12")
                tty.wait_frame("› Quote last reply")
                frame = tty.painted_rows()
                self.assertLess(frame.index("Quote last reply"), frame.index("View session.ts:2"))
                self.assertLess(frame.index("View session.ts:2"), frame.index("View retry.ts:1"))
                self.assertLess(frame.index("View retry.ts:1"), frame.index("Copy or quote lines"))
                tty.send("session")
                tty.wait_frame("› View session.ts:2")
                frame = tty.painted_rows()
                self.assertRegex(frame, r"View session\.ts:2 +On disk")
                if columns == 38:
                    self.assertIn("Current project file", frame)
                self.assertNotIn(b"selected_line", tty.log)
                tty.send("\r")
                tty.wait("y copy path")
                tty.wait("Esc draft")
                tty.wait_frame("selected_line")
                frame = tty.painted_rows()
                self.assertRegex(frame, r"On disk · session\.ts +1–3/3")
                self.assertIn("[REDACTED]", frame)
                self.assertNotIn("i edit", frame)
                if columns == 38:
                    self.assertIn(" File  y copy path Esc draft   ? more", frame)
                tty.send("?")
                tty.wait_frame("i edit")
                self.assertIn("selected_line", tty.painted_rows())
                tty.send("?")
                tty.wait_frame("Esc draft")
                tty.send("\x1b[27ux")
                tty.wait("draftx!")
                tty.send("\x1bn\x12/session")
                tty.wait_frame("› /session")
                tty.send("\x15retry.ts")
                tty.wait("View retry.ts:1")
                tty.send("\r")
                tty.wait_frame("retry_code")
                self.assertRegex(tty.painted_rows(), r"On disk · retry\.ts +1/1")
                tty.wait("Esc Normal")
                tty.send("\x1b[27u")
                tty.wait_frame(" Normal   ")
                tty.send("\x12retry.ts\r")
                tty.wait("retry_code")
                tty.send("iy")
                tty.wait("draftxy!")
                tty.send("\x15\x0b")
                self.assertNotIn(b"never_in_palette", tty.log)
        self.assertEqual(len(self.requests), 2)
        self.assertFalse(self.opened.exists())
        self.assertFalse(self.copied.exists())

    def test_palette_revalidates_the_project_boundary_on_accept_and_never_retargets_enter(self):
        source = self.cwd / "entry.py"
        source.write_text("first_version")
        outside = self.home / "outside.py"
        outside.write_text("outside_project")
        self.linked_reply("Read entry.py:1.")
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("inspect\r")
            tty.wait("\x1b]8;;" + source.resolve().as_uri())
            tty.send("draft\x12entry.py")
            tty.wait("View entry.py:1")
            source.unlink()
            source.symlink_to(outside)
            tty.send("\r")
            tty.wait("File unavailable")
            source.unlink()
            source.write_text("unexpected_replacement")
            tty.send("\r\x12x")
            tty.wait("draftx")
            tty.send("\x15")
            for marker in (b"first_version", b"outside_project", b"unexpected_replacement"):
                self.assertNotIn(marker, tty.log)
        self.assertEqual(len(self.requests), 1)
        self.assertFalse(self.opened.exists())

    def test_source_copy_and_link_open_require_explicit_keys(self):
        (self.cwd / "probe.py").write_text("at_start = 0\nvisible_at_line_two = 1\n")
        url = "https://example.com/destination"
        with self.terminal("--no-session") as tty:
            tty.send(f"inspect probe.py:2 and {url}\r")
            tty.wait("Done ✓")
            tty.send("kept draft\x1b[D\x1bns")
            tty.wait_frame(" Jump   ")
            tty.send("a")
            tty.wait("visible_at_line_two")
            tty.wait("On disk · probe.py")
            tty.wait("y copy")
            self.assertFalse(self.copied.exists())
            tty.send("s")
            tty.wait_frame(" Jump   ")
            tty.send("s")
            tty.wait("Link destination")
            tty.wait("Enter open")
            tty.wait("Esc jump")
            self.assertFalse(self.opened.exists())
            tty.send("\r")
            tty.until(self.opened.exists, "explicit browser request")
            tty.wait_frame(" Normal   ")
            self.assertEqual(self.opened.read_text(), url)
            tty.send("say")
            tty.wait("Copied")
            self.assertEqual(self.copied.read_text(), "probe.py:2")
            tty.send("i!\r")
            tty.wait("Done ✓")
        self.assertEqual(self.requests[-1][2]["messages"][-1]["content"][0]["text"], "kept draf!t")

    def test_edit_exits_each_jump_depth_without_opening_copying_or_submitting(self):
        (self.cwd / "review.py").write_text("answer = 42\n")
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("review.py:1\r")
            tty.wait("Done ✓")
            tty.send("draft!\x1b[D")
            for steps, cue, destination, addition in (
                ("", "Tap or type key", "Normal", "1"),
                ("a", "y copy path", "Normal", "2"),
                ("a\r", "y copy path", "Normal", "3"),
            ):
                tty.send("\x1bns" + steps)
                tty.wait(cue)
                tty.wait("Esc Normal ?" if not steps else "? more")
                tty.wait(f"Esc {destination}")
                tty.wait("i edit")
                tty.send("?")
                tty.wait("? less")
                tty.wait("Esc back")
                tty.send("i\x1b[13;1:2u" + addition)
                tty.wait("draft" + "123"[:int(addition)] + "!")
                self.assertEqual(len(self.requests), 1)
            tty.send("\x15\x0b")
        self.assertFalse(self.opened.exists())
        self.assertFalse(self.copied.exists())

    def test_source_selection_and_one_step_return_keep_the_caller_and_draft(self):
        (self.cwd / "review.ts").write_text("export async function refresh() {\n  return 1\n}\n")
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=24) as tty:
                tty.send("review.ts:1\r")
                tty.wait("Done ✓")
                tty.send("keep!\x1b[D\x1bns")
                tty.wait_frame(" Jump   ")
                tty.wait("Esc Normal")
                tty.send("?")
                tty.wait("a read")
                # Esc closes the guide. The file label needs no second confirmation.
                tty.send("\x1b[27ua")
                tty.wait_frame(" File   ")
                tty.wait("refresh()")
                tty.wait("Esc Normal")
                tty.wait("y copy path")
                self.assertNotIn(b"Enter view", tty.log[tty.start:])
                tty.send("?")
                tty.wait_frame("Esc back" if columns < 80 else "Esc close help")
                self.assertIn("s show labels", tty.painted_rows())
                tty.send("\x1b[27u")
                tty.wait("Esc Normal")
                tty.send("\x1b[27u\x1b[27;1:2u")
                tty.wait_frame(" Normal   ")
                tty.send("sa")
                tty.wait_frame(" File   ")
                tty.send("q\x1b[113;1:2u")
                tty.wait_frame(" Normal   ")
                tty.send("i me")
                tty.wait("keep me!")
                tty.send("\x12jump file\r")
                tty.wait_frame(" Jump   ")
                tty.send("a")
                tty.wait_frame(" File   ")
                self.assertIn("Esc draft", tty.painted_rows())
                tty.send("\x1b[27u here")
                tty.wait("keep me here!")
                tty.send("\x15\x0b")
        self.assertEqual(len(self.requests), 2)
        self.assertFalse(self.opened.exists())
        self.assertFalse(self.copied.exists())

    def test_hidden_and_sensitive_aliases_and_unreadable_sources_only_show_the_path(self):
        public = self.cwd / "public.py"
        public.write_text("source_must_not_be_read_through_alias")
        (self.cwd / ".hidden.py").symlink_to(public)
        (self.cwd / "credentials.py").symlink_to(public)
        (self.cwd / "binary.py").write_bytes(b"not_text\x00")
        (self.cwd / "large.py").write_bytes(b"too_large" * 32768)
        outside = self.home / "outside.py"
        outside.write_text("outside_project")
        (self.cwd / "escape.py").symlink_to(outside)
        with self.terminal("--no-session", columns=104, rows=24) as tty:
            tty.send("inspect .hidden.py credentials.py binary.py large.py escape.py absent.py\r")
            tty.wait("Done ✓")
            tty.send("draft\x1bns")
            tty.wait_frame(" Jump   ")
            for label in "asdfjk":
                tty.send(label)
                tty.wait("File path")
                tty.wait("y copy path")
                tty.wait("Esc jump")
                self.assertNotIn(b"j/k scroll", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
                tty.send("\rq")
                tty.wait_frame(" Jump   ")
            tty.send("qi\x15")
            for marker in (b"source_must_not_be_read_through_alias", b"not_text", b"too_large", b"outside_project"):
                self.assertNotIn(marker, tty.log)
        self.assertFalse(self.opened.exists())
        self.assertFalse(self.copied.exists())

    def test_click_preview_anchors_and_restores_chat_across_motion_and_resize(self):
        log = fixture(self, [
            ("read", {"path": "session.ts"}, "export const retryLimit = 2;"),
            ("read", {"path": "retry.ts"}, "export const shouldRetry = (status: number) => status >= 500;"),
        ])
        prompt = "Check the session refresh logic."
        reply = "Refresh retries twice on server errors. A 401 ends the session immediately."
        log.write_text(log.read_text().replace("Preview probes", prompt).replace("End of items", reply))
        draft = "Add a test for a timeout."
        # Once a conversation is open neither startup setting should
        # displace a reply or an inspection tooltip.
        for quiet, columns, rows in ((True, 38, 24), (True, 104, 28), (False, 38, 24), (False, 104, 28)):
            self.settings({"quietStartup": quiet, "retry": {"enabled": False}})
            with self.subTest(columns=columns, quiet=quiet), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=rows, ready="immediately.") as tty:
                tty.send(draft + "\x0f")
                tty.wait_frame("read retry.ts")
                first = label_cell(tty, "read session.ts")
                second = label_cell(tty, "read retry.ts")
                before = tty.painted_rows()
                self.assertNotIn("Find actions", before)
                tty.send(click(*first, 8))
                tty.wait_frame("View session.ts")
                frame = tty.painted_rows()
                for text in ("read session.ts", draft, "View saved tool result"):
                    self.assertIn(text, frame)
                self.assertNotIn("Quote reply", frame)
                # A tooltip may temporarily cover nearby text. Motion must
                # not retarget it; Escape restores all of the underlying rows.
                tty.send(hover(*second) + hover(*first) + hover(*second))
                with self.assertRaisesRegex(AssertionError, "Timed out"):
                    tty.wait("View retry.ts", timeout=.35)
                tty.send("\x1b[27u")
                tty.until(lambda: "View session.ts" not in tty.painted_rows(), "dismissed")
                for text in (prompt, "2 reads", "read retry.ts", "Refresh retries", "401", "immediately.", draft):
                    self.assertIn(text, tty.painted_rows())
                tty.send(click(*second, 8))
                tty.wait_frame("View retry.ts")
                self.assertNotIn("View session.ts", tty.painted_rows())
                tty.resize(*((104, 28) if columns == 38 else (38, 24)))
                tty.wait_frame(draft)
                resized = tty.painted_rows()
                self.assertIn(prompt, resized)
                self.assertIn("read retry.ts", resized)
                self.assertNotIn("View saved tool result", resized)
                self.assertNotIn("View retry.ts", resized)
                tty.send("\x15")

    def test_expanded_reads_open_the_recorded_result_by_touch_and_palette(self):
        log = fixture(self, [("read", {"path": "a.ts"}, "const version = 1;"),
                             ("read", {"path": "b.ts"}, "const retry = 2;\npassword=hide_in_reader")])
        # Replay may refer to an older checkout. Neither path may be read.
        outside = self.home / "replacement.ts"
        outside.write_text("replacement_outside_workspace")
        (self.cwd / "a.ts").symlink_to(outside)
        current = self.cwd / "b.ts"
        current.write_text("newer_version_on_disk")
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=24, ready="End of items") as tty:
                tty.send("draft!\x1b[D\x0f")
                tty.wait("2 reads")
                x, y = label_cell(tty, "read b.ts")
                x += len("read ")
                tty.send(click(x, y, 8))
                tty.wait("View saved tool result")
                tty.wait("View b.ts")
                tty.send(click(x, y))
                tty.wait("Snapshot · b.ts")
                tty.wait("[REDACTED]")
                tty.wait_frame("Esc draft")
                frame = tty.painted_rows()
                self.assertNotIn("Tool output: expanded", frame)
                self.assertLess(frame.index("Reply"), frame.index("End of items"))
                self.assertLess(frame.index("End of items"), frame.index("Snapshot · b.ts"))
                self.assertRegex(frame, r"Snapshot · b\.ts +1–2/2")
                self.assertNotIn("hide_in_reader", frame)
                self.assertNotIn("Preview probes", frame)
                # The retained reply is plain context. A pointer over it
                # cannot activate a covered link, read or tool group.
                x, y = label_cell(tty, "End of items")
                tty.send(hover(x, y) + click(x, y) + "w")
                tty.wait("w wrap")
                self.assertNotIn(b"View saved tool result", tty.log[tty.start:])
                tty.send("\x1b[27ux")
                tty.wait("draftx!")
                tty.send("\x1bn\x12file a.ts")
                # View a.ts can also appear in the unfiltered list.
                tty.wait_frame("file a.ts")
                frame = tty.painted_rows()
                self.assertIn("› View a.ts", frame)
                self.assertRegex(frame, r"View a\.ts +Snapshot")
                if columns == 38:
                    self.assertIn("Saved tool output", frame)
                tty.send("\r")
                tty.wait("Snapshot · a.ts")
                tty.wait_frame("Esc Normal")
                self.assertIn("End of items", tty.painted_rows())
                tty.send("iy")
                tty.wait("draftxy!")
                tty.send("\x15\x0b")
                self.assertNotIn(b"replacement_outside_workspace", tty.log)
                self.assertNotIn(b"newer_version_on_disk", tty.log)
        self.assertEqual(current.read_text(), "newer_version_on_disk")
        self.assertFalse(self.requests)
        self.assertFalse(self.opened.exists())
        self.assertFalse(self.copied.exists())

    def test_snapshot_link_and_group_disclosure_have_separate_tap_targets(self):
        code = "const records = await fetchOrders(account.id, options);"
        log = fixture(self, [("read", {"path": "orders.ts"}, code),
                             ("read", {"path": "retry.ts"}, "const retryLimit = 2;")])
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=24, ready="End of items") as tty:
                tty.send("keep draft\x0f")
                tty.wait_frame("read retry.ts")
                x, _ = label_cell(tty, "Snapshot")
                _, y = label_cell(tty, "read orders.ts")
                last = row_of(tty, "fetchOrders(account.id, options);")
                self.assertEqual(row_of(tty, "read retry.ts"), last + 2)
                if columns == 38:
                    self.assertEqual(last, y + 2)
                    self.assertIn("↳ fetchOrders(account.id, options);", tty.painted_rows())
                else:
                    self.assertEqual(last, y + 1)
                    self.assertIn(code, tty.painted_rows())
                tty.send(click(x, y))
                tty.wait_frame("Snapshot · orders.ts")
                tty.send("\x1b[27u")
                tty.wait_frame("read orders.ts")
                tty.send(click(*label_cell(tty, "▾ Explored")))
                tty.wait_frame("▸ Explored")
                frame = tty.painted_rows()
                self.assertNotIn("Snapshot", frame)
                self.assertNotIn("fetchOrders", frame)
                self.assertIn("keep draft", frame)
                tty.send("\x15\x0b")
        self.assertFalse(self.requests)
        self.assertFalse(self.opened.exists())
        self.assertFalse(self.copied.exists())

    def test_jump_action_labels_follow_their_targets_across_resize(self):
        self.settings({"quietStartup": True})
        log = fixture(self, [
            ("read", {"path": "session.ts"}, "recorded_session"),
            ("read", {"path": "retry.ts"}, "recorded_retry"),
        ])
        log.write_text(log.read_text().replace("End of items", "See session.ts:1 and retry.ts:1."))
        (self.cwd / "retry.ts").write_text("current_retry\n")
        with self.terminal("--session", str(log), "--approve", columns=38, rows=24, ready="retry.ts:1") as tty:
            tty.send("draft!\x1b[D\x1bns")
            tty.wait_frame("Tap or type key")
            for cue in ("[a] Expand", "[s] Read", "[d] Read", "[f] Read", "[j] Read", "Tap or type key"):
                self.assertIn(cue, tty.painted_rows())
            self.assertNotIn("current_retry", tty.painted_rows())
            tty.resize(104, 28)
            tty.wait_frame("Read files from disk")
            x, y = label_cell(tty, "[j] Read", history=True)
            tty.send(click(x + 7, y))
            tty.wait_frame("current_retry")
            self.assertIn("On disk · retry.ts", tty.painted_rows())
            self.assertNotIn("recorded_retry", tty.painted_rows())
            tty.send("s")
            tty.wait_frame("[a] Expand")
            x, y = label_cell(tty, "[a] Expand", history=True)
            tty.send(click(x + 9, y))
            tty.wait_frame("recorded_retry")
            tty.send("s")
            tty.wait_frame("[a] Collapse")
            tty.send("a")
            tty.wait_frame("▸ Explored")
            tty.send("i ok")
            tty.wait("draft ok!")
            tty.send("\x15\x0b")
        self.assertFalse(self.requests)
        self.assertFalse(self.opened.exists())
        self.assertFalse(self.copied.exists())

    def test_tool_group_jump_toggles_without_consuming_draft(self):
        self.settings({"codePreview": {"toolCallCollapsedStyle": "compact"}})
        log = fixture(self, [("read", {"path": f"file-{i}.txt"}, f"hidden body {i}") for i in range(3)])
        with self.terminal("--session", str(log), "--approve", columns=38, rows=24, ready="End of items") as tty:
            tty.send("draft\x1bnsa")
            tty.wait("hidden body 2")
            tty.send("\r")
            tty.wait("▸ Explored")
            tty.send("i\x15")
        self.assertFalse(self.requests)

    def test_read_only_file_jump_uses_one_snapshot_and_returns_to_the_same_draft(self):
        path = self.cwd / "review.py"
        lines = [f"answer_{n} = {n}" for n in range(1, 81)]
        lines[8] = "password=must_stay_private"
        lines[9] = "\x1b]0;private title\x07safe_value = 1"
        path.write_text("\n".join(lines))
        with self.terminal("--no-session", rows=24, columns=38) as tty:
            tty.send("read review.py:8\r")
            tty.wait("Done ✓")
            tty.send("draft!\x1b[D\x1bnsa")
            tty.wait_frame(" File   ")
            tty.wait("answer_8")
            path.write_text("replaced_after_read")
            tty.wait("j/k scroll")
            tty.wait("answer_13")
            tty.wait("[REDACTED]")
            tty.wait("safe_value")
            self.assertNotIn(b"must_stay_private", tty.log)
            self.assertNotIn(b"private title", tty.log)
            tty.send("G")
            tty.wait("answer_80")
            tty.resize(104, 28)
            tty.wait("answer_80")
            tty.send("gg")
            tty.wait("answer_1 = 1")
            self.assertNotIn(b"replaced_after_read", tty.log)
            tty.send("q")
            tty.wait_frame(" Normal   ")
            tty.send("i check\r")
            tty.wait("Done ✓")
        self.assertFalse(self.opened.exists())
        self.assertFalse(self.copied.exists())
        self.assertEqual(self.requests[-1][2]["messages"][-1]["content"][0]["text"], "draft check!")

    def test_narrow_reader_wraps_pan_and_resize_preserve_reference_and_caret(self):
        declaration = "export async function refresh() {"
        condition = "if (retryable && response.failed) { break; }"
        nested = "    if (!shouldRetry(res.status) || attempts >= retryLimit)"
        lines = [declaration, condition, nested, "return staleSession();", "}", "password=never_visible"]
        (self.cwd / "wrap.ts").write_text("\n".join(lines))
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("read wrap.ts:2\r")
            tty.wait("Done ✓")
            tty.send("draft!\x1b[D\x1bnsa")
            tty.wait_frame(" File   ")
            tty.wait("w unwrap")
            tty.wait(declaration)
            tty.wait("› 2 if (retryable && response.failed)")
            tty.wait("↳ { break; }")
            tty.wait_frame("[REDACTED]")
            x, y = label_cell(tty, "if (!shouldRetry")
            self.assertEqual(label_cell(tty, "|| attempts"), (x, y + 1))
            tty.send("w")
            tty.wait("w wrap")
            tty.wait("response.failed)…")
            tty.send("ll")
            tty.wait("response.failed) { break; }")
            tty.send("h")
            # The nested condition makes the document wide enough for
            # two full eight-cell pans. One step left lands at offset 8.
            tty.wait(condition[8:41] + "…")
            tty.send("0")
            tty.wait("response.failed)…")
            tty.send("w")
            tty.wait("↳ { break; }")
            tty.send("l")
            tty.wait("w wrap")
            tty.send("0")
            tty.wait("w unwrap")
            tty.resize(104, 28)
            tty.wait(condition)
            tty.wait(nested)
            tty.resize(38, 24)
            tty.wait_frame("↳ { break; }")
            self.assertEqual(label_cell(tty, "|| attempts"), (x, y + 1))
            tty.send("\x1b")
            tty.wait_frame(" Normal   ")
            tty.send("i still\r")
            tty.wait("Done ✓")
        self.assertNotIn(b"never_visible", tty.log)
        self.assertEqual(self.requests[-1][2]["messages"][-1]["content"][0]["text"], "draft still!")

    def test_pair_prefix_reset_and_hidden_file_preview(self):
        (self.cwd / ".private.py").write_text("private_body_must_not_be_visible = 1")
        files = " ".join(f"x{i}.py" for i in range(9)) + " .private.py"
        with self.terminal("--no-session", columns=100) as tty:
            tty.send(f"inspect {files}\r")
            tty.wait("Done ✓")
            tty.send("\x1bnsh")
            tty.wait_frame("Next letter")
            self.assertIn(" Jump     ", tty.painted_rows())
            self.assertIn("First key h", tty.painted_rows())
            tty.wait("Esc jump")
            tty.send("\x7f")
            tty.wait_frame(" Jump   ")
            tty.send("hs")
            tty.wait("File path")
            self.assertNotIn(b"private_body_must_not_be_visible", tty.log)
            tty.send("y")
            tty.wait("Copied")
            self.assertEqual(self.copied.read_text(), ".private.py")
            tty.send("i")

    def test_blocked_link_cannot_be_opened_with_enter(self):
        with self.terminal("--no-session") as tty:
            tty.send("inspect http://example.org/insecure\r")
            tty.wait("Done ✓")
            tty.send("\x1bnsa")
            tty.wait("Link destination")
            tty.wait("y copy")
            self.assertNotIn(b"Enter open", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\rq")
            tty.wait_frame(" Jump   ")
            tty.send("qi")
        self.assertFalse(self.opened.exists())
        self.assertFalse(self.copied.exists())

    def test_streaming_cannot_reassign_a_label_or_abort_on_escape(self):
        def stream(response, _):
            response.send_response(200)
            response.send_header("Content-Type", "text/event-stream")
            response.end_headers()
            response.chunk({"role": "assistant", "content": "Read alpha.py first"})
            self.release.wait(8)
            response.chunk({"content": "\n\n" + "new row\n\n" * 32 + "Read beta.py next"})
            response.chunk({}, "stop")
            response.wfile.write(b"data: [DONE]\r\n\r\n")

        self.serve_model = stream
        with self.terminal("--no-session") as tty:
            tty.send("review\r")
            tty.wait("Read alpha.py")
            tty.send("\x1bns")
            tty.wait_frame(" Jump   ")
            tty.send("\x1b")
            tty.wait_frame(" Normal   ")
            tty.send("s")
            tty.wait_frame(" Jump   ")
            self.release.set()
            tty.wait("Read beta.py")
            tty.wait("No visible targets")
            tty.send("ayq")
            tty.wait_frame(" Normal   ")
            tty.send("i")
        self.assertFalse(self.copied.exists())


class AgentJumps(Tree):
    terminal = terminal.TerminalTests.terminal

    def test_jump_to_live_agent_uses_the_visible_assignment(self):
        self.scripts = [start(launch(name="Editor"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which file?"}), None]
        with self.terminal("--no-session", "--approve", columns=108) as tty:
            tty.send("launch\r")
            tty.wait("Editor asks: Which file?")
            tty.wait_frame("▸ 1 agent waiting")
            tty.send("main draft\x1bnA")
            tty.wait_frame("⡯⢽ Editor  waiting for reply")
            tty.send("s")
            tty.wait_frame(" Jump   ")
            tty.send("d")
            tty.wait("Editor › ")
            tty.wait("Enter reply")
            tty.send("note.txt\r")
            tty.wait("completed")
            self.assertIn("Parent reply: note.txt", content(self.children[-1]))
            tty.send("\x1b[27u")
            tty.wait_frame("Esc chat")
            tty.send(click(*label_cell(tty, "Esc chat", history=True)))
            tty.wait("main draft")
            tty.send("i\x15")

    def test_sidebar_keeps_each_draft_when_jumping(self):
        def question(_peer, request):
            name = "Alpha" if "first task" in content(request) else "Beta"
            return "agent_contact_parent", {"kind": "question", "message": f"Continue {name}?"}

        self.scripts = [start(launch(name="Alpha", task="first task"), launch(name="Beta", task="second task"))]
        self.child_steps = [question, question]
        with self.terminal("--no-session", "--approve", columns=104, rows=32) as tty:
            tty.send("launch both\r")
            tty.wait("Continue Alpha?")
            tty.wait("Continue Beta?")
            tty.send("/subagents\r")
            tty.wait("Agents › Alpha")
            tty.send("\r")
            tty.wait("Enter reply")
            tty.send("first draft\x1bns")
            tty.wait_frame(" Jump   ")
            tty.send("i\x1b[13;1:2u!")
            tty.wait("first draft!")
            tty.send("\x7f\x1bns")
            tty.wait_frame(" Jump   ")
            tty.send("s")
            tty.wait("Beta › ")
            tty.send("isecond draft\x1bnss")
            tty.wait("Alpha › ")
            tty.wait("first draft")
            self.assertFalse(any("Parent reply:" in content(child) for child in self.children))
            tty.send(click(6, 2))
            tty.wait("Done ✓")


if __name__ == "__main__":
    unittest.main(verbosity=2)
