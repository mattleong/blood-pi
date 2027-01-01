"""Directory, trust and file arguments across session boundaries."""
import json
import os
import subprocess
import sys
import unittest

from cli import BIN, Harness
import terminal
from terminal import ATTACH_TTY, Driver


class Projects(Harness):
    def setUp(self):
        super().setUp()
        self.original = self.cwd
        (self.original / "AGENTS.md").write_text("Only in original project.")
        self.cli("--approve", "--session-id", "first-one", "first prompt")
        self.file = next(self.agent.rglob("*_first-one.jsonl"))
        self.cwd = self.dir / "second"
        self.cwd.mkdir()
        (self.cwd / "note.txt").write_text("other note")
        (self.cwd / "AGENTS.md").write_text("Only in second project.")

    def test_absolute_path_uses_session_directory(self):
        self.tool = ("read", {"path": "note.txt"})
        self.cli("--approve", "--session", str(self.file), "@note.txt", "read the note")
        messages = self.requests[-1][-1]["messages"]
        self.assertIn("Only in original", str(messages))
        self.assertNotIn("Only in second", str(messages))
        self.assertIn("other note", str(messages[-3]))
        self.assertIn("a note", str(messages[-1]))

    def confirm(self, answer):
        master, slave = os.openpty()
        try:
            cmd = [sys.executable, "-c", ATTACH_TTY, BIN, "--model", "lab/demo", "--approve",
                   "--session", "first-one", "-p", "again"]
            with subprocess.Popen(cmd, stdin=slave, stdout=slave, stderr=slave, env=self.env, cwd=self.cwd) as proc:
                try:
                    driver = Driver(proc, master)
                    driver.wait("Fork this session")
                    driver.send(answer + "\r")
                    driver.shutdown()
                    self.assertEqual(proc.returncode, 0, driver.log)
                    return driver.log
                finally:
                    if proc.poll() is None:
                        proc.kill()
        finally:
            os.close(master)
            os.close(slave)

    def test_cross_project_id_fork(self):
        before = self.file.read_bytes()
        self.assertIn(b"Aborted.", self.confirm("n"))
        self.assertEqual(len(self.requests), 1)
        self.assertIn(b"Done", self.confirm("yes"))
        self.assertIn("first prompt", str(self.requests[-1][-1]))
        self.assertEqual(self.file.read_bytes(), before)
        other, = (p for p in self.agent.rglob("*.jsonl") if p != self.file)
        header = json.loads(other.read_text().splitlines()[0])
        self.assertEqual(header["cwd"], str(self.cwd))
        self.assertEqual(header["parentSession"], str(self.file))

    def test_session_id_accepts_alias_for_launch_directory(self):
        alias = self.dir / "alias"
        alias.symlink_to(self.original)
        self.cwd = self.original
        header, entries = self.file.read_text().split("\n", 1)
        self.file.write_text(json.dumps({**json.loads(header), "cwd": str(alias)}) + "\n" + entries)
        self.cli("--session", "first-one", "-p", "second prompt")
        self.assertEqual(len(self.requests), 2)
        self.assertIn("first prompt", str(self.requests[-1][-1]["messages"]))

    def test_missing_directory(self):
        self.original.rename(self.dir / "moved")
        before = self.file.read_bytes()
        error = self.cli("--session", str(self.file), "moved?", ok=False)
        self.assertIn("Stored session working directory does not exist", error.stderr)
        self.assertEqual(self.file.read_bytes(), before)
        self.cli("--fork", str(self.file), "moved?")
        self.assertIn("first prompt", str(self.requests[-1][-1]))


class SharedSlug(Harness):
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        for folder, name in (("a-b", "Local"), ("a/b", "Remote")):
            self.cwd = self.dir / folder
            self.cwd.mkdir(parents=True)
            self.cli("--session-id", name.lower(), "--name", name, "-p", f"{name} history")
        self.cwd = self.dir / "a-b"
        os.utime(next(self.agent.rglob("*_local.jsonl")), (1, 1))

    def test_continue_and_id_stay_local_but_explicit_fork_can_search_globally(self):
        with self.rpc("-c") as rpc:
            self.assertEqual(rpc.call("get_state")["sessionId"], "local")
        with self.rpc("--session-id", "remote") as rpc:
            self.assertNotIn("Remote history", str(rpc.call("get_messages")))
        with self.rpc("--fork", "remote") as rpc:
            self.assertIn("Remote history", str(rpc.call("get_messages")))

    def test_resume_picker_reveals_other_workspace_only_in_all_sessions(self):
        with self.terminal("--resume") as tty:
            tty.wait_frame("Local")
            self.assertNotIn(b"Remote", tty.log)
            tty.send("\t")
            tty.wait("All sessions")
            tty.wait("Remote")
            tty.send("\x1b")
            tty.wait("No session selected")
            tty.shutdown()


class Naming(Harness):
    def test_empty_name_and_missing_option_values(self):
        for args, expected in [
            (("--name", " \t "), "--name requires a non-empty value"),
            (("-n", ""), "--name requires a non-empty value"),
            (("-n",), "--name requires a value"),
            (("--use-theme", "--help-needed"), "--use-theme requires a theme name"),
            (("--mode", "-p"), "--mode requires text, json, or rpc"),
            (("--tui-mode", "-p"), "--tui-mode requires regular or fullscreen"),
        ]:
            with self.subTest(args=args):
                self.assertIn(expected, self.cli("--no-session", "-p", "text", *args, ok=False).stderr)
        self.assertFalse(self.requests)

    def test_name_is_applied_to_selected_session_before_model_validation(self):
        first = self.cli("--session-id", "chosen", "--name", "First", "-p", "first")
        self.assertIn("No project session found with id 'chosen'", first.stderr)
        session = next(self.agent.rglob("*_chosen.jsonl"))
        second = self.cli("--session-id", "chosen", "-p", "second")
        self.assertNotIn("No project session", second.stderr)
        self.cli("--session", str(session), "--name", "  New name   ", "--model", "missing-model-zxy472",
                 "-p", "failed", ok=False)
        rows = list(map(json.loads, session.read_text().splitlines()))
        self.assertEqual([e["name"] for e in rows if e["type"] == "session_info"], ["First", "New name"])
        self.assertEqual(len(self.requests), 2)


if __name__ == "__main__":
    unittest.main()
