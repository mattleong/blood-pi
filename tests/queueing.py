"""User input entered before the active operation has settled."""

import json
import os
import select
import time
import unittest

from cli import Harness
from fixtures.viewer import transcript
import terminal


class QueuedInput(Harness):
    pi_compat = True

    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        path = self.agent / "prompts" / "recheck.md"
        path.parent.mkdir()
        path.write_text("Audit $1 and $2")
        self.template = path
        skill = self.agent / "skills" / "example" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("---\nname: example\ndescription: Test input\n---\nCheck the work.")
        (self.agent / "keybindings.json").write_text(json.dumps({
            "app.message.followUp": ["ctrl+f"], "app.message.dequeue": ["ctrl+y"],
        }))

    def wait_for_requests(self, tty, count):
        deadline = time.monotonic() + 3
        while len(self.requests) < count and time.monotonic() < deadline:
            if select.select([tty.fd], [], [], .02)[0]:
                tty.log += os.read(tty.fd, 65536)
        self.assertEqual(len(self.requests), count)

    def last_text(self, index):
        return self.requests[index][2]["messages"][-1]["content"][0]["text"]

    def test_rpc_queue_expands_templates_and_skills_once(self):
        self.pause = True
        with self.rpc("--no-session") as rpc:
            rpc.call("prompt", message="first")
            self.assertTrue(self.request_started.wait(2))
            rpc.call("follow_up", message="/skill:example details")
            rpc.call("steer", message='/recheck "this file" docs')
            rpc.call("prompt", message="/recheck tests fixtures", streamingBehavior="followUp")
            self.template.write_text("Replacement")
            self.release.set()
            rpc.until(lambda e: e["type"] == "agent_settled")
        self.assertEqual(len(self.requests), 4)
        self.assertEqual(self.last_text(1), "Audit this file and docs")
        self.assertIn("Check the work.\n</skill>\n\ndetails", self.last_text(2))
        self.assertEqual(self.last_text(3), "Audit tests and fixtures")

    def test_native_commands_run_even_during_streaming_but_do_not_enter_the_queue(self):
        self.pause = True
        with self.rpc("--no-session", "--plugin", "background-task") as rpc:
            rpc.call("prompt", message="first")
            self.assertTrue(self.request_started.wait(2))
            for kind in ("steer", "follow_up"):
                error = rpc.call(kind, ok=False, message="/tasks")
                self.assertIn("cannot be queued", error)
            for args in ({}, {"streamingBehavior": "steer"}):
                result = rpc.call("prompt", message="/tasks", **args)
                self.assertEqual(result, {"disposition": "handled"})
            self.assertTrue(any(e.get("method") == "notify" for e in rpc.events))
            self.assertFalse(any(e["type"] == "queue_update" for e in rpc.events))
            self.release.set()
            rpc.until(lambda e: e["type"] == "agent_settled")
        self.assertEqual(len(self.requests), 1)

    def test_terminal_expansion_and_dequeue_do_not_interrupt_response(self):
        self.pause = True
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("original\r")
            self.assertTrue(self.request_started.wait(2))
            tty.send("/recheck api docs\r")
            tty.wait("Steering: Audit api and docs")
            tty.send("later\x06")
            tty.wait("Follow-up: later")
            tty.send("\x19")
            tty.wait("Restored 2 queued messages")
            tty.send("\x03")
            tty.send("/recheck api src\r")
            tty.wait("Steering: Audit api and src")
            self.template.write_text("Replacement")
            self.release.set()
            self.wait_for_requests(tty, 2)
            tty.wait("Done ✓")
        self.assertEqual(self.last_text(1), "Audit api and src")
        self.assertNotIn("later", json.dumps(self.requests[1][2]["messages"]))

    def test_input_during_manual_compaction_starts_in_entry_order(self):
        self.pause = True
        source = self.cwd / "original.jsonl"
        source.write_text("".join(json.dumps(row) + "\n" for row in transcript(source, self.cwd)))
        self.settings({"compaction": {"keepRecentTokens": 1}})
        with self.terminal("--approve", "--session", str(source), ready="Reference image", rows=42) as tty:
            tty.send("/compact\r")
            self.assertTrue(self.request_started.wait(2))
            tty.send("first follow-up\x06")
            tty.wait("Follow-up: first follow-up")
            tty.send("/recheck two files\r")
            tty.wait("Steering: Audit two and files")
            self.release.set()
            self.wait_for_requests(tty, 3)
            tty.wait("Done ✓")
        self.assertEqual(self.last_text(1), "first follow-up")
        self.assertEqual(self.last_text(2), "Audit two and files")

    def test_input_during_foreground_shell_sends_without_an_extra_enter(self):
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("!while [ ! -f go ]; do sleep 0.05; done; echo available\r")
            tty.wait("while [ ! -f go ]")
            tty.send("describe that\r")
            tty.wait("Steering: describe that")
            (self.cwd / "go").touch()
            tty.wait("Done ✓")
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.last_text(0), "describe that")
        self.assertIn("available", json.dumps(self.requests[0][2]["messages"]))

    def test_foreground_shell_queue_drains_before_deferred_new_session(self):
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("!while [ ! -f go ]; do sleep 0.05; done; echo available\r")
            tty.wait("while [ ! -f go ]")
            try:
                tty.send("describe that\r")
                tty.wait("Steering: describe that")
                # /session runs immediately, after /new and /name are deferred.
                tty.send("/new\r/name Fresh\r/session\r")
                tty.wait("Cache Warming")
            finally:
                (self.cwd / "go").touch()
            tty.wait("Session name: Fresh")
            tty.send("second prompt\r")
            tty.wait("Done ✓")
        self.assertEqual([self.last_text(i) for i in range(len(self.requests))],
                         ["describe that", "second prompt"])
        self.assertIn("available", json.dumps(self.requests[0][2]["messages"]))
        self.assertNotIn("describe that", json.dumps(self.requests[1][2]["messages"]))

    def test_quit_during_active_request_does_not_wait_for_provider(self):
        self.pause = True
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("waiting\r")
            self.assertTrue(self.request_started.wait(2))
            tty.send("/quit\r")
            tty.shutdown()
            self.assertEqual(tty.proc.returncode, 0)
            self.assertFalse(self.release.is_set())


if __name__ == "__main__":
    unittest.main()
