"""Session selector sorting, aliases, progressive loading and scope retention."""
import json
import os
import time
import unittest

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
            tty.send("\x1b[B")
            tty.wait("project · 1 message · 1h")
            tty.send("\x10")
            tty.wait("…/Second.jsonl")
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
            tty.wait("Ctrl+T rename")
            tty.wait("Ctrl+W delete")
            tty.send("\x14")
            tty.wait("Ctrl+J to confirm")
            tty.send(" updated\n")
            tty.wait("› Raven updated")
            tty.send("\x17")
            tty.wait("Ctrl+Y to confirm")
            tty.send("\x13\r\x1b[27u")
            tty.wait("› Raven updated")
            self.assertTrue(path.exists())
            self.assertFalse((self.home / "removed").exists())
            tty.send("\x17")
            tty.wait("Delete session?")
            tty.send("\x19")
            tty.until(lambda: (self.home / "removed").exists(), "confirmed fixture removal")
            tty.send("\x1b[27u")
        self.assertFalse(path.exists())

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
            tty.send("\r")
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
