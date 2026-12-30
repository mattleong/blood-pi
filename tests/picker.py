"""Session selector sorting, aliases, progressive loading and scope retention."""
import json
import os
import time
import unittest

import interaction
import terminal
from cli import Harness
from fixtures.viewer import WHEN


class Selector(Harness):
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        self.directory = self.dir / "saved"
        self.directory.mkdir()
        self.alias = self.dir / "alias"
        self.alias.symlink_to(self.directory, target_is_directory=True)
        self.scope = ("--session-dir", str(self.alias), "--approve")

    def add(self, key, age, parent=None, cwd=None, length=0):
        now = time.time()
        path = self.directory / (key + ".jsonl")
        header = dict(type="session", version=3, id=key, timestamp=WHEN, cwd=str(cwd or self.cwd))
        if parent:
            header["parentSession"] = str(parent)
        turns = [header, dict(type="message", id="10000000", parentId=None, timestamp=WHEN,
                              message=dict(role="user", content=f"question {key}" + "!" * length,
                                           timestamp=int((now - age) * 1000))),
                 dict(type="session_info", id="20000000", parentId="10000000", timestamp=WHEN, name=key)]
        path.write_text("".join(json.dumps(e) + "\n" for e in turns))
        return path

    def orphan(self):
        path = self.add("Orphan", 50, cwd=self.cwd / "gone")
        with path.open("a") as file:
            for row in (
                dict(type="model_change", id="30000000", parentId="20000000", provider="lab", modelId="demo"),
                dict(type="thinking_level_change", id="40000000", parentId="30000000", thinkingLevel="medium")
            ):
                print(json.dumps(dict(row, timestamp=WHEN)), file=file)
        return path

    def test_resume_missing_cwd_cancel_then_continue_retains_stored_header(self):
        original = self.orphan()
        before = original.read_bytes()
        with self.terminal(*self.scope, rows=44) as tty:
            tty.send(f"/resume {original}\r")
            tty.wait("Continue in current folder")
            tty.send("\x1b[27u")
            tty.wait("Resume cancelled")
            self.assertEqual(list(self.directory.iterdir()), [original])
            self.assertEqual(original.read_bytes(), before)
            tty.send("/resume\r")
            tty.send("\t")
            tty.wait("› Orphan")
            tty.send("\r")
            tty.wait("Session cwd does not exist")
            tty.send("\r")
            tty.wait("Resumed session in")
            self.assertEqual(original.read_bytes(), before)
            tty.send("continue here\r")
            tty.wait("Done ✓")
        self.assertEqual(list(self.directory.iterdir()), [original])
        self.assertTrue(original.read_bytes().startswith(before))
        self.assertIn("question Orphan", str(self.requests[0][-1]))
        self.assertIn("continue here", original.read_text())
        with self.terminal(*self.scope, "--session", str(original), ready="Continue in current folder") as tty:
            tty.send("\x1b[27u")
            tty.shutdown()

    def test_resume_missing_cwd_forks_the_selected_branch_and_retains_original(self):
        original = self.orphan()
        before = original.read_bytes()
        # A regular file in place of the directory also needs recovery.
        (self.cwd / "gone").write_text("nothing to execute")
        with self.terminal(*self.scope, rows=44) as tty:
            tty.send(f"/resume {original}\r")
            tty.wait("Session cwd does not exist")
            tty.send("\x1b[B\r")
            tty.wait("Forked into new session")
            tty.wait("question Orphan")
            tty.send("fork here\r")
            tty.wait("Done ✓")
        self.assertEqual(original.read_bytes(), before)
        fork, = [p for p in self.directory.iterdir() if p != original]
        header, *rows = map(json.loads, fork.read_text().splitlines())
        self.assertEqual(header["cwd"], str(self.cwd))
        self.assertEqual(header["parentSession"], str(original))
        self.assertNotEqual(header["id"], "Orphan")
        self.assertEqual(rows[0]["id"], "10000000")
        self.assertIn("fork here", fork.read_text())

    def test_narrow_session_details_follow_the_highlight_and_path_toggle(self):
        self.add("First", 120)
        self.add("Second", 3700)
        with self.terminal("--resume", *self.scope, columns=38, rows=24) as tty:
            tty.wait("› First")
            tty.wait("project · 1 message · 2m")
            tty.wait("Esc close")
            tty.send("\x1b[B")
            tty.wait("project · 1 message · 1h")
            tty.send("\x10")
            tty.wait("…/Second.jsonl")
            tty.send("\x1b")
            tty.wait("No session selected")

    def test_compact_session_rows_keep_ages_aligned_without_cutting_titles(self):
        title = "A very specific review request"
        self.add("First", 120)
        self.add("Second", 3700)
        self.add(title, 8000)
        with self.terminal("--resume", *self.scope, columns=38, rows=24) as tty:
            tty.wait("› First")
            tty.wait("Esc close")
            listing = terminal.CONTROL.sub(b"", tty.log)
            for name, age in (("First", "2m"), ("Second", "1h"), (title, "2h")):
                self.assertIn((name.ljust(32) + age).encode(), listing)
            tty.send("\x1b")
            tty.wait("No session selected")

    def test_normal_sort_and_paths_preserve_the_filter_cursor_and_protect_delete(self):
        paths = [self.add(f"Token{i:02}", i * 120) for i in range(14)]
        with self.terminal("--resume", *self.scope, columns=104, rows=28) as tty:
            tty.wait("› Token00")
            tty.send("Tken\x1b[D\x1b[D\x1b[D\x1bn")
            tty.wait("BROWSE")
            tty.send("\x13")
            tty.wait("recent")
            tty.send("\x10")
            tty.wait("paths")
            tty.send("?")
            tty.wait("Ctrl+U/D half page")
            self.assertNotIn(b"Ctrl+D delete", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("?\x04")
            tty.wait("› Token06")
            tty.send("io")
            tty.wait_frame("/ Token")
            self.assertIn("Esc restore", tty.painted_rows())
            # Editing a retained list filter is reversible, even after
            # reordering the results and revealing their paths.
            tty.send("\x1b[27u")
            tty.wait_frame("/ Tken · i edit")
            restored = tty.painted_rows()
            for label in ("recent · paths", "BROWSE", "› Token06", "Token06.jsonl"):
                self.assertIn(label, restored)
            tty.send("\x1b[27u")
            tty.wait("No session selected")
            self.assertNotIn(b"Delete session?", tty.log)
        self.assertTrue(all(p.is_file() for p in paths))

    def test_resume_slash_finds_a_session_by_name_and_preserves_path_separators(self):
        self.add("Review", 60)
        self.add("Audit", 40)
        with self.terminal("--resume", *self.scope, columns=38, rows=24) as tty:
            tty.wait("› Audit")
            tty.send("/")
            tty.wait("/ ▏ Search sessions")
            tty.send("Review")
            tty.wait("/ Review▏")
            tty.wait("› Review")
            tty.send("\x15")
            tty.wait("› Audit")
            tty.send("/opt")
            tty.wait("/ opt▏")
            tty.send(interaction.click(*interaction.label_cell(tty, "▏", history=True)) + "/demo")
            tty.wait_frame("  /opt/demo▏")
            self.assertNotIn("/ /opt/demo", tty.painted_rows())
            tty.send("\x15re:^Review?$")
            tty.wait("/ re:^Review?$▏")
            tty.wait("› Review")
            tty.send("\x1b")
            tty.wait("No session selected")

    def test_resume_limits_workspace_names_to_the_shortest_unambiguous_suffix(self):
        self.add("Local", 140)
        self.add("Review", 60, cwd=self.dir / "first" / "shared" / "project")
        self.add("Audit", 40, cwd=self.dir / "second" / "shared" / "project")
        self.add("Tests", 50, cwd=self.dir / "second" / "shared" / "project")
        with self.terminal("--resume", *self.scope, columns=104, rows=28) as tty:
            tty.wait("project · 1 message · 2m")
            self.assertNotIn(str(self.cwd).encode(), terminal.CONTROL.sub(b"", tty.log))
            tty.send("\t")
            tty.wait("first/shared/project")
            tty.wait("second/shared/project")
            self.assertNotIn(str(self.dir).encode(), terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\x1b")
            tty.wait("No session selected")

    def test_newest_descendant_drives_group_order_despite_recent_rename(self):
        parent = self.add("Parent", 20000)
        other = self.add("Other", 1500)
        old = self.add("Old-child", 10000, parent)
        self.add("New-child", 1200, parent)
        self.add("Leaf", 100, old)
        os.utime(other, None)
        with self.terminal("--resume", *self.scope, rows=34) as tty:
            tty.wait("› Parent")
            tty.wait("Other")
            text = terminal.CONTROL.sub(b"", tty.log).decode(errors="replace")
            order = ["Parent", "├─ Old-child", "│  └─ Leaf", "└─ New-child", "Other"]
            self.assertEqual(sorted(order, key=text.index), order)
            self.assertNotIn("Ctrl+R rename", text)
            tty.send("\x13")
            tty.wait("recent")
            tty.wait("› Leaf")
            tty.send("\x1b")
            tty.wait("No session selected")
            tty.shutdown()

    def test_active_alias_cannot_be_deleted(self):
        active = self.add("original", 60)
        with self.terminal(*self.scope, "--session", str(active)) as tty:
            tty.send("/resume\r")
            tty.wait("● original")
            tty.send("\x04")
            tty.wait("Cannot delete the currently active session")
            tty.send("\x1b")
            tty.wait_editor()
        self.assertTrue(active.exists())

    def test_all_custom_storage_includes_other_projects_and_returns_to_filtered_view(self):
        path = self.dir / "link"
        path.symlink_to(self.cwd, target_is_directory=True)
        self.add("linked", 60, cwd=path)
        self.add("elsewhere", 1, cwd=self.dir)
        with self.terminal("--resume", *self.scope) as tty:
            tty.wait("› linked")
            self.assertNotIn(b"elsewhere", tty.log)
            tty.send("\t")
            tty.wait("All sessions")
            tty.wait("elsewhere")
            tty.send("\t")
            tty.wait("Resume session")
            tty.send("elsewhere")
            tty.wait("No matches")
            tty.send("\t")
            tty.wait("› elsewhere")
            tty.send("\x1b")
            tty.wait("No session selected")
            tty.shutdown()

    def test_empty_resume_only_offers_actions_available_without_a_selection(self):
        self.add("Other", 30, cwd=self.dir)
        with self.terminal("--resume", *self.scope, columns=38, rows=24) as tty:
            tty.wait("No sessions found")
            tty.wait("Tab scope")
            tty.wait("Esc close")
            tty.wait("? more")
            self.assertNotIn(b"Enter open", terminal.CONTROL.sub(b"", tty.log))
            tty.send("\r\x1bk")
            tty.wait("Ctrl+P paths")
            tty.wait("Esc back")
            guide = terminal.CONTROL.sub(b"", tty.log[tty.start:])
            for action in (b"Enter open", b"Ctrl+D delete", b"Ctrl+R rename"):
                self.assertNotIn(action, guide)
            tty.send("\x1b[27u\t")
            tty.wait("› Other")
            tty.wait("Enter open")
            tty.send("nothing")
            tty.wait_frame("/ nothing▏")
            # Scope is independent of the selected session and can remain
            # on the same row when the list becomes empty.
            screen = tty.painted_rows()
            self.assertIn("No matches", screen)
            self.assertIn("Tab scope", screen)
            self.assertNotIn("Enter open", screen)
            self.assertNotIn("(0/0)", screen)
            tty.send("\x1b")
            tty.wait("No session selected")
        self.assertFalse(self.requests)

    def test_session_shortcuts_follow_the_keymap_and_never_confirm_on_save(self):
        path = self.add("Raven", 1)
        (self.agent / "keybindings.json").write_text(json.dumps({
            "app.session.rename": "ctrl+t", "tui.input.submit": "ctrl+j",
            "tui.select.confirm": "ctrl+y", "app.session.delete": "ctrl+w",
        }))
        trash = self.dir / "trash"
        trash.write_text('#!/bin/sh\nmv "$1" "$HOME/removed"\n')
        trash.chmod(0o700)
        self.env["PATH"] = str(self.dir) + os.pathsep + "/bin:/usr/bin"
        with self.terminal(*self.scope, rows=45, columns=56) as tty:
            tty.send("/resume\n")
            tty.wait("› Raven")
            tty.send("\x1bk")
            tty.wait("Ctrl+T rename")
            tty.wait("Ctrl+W delete")
            tty.send("\x1bk\x14")
            tty.wait("Ctrl+J to confirm")
            tty.send(" updated\n")
            tty.wait("› Raven updated")
            tty.send("\x17")
            tty.wait("Ctrl+Y keep session")
            tty.send("\x13\r\x1b[27u")
            tty.wait("› Raven updated")
            self.assertTrue(path.exists())
            self.assertFalse((self.home / "removed").exists())
            tty.send("\x17")
            tty.wait("Delete session?")
            tty.wait("› Cancel")
            tty.send("j\x19")
            tty.until(lambda: (self.home / "removed").exists(), "confirmed fixture removal")
            tty.send("\x1b[27u")
        self.assertFalse(path.exists())

    def test_empty_workspace_centers_delete_and_rebuilds_its_click_bounds_on_resize(self):
        self.settings({"quietStartup": True})
        path = self.add("Review retry logic", 1)
        original = path.read_bytes()
        trash = self.dir / "trash"
        trash.write_text('#!/bin/sh\ntouch "$HOME/tried-trash"\nexit 1\n')
        trash.chmod(0o700)
        self.env["PATH"] = str(self.dir) + os.pathsep + "/bin:/usr/bin"
        (self.agent / "keybindings.json").write_text(json.dumps({"tui.select.confirm": "ctrl+y"}))
        with self.terminal(*self.scope, columns=104, rows=28, ready="Ctrl+R actions") as tty:
            tty.send("/resume\r")
            tty.wait("› Review retry logic")
            tty.send("retry\x04")
            for i, (columns, rows) in enumerate(((104, 28), (38, 24), (104, 28))):
                if i:
                    tty.resize(columns, rows)
                tty.wait_frame("Ctrl+Y keep session")
                self.assertIn("Review retry logic · project", tty.painted_rows())
                self.assertIn("› Cancel", tty.painted_rows())
                x, target = interaction.label_cell(tty, "Move to Trash", history=True)
                move, cue = interaction.label_cell(tty, "↑↓ j/k move", history=True)
                self.assertEqual(move, x)
                self.assertEqual(cue + 1, interaction.row_of(tty, "› Cancel", history=True))
                if columns == 104:
                    left, top = interaction.label_cell(tty, "╭──◆ Delete session?", history=True)
                    right, bottom = interaction.label_cell(tty, "╯", history=True)
                    self.assertGreater(left, 12)
                    self.assertEqual(left - 1, columns - right)
                    self.assertLessEqual(abs((top - 1) - (rows - 1 - bottom)), 1)
                    self.assertEqual(interaction.label_cell(tty, "Ctrl+Y keep session", history=True)[0], x)
                tty.send(interaction.click(x, target) * 2)
                tty.wait_frame("Ctrl+Y move to Trash")
                self.assertIn("› Move to Trash", tty.painted_rows())
                tty.send("k")
                tty.wait_frame("Ctrl+Y keep session")
            # Outside the centered frame two clicks cannot change the
            # default. Confirming Cancel returns to the original filter.
            tty.send(interaction.click(2, target) * 2 + "\x19")
            tty.wait_frame("› Review retry logic")
            self.assertIn("/ retry", tty.painted_rows())
            tty.send("\x1b[27u")
            tty.wait_editor()
        self.assertFalse((self.home / "tried-trash").exists())
        self.assertEqual(path.read_bytes(), original)

    def test_trash_names_target_and_needs_confirmation_even_after_pointer_selection(self):
        path = self.add("Review retry logic", 1)
        original = path.read_bytes()
        trash = self.dir / "trash"
        trash.write_text('#!/bin/sh\nmv "$1" "$HOME/removed"\n')
        trash.chmod(0o700)
        self.env["PATH"] = str(self.dir) + os.pathsep + "/bin:/usr/bin"
        with self.terminal(*self.scope, columns=38, rows=24) as tty:
            tty.send("/resume\r")
            tty.wait("› Review retry logic")
            tty.send("retry\x04")
            tty.wait("Review retry logic · project")
            tty.wait_frame("Enter keep session")
            self.assertIn("› Cancel", tty.painted_rows())
            self.assertIn("1 message · Active just now", tty.painted_rows())
            target = interaction.row_of(tty, "Move to Trash")
            tty.send(interaction.hover(7, target) + "\r")
            tty.wait("› Review retry logic")
            tty.wait("/ retry")
            self.assertEqual(path.read_bytes(), original)
            tty.send("\x04")
            tty.wait("› Cancel")
            target = interaction.row_of(tty, "Move to Trash")
            tty.send(interaction.click(7, target) * 2)
            tty.wait("› Move to Trash")
            tty.wait("Enter move to Trash")
            tty.send("\x1b")
            tty.wait("› Review retry logic")
            self.assertEqual(path.read_bytes(), original)
            tty.send("\x04")
            tty.wait("› Cancel")
            tty.send(interaction.click(7, interaction.row_of(tty, "Move to Trash")) + "\r")
            tty.until(lambda: (self.home / "removed").exists(), "explicitly confirmed trash")
            self.assertEqual((self.home / "removed").read_bytes(), original)
            tty.send("\x1b")
            tty.wait_editor(24)

    def test_matching_session_names_identify_the_selected_file_before_deletion(self):
        one = self.add("first", 5)
        two = self.add("second", 200)
        for path in (one, two):
            path.write_text(path.read_text().replace(f'"name": "{path.stem}"', '"name": "Review"'))
        with self.terminal(*self.scope) as tty:
            tty.send("/resume\r")
            tty.wait("› Review")
            tty.send("\x1b[B\x04")
            tty.wait("Review · project · second.jsonl")
            tty.wait("› Cancel")
            tty.send("\r")
            tty.wait("› Review")
            tty.send("\x1b")
            tty.wait_editor()
        self.assertTrue(one.exists() and two.exists())

    def test_permanent_delete_names_the_target_and_starts_on_cancel(self):
        path = self.add("unique-test-id", 1)
        path.write_text(path.read_text().replace('"name": "unique-test-id"', '"name": "Retry policy"'))
        original = path.read_bytes()
        self.env["PATH"] = str(self.dir)
        with self.terminal(*self.scope, columns=38, rows=24) as tty:
            tty.send("/resume\r")
            tty.wait("› Retry policy")
            tty.send("\x04")
            tty.wait("Delete session?")
            tty.wait("Retry policy · project")
            tty.wait("› Cancel")
            tty.send("\r")
            tty.wait("› Retry policy")
            self.assertEqual(path.read_bytes(), original)
            tty.send("\x04j")
            tty.wait("› Delete permanently")
            tty.wait("Enter delete permanently")
            tty.send("\x1b")
            tty.wait("› Retry policy")
            self.assertEqual(path.read_bytes(), original)
            tty.send("\x1b")
            tty.wait_editor(24)

    def test_rename_and_delete_retain_adjacent_selection(self):
        self.add("Newest", 1)
        middle = self.add("Middle", 200)
        self.add("Last", 400)
        trash = self.dir / "trash"
        trash.write_text('#!/bin/sh\nmv "$1" "$HOME/removed"\n')
        trash.chmod(0o700)
        self.env["PATH"] = str(self.dir) + os.pathsep + "/bin:/usr/bin"
        with self.terminal(*self.scope) as tty:
            tty.send("/resume\r")
            tty.wait("› Newest")
            tty.send("\x1b[B\x12")
            tty.wait("Rename session")
            tty.send(" renamed\r")
            tty.wait("› Middle renamed")
            tty.send("\x04")
            tty.wait("Delete session?")
            tty.wait("› Cancel")
            tty.send("\x1b[B\r")
            tty.wait("› Last")
            tty.send("\x1b")
            tty.wait_editor()
        self.assertFalse(middle.exists())
        self.assertIn("Middle renamed", (self.home / "removed").read_text())

    def test_rename_active_preserves_scope_and_query(self):
        self.add("newest", 10)
        current = self.add("current", 200)
        with self.terminal(*self.scope, "--session", str(current)) as tty:
            tty.send("/resume\r")
            tty.wait("Resume session")
            tty.send("\t")
            tty.wait("All sessions")
            tty.send("curren")
            tty.wait("› ● current")
            tty.send("\x12")
            tty.wait("Rename session")
            tty.send(" local\r")
            tty.wait("› ● current local")
            self.assertIn(b"All sessions", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            self.assertIn(b"curren", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\x1b")
            tty.wait_editor()

    def test_progress_accepts_input_during_large_index_and_cancel(self):
        self.add("target", 120)
        for i in range(100):
            self.add(f"z-{i:03}", i + 1, length=80000)
        with self.terminal("--resume", *self.scope) as tty:
            tty.send('re:^target$')
            tty.wait("› target")
            tty.send("\x1b")
            tty.wait("No session selected")
            tty.shutdown()
        with self.terminal("--resume", *self.scope) as tty:
            tty.send("\x1b")
            tty.wait("No session selected", timeout=2)
            tty.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
