"""Local deterministic provider. No API keys or external traffic."""
import contextlib
import http.server
import json
import re
import threading
import time


class Fixture(http.server.ThreadingHTTPServer):
    request_queue_size = 256
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Model)
        self.url = f"http://127.0.0.1:{self.server_port}/v1"
        self.allow = threading.Event()
        self.allow.set()
        self.lock = threading.Lock()
        self.admitted, self.completed = set(), set()
        self.active = self.peak = self.expected_rows = 0
        self.history_by_token = {}
        self.failures = []
        self.first_encoding = None
        self.stream_start = None
        self.stream_stop = None
        self.before_finish = None
        self.ready_to_finish = set()
        self.chunks = 32
        self.delay = 0.001
        self.parent = None
        self.verify_tools = None

    def check(self):
        with self.lock:
            if self.failures:
                raise AssertionError(self.failures[:4])


@contextlib.contextmanager
def provider():
    with Fixture() as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.025,), daemon=True)
        thread.start()
        try:
            yield server
            server.check()
        finally:
            server.allow.set()
            if server.stream_stop is not None:
                server.stream_stop.set()
            server.shutdown()
            thread.join()


def readable(message):
    parts = message.get("content", "")
    if isinstance(parts, str):
        return parts
    return "".join(p.get("text", "") for p in parts or [])


def verify_starts(messages):
    """A failed tool call can still be followed by a real foreground stream."""
    for message in reversed(messages):
        if message["role"] == "user":
            return
        if message["role"] == "tool":
            result = readable(message).lstrip()
            if re.search(r"(?m)^Failed starts?\b", result):
                # Offline synthesis only. Keep random run IDs out of diagnostics.
                reason = re.search(r"\[([a-z_]+)\]", result)
                raise ValueError("agent_start failed: " + (reason[1] if reason else result[:140]))


class Model(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        try:
            if self.server.first_encoding is None:
                self.server.first_encoding = self.headers.get('accept-encoding', '')
            data = self.rfile.read(int(self.headers["Content-Length"]))
            self.received_ns = time.clock_gettime_ns(time.CLOCK_MONOTONIC)
            body = json.loads(data)
            del data
            if self.path != "/v1/chat/completions" or body["model"] != "demo":
                raise ValueError("unexpected provider request")
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.chunk({"role": "assistant", "content": ""})
            self.respond(body)
            self.event([], usage=dict(prompt_tokens=100, completion_tokens=9, total_tokens=109))
            self.wfile.write(b"data: [DONE]\n\n")
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            with self.server.lock:
                self.server.failures.append(str(exc))

    def event(self, choices, **options):
        data = dict(id="chatcmpl-bench", created=123, object="chat.completion.chunk",
                    model="demo", choices=choices, **options)
        self.wfile.write(b"data: " + json.dumps(data, separators=(",", ":")).encode() + b"\n\n")
        self.wfile.flush()

    def chunk(self, delta, finish=None):
        self.event([dict(index=0, delta=delta, finish_reason=finish)])

    def tool(self, name, args):
        fn = dict(name=name, arguments=json.dumps(args))
        self.chunk({"tool_calls": [dict(index=0, id="invoke", type="function", function=fn)]})
        self.chunk({}, "tool_calls")

    def reply(self, text):
        self.chunk({"content": text})
        self.chunk({}, "stop")

    def respond(self, body):
        server = self.server
        if server.verify_tools:
            server.verify_tools(body.get("tools", []))
        tools = {t["function"]["name"] for t in body.get("tools", [])}
        if "agent_contact_parent" not in tools:
            if server.parent:
                verify_starts(body["messages"])
                return server.parent(self, body)
            raise ValueError("expected a child request")
        history = "\n".join(readable(msg) for msg in body["messages"])
        task = re.findall(r"Assigned task:\s*vamp\.([a-z]+)\.(\d+)", history)
        if not task:
            raise ValueError("missing task marker")
        kind, token = task[-1]
        rows = re.findall(r"History row (\d+)\.\nA stable paragraph", history)
        expected = server.history_by_token.get(token, server.expected_rows)
        if rows != [str(i) for i in range(expected)]:
            raise ValueError(f"{token} received {len(rows)} of {expected} history rows")
        with server.lock:
            server.admitted.add(token)
        if not server.allow.wait(40):
            raise TimeoutError("admission barrier timed out")
        if kind == "idle" and "Parent reply:" not in history:
            return self.tool("agent_contact_parent", {"kind": "question", "message": f"release {token}?"})
        if kind in ("stream", "events"):
            with server.lock:
                server.active += 1
                server.peak = max(server.active, server.peak)
            try:
                if server.stream_start is not None and not server.stream_start.wait(30):
                    raise TimeoutError("concurrent stream barrier timed out")
                if server.stream_stop is None:
                    for i in range(server.chunks):
                        text = f"{token}:{i} " if kind == "events" else "word "
                        self.chunk({"content": text})
                        time.sleep(server.delay)
                    if server.before_finish is not None:
                        with server.lock:
                            server.ready_to_finish.add(token)
                        if not server.before_finish.wait(30):
                            raise TimeoutError("timeout waiting for supervised event verification")
                else:
                    while not server.stream_stop.is_set():
                        self.chunk({"content": "word "})
                        server.stream_stop.wait(server.delay)
            finally:
                with server.lock:
                    server.active -= 1
        with server.lock:
            server.completed.add(token)
        self.reply("verified-" + token)
