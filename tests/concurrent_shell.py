"""Foreground commands and streamed model replies share one session owner."""

import json
import os
import unittest

from cli import Harness
import terminal


class ConcurrentShell(Harness):
    pi_compat = True

    terminal = terminal.TerminalTests.terminal

    def pause_turn(self, rpc):
        self.pause = True
        rpc.call("prompt", message="user prompt")
        self.assertTrue(self.request_started.wait(2))

    def finish_turn(self, rpc):
        self.release.set()
        settled = rpc.until(lambda e: e["type"] == "agent_settled")
        self.assertFalse(settled.get("aborted"))
        return rpc.call("get_messages")["messages"]

    def test_commit_user_shell_after_all_tool_results(self):
        self.tool = ("read", {"path": "fixture"})
        (self.cwd / "fixture").write_text("fixture content\n")
        with self.rpc("--no-session") as rpc:
            self.pause_turn(rpc)
            result = rpc.call("bash", command="printf parallel")
            self.assertEqual(result["output"], "parallel")
            self.assertTrue(rpc.call("get_state")["isStreaming"])
            self.assertNotIn("parallel", json.dumps(rpc.call("get_messages")))
            history = self.finish_turn(rpc)
        self.assertEqual([item["role"] for item in history[-5:]],
                         ["user", "assistant", "toolResult", "assistant", "bashExecution"])
        self.assertEqual(history[-1]["output"], "parallel")
        self.assertNotIn("parallel", json.dumps(self.requests[-1][2]["messages"]))

    def test_manual_compaction_commits_concurrent_shell_even_on_failure(self):
        self.settings({"compaction": {"keepRecentTokens": 1}})
        for finish in ("stop", "length"):
            with self.subTest(finish=finish), self.rpc() as rpc:
                self.pause = False
                self.finish = "stop"
                for message in ("first", "second"):
                    rpc.call("prompt", message=message)
                    rpc.until(lambda e: e["type"] == "agent_settled")
                self.pause = True
                self.finish = finish
                self.release.clear()
                self.request_started.clear()
                rpc.send("compact")
                try:
                    self.assertTrue(self.request_started.wait(5))
                    result = rpc.call("bash", command="printf shell-$((20+3))")
                    self.assertEqual(result["output"], "shell-23")
                    self.assertNotIn("shell-23", json.dumps(rpc.call("get_messages")))
                finally:
                    self.release.set()
                rpc.response("compact", ok=finish == "stop")
                history = rpc.call("get_messages")["messages"]
                self.assertEqual(history[-1]["role"], "bashExecution")
                self.assertEqual(history[-1]["output"], "shell-23")
                self.finish = "stop"
                rpc.call("prompt", message="what was printed?")
                rpc.until(lambda e: e["type"] == "agent_settled")
                self.assertEqual(json.dumps(self.requests[-1][2]["messages"]).count("shell-23"), 1)

    def test_parallel_shell_requests_preserve_ids_and_allow_independent_abort(self):
        with self.rpc("--no-session") as rpc:
            self.pause_turn(rpc)
            for name in ("a", "b"):
                rpc.send("bash", id=name, command="echo $$; exec sleep 30")
            shells = {}
            while len(shells) < 2:
                event = rpc.until(lambda e: e["type"] == "bash_execution_update")
                shells[event["id"]] = int(event["delta"])
            self.assertEqual(set(shells), {"a", "b"})
            self.assertEqual(len(set(shells.values())), 2)
            self.assertEqual(rpc.call("bash", command="printf ready")["output"], "ready")
            rpc.send("abort_bash")
            complete = {}
            while len(complete) < 3:
                reply = rpc.until(lambda e: e["type"] == "response")
                complete[reply["id"]] = reply
            for name in shells:
                self.assertTrue(complete[name]["data"]["cancelled"])
                with self.assertRaises(ProcessLookupError):
                    os.kill(shells[name], 0)
            self.assertTrue(complete["abort_bash"]["success"])
            self.assertTrue(rpc.call("get_state")["isStreaming"])
            history = self.finish_turn(rpc)
        self.assertEqual([m["role"] for m in history[-4:]], ["assistant"] + ["bashExecution"] * 3)

    def test_session_change_reaps_commands_and_keeps_their_output_in_the_old_session(self):
        with self.rpc() as rpc:
            rpc.send("bash", command="echo $$; exec sleep 30")
            event = rpc.until(lambda e: e["type"] == "bash_execution_update")
            first = int(event["delta"])
            rpc.send("new_session")
            self.assertTrue(rpc.response("bash")["cancelled"])
            rpc.response("new_session")
            with self.assertRaises(ProcessLookupError):
                os.kill(first, 0)
            self.assertNotIn("sleep 30", json.dumps(rpc.call("get_messages")))

    def test_disconnect_cancels_and_reaps_shell_without_waiting_for_the_deadline(self):
        with self.rpc("--no-session") as rpc:
            rpc.send("bash", command="echo $$; exec sleep 30")
            event = rpc.until(lambda e: e["type"] == "bash_execution_update")
            pid = int(event["delta"])
            rpc.proc.stdin.close()
            rpc.proc.wait(timeout=2)
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)

    def test_pending_shell_expansion_uses_remapped_shortcut_and_preserves_prior_output(self):
        self.pause = True
        (self.agent / "keybindings.json").write_text(json.dumps({"app.tools.expand": "ctrl+g"}))
        with self.terminal("--approve", rows=75) as tty:
            tty.send("running\r")
            self.assertTrue(self.request_started.wait(2))
            tty.send("!printf 'row-%02d\\n' {1..30}\r")
            tty.wait("Shell finished")
            tty.wait("10 earlier lines (ctrl+g to expand)")
            self.assertNotIn(b"row-01", tty.log[tty.start:])
            tty.send("\x07")
            tty.wait("row-01")
            tty.wait("ctrl+g to collapse")
            tty.send("!!printf 'private-%d' 42\r")
            tty.wait("private-42")
            tty.wait("Excluded from context")
            tty.send("\x07")
            tty.wait("ctrl+g to expand")
            self.release.set()
            tty.wait("Done ✓")
            tty.send("\x07")
            tty.wait("row-01")
        entries = [json.loads(line) for line in next((self.agent / "sessions").rglob("*.jsonl")).read_text().splitlines()]
        shells = [row["message"] for row in entries if row.get("message", {}).get("role") == "bashExecution"]
        self.assertEqual(len(shells), 2)
        self.assertTrue(shells[0]["output"].startswith("row-01\n"))
        self.assertTrue(shells[1]["excludeFromContext"])

    def test_interrupt_targets_model_then_shell_during_concurrent_execution(self):
        self.pause = True
        (self.agent / "keybindings.json").write_text(json.dumps({"app.interrupt": "ctrl+g"}))
        with self.terminal("--approve", rows=42) as tty:
            tty.send("running\r")
            self.assertTrue(self.request_started.wait(2))
            tty.send("!echo $$ > shellpid; echo pending-$((22+1)); exec sleep 30\r")
            tty.wait("pending-23")
            tty.wait("ctrl+g interrupts model first")
            tty.send("\x07")
            tty.wait("ctrl+g to cancel")
            pid = int((self.cwd / "shellpid").read_text())
            tty.send("\x07")
            tty.wait("Command cancelled")
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
            self.release.set()
        entries = [json.loads(line) for line in next((self.agent / "sessions").rglob("*.jsonl")).read_text().splitlines()]
        messages = [row["message"] for row in entries if row["type"] == "message"]
        self.assertEqual(messages[-2]["role"], "assistant")
        self.assertEqual(messages[-2]["stopReason"], "aborted")
        self.assertTrue(messages[-1]["cancelled"])

    def test_command_truncation_displays_the_saved_file(self):
        with self.terminal("--approve", rows=58, columns=205) as tty:
            tty.send("!printf 'line-%04d\\n' {1..2160}\r")
            tty.wait("Output truncated. Full output in")
            tty.wait("line-2160")
            tty.wait("blood-pi-bash-")
            tty.send("record the command\r")
            tty.wait("Done ✓")
        records = [json.loads(line) for line in next((self.agent / "sessions").rglob("*.jsonl")).read_text().splitlines()]
        saved = next(row["message"] for row in records if row.get("message", {}).get("role") == "bashExecution")
        self.assertTrue(saved["truncated"])
        with open(saved["fullOutputPath"]) as full:
            self.assertEqual(len(full.readlines()), 2160)

    def test_terminal_runs_shell_beside_response_and_keeps_double_bang_private(self):
        self.pause = True
        with self.terminal("--approve", rows=40) as tty:
            tty.send("running\r")
            self.assertTrue(self.request_started.wait(2))
            tty.send("!echo public-$((42+1))\r")
            tty.wait("public-43")
            tty.wait("Shell finished")
            tty.send("!!echo private-$((86+1))\r")
            tty.wait("private-87")
            self.assertEqual(len(self.requests), 1)
            self.release.set()
            tty.wait("Done ✓")
            def committed():
                session = next((self.agent / "sessions").rglob("*.jsonl"), None)
                return session and session.read_text().count('"role":"bashExecution"') == 2
            tty.until(committed, "both pending commands committed after the assistant")
            tty.wait("Excluded from context")
            tty.send("what was public?\r")
            self.assertTrue(self.release.is_set())
            tty.wait("Done ✓")
        self.assertEqual(len(self.requests), 2)
        prompt = json.dumps(self.requests[1][2]["messages"])
        self.assertIn("public-43", prompt)
        self.assertNotIn("private-87", prompt)
        self.assertNotIn("86+1", prompt)
        session = next((self.agent / "sessions").rglob("*.jsonl"))
        records = [json.loads(line) for line in session.read_text().splitlines()]
        messages = [entry["message"] for entry in records if entry["type"] == "message"]
        first = next(i for i, msg in enumerate(messages) if msg["role"] == "assistant")
        self.assertEqual([msg["role"] for msg in messages[first:first + 4]],
                         ["assistant", "bashExecution", "bashExecution", "user"])
        self.assertTrue(messages[first + 2]["excludeFromContext"])

    def test_shell_can_outlive_the_model_request(self):
        with self.rpc("--no-session") as rpc:
            self.pause_turn(rpc)
            rpc.send("bash", command="echo began; for _ in {1..160}; do [ -f ready ] && break; sleep 0.05; done; printf finish")
            rpc.until(lambda e: e["type"] == "bash_execution_update")
            history = self.finish_turn(rpc)
            self.assertEqual(history[-1]["role"], "assistant")
            (self.cwd / "ready").touch()
            self.assertEqual(rpc.response("bash")["output"], "began\nfinish")
            self.assertEqual(rpc.call("get_messages")["messages"][-1]["role"], "bashExecution")


if __name__ == "__main__":
    unittest.main()
