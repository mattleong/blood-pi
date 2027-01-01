"""Exercise visible reader actions through a terminal mouse, without desktop access."""
import json
import re

from cli import Harness
import interaction
from preview_cosmic_reference import fixture
import subagents
import terminal


def tap(tty, label, *, history=False, offset=1):
    """Use the real column of the shortcut in either full-width or split layouts."""
    if not history:
        tty.wait(label)
    paints = re.findall(rb"\x1b\[(\d+);1H\x1b\[2K(.*?)(?=\x1b\[\d+;\d+H|\x1b_G|$)", tty.log, re.S)
    for y, data in reversed(paints):
        text = terminal.CONTROL.sub(b"", data).decode(errors="replace")
        # Only the navigation key and its uniform spaces precede these
        # labels. Sidebar icons live above these rows.
        if label in text:
            tty.send(interaction.click(text.index(label) + offset + 1, int(y)))
            return
    raise AssertionError(f"no painted shortcut {label}")


def tap_select(tty, columns):
    more = "i edit ?" if columns == 38 else "? more"
    tap(tty, more, history=True, offset=len(more) - 1)
    tty.wait_frame("v select lines")
    tap(tty, "v select lines", history=True, offset=7)


class BrowseActions(Harness):
    terminal = terminal.TerminalTests.terminal

    def test_normal_leader_tap_opens_the_resolved_actions_without_editing_the_draft(self):
        log = fixture(self, [])
        for columns, binding, label in ((38, ",", ", actions"), (104, "ctrl+space", "Ctrl+Space actions")):
            (self.agent / "keybindings.json").write_text(json.dumps({"app.leader": binding}))
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=24, ready="End of items") as tty:
                tty.send("drft\x1b[D\x1b[D\x1bn")
                tty.wait_frame(label)
                tap(tty, label, history=True, offset=len(label) - 1)
                tty.wait_frame("Esc close")
                self.assertIn("Conversation", tty.painted_rows())
                tty.send("\x1b[27u?")
                tty.wait_frame("? less")
                tap(tty, "i edit", history=True, offset=5)
                tty.send("a")
                tty.wait_draft("draft")
                tty.send("\x03")
        self.assertFalse(self.requests)

    def test_phone_selection_never_trades_draft_text_for_an_edit_shortcut(self):
        draft = "Add a test for a timeout."
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("question\r")
            tty.wait("Done ✓")
            tty.send(draft + "\x1b[D\x1bnv")
            tty.wait_frame(" Select   ")
            self.assertIn("Draft " + draft, tty.painted_rows())
            self.assertIn("1 line ↵ quote Esc Normal ?", tty.painted_rows())
            self.assertNotIn("j/k extend", tty.painted_rows())
            self.assertNotIn("i edit", tty.painted_rows())
            tap(tty, "Esc Normal ?", history=True, offset=len("Esc Normal "))
            tty.wait_frame("? less")
            self.assertIn("Draft " + draft, tty.painted_rows())
            self.assertIn("j extend down", tty.painted_rows())
            self.assertIn("y copy", tty.painted_rows())
            self.assertIn("i edit", tty.painted_rows())
            tap(tty, "Esc back", history=True)
            tty.wait_frame("Esc Normal ?")
            tap(tty, draft, history=True, offset=20)
            tty.send("!")
            tty.wait("timeout!.")
            tty.send("\x03")
        self.assertEqual(len(self.requests), 1)

    def test_reader_help_opens_above_the_task_and_allows_touch_navigation(self):
        log = fixture(self, [("read", {"path": "source.txt"}, "source detail")])
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=24, ready="End of items") as tty:
                tty.send("drft\x1b[D\x1b[D\x1bn")
                tty.wait_frame("Space actions")
                more = "i edit ?" if columns == 38 else "? more"
                before = interaction.label_cell(tty, more, history=True)
                self.assertIn("i edit", tty.painted_rows())
                self.assertNotIn("s jump", tty.painted_rows())
                back = interaction.label_cell(tty, "i edit", history=True)
                tap(tty, more, history=True, offset=len(more) - 1)
                tty.wait_frame("Esc back" if columns == 38 else "Esc close help")
                self.assertIn("s jump to item", tty.painted_rows())
                less = interaction.label_cell(tty, "? less", history=True)
                self.assertEqual((less[0] + len("? less"), less[1]), (before[0] + len(more), before[1]))
                close = interaction.label_cell(tty, "Esc back" if columns == 38 else "Esc close help", history=True)
                self.assertEqual(close[1], back[1])
                if columns == 104:
                    self.assertEqual(back[0] + len("i edit"), close[0] + len("Esc close help"))
                for command in ("/ find text", "gg first", "G last" if columns == 38 else "G latest",
                                "h/l prompts" if columns == 38 else "h prev prompt"):
                    self.assertLess(interaction.row_of(tty, command, history=True), before[1])
                tap(tty, "/ find text", history=True, offset=9)
                tty.wait_frame(" Find     Type to search")
                tap(tty, "Esc Normal")
                tty.wait_frame(" Normal   ")
                tap_select(tty, columns)
                tty.wait_frame("↵ quote" if columns == 38 else "Enter quote")
                help_label = "Esc Normal ?" if columns == 38 else "? more"
                tap(tty, help_label, history=True, offset=len(help_label) - 1)
                tty.wait_frame("Esc back" if columns == 38 else "Esc close help")
                if columns == 38:
                    self.assertIn("Ctrl+B/F page", tty.painted_rows())
                    self.assertIn("Ctrl+U/D half", tty.painted_rows())
                else:
                    self.assertIn("Ctrl+B page up", tty.painted_rows())
                    self.assertIn("Ctrl+F page down", tty.painted_rows())
                self.assertIn("y copy", tty.painted_rows())
                tap(tty, "k extend up", offset=8)
                tty.wait(" 2 lines ")
                tap(tty, "Esc back" if columns == 38 else "Esc close help", history=True, offset=6 if columns == 38 else 12)
                tty.wait_frame(help_label)
                self.assertEqual("y copy" in tty.painted_rows(), columns == 104)
                tap(tty, "i edit", history=True)
                tty.send("a")
                tty.wait("draft")
                tty.send("\x03")
        self.assertFalse(self.requests)

    def test_selection_returns_to_its_caller_and_edit_keeps_the_caret(self):
        log = fixture(self, [("read", {"path": "probe.txt"}, "probe body")])
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=24, ready="End of items") as tty:
                tty.send("prbe!\x1b[D\x1b[D\x1b[D\x12")
                tty.wait("Command palette")
                tty.send("quote lines")
                tty.wait_frame("/ quote lines")
                self.assertIn("Copy or quote lines", tty.painted_rows())
                tty.send("\r")
                tty.wait_frame("↵ quote" if columns == 38 else "Enter quote")
                self.assertIn("Esc draft", tty.painted_rows())
                self.assertIn(" Select   ", tty.painted_rows())
                self.assertIn(" 1 line ", tty.painted_rows())
                self.assertNotIn("i edit", tty.painted_rows())
                self.assertNotIn("j/k extend", tty.painted_rows())
                tap(tty, "Esc draft", history=True, offset=7)
                tty.send("o")
                tty.wait("probe!")
                tty.send("\x1bnv")
                tty.wait_frame("Esc Normal")
                if columns == 38:
                    self.assertIn("i edit", tty.painted_rows())
                    self.assertIn(" Select   1 line ↵ quote Esc Normal ?", tty.painted_rows())
                    self.assertEqual(interaction.row_of(tty, "i edit", history=True),
                                     interaction.row_of(tty, "Draft  probe!", history=True))
                    self.assertEqual(interaction.row_of(tty, "↵ quote", history=True),
                                     interaction.row_of(tty, "Draft  probe!", history=True) - 1)
                tap(tty, "Esc Normal", history=True, offset=7)
                tty.wait_frame(" Normal   ")
                tap_select(tty, columns)
                tty.wait_frame(" Select   ")
                tap(tty, "i edit", history=True, offset=5)
                tty.send("x")
                tty.wait("proxbe!")
                tty.send("\x15\x0b")
        self.assertFalse(self.requests)

    def test_transcript_search_actions_do_not_cover_the_result_or_consume_a_draft(self):
        log = fixture(self, [("read", {"path": "needle1.txt"}, "first"),
                             ("read", {"path": "needle2.txt"}, "second")])
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=24, ready="End of items") as tty:
                tty.send("drft\x1b[D\x1b[D\x1bn/")
                tty.wait_frame(" Find     Type to search")
                tty.send("needle")
                tty.wait("1/2")
                first = interaction.row_of(tty, "needle1", history=True)
                bar = interaction.row_of(tty, "1/2", history=True)
                self.assertLess(first, bar)
                tap(tty, "Enter ↓" if columns == 38 else "Enter next", history=True)
                tty.wait("2/2")
                tap(tty, "Shift+Enter", history=True)
                tty.wait("1/2")
                tap(tty, "Esc Normal", history=True)
                tty.wait_frame(" Normal   ")
                tty.send("/never?matches")
                tty.wait_frame(" Find     never?matches")
                self.assertIn("No matches", tty.painted_rows())
                self.assertNotIn("? less", tty.painted_rows())
                tap(tty, "Draft  drft", history=True)
                tty.send("a")
                tty.wait("draft")
                tty.send("\x03")
        self.assertFalse(self.requests)

    def test_return_from_a_parked_draft_keeps_the_edit_point_in_all_readers(self):
        log = fixture(self, [("read", {"path": "a.txt"}, "source")])
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=24, ready="End of items") as tty:
                tty.send("\x1b[200~first\nlast!\x1b[201~\x1b[D")
                tty.wait("last!")
                for mode, marker, char in [("", " Normal   ", "1"), ("v", " Select   ", "2"), ("s", " Jump   ", "3")]:
                    tty.send("\x1bn" + mode)
                    tty.wait(marker)
                    tap(tty, "Draft  first…", history=True)
                    tty.send(char)
                    tty.wait("last" + "123"[:int(char)] + "!")
                tty.send("\x03")
        self.assertFalse(self.requests)

    def test_opening_welcome_help_does_not_expand_later_tools(self):
        with self.terminal("--no-session", columns=104, rows=28) as tty:
            tty.send("\x0f")
            tty.wait("hide this guide")
            tty.send("first\r")
            tty.wait("Done ✓")
            tty.send("\x0f")
            tty.wait("Tool output: expanded")
            self.assertNotIn(b"hide this guide", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\x0f")
            tty.wait("Tool output: collapsed")
        self.assertEqual(len(self.requests), 1)

    def test_first_draft_keeps_its_browse_target_through_tab_and_feedback(self):
        log = fixture(self, [("read", {"path": f"test-{i}.txt"}, f"read body {i}") for i in range(2)])
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=28, ready="End of items") as tty:
                tty.send("drft\x1b[D\x1b[D")
                tty.wait_draft("drft")
                self.assertNotIn("Esc Normal", tty.painted_rows())
                tty.send(interaction.hover(*interaction.label_cell(tty, "drft", history=True)))
                browse = interaction.label_cell(tty, "Esc Normal")
                actions = interaction.label_cell(tty, "Ctrl+R actions")
                tty.send("\ta")
                tty.wait("draft")
                self.assertNotIn(b" Normal   ", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
                tty.send("\x7f")
                tty.wait("drft")
                tty.send(interaction.hover(*browse))
                tty.wait_frame("Esc Normal")
                self.assertEqual(interaction.label_cell(tty, "Esc Normal", history=True), browse)
                self.assertEqual(interaction.label_cell(tty, "Ctrl+R actions", history=True), actions)
                tty.send("\x0f")
                tty.wait_frame("read body 0")
                tty.send(interaction.hover(*browse))
                tty.wait_frame("Esc Normal")
                receipt = interaction.row_of(tty, "Tool output: expanded", history=True)
                self.assertEqual(receipt, browse[1] - (columns == 38))
                # The narrow renderer need not repaint an unchanged guide.
                # Use the original screen coordinates, even during feedback.
                tty.send(interaction.click(*browse))
                tty.wait_frame(" Normal   ")
                tty.send("ia")
                tty.wait("draft")
                self.assertNotIn(b"Esc Normal", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
                tty.send("\x03")
        self.assertFalse(self.requests)

    def test_enter_operates_one_visible_group_without_retargeting_a_quote(self):
        log = fixture(self, [("read", {"path": f"test-{i}.txt"}, f"read body {i}") for i in range(2)])
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=24, ready="End of items") as tty:
                tty.send("drft\x1b[D\x1b[D\x1b[27u")
                tty.wait_frame("Enter expand")
                tap_select(tty, columns)
                tty.wait_frame(" Select   ")
                tap(tty, "i edit", history=True)
                tty.send("a\x1b[27u")
                tty.wait_frame("Enter expand")
                tty.send("\r")
                tty.wait("read body 0")
                if columns == 38:
                    tty.send("?")
                tty.wait("Enter collapse")
                tap(tty, "Enter collapse", history=True, offset=9)
                tty.wait("Enter expand")
                tty.send("i\x1b[27uv")
                quote = "↵ quote" if columns == 38 else "Enter quote"
                tty.wait_frame(quote)
                tap(tty, quote, history=True, offset=len(quote) - 1)
                tty.wait("> End of items")
                tty.send("here ")
                tty.wait("here ft")
                tty.send("\x03")
        self.assertFalse(self.requests)

    def test_narrow_highlight_keeps_tool_direct_and_the_remapped_menu_in_help(self):
        log = fixture(self, [("read", {"path": f"a-{i}"}, f"body {i}") for i in range(2)])
        for key, label in (("space", "Space actions"), (",", ", actions")):
            (self.agent / "keybindings.json").write_text(json.dumps({"app.leader": key}))
            with self.subTest(key=key), self.terminal("--session", str(log), "--approve",
                    columns=38, rows=24, ready="End of items") as tty:
                tty.send("drft\x1b[D\x1b[D\x1b[27u")
                tty.wait_frame("Enter expand")
                self.assertNotIn(label, tty.painted_rows())
                tap(tty, "i edit ?", offset=7, history=True)
                tty.wait_frame(label)
                tty.send(" " if key == "space" else key)
                tty.wait_frame("Esc close")
                tty.send("\x1b[27u")
                tty.wait_frame(label)
                tap(tty, label, offset=len(label) - 1, history=True)
                tty.wait_frame("Esc close")
                tty.send("\x1b[27u")
                tty.wait_frame(label)
                tty.send("\x1b[27u")
                tty.until(lambda: "? less" not in tty.painted_rows(), "guide dismissed")
                tap(tty, "Enter expand", offset=11, history=True)
                tty.wait_frame("Enter collapse")
                self.assertIn("body 0", tty.painted_rows())
                tap(tty, "Enter collapse", offset=0, history=True)
                tty.wait_frame("Enter expand")
                self.assertNotIn("body 0", tty.painted_rows())
                tty.send("ia")
                tty.wait_draft("draft")
                tty.send("\x03")
        self.assertFalse(self.requests)

    def test_multiple_results_stay_independent_and_ignore_taps_in_the_gutter(self):
        self.settings({"groupToolCalls": False, "codePreview": {"toolCallCollapsedStyle": "compact"}})
        log = fixture(self, [("read", {"path": "alpha.txt"}, "alpha details"),
                             ("bash", {"command": "echo x"}, "beta details")])
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=24, ready="End of items") as tty:
                tty.send("held\x1b[27u")
                tty.wait_frame(" Normal   ")
                self.assertNotIn(b"Enter expand", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
                tty.send("\r")
                more = "i edit ?" if columns == 38 else "? more"
                help_key = len("i edit ") if columns == 38 else 0
                tap(tty, more, history=True, offset=help_key - 1)
                tap(tty, more, history=True, offset=help_key)
                tty.wait("J/K tools" if columns == 38 else "J next tool")
                self.assertNotIn(b"beta details", tty.log)
                tap(tty, "Esc back" if columns == 38 else "Esc close help")
                tty.wait(more)
                tap(tty, "i edit", offset=5)
                tty.send(" safely")
                tty.wait("held safely")
                tty.send("\x03")
        self.assertFalse(self.requests)

    def test_tapping_a_label_reads_the_file_and_can_return_to_the_labels_or_draft(self):
        (self.cwd / "probe.py").write_text("first = 0\nsecond = 1\n")
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=24) as tty:
                tty.send("inspect probe.py:2\r")
                tty.wait("Done ✓")
                tty.send("held\x1bns")
                tty.wait("Tap or type key" if columns == 38 else "Read files from disk")
                painted = terminal.CONTROL.sub(b"", tty.log[tty.start:]).decode(errors="replace")
                badge = re.search(r"\[a\] Read|a(?:[↓↑]| probe\.py:2)", painted)
                self.assertIsNotNone(badge, painted)
                tap(tty, badge.group(), history=True, offset=0)
                tty.wait_frame(" File   ")
                self.assertIn("second = 1", tty.painted_rows())
                self.assertIn("Esc Normal", tty.painted_rows())
                self.assertNotIn(b"Enter view", tty.log[tty.start:])
                tap(tty, "? more", history=True)
                tty.wait_frame("Esc back" if columns == 38 else "Esc close help")
                frame = tty.painted_rows()
                for label in ("first = 0", "second = 1", "s show labels", "y copy path", "Copy returns to Normal."):
                    self.assertIn(label, frame)
                for label in ("j/k scroll", "h/l pan", "Ctrl+U", "Ctrl+B", "gg first", "w toggle wrap"):
                    self.assertNotIn(label, frame)
                tap(tty, "s show labels", history=True, offset=6)
                tty.wait("Tap or type key" if columns == 38 else "Read files from disk")
                tap(tty, "probe.py:2", history=True, offset=4)
                tty.wait_frame(" File   ")
                self.assertIn("s show labels", tty.painted_rows())
                tap(tty, "s show labels", history=True, offset=12)
                tty.wait_frame(" Jump   ")
                tap(tty, badge.group(), history=True, offset=0)
                tty.wait_frame(" File   ")
                tap(tty, "Esc Normal", history=True, offset=8)
                tty.wait_frame(" Normal   ")
                tap(tty, "i edit", offset=5)
                tty.send(" safely")
                tty.wait("held safely")
                tty.send("\x03")
        self.assertEqual(len(self.requests), 2)

    def test_file_guide_taps_move_the_snapshot_and_preserve_the_caret(self):
        lines = [f"marker_{i:03d} = {i}" for i in range(1, 101)]
        (self.cwd / "guide.py").write_text("\n".join(lines))
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=26) as tty:
                tty.send("inspect guide.py:50\r")
                tty.wait("Done ✓")
                tty.send("drft\x1b[D\x1b[D\x1bnsa?")
                tty.wait("Esc back" if columns == 38 else "Esc close help")
                tty.wait("marker_050")
                tap(tty, "G last", history=True, offset=4)
                tty.wait("marker_100")
                tap(tty, "gg first", history=True, offset=5)
                tty.wait("marker_001")
                if columns == 38:
                    tap(tty, "Ctrl+B/F page", history=True, offset=7)
                else:
                    tap(tty, "Ctrl+F page down", history=True, offset=12)
                tty.wait("marker_020")
                if columns == 38:
                    tap(tty, "Ctrl+B/F page", history=True, offset=5)
                else:
                    tap(tty, "Ctrl+B page up", history=True, offset=9)
                tty.wait("marker_001")
                tap(tty, "Esc back" if columns == 38 else "Esc close help", history=True)
                tty.wait("? more")
                tap(tty, "i edit", history=True)
                tty.send("a")
                tty.wait("draft")
                tty.send("\x03")
        self.assertEqual(len(self.requests), 2)


