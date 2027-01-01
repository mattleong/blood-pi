"""Build the public embedding examples with make examples before running."""
import fcntl
import os
import struct
import subprocess
import sys
import termios
import unittest

from cli import BIN, Harness, ROOT
import terminal


@unittest.skipUnless((ROOT / "build/session").is_file(), "run make examples to exercise the Blood SDK")
class Embedding(Harness):
    def invoke(self, entry, *args):
        return subprocess.run([ROOT / "build" / entry, *args], cwd=self.cwd,
                              capture_output=True, text=True, env=self.env, timeout=12)

    def test_direct_completion_without_tools(self):
        result = self.invoke("chat", "lab/demo", "hello there")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Done ✓", result.stdout)
        self.assertFalse(self.requests[0][-1].get("tools"))

    def test_scoped_agent_with_events(self):
        self.tool = "read", {"path": "note.txt"}
        result = self.invoke("session", "lab/demo", "check note", "summarize it")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Running read", result.stderr)
        self.assertEqual(result.stdout.count("Done ✓"), 2)
        body = self.requests[-1][-1]
        self.assertEqual([t["function"]["name"] for t in body["tools"]], ["read"])
        self.assertIn("a note", str(body["messages"]))
        self.assertIn("summarize it", str(body["messages"]))
        self.assertFalse(list(self.agent.rglob("*.jsonl")))

    @unittest.skipUnless((ROOT / "build/rpc").is_file(), "make examples builds the Blood RPC client")
    def test_rpc_example_with_pipelined_replies(self):
        binaries = [BIN] + ([os.environ["VAMPYRE_REFERENCE_BINARY"]] if os.getenv("VAMPYRE_REFERENCE_BINARY") else [])
        for binary in binaries:
            with self.subTest(binary=binary):
                self.tool = "read", {"path": "note.txt"}
                result = self.invoke("rpc", binary, "lab/demo", "check note", "summarize it")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Running read", result.stderr)
                self.assertIn("2 user messages", result.stderr)
                self.assertEqual(result.stdout.count("Done ✓"), 2)
                self.assertIn("a note", str(self.requests[-1][-1]["messages"]))

    @unittest.skipUnless((ROOT / "build/rpc").is_file(), "make examples builds the Blood RPC client")
    def test_rpc_child_exit_rejects_pending_request(self):
        target = self.dir / "fixture"
        target.write_text("#!/bin/sh\nread request\necho 'unavailable server' >&2\nexit 43\n")
        target.chmod(0o700)
        result = self.invoke("rpc", target, "lab/demo", "test")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Agent process exited (code=43 signal=null)", result.stderr)
        self.assertIn("unavailable server", result.stderr)

    def test_missing_model_exits_the_scope(self):
        result = self.invoke("session", "unknown-provider/unavailable-model", "unreachable")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unavailable-model", result.stderr)
        self.assertFalse(self.requests)

    def test_standalone_editor(self):
        master, slave = os.openpty()
        try:
            original = termios.tcgetattr(master)
            fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", 12, 36, 0, 0))
            args = [sys.executable, "-c", terminal.ATTACH_TTY, ROOT / "build/editor"]
            proc = subprocess.Popen(args, stdin=slave, stdout=slave, stderr=slave, cwd=self.cwd, env=self.env)
            try:
                tty = terminal.Driver(proc, master)
                tty.wait("\x1b[?2004h")
                tty.send("🌱love\x01I \x05 Blood\r")
                tty.shutdown()
                self.assertEqual(proc.returncode, 0)
                self.assertIn("I 🌱love Blood", tty.log.decode())
                self.assertEqual(termios.tcgetattr(master), original)
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=3)
        finally:
            os.close(slave)
            os.close(master)


if __name__ == "__main__":
    unittest.main()
