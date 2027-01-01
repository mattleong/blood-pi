"""Observable scheduling, history order, child processes and cancellation."""

import json
import time
import unittest

from cli import Harness


def barrier(name, other, wait=""):
    return {"command": f"touch {name}; for ((i=0; i<100; i++)); do "
            f"if test -f {other}; then {wait}echo {name}; exit 0; fi; sleep 0.02; done; exit 19"}


class Parallel(Harness):
    def serve_model(self, server, request):
        server.send_response(200)
        server.send_header("Content-Type", "text/event-stream")
        server.end_headers()
        if request["messages"][-1]["role"] == "tool":
            server.respond(request, self)
            return
        server.chunk({"role": "assistant"})
        for i, (name, args) in enumerate(self.calls):
            server.chunk({"tool_calls": [
                {"index": i, "id": f"call_{i}", "type": "function",
                 "function": {"name": name, "arguments": json.dumps(args)}}]})
        server.chunk({}, "tool_calls")
        server.wfile.write(b"data: [DONE]\r\n\r\n")

    def batch(self, calls, *args):
        self.calls = calls
        result = self.cli("--mode", "json", *args, "batch")
        self.events = list(map(json.loads, result.stdout.splitlines()))
        self.starts = [e for e in self.events if e["type"] == "tool_execution_start"]
        self.ends = [e for e in self.events if e["type"] == "tool_execution_end"]
        self.results = [e["message"] for e in self.events if e["type"] == "message_end"
                        and e["message"]["role"] == "toolResult"]
        self.assertEqual(len(self.results), len(calls), result.stderr)
        self.assertEqual([m["toolCallId"] for m in self.results], [f"call_{i}" for i in range(len(calls))])
        return ["".join(part["text"] for part in r["content"]) for r in self.results]

    def test_parallel_order(self):
        text = self.batch([("bash", barrier("slow", "fast", "sleep 0.15; ")),
                           ("bash", barrier("fast", "slow"))])
        self.assertEqual([s.strip() for s in text], ["slow", "fast"])
        self.assertEqual([e["toolCallId"] for e in self.ends], ["call_1", "call_0"])
        self.assertLess(self.events.index(self.starts[-1]), self.events.index(self.ends[0]))
        self.assertLess(self.events.index(self.ends[-1]), next(i for i, e in enumerate(self.events)
                        if e["type"] == "message_start" and e["message"]["role"] == "toolResult"))
        for item in self.events:
            if item["type"] == "tool_execution_update":
                self.assertEqual(item["args"], self.starts[int(item["toolCallId"][-1])]["args"])
        self.assertEqual([m["tool_call_id"] for m in self.requests[-1][2]["messages"] if m["role"] == "tool"],
                         ["call_0", "call_1"])

    def test_nested_parallel(self):
        args = [barrier("slow", "fast", "sleep 0.15; "), barrier("fast", "slow")]
        code = f"return await Promise.all({json.dumps(args)}.map(args => tools.bash(args)))"
        text, = self.batch([("codemode", {"code": code})], "--tools", "+codemode")
        self.assertEqual(text.count('"exit_code":0'), 2, text)
        self.assertEqual([e["toolCallId"] for e in self.ends], ["call_0/2", "call_0/1", "call_0"])
        self.assertEqual([c["status"] for c in self.results[0]["nestedCalls"]["calls"]], ["ok", "ok"])

    def test_file_queue(self):
        calls = [("write", {"path": "future", "content": "item-0\n"})]
        for i in range(20):
            calls.append(("edit", {"path": "future" if i % 2 else "./future",
                          "edits": [{"oldText": f"item-{i}", "newText": f"item-{i+1}"}]}))
        text = self.batch(calls)
        self.assertFalse(any(r["isError"] for r in self.results), text)
        self.assertEqual((self.cwd / "future").read_text(), "item-20\n")

    def test_errors_are_immediate(self):
        self.batch([("read", {"path": "note.txt"}), ("write", {}), ("bash", {"command": "pwd"})])
        self.assertTrue(self.results[1]["isError"])
        self.assertEqual(self.ends[0]["toolCallId"], "call_1")
        self.assertNotIn("durationMs", self.ends[0])
        self.assertNotIn("durationMs", self.results[1])
        self.assertIn("durationMs", self.results[0])

    def test_shell_environment(self):
        for key in ("VAMPYRE_SESSION_ID", "VAMPYRE_SESSION_FILE", "VAMPYRE_MODEL", "VAMPYRE_PROVIDER", "VAMPYRE_REASONING_LEVEL"):
            self.env[key] = "stale"
        command = 'printf "%s\\n" "$VAMPYRE_MODEL" "$VAMPYRE_PROVIDER" "$VAMPYRE_REASONING_LEVEL" "$VAMPYRE_SESSION_ID" "$VAMPYRE_SESSION_FILE"'
        text, = self.batch([("bash", {"command": command})], "--thinking", "high")
        model, provider, level, sid, path = text.splitlines()
        self.assertEqual((model, provider, level), ("demo", "lab", "high"))
        self.assertIn(sid, path)
        self.assertEqual(json.loads(open_header(path))["id"], sid)
        text, = self.batch([("bash", {"command": command})], "--no-session")
        self.assertNotIn("stale", text)
        self.assertEqual(len(text.strip().splitlines()), 4)

    def test_abort_stops_all_processes(self):
        self.calls = [("bash", {"command": f"touch start{i}; sleep 1.6; touch finish{i}"}) for i in range(3)]
        with self.rpc("--no-session") as client:
            client.call("prompt", message="run")
            deadline = time.monotonic() + 3
            while len(list(self.cwd.glob("start*"))) != 3 and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(len(list(self.cwd.glob("start*"))), 3)
            client.call("abort")
            if not any(e["type"] == "agent_end" for e in client.events):
                client.until(lambda e: e["type"] == "agent_end")
            self.assertEqual(len([e for e in client.events if e["type"] == "tool_execution_end"]), 3)
        time.sleep(1.7)
        self.assertEqual(list(self.cwd.glob("finish*")), [])


def open_header(path):
    with open(path) as f:
        return f.readline()


if __name__ == "__main__":
    unittest.main()
