"""Tree operations on a real terminal with a deterministic local provider."""

import json
import os
import time
import unittest

from cli import Harness
from fixtures.viewer import WHEN, transcript
import terminal


class TreeTests(Harness):
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        self.source = self.cwd / "tree.jsonl"
        self.sessions = ("--approve", "--session", str(self.source))
        rows = transcript(self.source, self.cwd)
        self.branch = next(e for e in rows if e["type"] == "label")["targetId"]
        self.before = next(e for e in rows if e["id"] == self.branch)["parentId"]
        rows.append(dict(type="context_edit", id="a00a010a", parentId=rows[-1]["id"],
                         targetId=self.branch, replacement={"content": "replacement only"}, timestamp=WHEN))
        self.write(rows)
        self.rows = rows

    def write(self, rows):
        self.source.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def read(self):
        return [json.loads(s) for s in self.source.read_text().splitlines()]

    def tree(self, tty, text="accepted design"):
        tty.send("/tree\r")
        tty.wait("Session tree")
        tty.send(text + "\r")
        tty.wait("Summarize branch?")

    def test_focus_context_edits_and_files(self):
        with self.terminal(*self.sessions, ready="Reference image", rows=55) as tty:
            self.tree(tty)
            tty.send("\x1b[B\x1b[B\r")
            tty.wait("Custom summarization instructions")
            tty.send("remember io\r")
            tty.wait("Navigated to selected point")
            tty.wait("Show the **selected approach**.")
            tty.send("\x03")
        self.assertEqual(len(self.requests), 1)
        body = self.requests[0][2]
        prompt = json.dumps(body["messages"], ensure_ascii=False)
        self.assertNotIn("tools", body)
        self.assertIn("Additional focus: remember io", prompt)
        self.assertIn("replacement only", prompt)
        self.assertIn("notes.md", prompt)
        for hidden in ("[Tool result]", "Line 1: use a bounded buffer", "Review the two alternatives.",
                       "Rejected branch", "Show the **selected approach**."):
            self.assertNotIn(hidden, prompt)
        rows = self.read()
        summary = rows[-1]
        self.assertEqual(summary["parentId"], self.before)
        self.assertEqual(summary["type"], "branch_summary")
        self.assertEqual(summary["fromId"], rows[-2]["id"])
        self.assertEqual(summary["usage"]["totalTokens"], 109)
        self.assertEqual(summary["details"], {"readFiles": ["notes.md"], "modifiedFiles": []})
        self.assertIn("Done ✓", summary["summary"])

    def test_decline_prompt_and_cancel_summary(self):
        self.pause = True
        with self.terminal(*self.sessions, ready="Reference image", rows=48) as tty:
            self.tree(tty)
            tty.send("\x1b")
            tty.wait("Session tree")
            tty.send("\r")
            tty.wait("Summarize branch?")
            tty.send("\x1b[B\r")
            tty.wait("Summarizing branch")
            tty.until(self.request_started.is_set, "summary request", timeout=1)
            tty.send("\x1b[27u\x1b[27u")
            tty.wait("Session tree")
            tty.send("\x1b")
            tty.wait("Branch summarization cancelled")
            self.release.set()
        self.assertFalse(any(e["type"] == "branch_summary" for e in self.read()))

    def test_incomplete_summary_keeps_original_branch(self):
        self.finish = "length"
        with self.terminal(*self.sessions, ready="Reference image", rows=45) as tty:
            self.tree(tty)
            tty.send("\x1b[B\r")
            tty.wait("Branch summarization failed")
            self.finish = "stop"
            tty.send("still here?\r")
            tty.wait("Done ✓")
        self.assertFalse(any(e["type"] == "branch_summary" for e in self.read()))
        self.assertIn("Reference image", json.dumps(self.requests[-1][2]["messages"]))

    def test_restart_keeps_selected_branch_instead_of_latest_entry(self):
        with self.terminal(*self.sessions, ready="Reference image") as tty:
            self.tree(tty, "user: rejected")
            tty.send("\r")
            tty.wait("Navigated to selected point")
            tty.send("\x15/restart\r")
            tty.wait("Session restored")
            tty.send("different answer\r")
            tty.wait("Done ✓")
        history = self.requests[-1][2]["messages"]
        self.assertIn("different answer", json.dumps(history[-1]))
        self.assertNotIn("Rejected branch", json.dumps(history))
        self.assertNotIn("replacement only", json.dumps(history))

    def test_draft_is_preserved(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"app.session.tree": ["ctrl+y"]}))
        with self.terminal(*self.sessions, ready="Reference image") as tty:
            tty.send("draft in progress\x19")
            tty.wait("Session tree")
            tty.send("user: rejected\r")
            tty.wait("Summarize branch?")
            tty.send("\r")
            tty.wait("Navigated to selected point")
            tty.send("\r")
            tty.wait("Done ✓")
        history = self.requests[-1][2]["messages"]
        self.assertIn("draft in progress", json.dumps(history[-1]))
        self.assertNotIn("Rejected branch", json.dumps(history))

    def test_clipboard_is_full_text_and_does_not_leak_thinking(self):
        clipboard = self.dir / "pbcopy"
        clipboard.write_text('#!/bin/sh\ncat > "$HOME/copied"\n')
        clipboard.chmod(0o700)
        (self.dir / "wl-copy").symlink_to(clipboard)
        self.env["WAYLAND_DISPLAY"] = "fixture"
        self.env["PATH"] = str(self.dir) + os.pathsep + self.env["PATH"]
        selection = next(e for e in self.rows if e.get("message", {}).get("role") == "assistant")
        text = selection["message"]["content"][1]["text"] + " 甲乙\n" * 1000
        selection["message"]["content"][1]["text"] = text
        self.write(self.rows)
        with self.terminal(*self.sessions, ready="Reference image", columns=57, rows=46) as tty:
            tty.send("/tree\r")
            tty.wait("Session tree")
            tty.send("historical choice\x18")
            tty.wait("Copied")
            self.assertEqual((self.home / "copied").read_text(), text)
            tty.send("\x1b")
            tty.wait("Reference image")
            tty.send("\x1b")
            tty.wait_editor(46)

    def test_incoming_response_is_saved_while_the_user_edits_a_summary_prompt(self):
        self.pause = True
        with self.terminal(*self.sessions, ready="Reference image", rows=55) as tty:
            tty.send("background answer\r")
            tty.until(self.request_started.is_set, "background request", timeout=2)
            self.tree(tty)
            tty.send("\x1b[B\x1b[B\r")
            tty.wait("Custom summarization instructions")
            tty.send("keep focus")
            self.release.set()
            tty.wait("Done ✓")
            # A text delta can render before the terminal usage frame arrives.
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline and "Done ✓" not in self.source.read_text():
                time.sleep(0.01)
            self.assertIn("Done ✓", json.dumps(self.read()[-1], ensure_ascii=False))
            tty.send("\r")
            tty.wait("Navigated to selected point")
            tty.send("\x03")
        self.assertEqual(len(self.requests), 2)
        summary = json.dumps(self.requests[-1][2]["messages"], ensure_ascii=False)
        self.assertIn("Additional focus: keep focus", summary)
        self.assertIn("background answer", summary)
        self.assertIn("Done ✓", summary)
        self.assertEqual(self.read()[-1]["type"], "branch_summary")

    def test_compaction_can_finish_while_summary_choice_is_open(self):
        self.pause = True
        self.settings({"compaction": {"keepRecentTokens": 1}})
        with self.terminal(*self.sessions, ready="Reference image", rows=55) as tty:
            tty.send("/compact\r")
            tty.until(self.request_started.is_set, "compaction request", timeout=2)
            self.tree(tty)
            self.release.set()
            tty.wait("Context compacted.")
            self.assertEqual(self.read()[-1]["type"], "compaction")
            tty.send("\r")
            tty.wait("Navigated to selected point")
            tty.send("\x03")
        self.assertEqual(len(self.requests), 1)

    def test_confirmation_during_compaction_leaves_the_leaf_alone(self):
        self.pause = True
        self.settings({"compaction": {"keepRecentTokens": 1}})
        with self.terminal(*self.sessions, ready="Reference image", rows=55) as tty:
            tty.send("/compact\r")
            # Drain the PTY while the application paints its compaction status.
            tty.until(self.request_started.is_set, "compaction request", timeout=2)
            self.tree(tty)
            tty.send("\r")
            tty.wait("Wait for the current compaction")
            self.release.set()
            tty.wait("Context compacted.")
        saved = self.read()
        self.assertEqual(saved[-1]["type"], "compaction")
        self.assertEqual(saved[-1]["parentId"], saved[-2]["id"])

    def test_selection_interrupts_and_drains_running_turn_before_next_keystroke(self):
        self.pause = True
        self.settings({"branchSummary": {"skipPrompt": True}})
        with self.terminal(*self.sessions, ready="Reference image") as tty:
            tty.send("pending turn\r")
            # Drain the terminal while the pending turn is admitted. A
            # full PTY output buffer can block the first provider request.
            tty.until(self.request_started.is_set, "pending model request", timeout=2)
            tty.send("/tree\r")
            tty.wait("Session tree")
            self.pause = False
            tty.send("user: rejected\r\x03new answer\r")
            tty.wait("Navigated to selected point")
            tty.wait("Done ✓")
            self.release.set()
        self.assertEqual(len(self.requests), 2)
        messages = json.dumps(self.requests[-1][2]["messages"])
        self.assertIn("new answer", messages)
        self.assertNotIn("pending turn", messages)
        self.assertNotIn("Rejected branch", messages)


