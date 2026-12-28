"""Process lifetime and terminal-independent signal handling."""

from contextlib import contextmanager
import json
import os
import signal
import subprocess
import time
import unittest

from cli import BIN, Harness, Rpc


class ProcessExit(Harness):
    @contextmanager
    def child(self, *args, rpc=False):
        cmd = [BIN, *self.base_args, "--no-session", *args]
        if rpc:
            cmd += ["--mode", "rpc"]
        with subprocess.Popen(cmd, cwd=self.cwd, env=self.env,
                              stdin=subprocess.PIPE if rpc else subprocess.DEVNULL,
                              # Large JSON declarations can fill an unread PTY-sized pipe.
                              stdout=subprocess.PIPE if rpc else subprocess.DEVNULL,
                              stderr=subprocess.PIPE, text=True) as proc:
            try:
                yield proc
            finally:
                self.release.set()
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()

    def stop(self, proc, sig):
        proc.send_signal(sig)
        result = proc.wait(timeout=3)
        self.assertEqual(result, 128 + sig, proc.stderr.read())

    def test_file_and_null_device_end_without_waiting_for_another_event(self):
        path = self.cwd / "commands.jsonl"
        path.write_text('{"type":"get_state"}\n{"type":"get_commands"}\n')
        for source, expected in ((os.devnull, []), (path, ["get_state", "get_commands"])):
            with self.subTest(source=source), open(source) as stream:
                result = subprocess.run([BIN, "--minimal", "--no-session", "--mode", "rpc"],
                                        cwd=self.cwd, env=self.env, text=True, stdin=stream,
                                        capture_output=True, timeout=3, check=True)
                self.assertEqual([json.loads(line)["command"] for line in result.stdout.splitlines()], expected)

    def test_idle_rpc_wait_wakes_on_hangup(self):
        with self.child(rpc=True) as proc:
            rpc = Rpc(proc)
            rpc.call("get_state")
            self.stop(proc, signal.SIGHUP)

    def test_minimal_rpc_can_run_and_reap_user_shell_on_term(self):
        with self.child("--minimal", rpc=True) as proc:
            rpc = Rpc(proc)
            self.assertEqual(rpc.call("bash", command="echo ok")["output"], "ok\n")
            rpc.send("bash", command="echo $$; exec sleep 15")
            pid = int(rpc.until(lambda e: e["type"] == "bash_execution_update")["delta"])
            self.stop(proc, signal.SIGTERM)
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)

    def test_rpc_host_signal_closes_background_process_group(self):
        self.tool = ("background_task", {"action": "start",
                      "command": "sleep 25 & echo $! > descendant; wait"})
        marker = self.cwd / "descendant"
        with self.child("--approve", rpc=True) as proc:
            rpc = Rpc(proc)
            rpc.call("prompt", message="start watcher")
            reply = rpc.until(lambda e: e["type"] == "tool_execution_end")
            self.assertFalse(reply["isError"], reply)
            leader = reply["result"]["details"]["snapshot"]["pid"]
            end = time.monotonic() + 2
            while not marker.exists() and time.monotonic() < end:
                time.sleep(.01)
            child = int(marker.read_text())
            self.stop(proc, signal.SIGTERM)
            for pid in (leader, child):
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)

    def test_shutdown_interrupts_a_stalled_print_provider(self):
        self.pause = True
        with self.child("-p", "start") as proc:
            self.assertTrue(self.request_started.wait(2))
            self.stop(proc, signal.SIGTERM)
            self.assertFalse(self.release.is_set())

    def test_json_shutdown_reaps_model_tool(self):
        pidfile = self.cwd / "owner"
        self.tool = ("bash", {"command": "echo $$ >owner; exec sleep 15"})
        with self.child("--mode", "json", "-p", "run a command") as proc:
            deadline = time.monotonic() + 3
            while not pidfile.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(pidfile.exists())
            pid = int(pidfile.read_text())
            self.stop(proc, signal.SIGINT)
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)


if __name__ == "__main__":
    unittest.main()
