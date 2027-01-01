"""Black-box tests of the compiled program. No account, network service or Node needed."""

import contextlib
import http.server
import json
import os
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
BIN = Path(os.environ.get("VAMPYRE_TEST_BINARY", ROOT / "vamp")).resolve()


def check_contract(event):
    checker = os.environ.get("VAMPYRE_CONTRACT_CHECK")
    if not checker or event.get("type") != "tool_execution_end":
        return
    data = event.get("result", {}).get("structuredContent")
    if data is None:
        return
    check = subprocess.run([checker, event["toolName"]], input=json.dumps(data),
                           capture_output=True, text=True, timeout=5)
    if check.returncode:
        raise AssertionError(check.stderr or f'{event["toolName"]} contract checker exited {check.returncode}')


class Model(http.server.BaseHTTPRequestHandler):
    """Deliberately split SSE messages across writes, including inside UTF-8."""

    def log_message(self, *_):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        owner = self.server.owner
        owner.requests.append((self.path, dict(self.headers.items()), request))
        owner.request_started.set()
        if hasattr(owner, "serve_model"):
            try:
                return owner.serve_model(self, request)
            except (BrokenPipeError, ConnectionResetError):
                return
        if self.headers.get("authorization") != "Bearer " + getattr(owner, "expected_key", "test-fixture"):
            self.send_error(401)
            return
        if owner.retry and len(owner.requests) == 1:
            self.send_response(429)
            self.end_headers()
            self.wfile.write(b'{"error":{"message":"rate limit"}}')
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if owner.pause:
            owner.release.wait(8)
        try:
            self.respond(request, owner)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def event(self, obj, event=""):
        prefix = f"event: {event}\r\n" if event else ""
        data = (prefix + "data: " + json.dumps(obj, ensure_ascii=False) + "\r\n\r\n").encode()
        split = data.find("✓".encode()) + 1 or len(data) // 2
        for fragment in [data[:split], data[split:]]:
            self.wfile.write(fragment)
            self.wfile.flush()
            time.sleep(0.004)

    def chunk(self, delta, finish=None):
        self.event({
            "object": "chat.completion.chunk", "model": "demo", "id": "chatcmpl-1",
            "created": 123, "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        })

    def respond(self, request, owner):
        self.chunk({"role": "assistant", "content": ""})
        messages = request.get("messages", [])
        call = owner.tool and messages[-1]["role"] != "tool" and bool(request.get("tools"))
        if call:
            self.chunk({"content": "Looking now."})
            name, arguments = owner.tool
            args = json.dumps(arguments, separators=(",", ":"))
            cut = len(args) // 2
            self.chunk({"tool_calls": [{
                "index": 0, "id": "call_one", "type": "function",
                "function": {"name": name, "arguments": args[:cut]},
            }]})
            self.chunk({"tool_calls": [{"index": 0, "function": {"arguments": args[cut:]}}]})
            self.chunk({}, "tool_calls")
        else:
            self.chunk({"content": "Done"})
            self.chunk({"content": " ✓"})
            self.chunk({}, owner.finish)
        self.event({"id": "chatcmpl-1", "created": 123, "object": "chat.completion.chunk",
                    "model": "demo", "choices": [],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 9, "total_tokens": 109}})
        self.wfile.write(b"data: [DONE]\r\n\r\n")


class Rpc:
    def __init__(self, proc):
        self.proc = proc
        self.events = []
        self.q = queue.Queue()
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        for line in self.proc.stdout:
            self.q.put(line)
        self.q.put(None)

    def send(self, kind, **args):
        line = json.dumps({"type": kind, "id": kind, **args}) + "\n"
        self.proc.stdin.write(line)
        self.proc.stdin.flush()

    def until(self, predicate, timeout=5):
        end = time.monotonic() + timeout
        while True:
            try:
                line = self.q.get(timeout=max(0, end - time.monotonic()))
            except queue.Empty:
                raise AssertionError(f"RPC timeout after {[e['type'] for e in self.events[-8:]]}")
            if line is None:
                raise AssertionError(f"RPC exited: {self.proc.stderr.read()}")
            item = json.loads(line)
            check_contract(item)
            self.events.append(item)
            if predicate(item):
                return item

    def response(self, kind, ok=True):
        item = self.until(lambda e: e.get("id") == kind and e["type"] == "response")
        if item.get("success") != ok:
            raise AssertionError(item)
        return item.get("data") if ok else item.get("error")

    def abort_turn(self):
        """Abort returns only after the current operation is idle."""
        start = len(self.events)
        self.call("abort")
        events = self.events[start:]
        settled = [e for e in events if e["type"] == "agent_settled"]
        if len(settled) != 1 or not settled[0]["aborted"]:
            raise AssertionError("abort acknowledged before settlement: %s" % [e["type"] for e in events])
        return settled[0]

    def call(self, kind, ok=True, **args):
        self.send(kind, **args)
        return self.response(kind, ok)


class Harness(unittest.TestCase):
    base_args = ("--model", "lab/demo")
    pi_compat = False

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="vampyre-")
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name).resolve()
        self.agent = self.dir / "agent"
        self.cwd = self.dir / "project"
        self.home = self.dir / "home"
        for directory in (self.agent, self.cwd, self.home):
            directory.mkdir()
        self.env = dict(HOME=str(self.home), PATH=os.environ["PATH"], VAMPYRE_OFFLINE="1",
                        VAMPYRE_AGENT_DIR=str(self.agent), TMPDIR=str(self.dir))
        if os.environ.get("VAMPYRE_REFERENCE_BINARY"):
            # The upstream process uses its own variables for the same isolated fixture.
            self.env.update(PI_CODING_AGENT_DIR=str(self.agent), PI_OFFLINE="1")
        if os.environ.get("VAMPYRE_TEST_TSAN") == "1":
            # Keep race detection active through shutdown. The default sanitizer
            # wait alone can exceed the RPC shutdown deadline on macOS.
            self.env["TSAN_OPTIONS"] = "halt_on_error=1:atexit_sleep_ms=250"
        self.requests = []
        self.tool = None
        self.pause = False
        self.retry = False
        self.finish = "stop"
        self.release = threading.Event()
        self.request_started = threading.Event()
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Model)
        server.owner = self
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(self.release.set)
        self.url = f"http://127.0.0.1:{server.server_port}/v1"
        self.provider({"baseUrl": self.url, "apiKey": "test-fixture", "api": "openai-completions",
                       "models": [{"id": "demo", "name": "Demo", "reasoning": True},
                                  {"id": "demo-alpha", "input": ["text", "image"]}]})
        self.settings({"retry": {"enabled": False}})
        (self.cwd / "note.txt").write_text("a note\n")

    def provider(self, opts):
        (self.agent / "models.json").write_text(json.dumps({"providers": {"lab": opts}}))

    def settings(self, opts):
        # Tests comparing Pi's exact tools, skills or wire declarations need
        # that same feature set, independent of the terminal layout.
        if self.pi_compat and "vampyre" not in opts:
            extras = ("ask-user", "background-task", "better-openai", "code-previews",
                      "cosmic-ui", "intercom", "subagents")
            opts = {**opts, "vampyre": {"plugins": dict.fromkeys(extras, False)}}
        (self.agent / "settings.json").write_text(json.dumps(opts))

    def cli(self, *args, data="", ok=True):
        result = subprocess.run([BIN, *self.base_args, *args], input=data, text=True,
                                env=self.env, cwd=self.cwd, capture_output=True, timeout=12)
        if ok:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
        return result

    @contextlib.contextmanager
    def rpc(self, *args, executable=None):
        with subprocess.Popen([executable or BIN, *self.base_args, "--mode", "rpc", *args], env=self.env,
                              cwd=self.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, bufsize=1) as proc:
            client = Rpc(proc)
            try:
                yield client
            finally:
                self.release.set()
                proc.stdin.close()
                try:
                    status = proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    raise
                self.assertEqual(status, 0, proc.stderr.read())


