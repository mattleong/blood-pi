"""Exercise the native Rex host without touching a user's terminal sessions."""
import base64
import contextlib
import fcntl
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import termios
import time
import unittest

import terminal
from cli import BIN, ROOT
from questionnaires import asynchronous, question, request
from subagents import Tree, content, launch, start


class Split(Tree):
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        self.configure("subagents", {"version": 6, "sessionHost": "rex"})
        self.env.update(REX_BIN_DIR=str(self.dir), REX_BLOCK="root")
        fake = self.dir / "rex"
        fake.write_bytes((ROOT / "tests/fixtures/rex.py").read_bytes())
        fake.chmod(0o700)
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which branch?"}), None]
        self.name = "Review $(false) / Ⅲ"

    def until(self, predicate, tty=None):
        until = time.monotonic() + 5
        while not predicate():
            self.assertLess(time.monotonic(), until, terminal.CONTROL.sub(b"", tty.log)[-600:] if tty else "")
            if tty is None:
                time.sleep(0.01)
            elif tty.ready(.02)[0]:
                tty.log += os.read(tty.fd, 65536)

    def request(self, tty, profile="explorer"):
        self.scripts = [start(launch(profile, name=self.name))]
        tty.send("inspect\r")
        tty.wait("Which branch?")
        tty.send("/subagents\r")
        tty.wait("open pane")
        tty.send("p")
        split = self.dir / "split"
        self.until(split.exists, tty)
        args = json.loads(split.read_text())
        self.assertEqual(args[args.index("--label") + 1], "subagent: " + self.name)
        binary, flag, path, parent = args[args.index("--") + 1:]
        self.assertEqual(Path(binary).resolve(), Path(BIN).resolve())
        self.assertEqual(flag, "--rex-view")
        self.assertEqual(int(parent), tty.proc.pid)
        self.socket_dir = Path(path)
        self.assertEqual(self.socket_dir.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.socket_dir / "pane.sock").stat().st_mode & 0o777, 0o600)
        return tty, [binary, flag, path, parent]

    @contextlib.contextmanager
    def pane(self, request, expected=True):
        parent, args = request
        master, slave = os.openpty()
        fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", 32, 108, 0, 0))
        cmd = [sys.executable, "-c", terminal.ATTACH_TTY, *args]
        env = dict(REX_BLOCK="view", HOME=str(self.home), PATH=self.env["PATH"], TERM="xterm-256color")
        proc = subprocess.Popen(cmd, cwd=self.cwd, env=env, stdin=slave, stdout=slave, stderr=slave)
        try:
            (self.dir / "pid").write_text(str(proc.pid if expected else os.getpid()))
            screen = terminal.Driver(proc, master)
            screen.peer, parent.peer = parent, screen
            if expected:
                screen.wait("Which branch?")
                screen.wait("Enter reply")
                self.assertFalse(self.socket_dir.exists())
                self.assertNotIn(b"test-fixture", screen.log)
            yield screen
        finally:
            parent.peer = None
            if proc.poll() is None:
                proc.kill()
            # macOS can wait for an unread terminal's output queue on exit.
            # Release both ends even when an assertion interrupted the test.
            os.close(master)
            os.close(slave)
            proc.wait(timeout=3)

    def test_hide_reply_resume_and_parent_exit(self):
        with self.terminal("--no-session", "--approve", columns=142) as tty:
            with self.pane(self.request(tty)) as pane:
                tty.wait("hide pane")
                tty.start = len(tty.log)
                pane.send("trunk")
                pane.wait("trunk")
                pane.send("\x1b")
                self.until((self.dir / "detached").exists, tty)
                tty.wait("open pane")
                tty.send("p")
                self.until(lambda: not (self.dir / "detached").exists(), tty)
                tty.wait("hide pane")
                pane.send("\r")
                pane.wait("answered")
                pane.wait("Enter resume")
                pane.wait("Done ✓")
                self.assertIn("trunk", content(self.children[-1]))
                pane.send("explain more\r")
                pane.wait("resumed")
                pane.wait("Done ✓")
                pane.wait("Enter resume")
                self.assertIn("explain more", content(self.children[-1]))
                tty.send("p")
                self.until((self.dir / "detached").exists, tty)
                tty.send("q")
                tty.send("\x04")
                tty.shutdown()
                pane.shutdown()
                self.assertFalse(self.socket_dir.exists())

    def ask_in_pane(self, tty, pane, asynchronous_form=False, text=False):
        tty.wait("hide pane")
        tty.send("q")
        tty.wait("Done ✓")
        q = question("text" if text else "single", title="Deploy", prompt="Where should we deploy?")
        self.scripts = [("ask_user_async", asynchronous(q, askedBy=self.name))] if asynchronous_form else [
            ("ask_user", request(q, askedBy=self.name))]
        pane.send("\x1b]7501;?\x1b\\")
        pane.wait("7501;state=blocked")
        pane.start = len(pane.log)
        tty.send("request a decision\r")
        tty.wait("Deploy · needs your input")
        tty.wait("0/1 answered · in pane")
        pane.wait("Where should we deploy?")
        pane.wait("asks")
        pane.wait("msg=" + base64.b64encode(b"Deploy").decode())
        self.assertFalse(self.socket_dir.exists())

    def test_routed_answer_only_returns_to_asking_session(self):
        with self.terminal("--no-session", "--approve", columns=142) as tty:
            with self.pane(self.request(tty)) as pane:
                self.ask_in_pane(tty, pane)
                pane.send("n")
                pane.wait("Note for ")
                pane.send("avoid Fridays\r")
                pane.wait("Edit note — avoid Fridays")
                pane.send("2\r")
                pane.wait("Enter reply")
                tty.wait("Done ✓")
                self.until(lambda: "dev (Dev)" in content(self.roots[-1]), tty)
                self.assertIn("Note: avoid Fridays", content(self.roots[-1]))
                self.assertFalse(any("avoid Fridays" in content(c) for c in self.children))

    def test_routed_hidden_async_form_resumes_with_draft(self):
        with self.terminal("--no-session", "--approve", columns=142) as tty:
            with self.pane(self.request(tty)) as pane:
                self.ask_in_pane(tty, pane, asynchronous_form=True)
                tty.wait("Done ✓")
                pane.send("nkeep dry runs\r")
                pane.wait("Edit note — keep dry runs")
                # Let the parent produce a status update while the split is focused.
                time.sleep(.2)
                pane.send("b")
                pane.wait("Enter reply")
                tty.send("/ask-user\r")
                tty.wait("Edit note — keep dry runs")
                tty.send("1\r")
                tty.wait("Done ✓")
                self.until(lambda: "Note: keep dry runs" in content(self.roots[-1]), tty)
                self.assertIn("main (Main)", content(self.roots[-1]))

    def test_pane_loss_restores_active_text_draft_in_caller(self):
        with self.terminal("--no-session", "--approve", columns=142) as tty:
            with self.pane(self.request(tty)) as pane:
                self.ask_in_pane(tty, pane, text=True)
                pane.send("staging")
                pane.wait("staging")
                pane.proc.kill()
                tty.wait("staging")
                tty.send(" only\r")
                tty.wait("Done ✓")
                self.until(lambda: any("staging only" in content(r) for r in self.roots), tty)

    def queue_questions(self, tty, pane):
        tty.wait("hide pane")
        tty.send("q")
        tty.wait("Done ✓")
        args = [asynchronous(question("text", key, title=key, prompt=prompt), askedBy=owner)
                for key, prompt, owner in [("service", "Which service?", self.name),
                                           ("region", "Which region?", self.name),
                                           ("schedule", "When to deploy?", "")]]
        script = """const states=[]
            for (const q of %s) {
                const {request} = await tools.ask_user_async(q)
                states.push(request.presentation)
            }
            return states""" % json.dumps(args)
        self.scripts = [("codemode", {"code": script})]
        before = len(self.roots)
        tty.send("choose targets\r")
        self.until(lambda: len(self.roots) >= before + 2, tty)
        tty.wait("Done ✓")
        result = self.roots[-1]["messages"][-1]["content"]
        self.assertIn('["open","queued","queued"]', result)
        pane.wait("Which service?")
        self.assertNotIn(b"Which region?", pane.log)

    def test_pane_loss_returns_queued_questions_before_local_requests(self):
        with self.terminal("--no-session", "--approve", "--tools", "+codemode", columns=142) as tty:
            with self.pane(self.request(tty)) as pane:
                self.queue_questions(tty, pane)
                pane.send("payments")
                pane.wait("payments")
                tty.start = len(tty.log)
                pane.proc.kill()
                tty.wait("payments")
                tty.send(" service\r")
                tty.wait(" region")
                tty.wait("Which region?")
                tty.send("west\r")
                tty.wait(" schedule")
                tty.wait("When to deploy?")
                tty.send("Monday\r")
                self.until(lambda: "- schedule: Monday" in content(self.roots[-1]), tty)
                text = content(self.roots[-1])
                answers = ["- service: payments service", "- region: west", "- schedule: Monday"]
                self.assertEqual([text.count(s) for s in answers], [1, 1, 1])
                self.assertLess(text.index(answers[0]), text.index(answers[1]))
                self.assertLess(text.index(answers[1]), text.index(answers[2]))

    def test_withdrawing_queued_and_open_pane_questions_never_reopens_a_cancelled_form(self):
        with self.terminal("--no-session", "--approve", "--tools", "+codemode", columns=142) as tty:
            with self.pane(self.request(tty)) as pane:
                self.queue_questions(tty, pane)
                pane.send("unfinished")
                pane.wait("unfinished")
                pane.start = len(pane.log)
                code = """const control=tools.ask_user_async_control
                    const {requests}=await control({action:'status'})
                    const results=[]
                    for (const {requestId} of [requests[1],requests[0]]) {
                        const stopped=await control({action:'cancel', requestId})
                        results.push(stopped.requests[0].status)
                    }
                    return results"""
                self.scripts = [("codemode", {"code": code})]
                tty.send("cancel the first two\r")
                tty.wait(" schedule")
                # Both strings also appear in the replayed CodeMode source.
                # Drain the parent PTY until the new input dock is mounted.
                tty.wait("When to deploy?")
                tty.wait("0 / 4,000 characters")
                pane.wait("Enter reply")
                self.assertNotIn(b"Which region?", pane.log)
                tty.send("Thursday\r")
                self.until(lambda: "- schedule: Thursday" in content(self.roots[-1]), tty)
                text = content(self.roots[-1])
                self.assertIn(r'[\"cancelled\",\"cancelled\"]', text)
                self.assertNotIn("unfinished", text)

    def test_closing_reader_stops_it(self):
        with self.terminal("--no-session", "--approve", columns=142) as tty:
            with self.pane(self.request(tty)) as pane:
                pane.send("\x04")
                pane.shutdown()
                tty.wait("cancelled")
                self.until(lambda: not self.socket_dir.exists())
                tty.send("q")

    def test_closing_writer_keeps_assignment(self):
        with self.terminal("--no-session", "--approve", columns=142) as tty:
            with self.pane(self.request(tty, "worker")) as pane:
                tty.wait("close pane")
                tty.send("p")
                pane.shutdown()
                tty.wait("open pane")
                self.until(lambda: not self.socket_dir.exists())
                tty.send("m")
                tty.wait("Reply to")
                tty.send("still here\r")
                tty.wait("completed")
                self.assertIn("still here", content(self.children[-1]))
                tty.send("q")

    def test_reject_another_pid_before_sending_conversation(self):
        with self.terminal("--no-session", "--approve", columns=142) as tty:
            with self.pane(self.request(tty), expected=False) as pane:
                pane.shutdown()
                self.assertNotIn(b"Which branch?", pane.log)
                tty.wait("connection did not come")
                self.until(lambda: not self.socket_dir.exists())
                tty.send("m")
                tty.wait("Reply to")
                tty.send("fallback\r")
                tty.wait("completed")
                tty.send("q")

    def test_outside_rex_no_pane(self):
        self.env.pop("REX_BLOCK")
        self.scripts = [start(launch())]
        with self.terminal("--no-session", "--approve", columns=142) as tty:
            tty.send("inspect\r")
            tty.wait("Which branch?")
            tty.send("/subagents\r")
            tty.wait("i interrupt")
            tty.send("p")
            tty.send("o")
            tty.wait("Enter reply")
            self.assertNotIn(b"open pane", tty.log)
            self.assertFalse((self.dir / "split").exists())
            tty.send("\x1b")
            tty.wait_frame("Esc Agents")
            tty.send("\x1b")
            tty.wait_frame("Enter open")
            tty.send("q")


if __name__ == "__main__":
    unittest.main()
