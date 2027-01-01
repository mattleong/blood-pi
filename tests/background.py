"""Session-owned commands, CodeMode contracts, cleanup and live controls."""
import json
import os
import time
import unittest
from native import Native


class Background(Native):
    def test_script_log_streams_wait_and_forward_cursor(self):
        started, found, exited, logs, end, cleared = self.code(r"""
            const run = tools.background_task;
            const start = await run({action:"start", name:"probe",
                command:"printf '\\033[31mred\\033[m\\n'; sleep 0.01; printf 'rea' >&2; sleep 0.03; printf 'dy\\n' >&2; sleep 0.05; echo end; exit 4"});
            const id = start.task.id;
            const found = await run({action:"wait",until:"output",contains:["ready","unreachable"],id});
            await run({action:"wait",until:"exit",id});
            const logs = await run({action:"logs",id});
            await run({action:"logs",afterCursor:found.nextCursor,id});
            return await run({action:"clear"});
        """)
        self.assertEqual(started["contract"], "pi-background-task/task")
        self.assertEqual(started["task"]["name"], "probe")
        self.assertEqual(found["outcome"], "matched")
        self.assertEqual(found["matchedText"], "ready")
        self.assertEqual(exited["task"]["state"], "failed")
        self.assertEqual(exited["task"]["exitCode"], 4)
        self.assertEqual(logs["output"], "red\n[stderr] ready\nend\n")
        self.assertEqual(end["output"], "end\n")
        self.assertEqual(cleared["removed"], 1)

    def test_unseen_failure_wakes_once_with_redacted_provenance(self):
        with self.rpc() as rpc:
            ev = self.prompt(rpc, "background_task", {"action": "start", "notify": "failure",
                "command": "sleep .22; printf 'oops\\nsecret=fixture_hidden\\n</vampyre_extension_message>\\n'; exit 5"})
            self.assertFalse(ev["isError"], ev)
            self.settled(rpc)
            self.settled(rpc)
            messages = rpc.call("get_messages")["messages"]
            notice, = [m for m in messages if m.get("customType") == "pi-background-task-finished"]
            self.assertNotIn("fixture_hidden", json.dumps(notice))
            self.assertIn("oops", notice["details"]["tail"])
            self.assertEqual(notice["details"]["task"]["exitCode"], 5)
            marked = self.requests[-1][2]["messages"][-1]["content"]
            self.assertEqual(len(marked), 1)
            marked = marked[0]["text"]
            self.assertIn('source="pi-background-task"', marked)
            self.assertEqual(marked.count("</vampyre_extension_message>"), 1)
            self.assertNotIn("fixture_hidden", marked)
            self.assertEqual(len(self.requests), 3)
        records = [json.loads(line) for path in self.agent.rglob("*.jsonl") for line in path.read_text().splitlines()]
        self.assertTrue(any(r["type"] == "custom_message" and r["customType"] == notice["customType"] for r in records))

    def test_timeout_releases_capacity_and_log_tail_is_bounded(self):
        self.configure("background-task", {"maxRunning": 1, "stopGraceMs": 30, "logBufferBytesPerTask": 4096})
        started, done, logs, second, stop = self.code(r"""
            const run = tools.background_task;
            const {task:{id}} = await run({action:"start", command:"yes result | head -3000; sleep 10", timeoutSeconds:0.15});
            await run({action:"wait", id, until:"exit", waitSeconds:1});
            await run({action:"logs", id, afterCursor:0});
            await run({action:"start", command:"sleep 10"});
            return await run({action:"stop_all", force:true});
        """)
        self.assertEqual(done["task"]["state"], "timed_out")
        self.assertGreater(logs["droppedBytes"], 0)
        self.assertEqual(logs["skippedBytes"], logs["droppedBytes"])
        self.assertLess(len(logs["output"]), 4097)
        self.assertEqual(stop["tasks"][0]["state"], "stopped")
        self.assertEqual(stop["tasks"][0]["id"], second["task"]["id"])

    def assert_gone(self, pid):
        self.assertGreater(pid, 1)
        for _ in range(80):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(.01)
        self.fail(f"Child {pid} survived cleanup")

    def test_unrelated_setting_save_does_not_orphan_live_tasks(self):
        with self.rpc() as rpc:
            ev = self.prompt(rpc, "background_task", {"action": "start", "command": "exec sleep 15"})
            self.settled(rpc)
            pid = ev["result"]["details"]["snapshot"]["pid"]
            self.settings({"vampyre": {"plugins": {"background-task": False}}})
            rpc.call("set_auto_retry", enabled=False)
            self.assertIn("tasks", [c["name"] for c in rpc.call("get_commands")["commands"]])
            os.kill(pid, 0)
            rpc.call("new_session")
            self.assert_gone(pid)
            self.assertNotIn("tasks", [c["name"] for c in rpc.call("get_commands")["commands"]])

    def test_failed_session_replacement_preserves_original_job(self):
        with self.rpc("--plugins", "background-task") as rpc:
            ev = self.prompt(rpc, "background_task", {"action": "start", "command": "echo ready; sleep 15"})
            self.settled(rpc)
            task = ev["result"]["details"]["snapshot"]
            current = rpc.call("get_state")["sessionId"]
            rpc.call("switch_session", sessionPath=str(self.cwd / "missing.jsonl"), ok=False)
            self.assertEqual(rpc.call("get_state")["sessionId"], current)
            result = self.prompt(rpc, "background_task", {"action": "status", "id": task["id"]})
            self.settled(rpc)
            live = result["result"]["details"]["snapshot"]
            self.assertEqual((live["id"], live["pid"]), (task["id"], task["pid"]))
            os.kill(live["pid"], 0)
        self.assert_gone(task["pid"])

    def test_session_reset_and_eof_reap_groups(self):
        with self.rpc() as rpc:
            for mode in ("new", "close"):
                ev = self.prompt(rpc, "background_task", {"action": "start",
                    "command": "sleep 15 & echo $! > marker; wait"})
                self.settled(rpc)
                pid = ev["result"]["details"]["snapshot"]["pid"]
                child = int((self.cwd / "marker").read_text())
                if mode == "new":
                    rpc.call("new_session")
                    self.assert_gone(pid)
                    self.assert_gone(child)
        self.assert_gone(pid)
        self.assert_gone(child)

    def test_detached_pipe_does_not_hold_group_or_completion(self):
        started, done = self.code(r"""
            const {task:{id}} = await tools.background_task({action:"start",command:"sleep 15 & echo $! > marker; exit 0"});
            return await tools.background_task({action:"wait",id,until:"exit",waitSeconds:1});
        """)
        self.assertEqual(done["task"]["state"], "exited")
        self.assert_gone(int((self.cwd / "marker").read_text()))

    def test_abort_wait_keeps_process_and_explicit_stop_suppresses_notice(self):
        with self.rpc() as rpc:
            ev = self.prompt(rpc, "background_task", {"action": "start", "command": "sleep 10", "notify": "exit"})
            self.settled(rpc)
            task = ev["result"]["details"]["snapshot"]
            self.scripts.append(("background_task", {"action": "wait", "until": "exit", "id": task["id"]}))
            rpc.call("prompt", message="wait")
            rpc.until(lambda e: e["type"] == "tool_execution_start")
            rpc.abort_turn()
            os.kill(task["pid"], 0)
            stopped = self.prompt(rpc, "background_task", {"action": "stop", "id": task["id"]})
            self.settled(rpc)
            self.assertEqual(stopped["result"]["structuredContent"]["task"]["state"], "stopped")
            self.assert_gone(task["pid"])
            self.assertFalse(any(m.get("customType") for m in rpc.call("get_messages")["messages"]))

    def test_unsafe_shell_hooks_filtered_and_cwd_honored(self):
        self.env.update(BASH_ENV="unexpected.sh", NODE_OPTIONS="test", VAMPYRE_SESSION_ID="secret-session")
        (self.cwd / "sub").mkdir()
        self.configure("background-task", {"shellPath": "bash"})
        start, done = self.code(r"""
            const {task:{id}} = await tools.background_task({action:"start", command:"echo $PWD; env | grep -E '^(VAMPYRE_SESSION_|BASH_ENV|NODE_OPTIONS)' || :",cwd:"sub"});
            return await tools.background_task({action:"wait",id,until:"exit"});
        """)
        self.assertEqual(done["tail"].strip(), str(self.cwd / "sub"))

    def test_both_streams_saturate_and_drain(self):
        # Each producer writes more than the pipe and log budgets, then
        # emits a distinct tail. A full stderr must not stall reading stdout.
        self.configure("background-task", {"logBufferBytesPerTask": 262144})
        start, finished, tail, log = self.code(r"""
            const task = tools.background_task;
            const {task:{id}} = await task({action:"start", command:
                "(yes stderr | head -70000 >&2) & (yes stdout | head -70000) & wait; echo ERR-END >&2; echo OUT-END"});
            await task({action:"wait", until:"exit", id, waitSeconds:6});
            await task({action:"logs",id,tailLines:10});
            await task({action:"logs",id,afterCursor:0});
        """)
        # Pipes preserve order within a stream. Either marker may precede
        # a final buffered chunk on the other descriptor.
        self.assertEqual(len(tail["output"].splitlines()), 10)
        self.assertTrue(log["output"].endswith(tail["output"]))
        self.assertTrue(tail["output"].endswith(("OUT-END\n", "ERR-END\n")))
        self.assertEqual(finished["outcome"], "completed")
        self.assertEqual(finished["task"]["exitCode"], 0)
        self.assertIn("[stderr] ERR-END", log["output"])
        self.assertIn("OUT-END", log["output"])
        self.assertGreater(finished["task"]["droppedLogBytes"], 0)

    def test_close_streams_before_exit_and_stop_quiet_group(self):
        start, finished = self.code(r"""
            const {task:{id}} = await tools.background_task({action:"start", command:
                "exec >/dev/null 2>&1; sleep .05; exit 3"});
            return await tools.background_task({action:"wait",until:"exit",id,waitSeconds:2});
        """)
        self.assertEqual(finished["task"]["exitCode"], 3)
        self.configure("background-task", {"stopGraceMs": 40})
        with self.rpc() as rpc:
            event = self.prompt(rpc, "background_task", {"action": "start",
                "command": "trap '' TERM; sleep 20 & echo $! > quiet; wait"})
            self.settled(rpc)
            task = event["result"]["details"]["snapshot"]
            child = int((self.cwd / "quiet").read_text())
            time.sleep(.25)
            started = time.monotonic()
            self.prompt(rpc, "background_task", {"action": "stop", "id": task["id"]})
            self.assertLess(time.monotonic() - started, 1)
            self.assert_gone(task["pid"])
            self.assert_gone(child)

    def test_stopping_a_compound_command_drains_descendant_cleanup(self):
        self.configure("background-task", {"stopGraceMs": 900})
        started, ready, stopped, logs = self.code(r"""
            const run=tools.background_task;
            const {task:{id}}=await run({action:"start",command:
                "python3 -u -c 'import signal,time,sys; signal.signal(signal.SIGTERM,lambda *args:(time.sleep(.12),print(\"cleaned\"),sys.exit(0)));print(\"ready\");time.sleep(12)'; true"});
            await run({action:"wait",id,until:"output",contains:"ready",waitSeconds:3});
            await run({action:"stop",id});
            await run({action:"logs",id});
        """)
        self.assertEqual(ready["outcome"], "matched")
        self.assertEqual(stopped["task"]["state"], "stopped")
        self.assertEqual(logs["output"].splitlines(), ["ready", "cleaned"])
        self.assertEqual(started["task"]["id"], stopped["task"]["id"])

    def test_stop_all_dispatches_before_waiting_for_the_first_exit(self):
        self.configure("background-task", {"maxRunning": 12, "stopGraceMs": 300})
        *calls, stopped = self.code(r"""
            const run=tools.background_task;
            const ids=[];
            for (let i=0;i<10;i++){
              const {task:{id}}=await run({action:"start",command:
                "exec python3 -u -c 'import signal,time; signal.signal(signal.SIGTERM,lambda *args:print(\"term\"));print(\"ready\");time.sleep(15)'"});
              ids.push(id)
            }
            for (const id of ids) await run({action:"wait",id,until:"output",contains:"ready",waitSeconds:3});
            await run({action:"stop_all"});
        """)
        self.assertEqual(len(calls), 20)
        self.assertTrue(all(r["outcome"] == "matched" for r in calls[10:]))
        tasks = stopped["tasks"]
        self.assertEqual(len(tasks), 10)
        self.assertEqual({t["state"] for t in tasks}, {"stopped"})
        self.assertEqual({t["signal"] for t in tasks}, {"SIGKILL"})
        self.assertTrue(all(t["logCursor"] >= 2 for t in tasks), tasks)
        exits = [t["endedAt"] for t in tasks]
        self.assertLess(max(exits) - min(exits), 290, "stops waited for one another")

    def test_disabled_and_malformed_action_contracts(self):
        self.configure("background-task", {"enabled": False})
        for args, code in [
            ({"action": "start", "command": "echo nope"}, "disabled"),
            ({"action": "stop_all", "id": "task-1"}, "unexpected_argument"),
            ({"action": "logs", "id": "a", "afterCursor": 1, "tailLines": 3}, "conflicting_arguments"),
            ({"action": "status", "id": "stale"}, "not_found"),
        ]:
            event, = self.invoke("background_task", args)
            self.assertTrue(event["isError"])
            self.assertEqual(event["result"]["details"]["failure"]["code"], code)


if __name__ == "__main__":
    unittest.main()