class AgentReaderActions(subagents.Tree):
    terminal = terminal.TerminalTests.terminal

    def test_tap_quote_stays_in_the_current_agent(self):
        self.scripts = [subagents.start(subagents.launch(name="Inspector"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which branch?"}), None]
        with self.terminal("--no-session", "--approve", rows=40, columns=104) as tty:
            tty.send("investigate\r")
            tty.wait("Which branch?")
            tty.send("/subagents\r")
            tty.wait("Inspector")
            tty.send("o")
            tty.wait("Enter reply")
            tty.send("draft\x1bnv")
            tty.wait_frame(" Select   ")
            tap(tty, "Enter quote", history=True, offset=6)
            tty.wait("> ")
            tty.send("kept")
            tty.wait("kept")
            self.assertEqual(len(self.children), 1)
            self.assertFalse(any("Parent reply:" in subagents.content(child) for child in self.children))
            tty.send("\r")
            tty.wait("completed")
            reply = subagents.content(self.children[-1])
            self.assertIn("Parent reply: draft", reply)
            self.assertIn("kept", reply)
            tty.send("\x1b[27u")
            tty.wait_frame("Esc Agents")
            tty.send("\x1b[27u")
            tty.wait_frame("Esc chat")
            tty.send("q")
            tty.wait("Done ✓")
