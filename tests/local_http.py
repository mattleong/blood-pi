"""Exercise direct local inference and its explicit curl fallback over loopback."""
import json
import threading
import time
from cli import Harness


def event(text, finish=None):
    choice = dict(index=0, delta=dict(content=text), finish_reason=finish)
    data = {"object": "chat.completion.chunk", "model": "demo", "choices": [choice]}
    return ("data: " + json.dumps(data, ensure_ascii=False) + "\r\n\r\n").encode()


class LocalHTTP(Harness):
    def setUp(self):
        super().setUp()
        self.headers = []
        self.done = threading.Event()
        self.settings({"retry": {"enabled": False, "provider": {"maxRetries": 0}},
                       "httpIdleTimeoutMs": 1000})
        self.data = event("ready · 猫") + event(" ✓", "stop")
        self.framing = "length"
        self.hold = False

    def serve_model(self, peer, request):
        self.headers.append({k.lower(): v for k, v in peer.headers.items()})
        if self.framing == "silent":
            self.release.wait(5)
            return
        # Send interim and final headers together, with a partial line at
        # the end. Neither status nor the final blank line is a body event.
        peer.wfile.write(b"HTTP/1.1 103 Early Hints\r\nX-Lab: demo\r\n\r\nHTTP/1.1 20")
        peer.wfile.flush()
        time.sleep(.002)
        fields = b"0 OK\r\nContent-Type: text/event-stream\r\n"
        if self.framing == "chunked":
            fields += b"Transfer-Encoding: chunked\r\n\r\n"
            body = b"".join(b"1;test=value\r\n" + bytes([c]) + b"\r\n" for c in self.data)
            body += b"0\r\nX-Trailer: done\r\n\r\n"
        else:
            size = len(self.data) + (10 if self.framing == "truncated" else 0)
            fields += f"Content-Length: {size}\r\n\r\n".encode()
            body = self.data
        for block in (fields[:-1], fields[-1:] + body[:7], body[7:]):
            peer.wfile.write(block)
            peer.wfile.flush()
            time.sleep(.002)
        if self.hold:
            # The client should finish without first seeing an EOF.
            peer.connection.settimeout(2)
            if peer.rfile.read(1) == b"":
                self.done.set()

    def ask(self):
        result = self.cli("-p", "--no-session", "go")
        self.assertEqual(result.stdout.strip(), "ready · 猫 ✓")
        self.assertEqual(self.headers[-1]["authorization"], "Bearer test-fixture")
        self.assertTrue(self.headers[-1]["accept"].startswith("text/event-stream"))

    def test_framed_responses_finish_without_peer_close(self):
        self.hold = True
        for framing in ("chunked", "length"):
            with self.subTest(framing=framing):
                self.framing = framing
                self.done.clear()
                self.ask()
                self.assertTrue(self.done.wait(1))
                self.assertEqual(self.headers[-1]["accept-encoding"], "identity")

    def test_request_and_result_survive_transport_selection(self):
        self.framing = "chunked"
        self.ask()
        self.env["VAMPYRE_LOCAL_HTTP"] = "curl"
        self.ask()
        self.assertEqual(len(self.requests), 2)
        self.assertNotEqual(self.headers[1].get("accept-encoding"), "identity")
        self.assertEqual(self.requests[0][2]["messages"][-1], self.requests[1][2]["messages"][-1])

    def test_incomplete_body_cannot_be_treated_as_a_complete_reply(self):
        self.framing = "truncated"
        self.data = event("first")
        result = self.cli("-p", "--no-session", "go", ok=False)
        self.assertIn("Incomplete HTTP response", result.stderr)
        self.assertEqual(len(self.requests), 1)

    def test_abort_when_peer_never_sends_headers(self):
        self.framing = "silent"
        with self.rpc("--no-session") as rpc:
            rpc.call("prompt", message="wait")
            self.assertTrue(self.request_started.wait(3))
            start = time.monotonic()
            rpc.abort_turn()
            self.assertLess(time.monotonic() - start, .7)
        self.assertEqual(len(self.requests), 1)

    def test_proxy_is_never_bypassed_by_a_loopback_endpoint(self):
        for name in ("HTTP_PROXY", "ALL_PROXY"):
            with self.subTest(proxy=name):
                self.env[name] = "http://127.0.0.1:1"
                self.cli("-p", "--no-session", "go", ok=False)
                self.assertEqual(self.requests, [])
                del self.env[name]
