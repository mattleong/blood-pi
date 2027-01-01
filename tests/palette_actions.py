"""Exercise contextual actions and verify they do not send the draft."""
import json
import sys

import subagents
import terminal
import visual_select
from cli import Harness
from interaction import click, hover, label_cell, row_of


class PaletteActions(Harness):
    terminal = terminal.TerminalTests.terminal
    serve_model = visual_select.Visual.serve_model

    def test_default_quote_requires_a_fresh_press_and_holding_it_never_sends(self):
        self.wrapped_reply = "**Still a draft**"
        for width, binding, key, repeat in (
            (38, "enter", "\r", "\x1b[13;1:2u"),
            (104, "ctrl+y", "\x19", "\x1b[121;5:2u"),
        ):
            with self.subTest(binding=binding):
                (self.agent / "keybindings.json").write_text(json.dumps({
                    "tui.select.confirm": binding, "tui.input.submit": binding,
                }))
                with self.terminal("--no-session", columns=width, rows=24) as tty:
                    base = len(self.requests)
                    tty.send("question" + key)
                    tty.wait("Still a draft")
                    tty.send("Reply")
                    tty.wait_draft("Reply")
                    tty.send("\x12")
                    tty.wait_frame("› Quote last reply")
                    tty.send(repeat + "quote")
                    tty.wait_frame("/ quote")
                    frame = tty.painted_rows()
                    self.assertIn("› Quote last reply", frame)
                    self.assertIn("Copy or quote lines", frame)
                    if width == 38:
                        self.assertRegex(frame, r"Quote last reply +Markdown")
                        self.assertRegex(frame, r"Copy or quote lines +Rendered")
                    tty.send("\x15")
                    tty.wait_frame("▏ Type to search")
                    tty.send(key + repeat * 2 + "after")
                    tty.wait_frame("after")
                    self.assertIn("> **Still a draft**", tty.painted_rows())
                    self.assertEqual(len(self.requests), base + 1)
                    tty.send("\x03")
                    tty.wait_editor(24)

    def test_quote_last_reply_at_the_caret_is_one_undoable_edit(self):
        self.wrapped_reply = "Alpha\n**Beta**"
        for width in (38, 104):
            with self.subTest(width=width), self.terminal("--no-session", columns=width, rows=24) as tty:
                base = len(self.requests)
                tty.send("question\r")
                tty.wait("Beta")
                # Wait for the committed reply, not the last text delta.
                tty.send("drft\x1b[D\x1b[D")
                tty.wait_draft("drft")
                tty.send("\x12")
                tty.wait("Quote last reply")
                tty.send(click(*label_cell(tty, "Draft  drft")))
                tty.send("a")
                tty.wait("draft")
                tty.send("\x12quote last\r")
                tty.wait("> Alpha")
                tty.wait("> **Beta**")
                self.assertEqual(len(self.requests), base + 1)
                tty.send("\x1f-\r")
                tty.until(lambda: len(self.requests) == base + 2, "user submission after undo")
                self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"], "dra-ft")
                tty.wait("Beta")

    def test_quote_last_reply_is_inert_until_the_user_sends(self):
        self.wrapped_reply = "One\n\nTwo"
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("question\r")
            tty.wait("Two")
            tty.send("left-right\x1b[D\x1b[D\x1b[D\x1b[D\x1b[D")
            tty.wait_draft("left-right")
            tty.send("\x12")
            tty.wait("Quote last reply")
            tty.send(click(*label_cell(tty, "Quote last reply")) * 2)
            tty.wait("> Two")
            self.assertEqual(len(self.requests), 1)
            tty.send("now \r")
            tty.until(lambda: len(self.requests) == 2, "quoted draft")
            self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"],
                             "left-\n> One\n> \n> Two\nnow right")
            tty.wait("Two")

    def test_chevron_opens_actions_without_moving_the_caret(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"app.palette": "ctrl+q"}))
        for width in (38, 104):
            with self.subTest(width=width), self.terminal("--no-session", columns=width, rows=24) as tty:
                tty.send("drft\x1b[D\x1b[D")
                line = row_of(tty, "drft")
                tty.send(click(4, line, 8))
                tty.wait("Command palette")
                tty.wait("Ctrl+Q")
                tty.send(click(4, line))
                tty.wait("Quick access")
                tty.send("\x1b[27ua")
                # The palette can still be painting its Esc draft hint.
                # Wait for the actual composer before targeting its gutter.
                tty.wait_frame("› draft")
                line = row_of(tty, "› draft", history=True)
                # The space beside the arrow is still an editing target.
                tty.send(click(5, line) + "my ")
                tty.wait("my draft")
                tty.send("\x03")
                tty.wait_editor(24)
        self.assertFalse(self.requests)

    def test_shortcuts_by_name_or_short_prefix_preserve_the_draft(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"app.palette": "ctrl+w"}))
        for width in (38, 104):
            with self.subTest(width=width), self.terminal("--no-session", columns=width, rows=24) as tty:
                tty.wait("Ctrl+W Actions" if width == 38 else "Ctrl+W    Find actions")
                for query in ("k", "ke", "keys", "shortcuts", "/hotkeys"):
                    tty.send("my drft\x1b[D\x1b[D\x17")
                    tty.wait("Command palette")
                    tty.wait("Keyboard shortcuts")
                    tty.send(query + "\r")
                    tty.wait_frame("Shortcut reference")
                    self.assertIn("Draft  my drft", tty.painted_rows())
                    tty.send("\x1b[27u")
                    tty.wait("Command palette")
                    tty.send("\x1b[27ua")
                    tty.wait("my draft")
                    tty.send("\x03")
                    tty.wait_editor(24)
        self.assertFalse(self.requests)

    def test_filtered_shortcut_lookup_is_read_only_and_tapping_the_draft_resumes_at_the_caret(self):
        (self.agent / "keybindings.json").write_text(json.dumps({
            "app.palette": "ctrl+w", "tui.select.confirm": "ctrl+y",
            "app.model.select": "ctrl+q", "app.message.copy": [],
        }))
        for columns, rows in ((38, 24), (104, 28)):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=rows) as tty:
                tty.send("kept drft\x1b[D\x1b[D\x17keys ctrl+q")
                tty.wait_frame("keys ctrl+q")
                frame = tty.painted_rows()
                self.assertIn("› Keyboard shortcuts", frame)
                self.assertIn("Ctrl+Y view", frame)
                tty.send("\x19")
                tty.wait_frame("Shortcut reference")
                frame = tty.painted_rows()
                self.assertIn("› Select model", frame)
                self.assertIn("Ctrl+Q", frame)
                self.assertIn("Draft  kept drft", frame)
                tty.send("\x19")
                tty.wait_frame("Command palette")
                self.assertIn("keys ctrl+q", tty.painted_rows())
                self.assertNotIn(b"/login to add providers", tty.log)
                tty.send("\x15\x1b[200~/hotkeys copy last\x1b[201~")
                tty.wait_frame("hotkeys copy last")
                tty.send("\x19")
                tty.wait_frame("Shortcut reference")
                self.assertIn("› Copy last reply", tty.painted_rows())
                self.assertIn("Unbound", tty.painted_rows())
                tty.send(click(*label_cell(tty, "Draft  kept drft", history=True)) + "a")
                tty.wait_frame("› kept draft")
                self.assertNotIn("Command palette", tty.painted_rows())
                tty.send("\x03")
                tty.wait_editor(rows)
        self.assertFalse(self.requests)

    def test_expand_only_the_visible_pair_from_the_draft_or_reader(self):
        from preview_cosmic_reference import fixture

        self.settings({"codePreview": {"toolCallCollapsedStyle": "compact"}})
        (self.agent / "keybindings.json").write_text(json.dumps({"app.palette": "ctrl+w", "app.tools.expand": "ctrl+y"}))
        log = fixture(self, [
            ("bash", {"command": "git clean -fd"}, "unrelated result"),
            ("read", {"path": "first.txt"}, "first result"),
            ("read", {"path": "second.txt"}, "second result"),
        ])
        for width in (38, 104):
            with self.subTest(width=width), self.terminal("--session", str(log), "--approve", columns=width,
                                                         rows=28, ready="End of items") as tty:
                tty.send("drft\x1b[D\x1b[D\x17")
                tty.wait("Expand 2 reads")
                tty.send("expand 2")
                tty.wait("Expand 2 reads")
                tty.resize(104 if width == 38 else 38, 28)
                tty.wait("Expand 2 reads")
                tty.send("\r")
                tty.wait("first result")
                tty.wait("second result")
                self.assertNotIn(b"unrelated result", terminal.CONTROL.sub(b"", tty.log))
                tty.send("a")
                tty.wait("draft")
                tty.send("\x1bn\x17")
                tty.wait("Collapse 2 reads")
                tty.wait("Only this group")
                tty.send("collapse 2\r")
                tty.wait("✓ Explored")
                tty.wait_frame(" Normal   ")
                tty.send("i!\x17")
                tty.wait("Command palette")
                tty.send("expand all")
                tty.wait("Expand all tool details")
                tty.wait("Every tool in this chat")
                tty.wait("Ctrl+Y")
                tty.send("\r")
                tty.wait("unrelated result")
                self.assertNotIn(b"hide this guide", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
                tty.wait("dra!ft")
                tty.send("\x03")
                tty.wait_editor(28)
        self.assertFalse(self.requests)

    def test_visible_actions_preserve_draft_and_respect_remaps(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"app.navigation": "alt+u"}))
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=24) as tty:
                tty.send("question\r")
                tty.wait("Omega")
                tty.send("draft\x12")
                tty.wait("Command palette")
                tty.wait("In this chat")
                tty.wait_frame("Find in chat")
                chord = "Option" if sys.platform == "darwin" else "Alt"
                route = chord + ("+U→v" if columns == 38 else "+U → v")
                self.assertNotIn(route, tty.painted_rows())
                tty.send("?")
                tty.wait_frame("? less")
                self.assertIn(route, tty.painted_rows())
                tty.send("\x1b[27u")
                tty.wait_frame("? more")
                self.assertNotIn(route, tty.painted_rows())
                tty.send("\t")
                tty.wait("› /context")
                tty.send("\x1b[Z")
                tty.wait("In this chat")
                tty.send("quote lines")
                tty.wait_frame("/ quote lines")
                frame = tty.painted_rows()
                self.assertIn("Enter select", frame)
                self.assertIn("Select rendered lines" if columns == 38 else "Select text as shown", frame)
                self.assertEqual(row_of(tty, "› Copy or quote lines", history=True), row_of(tty, route, history=True))
                tty.send("\x15" + route)
                tty.wait_frame("/ " + route)
                self.assertIn("› Copy or quote lines", tty.painted_rows())
                self.assertGreaterEqual(tty.painted_rows().count(route), 2)
                tty.send("\r")
                tty.wait_frame(" Select   ")
                tty.wait("Esc draft")
                tty.send("kk\r")
                tty.wait("> Alpha")
                tty.wait("draft")
                tty.send("\x12")
                tty.wait("In this chat")
                tty.wait("Quick access")
                self.assertNotIn(b"Recent", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
                tty.send("jump file")
                tty.wait("Jump to a visible item")
                tty.send("\r")
                tty.wait_frame(" Jump   ")
                tty.wait("Esc draft")
                tty.send("qFollow-up")
                tty.wait("Follow-up")
                tty.wait("> Alpha")
                tty.wait("draft")
                tty.send("\x03")
                tty.wait_editor(24)
        self.assertEqual(len(self.requests), 2)

    def test_phone_palette_hover_and_double_tap_hit_the_same_action(self):
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("question\r")
            tty.wait("Omega")
            tty.send("draft")
            tty.wait_draft("draft")
            tty.send("\x12")
            target = row_of(tty, "Copy or quote lines")
            tty.send(hover(5, target))
            tty.wait_frame("› Copy or quote lines")
            self.assertEqual(row_of(tty, "╰ Select rendered lines"), target)
            tty.send(hover(5, target) + click(5, target) * 2)
            tty.wait_frame(" Select   ")
            tty.send("\x1b[27u!")
            tty.wait("draft!")
            tty.send("\x03")
            tty.wait_editor(24)
        self.assertEqual(len(self.requests), 1)

    def test_chat_palette_keeps_the_turn_and_draft_while_scrolling_and_toggling_help(self):
        from preview_cosmic_reference import fixture

        log = fixture(self, [
            ("read", {"path": "session.ts"}, "export const retryLimit = 2;"),
            ("read", {"path": "retry.ts"}, "export const shouldRetry = (status: number) => status >= 500;"),
        ])
        reply = "Refresh retries twice on server errors. A 401 ends the session immediately."
        log.write_text(log.read_text().replace("End of items", reply))
        for columns, rows, count in ((38, 24, 4), (104, 28, 6)):
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=rows, ready="immediately.") as tty:
                tty.send("keep!\x1b[D\x0f")
                tty.wait_frame("read retry.ts")
                tty.send("\x12")
                tty.wait_frame("› Quote last reply")
                frame = tty.painted_rows()
                self.assertIn("Preview probes", frame)
                self.assertIn("Refresh retries twice", frame)
                self.assertIn("immediately.", frame)
                self.assertIn("View session.ts", frame)
                self.assertIn("View retry.ts", frame)
                self.assertIn("Copy or quote lines", frame)
                self.assertIn(f"1–{count} of ", frame)
                self.assertIn("Tab → Quick access", frame)
                self.assertRegex(frame, r"Draft +keep!")
                if columns == 38:
                    self.assertEqual(row_of(tty, "Command palette"), row_of(tty, "immediately.", history=True) + 1)
                else:
                    self.assertIn("Select text as shown", frame)
                    self.assertIn("Find in chat", frame)
                    self.assertEqual(frame.count("Insert full Markdown at cursor"), 1)
                tty.send("\x1b[B" * 4)
                tty.wait_frame("› Collapse 2 reads")
                focus = label_cell(tty, "› Collapse 2 reads")
                tty.send("?")
                tty.wait_frame("? less")
                self.assertIn("› Collapse 2 reads", tty.painted_rows())
                tty.send("\x1b[27u")
                tty.wait_frame("? more")
                self.assertEqual(label_cell(tty, "› Collapse 2 reads", history=True), focus)
                tty.send("\x1b[27ux")
                tty.wait("keepx!")
                tty.send("\x15\x0b")
        self.assertFalse(self.requests)

    def test_remapped_return_taps_distinguish_temporary_search_and_browse_origin(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"tui.select.cancel": "ctrl+t"}))
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("question\r")
            tty.wait("Omega")
            tty.send("drft\x1b[D\x1b[D\x12")
            tty.wait("Command palette")
            tty.send(click(*label_cell(tty, "Ctrl+T draft")))
            # The caret is two cells into the draft. wait_editor looks
            # only for the first column of an empty composer.
            tty.wait_draft("drft")
            self.assertNotIn("Command palette", tty.painted_rows())
            tty.send("\x1bn\x12")
            tty.wait_frame("Ctrl+T Normal")
            tty.send("\x1bn")
            tty.wait_frame("j/k move")
            tty.send("/")
            tty.wait_frame("▏ Search actions")
            # The first tap closes only the temporary search. The very
            # same chord in the list then returns to the transcript.
            tty.send(click(*label_cell(tty, "Ctrl+T Normal", history=True)))
            tty.wait_frame("j/k move")
            tty.send(click(*label_cell(tty, "Ctrl+T Normal", history=True)))
            tty.wait_frame(" Normal   ")
            tty.send("ia")
            tty.wait("draft")
            tty.send("\x03")
            tty.wait_editor(24)
        self.assertEqual(len(self.requests), 1)

    def test_cancel_rejoins_the_original_editor_or_reader_at_both_widths(self):
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=24) as tty:
                tty.send("question\r")
                tty.wait("Omega")
                tty.send("drft\x1b[D\x1b[D\x12quote lines\r")
                tty.wait_frame(" Select   ")
                tty.wait("Esc draft")
                tty.send("?")
                tty.wait_frame("? less")
                self.assertIn("Esc back" if 37 <= columns < 80 else "Esc close help", tty.painted_rows())
                self.assertIn("i edit", tty.painted_rows())
                tty.send("\x1b[27u")
                tty.wait("Esc draft ?" if columns == 38 else "? more")
                tty.wait("Esc draft")
                tty.send("\x1b[27ua")
                tty.wait("draft")
                tty.send("\x12jump file\r")
                tty.wait_frame(" Jump   ")
                tty.wait("Esc draft")
                tty.send("\x1b[27u-")
                tty.wait("dra-ft")
                # Even recent commands shouldn't push local actions off
                # the first screen when the user is reading the chat.
                tty.send("\x1bn\x12")
                tty.wait("Command palette")
                self.assertLess(row_of(tty, "In this chat"), row_of(tty, "Find in chat"))
                tty.wait("Copy or quote lines")
                tty.send("quote lines\r")
                tty.wait_frame(" Select   ")
                tty.wait("Esc Normal")
                tty.wait("i edit")
                tty.send("\x1b[27u")
                tty.wait_frame(" Normal   ")
                tty.send("\x12jump file\r")
                tty.wait_frame(" Jump   ")
                tty.wait("Esc Normal")
                tty.wait("i edit")
                tty.send("\x1b[27u")
                tty.wait_frame(" Normal   ")
                tty.send("i!")
                tty.wait("dra-!ft")
                tty.send("\x03")
                tty.wait_editor(24)
        self.assertEqual(len(self.requests), 2)

    def test_search_during_stream_is_immediate_and_preserves_caret(self):
        self.pause = True
        with self.terminal("--no-session") as tty:
            tty.send("question\r")
            tty.wait("Partial")
            tty.send("drft\x1b[D\x1b[D\x12")
            tty.wait("Command palette")
            tty.send("/find in chat\r")
            tty.wait_frame(" Find     Type to search")
            self.assertFalse(self.release.is_set())
            tty.send("Partial")
            tty.wait("1/1")
            tty.send("\x1b[27u")
            tty.send("a")
            tty.wait("draft")
            self.release.set()
            tty.wait("Partial answer")
            tty.send("\x03")
            tty.wait_editor()
            self.assertNotIn(b"Queued find", tty.log)
        self.assertEqual(len(self.requests), 1)

    def test_shortcut_lookup_during_a_turn_is_read_only_and_preserves_caret(self):
        self.pause = True
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("question\r")
            tty.wait("Partial")
            tty.send("drft\x1b[D\x1b[D\x12")
            tty.wait("Command palette")
            tty.send("hotkeys\r")
            tty.wait_frame("Shortcut reference")
            self.assertIn("Draft  drft", tty.painted_rows())
            tty.send("model selector")
            tty.wait("Select model")
            tty.send("\r")
            tty.wait("Command palette")
            tty.wait("hotkeys")
            self.assertFalse(self.release.is_set())
            tty.send("\x1b[27ua")
            tty.wait("draft")
            self.release.set()
            tty.wait("Partial answer")
            tty.send("\x03")
            tty.wait_editor(24)
            self.assertNotIn(b"Queued hotkeys", tty.log)
            self.assertNotIn(b"/login to add providers", tty.log)
        self.assertEqual(len(self.requests), 1)

    def test_no_transcript_actions_for_empty_or_regular_chat(self):
        for mode in ("fullscreen", "regular"):
            with self.subTest(mode=mode), self.terminal("--no-session", mode=mode) as tty:
                if mode == "regular":
                    tty.send("question\r")
                    tty.wait("Omega")
                tty.send("\x12")
                tty.wait("Command palette")
                tty.send("quote lines")
                tty.wait("No matches")
                tty.send("\x1b[27u")
                tty.send("/quit\r")
                tty.shutdown()
        self.assertEqual(len(self.requests), 1)


