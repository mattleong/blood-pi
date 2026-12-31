"""A terminal owns its unsent drafts. Only the active session can submit one."""
import base64
import json
import os
import unittest

import attachments
import picker
import terminal
from cli import Harness
from fixtures.viewer import transcript
from interaction import drop


class Drafts(Harness):
    terminal = terminal.TerminalTests.terminal
    add = picker.Selector.add

    def setUp(self):
        super().setUp()
        self.directory = self.dir / "saved"
        self.directory.mkdir()
        alias = self.dir / "alias"
        alias.symlink_to(self.directory, target_is_directory=True)
        self.scope = ("--session-dir", str(alias), "--approve")
        self.image = self.cwd / "preview.png"
        self.image.write_bytes(attachments.tile())

    def palette(self, tty, name):
        tty.send("\x12" + name)
        tty.wait("› /" + name)
        tty.send("\r")

    def resume(self, tty, name):
        self.palette(tty, "resume")
        tty.wait("Resume session")
        tty.send(name + "\r")
        tty.wait("question " + name)

    def content(self, index=-1):
        return self.requests[index][2]["messages"][-1]["content"]

    def test_new_after_recalling_two_prompts_has_no_stale_history(self):
        with self.terminal(*self.scope) as tty:
            for turn, prompt in enumerate(("first", "second"), 1):
                tty.send(prompt + "\r")
                tty.wait_answers(turn)
            tty.send("\x1b[A\x1b[A")
            tty.wait("first")
            self.palette(tty, "new")
            tty.wait_editor()
            tty.send("\x1b[Bnext\r")
            tty.until(lambda: len(self.requests) == 3, "fresh prompt")
            tty.wait_answers(1)
        self.assertEqual(self.content(), [{"type": "text", "text": "next"}])

    def test_branch_rebuild_returns_from_history_to_original_draft(self):
        path = self.directory / "tree.jsonl"
        transcript(path, self.cwd)
        with self.terminal(*self.scope, "--session", str(path), ready="Reference image", rows=44) as tty:
            tty.send("draft\x01\x1b[A\x1b[A\x1b[A")
            tty.wait("Compare both approaches")
            self.palette(tty, "tree")
            tty.wait("Session tree")
            tty.send("user: compare\r")
            tty.wait("Summarize branch?")
            tty.send("\r")
            tty.wait("Navigated to selected point")
            tty.wait("draft")
            tty.send("my \x1b[B!\r")
            tty.wait("Done ✓")
        self.assertEqual(self.content(), [{"type": "text", "text": "my draft!"}])

    def test_restart_while_browsing_history_keeps_the_unsent_draft(self):
        original = self.add("Work", 60)
        with self.terminal(*self.scope, "--session", str(original), ready="question Work") as tty:
            tty.send("private draft\x01\x1b[A")
            tty.wait("question Work")
            self.palette(tty, "restart")
            tty.wait("Session restored")
            tty.send("\x1b[B!\r")
            tty.wait("Done ✓")
        self.assertEqual(self.content()[0]["text"], "private draft!")

    def test_new_restart_resume_restores_only_saved_draft_with_image_and_paste(self):
        original = self.add("Work", 60)
        body = "αβ" * 700
        with self.terminal(*self.scope, "--session", str(original), model="lab/demo-alpha", ready="question Work") as tty:
            # Finish the asynchronous image drop before handling the next keystroke.
            tty.send("private\x17A界" + drop(body) + "C\x1b[D" + drop(str(self.image)) + "\x12new")
            tty.wait("› /new")
            self.image.unlink()
            tty.send("\r")
            tty.wait_editor()
            tty.send("\x19second\r")  # A kill-ring entry must not cross sessions either.
            tty.wait("Done ✓")
            self.assertEqual(self.content(), [{"type": "text", "text": "second"}])
            tty.send("/restart\r")
            tty.wait("Session restored")
            self.assertFalse(list((self.agent / "restarts").glob("*.json")))
            self.assertNotIn(body, original.read_text())
            self.resume(tty, "Work")
            tty.wait("[paste #1")
            tty.wait("PNG 64×32")
            tty.send("B\r")
            tty.wait("Done ✓")
        text, sent = self.content()
        self.assertEqual(text["text"], "A界" + body + "BC")
        self.assertEqual(base64.b64decode(sent["image_url"]["url"].split(",")[1]), attachments.tile())

    def test_resume_marks_inactive_drafts_without_previewing_private_text(self):
        path = self.add("Work", 60)
        second = self.add("Other", 90)
        second.write_text(second.read_text().replace('"id": "Other"', '"id": "Work"'))
        with self.terminal(*self.scope, "--session", str(path), ready="question Work",
                           columns=38, rows=24) as tty:
            tty.send("still composing")
            self.palette(tty, "new")
            tty.wait_editor()
            self.palette(tty, "resume")
            tty.wait("✎ Work")
            tty.wait("Draft · project")
            listing = terminal.CONTROL.sub(b"", tty.log[tty.start:])
            self.assertNotIn("✎ Other".encode(), listing)
            self.assertNotIn(b"still composing", listing)
            tty.send("Work\r")
            tty.wait("still composing")
            tty.send("\x15")
            self.palette(tty, "resume")
            tty.wait("● Work")
            self.assertNotIn("✎".encode(), terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\x1b")
            tty.wait_editor(24)
        self.assertFalse(self.requests)

    def test_narrow_resume_identifies_the_current_session_and_restored_draft(self):
        path = self.add("Review retry logic", 120)
        self.add("Fix token refresh", 600)
        with self.terminal(*self.scope, "--session", str(path), ready="question Review retry logic",
                           columns=38, rows=24) as tty:
            tty.send("Add a test for a timeout.")
            self.resume(tty, "Fix token refresh")
            tty.send("/resume\r")
            tty.wait("✎ Review retry logic")
            tty.wait("● Fix token refresh")
            tty.wait_frame("● Current   ✎ Draft  ↑↓")
            self.assertIn("/ ▏ Search", tty.painted_rows())
            tty.wait("Draft · project")
            tty.send("\x1b[B")
            tty.wait("Current · project")
            tty.send("\x1b[A\r")
            tty.wait("Add a test for a timeout.")
            listing = terminal.CONTROL.sub(b"", tty.log[tty.start:])
            self.assertIn(" project ─── Review retry logic ─╮".encode(), listing)
            tty.send("\x15")
            tty.wait_editor(24)
        self.assertFalse(self.requests)

    def test_duplicate_ids_in_different_files_do_not_share_drafts(self):
        first = self.add("Alpha", 20)
        second = self.add("Beta", 40)
        second.write_text(second.read_text().replace('"id": "Beta"', '"id": "Alpha"'))
        with self.terminal(*self.scope, "--session", str(first), ready="question Alpha") as tty:
            tty.send("first draft")
            self.resume(tty, "Beta")
            tty.send("second draft")
            self.resume(tty, "Alpha")
            tty.wait("first draft")
            tty.send("\r")
            tty.wait("Done ✓")
            self.resume(tty, "Beta")
            tty.wait("second draft")
            tty.send("\r")
            tty.wait("Done ✓")
        self.assertEqual([self.content(i)[0]["text"] for i in range(2)], ["first draft", "second draft"])

    def test_ephemeral_switch_between_duplicate_ids_discards_undo_and_kill_ring(self):
        first = self.add("Alpha", 20)
        second = self.add("Beta", 40)
        second.write_text(second.read_text().replace('"id": "Beta"', '"id": "Alpha"'))
        originals = [p.read_bytes() for p in (first, second)]
        for action in ("\x19", "\x1f"):
            with self.subTest(action=repr(action)), self.terminal(
                    *self.scope, "--no-session") as tty:
                self.resume(tty, "Alpha")
                tty.send("private")
                tty.wait("private")
                tty.send("\x17")
                tty.wait_editor()
                self.resume(tty, "Beta")
                tty.send(action + "second\r")
                tty.wait("Done ✓")
        self.assertEqual([self.content(i)[0]["text"] for i in range(2)], ["second", "second"])
        self.assertEqual([p.read_bytes() for p in (first, second)], originals)

    def test_unsaved_draft_allows_browsing_but_holds_switch_until_cleared(self):
        self.add("Other", 60)
        for flags in ((), ("--no-session",)):
            with self.subTest(flags=flags), self.terminal(*self.scope, *flags, model="lab/demo-alpha") as tty:
                tty.send("unsent")
                self.palette(tty, "resume")
                tty.wait("Resume session")
                tty.send("\x1b")
                tty.wait("unsent")
                self.palette(tty, "new")
                tty.wait("Send or clear this draft")
                tty.send("\x03" + drop(str(self.image)))
                tty.wait("PNG 64×32")
                self.palette(tty, "resume")
                tty.wait("› Other")
                tty.send("\r")
                tty.wait("Send or clear this draft")
                tty.wait("PNG 64×32")
                tty.send("\x03")
                self.resume(tty, "Other")
        self.assertFalse(self.requests)

    def test_fork_seeds_selected_prompt_and_leaves_source_draft_in_place(self):
        source = self.add("Source", 120)
        with self.terminal(*self.scope, "--session", str(source), ready="question Source") as tty:
            tty.send("original draft")
            self.palette(tty, "fork")
            tty.wait("Fork from a previous message")
            tty.send("\r")
            tty.wait("question Source")
            tty.send(" edited\r")
            tty.wait("Done ✓")
            self.resume(tty, "Source")
            tty.wait("original draft")
            tty.send("\r")
            tty.wait("Done ✓")
        self.assertEqual([self.content(i)[0]["text"] for i in range(2)], ["question Source edited", "original draft"])

    def test_tree_does_not_seed_a_previous_prompt_over_an_image_only_draft(self):
        path = self.directory / "tree.jsonl"
        transcript(path, self.cwd)
        with self.terminal(*self.scope, "--session", str(path), model="lab/demo-alpha", ready="Reference image") as tty:
            tty.send(drop(str(self.image)))
            tty.wait("PNG 64×32")
            self.palette(tty, "tree")
            tty.wait("Session tree")
            tty.send("user: compare\r")
            tty.wait("Summarize branch?")
            tty.send("\r")
            tty.wait("Navigated to selected point")
            tty.send("\r")
            tty.wait("Done ✓")
        image, = self.content()
        self.assertEqual(base64.b64decode(image["image_url"]["url"].split(",")[1]), attachments.tile())

    def test_full_draft_store_keeps_current_input_and_the_oldest_draft(self):
        paths = [self.add(f"Job{n:02}", 60 + n) for n in range(17)]
        with self.terminal(*self.scope, "--session", str(paths[0]), ready="question Job00") as tty:
            for n in range(16):
                tty.send(f"pending {n}")
                self.resume(tty, f"Job{n+1:02}")
            tty.send("last draft")
            self.palette(tty, "new")
            tty.wait("Draft storage is full")
            self.resume(tty, "Job00")
            tty.wait("pending 0")
            self.resume(tty, "Job16")
            tty.wait("last draft")
            tty.send("\r")
            tty.wait("Done ✓")
            self.resume(tty, "Job00")
            tty.wait("pending 0")
            tty.send("\r")
            tty.wait("Done ✓")
        self.assertEqual([self.content(i)[0]["text"] for i in range(2)], ["last draft", "pending 0"])

    def test_failed_trash_preserves_the_exact_session_and_unsent_draft(self):
        original = self.add("Alpha", 90)
        trash = self.dir / "trash"
        trash.write_text('#!/bin/sh\nexit 1\n')
        trash.chmod(0o700)
        self.env["PATH"] = str(self.dir) + os.pathsep + "/bin:/usr/bin"
        with self.terminal(*self.scope, "--session", str(original), ready="question Alpha",
                           columns=38, rows=24) as tty:
            tty.send("still working")
            self.palette(tty, "new")
            tty.wait_editor(24)
            self.palette(tty, "resume")
            tty.wait("Resume session")
            tty.send("Alpha\x04")
            tty.wait("Delete session and draft?")
            before = original.read_bytes()
            tty.send("j\r")
            tty.wait("Resume session")
            self.assertTrue(original.exists())
            self.assertEqual(original.read_bytes(), before)
            tty.wait("Cannot move session to trash")
            tty.send("\r")
            tty.wait("still working")
            tty.send("\r")
            tty.wait("Done ✓")
        self.assertEqual(self.content(0)[0]["text"], "still working")

    def test_delete_keeps_draft_until_consent_and_removes_only_its_exact_file(self):
        original = self.add("Alpha", 120)
        other = self.add("Beta", 60)
        other.write_text(other.read_text().replace('"id": "Beta"', '"id": "Alpha"'))
        trash = self.dir / "trash"
        trash.write_text('#!/bin/sh\nmv "$1" "$HOME/removed"\n')
        trash.chmod(0o700)
        self.env["PATH"] = str(self.dir) + os.pathsep + "/bin:/usr/bin"
        with self.terminal(*self.scope, "--session", str(original), ready="question Alpha") as tty:
            tty.send("discard only this")
            self.resume(tty, "Beta")
            tty.send("other draft")
            self.palette(tty, "new")
            tty.wait_editor()
            self.palette(tty, "resume")
            tty.wait("Resume session")
            tty.send("Alpha\x04")
            tty.wait("Delete session and draft?")
            tty.wait("› Cancel")
            tty.wait("Deleting also discards the unsent draft.")
            tty.send("\r")
            tty.wait("› ✎ Alpha")
            tty.wait("Draft · project")
            self.assertTrue(original.exists())
            tty.send("\x04")
            tty.wait("Delete session and draft?")
            tty.send("j\r")
            tty.until(lambda: not original.exists(), "confirmed removal")
            tty.send("\x1b")
            tty.wait_editor()
            # Reintroducing the same file and ID must not resurrect discarded input.
            (self.home / "removed").rename(original)
            self.resume(tty, "Alpha")
            tty.send("fresh\r")
            tty.wait("Done ✓")
            self.resume(tty, "Beta")
            tty.wait("other draft")
            tty.send("\r")
            tty.wait("Done ✓")
        self.assertEqual([self.content(i)[0]["text"] for i in range(2)], ["fresh", "other draft"])

    def test_recalled_literal_paste_marker_cannot_submit_unsent_material(self):
        literal = "previous [paste #1 1200 chars]"
        with self.terminal(*self.scope) as tty:
            tty.send(literal + "\r")
            tty.wait("Done ✓")
            tty.send(drop("s" * 1200))
            tty.wait("[paste #1 1200 chars]")
            tty.send("\x01\x1b[A\r")
            tty.until(lambda: len(self.requests) == 2, "recalled prompt")
            tty.wait("Done ✓")
        self.assertEqual(self.content()[0]["text"], literal)

    def test_failed_session_removal_keeps_the_parked_draft(self):
        original = self.add("Alpha", 120)
        with self.terminal(*self.scope, "--session", str(original), ready="question Alpha") as tty:
            tty.send("surviving draft")
            self.palette(tty, "new")
            tty.wait_editor()
            self.palette(tty, "resume")
            tty.wait("Resume session")
            tty.send("Alpha\x04")
            tty.wait("Delete session and draft?")
            stamp = original.stat().st_mtime + 90
            os.utime(original, (stamp, stamp))
            tty.send("j\r")
            tty.wait("This session changed")
            tty.send("\r")
            tty.wait("surviving draft")
            tty.send("\r")
            tty.wait("Done ✓")
        self.assertEqual(self.content()[0]["text"], "surviving draft")


if __name__ == "__main__":
    unittest.main(verbosity=2)