class CliTests(Harness):
    pi_compat = True

    def test_turn_with_fragmented_tool_call_and_session_replay(self):
        self.tool = ("read", {"path": "note.txt"})
        result = self.cli("--mode", "json", "--name", "Test & Show", "Read note.txt")
        events = list(map(json.loads, result.stdout.splitlines()))
        self.assertEqual(len(events), 31)
        self.assertEqual([e["type"] for e in events], [
            "session", "agent_start", "turn_start", "message_start", "message_end",
            "message_start", "message_end", "message_start", *(["message_update"] * 7),
            "message_end", "tool_execution_start", "tool_execution_end", "message_start",
            "message_end", "turn_end", "turn_start", "message_start", *(["message_update"] * 4),
            "message_end", "turn_end", "agent_end", "agent_settled",
        ])
        self.assertEqual(events[17]["result"]["structuredContent"], "a note\n")
        self.assertEqual(events[29]["messages"], [e["message"] for e in events if e["type"] == "message_end"])
        self.assertEqual(events[20]["toolResults"], [events[19]["message"]])
        self.assertEqual(events[28]["toolResults"], [])
        self.assertEqual(events[15]["message"]["stopReason"], "toolUse")
        self.assertEqual(events[27]["message"]["content"][0]["text"], "Done ✓")
        self.assertEqual(events[27]["message"]["usage"]["totalTokens"], 109)
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.requests[0][0], "/v1/chat/completions")
        req = self.requests[1][-1]
        self.assertEqual(req["reasoning_effort"], "medium")
        self.assertEqual([x["function"]["name"] for x in req["tools"]], ["read", "bash", "edit", "write"])
        self.assertEqual(req["messages"][-1], {"role": "tool", "tool_call_id": "call_one", "content": "a note\n"})
        saved, = self.agent.rglob("*.jsonl")
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("test-fixture", saved.read_text())
        with self.rpc("--session", saved) as rpc:
            self.assertEqual(rpc.call("get_last_assistant_text"), {"text": "Done ✓"})
            self.assertEqual(rpc.call("get_session_stats")["tokens"]["total"], 218)
            self.assertEqual(rpc.call("get_state")["sessionName"], "Test & Show")
            self.assertEqual(len(rpc.call("get_messages")["messages"]), 5)
            before = rpc.call("get_entries")
            self.assertEqual(rpc.call("get_entries", since=before["leafId"])["entries"], [])
            self.assertIn("Entry not found", rpc.call("get_entries", since="bad", ok=False))
            self.assertEqual(len(rpc.call("get_tree")["tree"]), 1)
            user, = rpc.call("get_fork_messages")["messages"]
            self.assertEqual(rpc.call("fork", entryId=user["entryId"])["text"], "Read note.txt")
            self.assertNotEqual(rpc.call("get_state")["sessionId"], events[0]["id"])

    def test_length_preserves_partial_output_and_reports_status_by_mode(self):
        self.settings({"compaction": {"enabled": False}, "retry": {"enabled": False}})
        self.finish = "length"
        result = self.cli("--no-session", "-p", "length", ok=False)
        self.assertEqual(result.stdout, "Done ✓\n")
        self.assertIn("Response was truncated: the model reached its output token limit.", result.stderr)
        events = self.cli("--no-session", "--mode", "json", "length")
        end = next(json.loads(line) for line in events.stdout.splitlines() if '"type":"agent_end"' in line)
        self.assertEqual(end["messages"][-1]["stopReason"], "length")

    def test_text_and_file_input(self):
        result = self.cli("-p", "--no-session", "-nt", "@note.txt", "end", data=" start\n")
        self.assertEqual(result.stdout, "Done ✓\n")
        request = self.requests[0][-1]
        self.assertNotIn("tools", request)
        self.assertEqual(request["messages"][-1]["content"][0]["text"],
                         f'start<file name="{self.cwd}/note.txt">\na note\n\n</file>\nend')
        self.assertFalse(list(self.agent.rglob("*.jsonl")))

    def test_shell_and_model_commands(self):
        with self.rpc("--no-session") as rpc:
            self.assertEqual(rpc.call("bash", command="printf hello")["output"], "hello")
            self.assertTrue(any(e["type"] == "bash_execution_update" for e in rpc.events))
            self.assertEqual(rpc.call("get_messages")["messages"][0]["role"], "bashExecution")
            self.assertEqual(rpc.call("cycle_model")["model"]["id"], "demo-alpha")
            self.assertEqual(rpc.call("get_available_thinking_levels")["levels"], ["off"])
            self.assertEqual(rpc.call("get_state")["thinkingLevel"], "off")
            self.assertEqual(rpc.call("set_model", provider="lab", modelId="demo")["name"], "Demo")
            rpc.call("set_thinking_level", level="high")
            self.assertEqual(rpc.call("get_state")["thinkingLevel"], "high")
            rpc.call("new_session")
            self.assertEqual(rpc.call("get_state")["messageCount"], 0)

    def test_live_abort_and_reuse(self):
        self.pause = True
        with self.rpc("--no-session") as rpc:
            self.assertEqual(rpc.call("prompt", message="first")["disposition"], "started")
            self.assertTrue(self.request_started.wait(3))
            self.assertTrue(rpc.call("get_state")["isStreaming"])
            self.assertEqual(rpc.call("steer", message="second")["disposition"], "queued")
            self.assertEqual(rpc.call("follow_up", message="third")["disposition"], "queued")
            self.assertEqual(rpc.call("clear_queue"), {"steering": ["second"], "followUp": ["third"]})
            rpc.abort_turn()
            self.pause = False
            self.release.set()
            rpc.call("prompt", message="again")
            rpc.until(lambda e: e["type"] == "agent_settled")
            self.assertEqual(rpc.call("get_last_assistant_text")["text"], "Done ✓")

    def test_retries_and_compaction_guard(self):
        self.retry = True
        self.settings({"retry": {"enabled": True, "baseDelayMs": 5}, "compaction": {"keepRecentTokens": 1}})
        with self.rpc("--no-session") as rpc:
            self.assertIn("Nothing to compact", rpc.call("compact", ok=False))
            rpc.call("prompt", message="a question")
            rpc.until(lambda e: e["type"] == "agent_settled")
            self.assertEqual(len(self.requests), 2)
            self.assertTrue(any(e["type"] == "auto_retry_end" and e["success"] for e in rpc.events))
            self.finish = "length"
            before = rpc.call("get_entries")
            self.assertIn("incomplete", rpc.call("compact", ok=False))
            self.assertEqual(rpc.call("get_entries"), before)
            self.finish = "stop"
            result = rpc.call("compact", customInstructions="Preserve the tests")
            self.assertIn("Done ✓", result["summary"])
            self.assertIn("Preserve the tests", self.requests[-1][-1]["messages"][-1]["content"][0]["text"])
            self.assertEqual(rpc.call("get_messages")["messages"][1]["role"], "compactionSummary")


if __name__ == "__main__":
    unittest.main(verbosity=2)