class AgentActions(subagents.Tree):
    terminal = terminal.TerminalTests.terminal

    def chat(self, tty, *, narrow=False):
        self.scripts = [subagents.start(subagents.launch(name="Scout", task="Review the refresh path."))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which branch?"})]
        tty.send("investigate\r")
        tty.wait("Which branch?")
        tty.send("/subagents\r")
        tty.wait("Enter open")
        tty.send("\r")
        tty.wait("Scout")
        tty.wait("⡯⢽ › " if narrow else "Scout › ")
        tty.wait("Enter reply")

    def test_agent_inspection_only_opens_the_local_tool_and_keeps_the_reply(self):
        self.settings({"codePreview": {"toolCallCollapsedStyle": "compact"}})
        (self.agent / "keybindings.json").write_text(json.dumps({"app.navigation": "ctrl+y"}))
        self.scripts = [subagents.start(subagents.launch(name="Scout"))]

        def hold(_peer, _request):
            self.release.wait(10)

        self.child_steps = [("read", {"path": "note.txt"}), hold]
        with self.terminal("--no-session", "--approve", columns=104, rows=28) as tty:
            tty.send("investigate\r")
            tty.until(lambda: len(self.children) >= 2, "child read complete")
            tty.send("/subagents\r")
            tty.wait("Enter open")
            tty.send("\r")
            tty.wait("note.txt")
            # Tapping the agent footer offers the same single visible
            # disclosure as the navigation shortcut.
            tty.send(click(*label_cell(tty, "Ctrl+Y Normal")))
            tty.wait("Enter expand")
            tty.send("i")
            tty.wait_frame("Esc Normal")
            self.assertIn("Ctrl+Y Normal", tty.painted_rows())
            tty.send("drft\x1b[D\x1b[D\x12")
            tty.wait("Actions · Scout")
            tty.wait("Expand read")
            tty.send("expand read\r")
            tty.wait("a note")
            tty.send("a")
            tty.wait("draft")
            tty.send("\x12")
            tty.wait("Collapse read")
            tty.send("collapse read\r")
            tty.wait("draft")
            self.assertEqual(len(self.children), 2)
            tty.send("\x1b[27u")
            tty.wait_frame("Esc Agents")
            tty.send("\x1b[27u")
            tty.wait("Enter open")
            tty.send("q")
            self.release.set()
            tty.wait("Done ✓")

    def test_agent_actions_keep_the_draft_and_cannot_run_session_commands(self):
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            self.chat(tty, narrow=True)
            tty.wait("Ctrl+R menu")
            tty.send("drft\x1b[D\x1b[D")
            line = row_of(tty, "drft")
            tty.send(click(7, line))
            tty.wait("Actions · Scout")
            tty.wait("demo via lab")
            tty.wait("Copy or quote lines")
            tty.wait_frame("Esc chat")
            query = row_of(tty, "▏ Type to search actions")
            first = row_of(tty, "› Find in chat")
            controls = ("Esc chat", "? more", "Draft  drft")
            positions = [label_cell(tty, name, history=True) for name in controls]
            tty.send("quote")
            tty.wait_frame("› Copy or quote lines")
            self.assertEqual(row_of(tty, "/ quote▏"), query)
            self.assertEqual(row_of(tty, "› Copy or quote lines"), first)
            self.assertEqual([label_cell(tty, name, history=True) for name in controls], positions)
            tty.send(click(*label_cell(tty, "Ctrl+U clear")))
            tty.wait_frame("› Find in chat")
            self.assertEqual(row_of(tty, "▏ Type to search actions"), query)
            self.assertEqual(row_of(tty, "› Find in chat"), first)
            tty.send("/quit")
            tty.wait_frame("No matches")
            self.assertEqual(row_of(tty, "No matches"), first)
            self.assertEqual([label_cell(tty, name, history=True) for name in controls], positions)
            tty.send("\x1b[27ua")
            tty.wait("draft")
            tty.send("\x12quote lines")
            tty.wait_frame("╰ Select rendered lines")
            self.assertIn("Esc chat", tty.painted_rows())
            tty.send("\r")
            tty.wait_frame(" Select   ")
            tty.wait("Esc draft")
            tty.send("\x1b[27u-")
            tty.wait("dra-ft")
            tty.send("\x7f\x12quote lines\r")
            tty.wait_frame(" Select   ")
            tty.send("\r")
            # The selected line is inserted at the original caret, not at
            # the end of the draft. Both halves must survive the quote.
            tty.wait("> Waiting for reply")
            tty.wait("ft")
            tty.send("\x12find in chat\r")
            tty.wait_frame(" Find     Type to search")
            tty.send("branch")
            tty.wait("1/1")
            tty.send("\x1b[27u!")
            tty.wait("!ft")
            self.assertEqual(len(self.children), 1)
            self.assertNotIn(b"Parent reply:", tty.log)
            tty.send("\x1b[27u")
            tty.wait_frame("Esc Agents")
            tty.send("\x1b[27u")
            tty.wait("Enter open")
            tty.send("q")
            tty.wait("Which branch?")

    def test_agent_pointer_and_shortcut_use_only_the_active_pane(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"app.palette": "ctrl+q"}))
        with self.terminal("--no-session", "--approve", columns=104, rows=28) as tty:
            self.chat(tty)
            tty.wait("Ctrl+Q actions")
            tty.send("held\x11")
            tty.wait("Actions · Scout")
            row = row_of(tty, "Copy or quote lines")
            tty.send(click(3, 2))
            tty.send(click(32, row))
            tty.wait("Copy or quote lines")
            tty.send(click(32, row))
            tty.wait_frame(" Select   ")
            tty.send("i!")
            tty.wait("held!")
            tty.send("\x11")
            tty.wait("Actions · Scout")
            tty.resize(38, 24)
            tty.wait("Actions · Scout")
            tty.wait("demo via lab")
            tty.send("\x11?")
            tty.wait("held!?")
            self.assertEqual(len(self.children), 1)
            tty.send("\x1b[27u")
            tty.wait_frame("Esc Agents")
            tty.send("\x1b[27u")
            tty.wait("Enter open")
            tty.send("q")
            tty.wait("Which branch?")