class NormalNavigation(Harness):
    terminal = terminal.TerminalTests.terminal

    def test_normal_repeats_a_closed_find_and_returns_at_the_saved_caret(self):
        from preview_cosmic_reference import fixture

        log = fixture(self, [])
        rows = [json.loads(row) for row in log.read_text().splitlines()]
        lines = ["needle first", *(f"line {i}" for i in range(50)), "needle second", "End of items"]
        rows[-1]["message"]["content"][0]["text"] = "\n\n".join(lines)
        log.write_text("".join(json.dumps(row) + "\n" for row in rows))
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=24, ready="End of items") as tty:
                tty.send("drft\x1b[D\x1b[D\x1bngg")
                tty.wait_frame("needle first")
                tty.send("/needle")
                tty.wait_frame("1/2")
                tty.send("\x1b[27u")
                tty.wait_frame("Space actions")
                tty.send("n")
                tty.wait_frame("needle second")
                self.assertNotIn("needle first", tty.painted_rows())
                tty.send("N")
                tty.wait_frame("needle first")
                self.assertNotIn("needle second", tty.painted_rows())
                tty.send("ia")
                tty.wait_draft("draft")
                tty.send("\x03")
        self.assertFalse(self.requests)

    def test_spare_space_hint_is_clickable_and_retires_without_moving_the_draft(self):
        from interaction import click, hover, row_of
        from preview_cosmic_reference import fixture

        self.settings({"quietStartup": True})
        (self.agent / "keybindings.json").write_text(json.dumps({"app.palette": "ctrl+w"}))
        log = fixture(self, [])
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=24, ready="End of items") as tty:
                tty.send("drft\x1b[D\x1b[D")
                tty.wait_draft("drft")
                self.assertNotIn("Esc Normal", tty.painted_rows())
                editor = row_of(tty, "drft", history=True)
                tty.send(hover(4, editor))
                hint = row_of(tty, "Esc Normal")
                tty.wait("Ctrl+W actions")
                self.assertLess(hint, editor)
                tty.send(click(21, hint))
                tty.wait("Command palette")
                tty.send("\x1b[27u")
                tty.wait_draft("drft")
                tty.send(hover(5, hint))
                tty.wait("Esc Normal")
                tty.send(click(5, hint, 8))
                tty.wait("Browse chat")
                tty.wait("Return to the draft")
                tty.send(click(5, hint))
                tty.wait_frame(" Normal   ")
                tty.send("ia")
                self.assertEqual(row_of(tty, "draft"), editor)
                self.assertNotIn(b"Esc Normal", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
                tty.send("\x03")
        self.assertFalse(self.requests)

    def test_opening_a_tool_keeps_the_unused_actions_path_until_it_is_used(self):
        from interaction import click, hover, label_cell, row_of
        from preview_cosmic_reference import fixture

        self.settings({"quietStartup": True})
        (self.agent / "keybindings.json").write_text(json.dumps({"app.palette": "ctrl+w"}))
        # A single short read already paints its body when collapsed.
        log = fixture(self, [("read", {"path": f"sample-{i}.txt"}, f"file contents {i}") for i in range(2)])
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=24, ready="End of items") as tty:
                tty.send("drft\x1b[D\x1b[D")
                tty.wait_draft("drft")
                tty.send(hover(4, row_of(tty, "drft", history=True)))
                original = row_of(tty, "Ctrl+W actions")
                tty.send("\x1b[27u")
                tty.wait_frame(" Normal   ")
                tty.send("i\x0f")
                tty.wait_frame("Tool output: expanded")
                tty.wait("file contents 0")
                tty.send(hover(4, original))
                tty.wait_frame("Ctrl+W actions")
                x, y = label_cell(tty, "Ctrl+W actions", history=True)
                self.assertEqual(y, original)
                tty.send(click(x, y))
                tty.wait("Command palette")
                tty.send("quote lines")
                tty.wait("Copy or quote lines")
                tty.send("\x1b[27ua")
                tty.wait_frame("draft")
                frame = terminal.CONTROL.sub(b"", tty.log[tty.start:])
                self.assertNotIn(b"Esc Normal", frame)
                self.assertNotIn(b"Ctrl+W actions", frame)
                tty.send("\x03")
        self.assertFalse(self.requests)

    def test_first_draft_guide_never_displaces_a_conversation(self):
        from preview_cosmic_reference import fixture

        self.settings({"quietStartup": True})
        log = fixture(self, [("bash", {"command": f"echo {i}"}, f"reply {i}") for i in range(12)])
        with self.terminal("--session", str(log), "--approve", columns=38, rows=16, ready="End of items") as tty:
            tty.send("unsent draft")
            tty.wait("unsent draft")
            self.assertNotIn(b"Esc Normal", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\x1b[27u")
            tty.wait_frame(" Normal   ")
            tty.send("i\x03")
        self.assertFalse(self.requests)

    def test_idle_escape_to_quote_keeps_middle_caret_and_ignores_repeat(self):
        from preview_cosmic_reference import fixture

        # A visible response can still be streaming. Start with a settled
        # transcript so Esc cannot legitimately interrupt a live request.
        log = fixture(self, [])
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=24, ready="End of items") as tty:
                tty.send("Add tail\x1b[D\x1b[D\x1b[D\x1b[D\x1b[27u\x1b[27;1:2u")
                tty.wait_frame(" Normal   ")
                tty.send("v")
                tty.wait("↵ quote" if columns == 38 else "Enter quote")
                tty.send("\r")
                tty.wait("> End of items")
                tty.send("more ")
                tty.wait("more tail")
                tty.send("\x03")
        self.assertFalse(self.requests)

    def test_draft_tab_stays_in_the_editor_and_escape_offers_the_visible_group(self):
        from preview_cosmic_reference import fixture

        self.settings({"codePreview": {"toolCallCollapsedStyle": "compact"}})
        log = fixture(self, [("read", {"path": f"a-{i}.txt"}, f"hidden body {i}") for i in range(2)])
        (self.cwd / "unique-file.txt").write_text("file")
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal("--session", str(log), "--approve",
                    columns=columns, rows=24, ready="End of items") as tty:
                tty.send("Use unique-f\t")
                tty.wait("unique-file.txt")
                tty.send(" and review.\tNow")
                tty.wait("review.Now")
                self.assertNotIn(b" Normal   ", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
                tty.send("\x1b[27u")
                tty.wait_frame("Enter expand")
                self.assertNotIn("Space", tty.painted_rows())
                if columns == 38:
                    tty.wait("i edit ?")
                self.assertNotIn(b"J/K tools", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
                tty.send("\r")
                tty.wait("hidden body 1")
                if columns == 38:
                    tty.wait("Enter collapse")
                    tty.send("?")
                    tty.wait("Space actions")
                tty.wait("Enter collapse")
                tty.send("i!")
                tty.wait("review.Now!")
                tty.send("\x15")
        self.assertFalse(self.requests)

    def test_editor_navigation_fallbacks_respect_disabled_navigation(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"app.navigation": []}))
        with self.terminal("--no-session") as tty:
            tty.send("first\r")
            tty.wait("Done ✓")
            tty.send("part\x1b[27u two")
            tty.wait("part two")
            tty.send("\x15")
        self.assertEqual(len(self.requests), 1)

    def test_normal_mode_protects_the_draft_and_cursor(self):
        with self.terminal("--no-session") as tty:
            tty.send("one two\x1b[D\x1b[D\x1b[D\x1bn")
            tty.wait_frame(" Normal   ")
            # Delete both ways, clear twice, insert a newline, paste and
            # submit a follow-up. All belong to the editor, even on repeat.
            tty.send("\x17\x0b\x03\x03\n\x1b[200~replace\x1b[201~\x1b\r\r\x1b[119;5:2u?")
            tty.wait("h prev prompt")
            tty.send("\x1b")
            tty.wait_frame("Space actions")
            self.assertFalse(self.requests)
            tty.send("iJ/K? \r")
            tty.wait("Done ✓")
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.requests[0][2]["messages"][-1]["content"][0]["text"], "one J/K? two")

    def test_normal_mode_keeps_global_remaps_without_admitting_remapped_prompts(self):
        (self.agent / "keybindings.json").write_text(json.dumps({
            "app.navigation": "alt+m", "app.palette": "ctrl+w", "app.tools.expand": "ctrl+y",
            "tui.input.submit": "ctrl+e", "app.message.followUp": "ctrl+k",
        }))
        with self.terminal("--no-session") as tty:
            tty.send("keep this\x1bm")
            tty.wait_frame(" Normal   ")
            tty.send("\x05\x0b\x17")
            tty.wait_frame("Esc Normal")
            self.assertIn("Command palette", tty.painted_rows())
            tty.send("\x1b[27u")
            tty.wait_frame("Space actions")
            tty.send("\x19")
            tty.wait("Tool output: expanded")
            self.assertFalse(self.requests)
            tty.send("i draft\x05")
            tty.wait("Done ✓")
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.requests[0][2]["messages"][-1]["content"][0]["text"], "keep this draft")

    def test_normal_escape_returns_to_typing_and_only_the_next_explicit_interrupt_stops_a_turn(self):
        self.pause = True
        for chord, key in (("escape", "\x1b[27u\x1b[27u"), ("ctrl+g", "\x07")):
            with self.subTest(chord=chord):
                self.request_started.clear()
                self.release.clear()
                (self.agent / "keybindings.json").write_text(json.dumps({"app.interrupt": chord}))
                with self.terminal("--no-session") as tty:
                    tty.send("running\r")
                    tty.until(self.request_started.is_set, "model request")
                    tty.send("pending draft\x1bn?")
                    tty.wait("Esc close")
                    # A resize repaints the working row as well as the guide.
                    # Esc closes help, but a custom interrupt takes priority.
                    tty.resize(92, 28)
                    tty.wait("Esc close")
                    if chord == "escape":
                        self.assertNotIn(b"Esc interrupt", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
                    else:
                        tty.wait("Ctrl+G interrupt")
                    tty.send("\x1b")
                    tty.wait("? more")
                    tty.resize(96, 28)
                    tty.wait("i edit")
                    if chord == "escape":
                        self.assertNotIn(b"Esc interrupt", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
                        tty.send("\x1b[27u\x1b[27;1:2u typed")
                        tty.wait("pending draft typed")
                        tty.wait("Esc Esc interrupt")
                        self.assertNotIn(b"Aborted", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
                        # A single Escape still enters Normal during a live
                        # reply. Only a quick second press interrupts it.
                        tty.send("\x1b[27u")
                        tty.wait_frame("Space actions")
                        self.assertNotIn(b"Aborted", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
                        tty.send("i")
                        tty.wait_frame("Esc Esc interrupt")
                    else:
                        tty.wait("Ctrl+G interrupt")
                    tty.send(key)
                    tty.wait("Aborted")
                    self.release.set()
                    tty.send(" kept" if chord == "escape" else "i kept")
                    tty.wait("pending draft typed kept" if chord == "escape" else "pending draft kept")
                    tty.send("\x15")
        self.assertEqual(len(self.requests), 2)

    def test_normal_guide_opens_agents_through_the_remapped_palette_without_sending_a_draft(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"app.palette": "ctrl+w"}))
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("unsent draft\x1bn?")
            tty.wait("Ctrl+W actions")
            tty.send("\x17")
            tty.wait("Command palette")
            tty.send("/subagents\r")
            tty.wait("No subagents")
            tty.send("q")
            tty.wait("unsent draft")
            tty.send("i\x15")
        self.assertFalse(self.requests)

    def test_normal_mode_disabled_global_toggle_leaves_individual_disclosure(self):
        from preview_cosmic_reference import fixture

        (self.agent / "keybindings.json").write_text(json.dumps({"app.tools.expand": []}))
        self.settings({"codePreview": {"toolCallCollapsedStyle": "compact"}})
        log = fixture(self, [("read", {"path": "file.txt"}, "hidden answer")])
        with self.terminal("--session", str(log), "--approve", ready="End of items") as tty:
            tty.send("\x1bn\x0f?")
            tty.wait("K prev tool")
            hints = terminal.CONTROL.sub(b"", tty.log[tty.start:])
            for unexpected in (b"Ctrl+O", b"Tool output:", b"hidden answer"):
                self.assertNotIn(unexpected, hints)
            tty.send("?K\r")
            tty.wait("hidden answer")
            tty.send("q")
        self.assertFalse(self.requests)

    def test_disclosures_keep_up_with_a_single_burst_of_vim_keys(self):
        from preview_cosmic_reference import fixture

        self.settings({"codePreview": {"toolCallCollapsedStyle": "compact"}})
        log = fixture(self, [
            ("read", {"path": f"file-{i}.txt"}, f"first body {i}") for i in range(3)
        ] + [("bash", {"command": "pwd"}, "next output")])
        with self.terminal("--session", str(log), "--approve", columns=60, rows=36, ready="End of items") as tty:
            tty.send("\x1bnJ\rJJJ\rJ\r")
            tty.wait("first body 2")
            tty.wait("next output")
            tty.send("i")
        self.assertFalse(self.requests)

    def test_normal_mode_guide_and_keyboard_tool_disclosure_at_38_columns(self):
        from preview_cosmic_reference import fixture

        self.settings({"codePreview": {"toolCallCollapsedStyle": "compact"}})
        log = fixture(self, [
            ("read", {"path": f"file-{i}.txt"}, f"hidden body {i}") for i in range(3)
        ] + [("bash", {"command": "pwd"}, "hidden working directory")])
        with self.terminal("--session", str(log), "--approve", columns=38, rows=24, ready="End of items") as tty:
            tty.send("draft\x1bn")
            tty.wait_frame(" Normal   ")
            tty.wait_frame("Enter expand")
            tty.wait("i edit ?")
            self.assertNotIn("v select lines", tty.painted_rows())
            self.assertNotIn(b"Ctrl+R actions", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("?")
            tty.wait("? less")
            tty.wait("Esc back")
            for hint in ("v select lines", "/ find text", "s jump to item", "J/K tools",
                         "Ctrl+O all tools", "Space actions", "h/l prompts", "gg first", "G last"):
                tty.wait(hint)
            self.assertNotIn(b"[e ]e errors", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            self.assertNotIn(b"a live agents", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\x1b")
            tty.wait_frame("i edit ?")
            tty.send("J\r")
            tty.wait_frame("file-2.txt")
            self.assertNotIn("hidden body", tty.painted_rows())
            tty.send("JJJ\r")
            tty.wait("hidden body 2")
            self.assertNotIn(b"hidden working directory", terminal.CONTROL.sub(b"", tty.log))
            tty.send("J\r")
            tty.wait("hidden working directory")
            tty.send("K\r")
            tty.wait_frame("file-2.txt")
            self.assertNotIn("hidden body 2", tty.painted_rows())
            tty.resize(84, 28)
            tty.wait("hidden working directory")
            self.assertNotIn(b"hidden body", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\x0f")
            tty.wait("Tool output: expanded")
            tty.wait("hidden body 2")
            tty.send("i\x15")
        self.assertFalse(self.requests)


if __name__ == "__main__":
    unittest.main(verbosity=2)
