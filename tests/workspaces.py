"""Check worktree ownership, successor assignment, and integration through vamp."""
import fcntl
import json
import shutil
import os
import uuid
import time
from pathlib import Path
import subprocess
import unittest

from subagents import Tree, content, launch, tools


class Workspaces(Tree):
    def git(self, *args):
        return subprocess.run(["git", "-c", "user.email=fixture@example.org", "-c", "user.name=Test",
                               "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgSign=false",
                               *args], cwd=self.cwd, env=self.env, capture_output=True, check=True, text=True).stdout

    def setUp(self):
        super().setUp()
        self.git("init", "-q")
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")
        self.note = self.cwd / "note.txt"

    def done(self, r, since):
        if not any(e["type"] == "message_end" and e["message"].get("customType") == "pi-subagents-completed"
                   for e in r.events[since:]):
            self.notice(r, "pi-subagents-completed", timeout=7)
            self.settled(r)

    def writer(self, r, value="worker text\n"):
        if value is not None:
            self.child_steps = [("write", {"path": "note.txt", "content": value}), None]
        since = len(r.events)
        result = self.call_tool(r, "agent_start", {"agents": [launch("worker", context="fresh", isolation="worktree")]})
        row, = result["details"]["startEntries"]
        self.assertIn("workspaceId", row, result)
        self.assertEqual(row["writerWorkspaceMode"], "worktree")
        self.assertEqual(row["sourceCwd"], str(self.cwd))
        self.assertNotIn("workspaceId", result["structuredContent"]["launches"][0])
        self.wid = row["workspaceId"]
        self.run_id = row["runId"]
        self.worker = self.agent / "subagent-worktrees" / self.wid / "worker"
        self.done(r, since)
        self.assertNotIn("agent_worktree", tools(self.children[0]))
        self.assertIn("agent_worktree", tools(self.roots[-1]))
        request = next(content(req) for req in self.children if str(self.worker) in content(req))
        self.assertIn(f"Isolated workspace: {self.worker} (created from {self.cwd}).", request)
        self.assertEqual(request.count("worktree on a detached HEAD"), 1)
        self.assertIn("don't stage, commit, merge, or integrate", request)
        self.assertNotIn("You may share the working directory", request)

    def operate(self, rpc, action, **kw):
        data = {"action": action, **kw}
        if action != "list":
            data["workspaceId"] = self.wid
        return self.call_tool(rpc, "agent_worktree", data)

    def test_prepare_integrate_and_release(self):
        with self.rpc() as r:
            self.writer(r)
            self.assertEqual(self.note.read_text(), "a note\n")
            self.assertEqual((self.worker / "note.txt").read_text(), "worker text\n")
            self.assertEqual(self.operate(r, "list")["details"]["workspaceCount"], 1)
            row = self.operate(r, "review")
            self.assertIn("+worker text", json.dumps(row))
            rev = row["details"]["revisionId"]
            data = self.operate(r, "prepare", revisionId=rev)["details"]
            target = Path(data["preparedCwd"]) / "note.txt"
            self.assertEqual(target.read_text(), "worker text\n")
            self.assertNotEqual(target.parent, self.worker)
            (self.cwd / "other").write_text("user edit")
            result = self.operate(r, "apply", revisionId=rev)
            self.assertEqual(result["details"]["testing"], "parent-tested")
            warning, = result["details"]["warnings"]
            self.assertEqual(warning["code"], "untested-parent-changes")
            self.assertIn("other", warning["detail"])
            self.assertEqual(result["details"]["preparedCwd"], data["preparedCwd"])
            self.assertEqual(self.note.read_text(), "worker text\n")
            self.assertEqual(self.git("show", ":note.txt"), "a note\n")
            self.assertEqual((self.cwd / "other").read_text(), "user edit")
            self.assertFalse(target.exists())
            self.assertFalse(self.worker.exists())
            self.assertEqual(self.operate(r, "list")["details"]["workspaceCount"], 0)

    def test_revision_invalidates_review_and_changes_owner(self):
        with self.rpc() as r:
            self.writer(r)
            rev = self.operate(r, "review")["details"]["revisionId"]
            self.note.write_text("parent text\n")
            since = len(r.events)
            self.child_steps = [("write", {"path": "note.txt", "content": "merged\n"}), None]
            successor = self.operate(r, "revise", message="resolve the conflict", rebase=True)["details"]
            self.assertNotEqual(successor["successorRunId"], self.run_id)
            self.assertEqual(successor["conflictCount"], 1)
            self.done(r, since)
            self.assertIn("Resolve these merge conflicts", content(self.children[-1]))
            self.assertIn("workspace_revision_stale", json.dumps(self.operate(r, "apply", revisionId=rev)))
            refused = self.call_tool(r, "agent_send", {"to": self.run_id, "message": "revive?"})
            self.assertIn("workspace_owner_unavailable", json.dumps(refused))
            self.assertEqual(self.operate(r, "apply")["details"]["testing"], "untested")
            self.assertEqual(self.note.read_text(), "merged\n")

    def test_hidden_worker_edits_survive_cleanup_and_are_rechecked_before_apply(self):
        with self.rpc() as r:
            for flag, tag in [("assume-unchanged", "h"), ("skip-worktree", "S")]:
                with self.subTest(flag=flag):
                    command = f"git update-index --{flag} note.txt && echo hidden > note.txt && cat note.txt"
                    self.child_steps = [("bash", {"command": command}), None]
                    self.writer(r, None)
                    self.assertTrue(self.worker.is_dir(), "modified worker discarded")
                    review = self.operate(r, "review")
                    self.assertIn("+hidden", json.dumps(review))
                    self.assertEqual(self.git("-C", self.worker, "ls-files", "-v", "note.txt"), f"{tag} note.txt\n")
                    (self.worker / "note.txt").write_text("later edit\n")
                    result = self.operate(r, "apply", revisionId=review["details"]["revisionId"])
                    self.assertIn("workspace_worker_changed", json.dumps(result))
                    self.assertEqual(self.note.read_text(), "a note\n")
                    self.operate(r, "discard")

    def test_unchanged_automatic_cleanup_and_orphan_adoption(self):
        with self.rpc() as r:
            self.writer(r, None)
            self.assertFalse(self.worker.exists())
            self.writer(r, "recoverable\n")
            self.assertTrue(self.worker.exists())
            with self.rpc() as other:
                refused = self.operate(other, "discard")
                self.assertIn("workspace_owner_unavailable", json.dumps(refused))
        with self.rpc() as adopter:
            listing = self.operate(adopter, "list")["details"]
            self.assertEqual(listing["entries"][0]["orphan"], "adoptable")
            self.assertEqual(listing["adoptableCount"], 1)
            self.assertIn("recoverable", json.dumps(self.operate(adopter, "review")))
            self.operate(adopter, "discard")
            self.assertFalse(self.worker.exists())
            self.assertEqual(self.note.read_text(), "a note\n")

    def test_new_session_can_review_and_unsupported_records_are_opaque(self):
        with self.rpc() as r:
            self.writer(r)
            incomplete = self.worker.parent.parent / str(uuid.uuid4())
            incomplete.mkdir(mode=0o700)
            (incomplete / "record.json").write_text('{"sourceCwd":"secret file","status":"active"}')
            r.call("new_session")
            result = self.operate(r, "list", offset=0, rebase=False, message="", revisionId="")
            self.assertNotIn("secret file", json.dumps(result))
            listing = result["details"]
            self.assertEqual([listing[k] for k in ("workspaceCount", "listedCount", "unavailableCount", "adoptableCount")],
                             [2, 2, 1, 1])
            rows = {row["workspaceId"]: row for row in listing["entries"]}
            self.assertEqual(rows[incomplete.name], {"workspaceId": incomplete.name, "status": "unavailable"})
            self.assertEqual(rows[self.wid]["orphan"], "adoptable")
            result = self.operate(r, "review")
            self.assertIn("+worker text", json.dumps(result))
            self.assertNotIn("orphan", json.dumps(self.operate(r, "list")["details"]["entries"]))
            self.operate(r, "discard")
            self.assertEqual(self.operate(r, "list")["details"]["workspaceCount"], 1)
            self.assertTrue(incomplete.is_dir())

    def test_lease_ends_at_session_switch_while_original_process_is_running(self):
        with self.rpc() as owner:
            self.writer(owner)
            with self.rpc() as other:
                self.assertIn("workspace_owner_unavailable", json.dumps(self.operate(other, "review")))
                owner.call("new_session")
                self.assertEqual(self.operate(other, "list")["details"]["adoptableCount"], 1)
                fd = os.open(self.worker.parent, os.O_RDONLY)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self.assertIn("workspace_operation_in_progress", json.dumps(self.operate(other, "review")))
                finally:
                    os.close(fd)
                self.assertIn("worker text", json.dumps(self.operate(other, "review")))
                self.assertIn("workspace_owner_unavailable", json.dumps(self.operate(owner, "discard")))
                self.operate(other, "discard")
            self.assertFalse(list(self.worker.parent.parent.glob(".owner-*")))

    def test_old_orphan_sweep_is_checkout_scoped_and_preserves_the_latest_patch(self):
        with self.rpc() as original:
            self.writer(original)
            self.operate(original, "review")
            record = self.worker.parent / "record.json"
            aged = json.loads(record.read_text())
            aged["changedAt"] = int(time.time() * 1_000) - 31 * 86400000
            record.write_text(json.dumps(aged))
            self.git("-C", self.worker, "update-index", "--assume-unchanged", "note.txt")
            self.git("-C", self.worker, "update-index", "--skip-worktree", "note.txt")
            (self.worker / "note.txt").write_text("later revision\n")
            with self.rpc() as concurrent:
                self.assertNotIn("orphan", json.dumps(self.operate(concurrent, "list")["details"]))
                self.assertTrue(self.worker.is_dir())
        old = self.cwd
        self.cwd = self.dir / "neighbor"
        self.cwd.mkdir()
        self.git("init", "-q")
        self.git("commit", "-qm", "fixture", "--allow-empty")
        with self.rpc() as neighbor:
            self.assertEqual(self.operate(neighbor, "list")["details"]["workspaceCount"], 0)
            self.assertTrue(self.worker.is_dir())
        self.cwd = old
        with self.rpc() as reopened:
            limit = time.monotonic() + 5
            while self.worker.exists():
                self.assertLess(time.monotonic(), limit, "sweep did not complete")
                time.sleep(.01)
            self.assertEqual(self.operate(reopened, "list")["details"]["workspaceCount"], 0)
            self.assertEqual(json.loads(record.read_text())["disposition"], "orphan-swept")
            self.assertIn("+later revision", (self.worker.parent / "revision.diff").read_text())
            self.assertEqual(self.note.read_text(), "a note\n")
            self.assertNotIn("orphan-swept", json.dumps(self.roots[-1]))

    def test_replaced_source_identity_refuses_discard_and_publication(self):
        with self.rpc() as owner:
            self.writer(owner)
        before = self.dir / "previous"
        self.cwd.rename(before)
        shutil.copytree(before, self.cwd, symlinks=True)
        with self.rpc() as other:
            self.assertEqual(self.operate(other, "list")["details"]["unavailableCount"], 1)
            for operation in ("discard", "apply"):
                self.assertIn("workspace_source_changed", json.dumps(self.operate(other, operation)))
            self.assertTrue(self.worker.is_dir())
            self.assertEqual(self.note.read_text(), "a note\n")

    def test_review_is_paged_and_bound_to_stored_patch(self):
        with self.rpc() as r:
            self.writer(r, "📂" * 8100 + "\n")
            (self.worker / "credentials.json").write_text("private value")
            first = self.operate(r, "review")
            detail = first["details"]
            self.assertLessEqual(detail["nextOffset"], 16000)
            rev = detail["revisionId"]
            last = self.operate(r, "review", revisionId=rev, offset=detail["nextOffset"])
            pages = []
            for page in (first, last):
                span = page["details"]["displayContent"]
                data = page["content"][0]["text"].encode("utf-16-le")
                pos = 2 * span["offset"]
                pages.append(data[pos:pos+2*span["length"]].decode("utf-16-le"))
            self.assertEqual(len("".join(pages).encode("utf-16-le")), 2 * detail["totalChars"])
            self.assertIn("📂" * 8100, "".join(pages))
            self.assertIn("credentials.json", pages[0])
            self.assertNotIn("private value", "".join(pages))
            self.assertIn("SUMMARY: 1 file changed, +1 -1", pages[0])
            self.assertNotIn("nextOffset", last["details"])
            self.assertIn("credential-files-left-out", json.dumps(self.operate(r, "prepare", revisionId=rev)))
            (self.worker.parent / "revision.diff").write_text("a different patch")
            self.assertIn("workspace_revision_stale", json.dumps(self.operate(r, "review")))
            self.operate(r, "discard")

    def test_deletions_clean_empty_directories_and_preserve_neighbors(self):
        for path in ["empty/a", "other/b"]:
            p = self.cwd / path
            p.parent.mkdir()
            p.write_text("file")
        self.git("add", ".")
        self.git("commit", "-qm", "directories")
        with self.rpc() as r:
            self.writer(r)
            for path in ["empty/a", "other/b"]:
                (self.worker / path).unlink()
            (self.worker / ".gitattributes").write_text("*.txt text eol=crlf\n")
            (self.worker / "!first.txt").write_text("one\ntwo\n")
            (self.worker / "link").symlink_to("!first.txt")
            (self.worker / "program").write_text("#!/bin/sh\n")
            os.chmod(self.worker / "program", 0o755)
            self.operate(r, "review")
            (self.cwd / "other/kept").write_text("keep")
            index = self.git("write-tree")
            result = self.operate(r, "apply")
            self.assertIn("changedPathCount", result["details"], result)
            self.assertFalse((self.cwd / "empty").exists())
            self.assertEqual((self.cwd / "other/kept").read_text(), "keep")
            self.assertEqual((self.cwd / "!first.txt").read_bytes(), b"one\r\ntwo\r\n")
            self.assertEqual(os.readlink(self.cwd / "link"), "!first.txt")
            self.assertTrue(os.access(self.cwd / "program", os.X_OK))
            self.assertEqual(index, self.git("write-tree"))

    def test_staged_only_parent_change_refuses_publish(self):
        with self.rpc() as r:
            self.writer(r)
            rev = self.operate(r, "review")["details"]["revisionId"]
            self.operate(r, "prepare", revisionId=rev)
            self.note.write_text("staged content")
            self.git("add", "note.txt")
            self.note.write_text("a note\n")
            self.assertIn("workspace_parent_changed", json.dumps(self.operate(r, "apply", revisionId=rev)))
            self.assertEqual(self.note.read_text(), "a note\n")
            self.assertEqual(self.git("show", ":note.txt"), "staged content")
            self.operate(r, "discard")

    def blocking_hook(self, kind):
        self.launched = self.agent / "blocking-hook"
        block = 'cat >/dev/null; sleep 12 & echo "$$ $!" > "$1"; wait'
        hook = {"command": ["/bin/sh", "-c", block, "fixture", str(self.launched)], "timeout": 15}
        self.configure("subagents", {"version": 6, "hooks": {kind: [hook]}})

    def abort_hook(self, r, tool, args):
        self.scripts.append((tool, args))
        r.call("prompt", message="exercise cancellation")
        r.until(lambda e: e["type"] == "tool_execution_start" and e["toolName"] == tool)
        start = time.monotonic()
        while not (self.launched.exists() and self.launched.stat().st_size):
            self.assertLess(time.monotonic() - start, 5, "hook never ran")
            time.sleep(.01)
        pids = list(map(int, self.launched.read_text().split()))
        self.assertEqual(len(pids), 2)
        self.assertTrue(r.call("get_state")["isStreaming"])
        r.abort_turn()
        for pid in pids:
            while True:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
                self.assertLess(time.monotonic() - start, 5, f"hook process {pid} is still alive")
                time.sleep(.01)

    def test_abort_during_create_stops_hook_and_releases_the_checkout(self):
        self.blocking_hook("WorktreeCreate")
        with self.rpc() as r:
            self.abort_hook(r, "agent_start", {"agents": [launch("worker", context="fresh", isolation="worktree")]})
            self.assertFalse(self.children)
            self.assertEqual(self.git("for-each-ref", "refs/vampyre/workspaces/"), "")
            self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)
            self.assertEqual(self.git("status", "--porcelain"), "")

    def test_cancelled_removal_leaves_review_usable(self):
        self.blocking_hook("WorktreeRemove")
        with self.rpc() as r:
            self.writer(r)
            rev = self.operate(r, "review")["details"]["revisionId"]
            self.abort_hook(r, "agent_worktree", {"action": "discard", "workspaceId": self.wid})
            self.assertEqual(self.operate(r, "review")["details"]["revisionId"], rev)
            self.assertEqual(self.note.read_text(), "a note\n")
        self.configure("subagents", {"version": 6})
        with self.rpc() as other:
            self.assertIn("Discarded", json.dumps(self.operate(other, "discard")))
            self.assertFalse(self.worker.exists())

    def test_hook_failure_leaves_parent_and_refs_clean(self):
        self.configure("subagents", {"version": 6, "hooks": {"WorktreeCreate": [{"command": ["/usr/bin/false"]}]}})
        with self.rpc() as r:
            row, = self.call_start(r, launch("worker", context="fresh", isolation="worktree"))
            self.assertEqual(row["status"], "failed", row)
            self.assertIn("hook", json.dumps(row))
            self.assertFalse(self.children)
            self.assertEqual(self.git("status", "--porcelain"), "")
            self.assertEqual(self.git("for-each-ref", "refs/vampyre/workspaces/"), "")
            self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
