"""Loopback Codex WebSockets, fragmentation, connection reuse and fallback."""

import base64
import hashlib
import http.server
import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import threading
import time
import unittest

from cli import Harness, Model
import providers


def frame(payload, opcode=1, final=True):
    data = bytes([(128 if final else 0) | opcode])
    if len(payload) < 126:
        return data + bytes([len(payload)]) + payload
    return data + b"\x7e" + len(payload).to_bytes(2, "big") + payload


def receive(file):
    header = file.read(2)
    if not header or header[0] & 15 == 8:
        raise EOFError
    length = header[1] & 127
    if length >= 126:
        length = int.from_bytes(file.read(2 if length == 126 else 8), "big")
    assert header[1] & 128 and length < 1024 * 1024
    mask = file.read(4)
    raw = file.read(length)
    return header[0] & 15, bytes(b ^ mask[i % 4] for i, b in enumerate(raw))


class SocketHandler(Model):
    protocol_version = "HTTP/1.1"

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["content-length"]))
        if self.headers.get("content-encoding") == "zstd":
            raw = subprocess.run(["zstd", "-d", "-c", "-q"], input=raw,
                                 check=True, capture_output=True).stdout
        owner = self.server.owner
        body = json.loads(raw)
        owner.posts.append((self.path, dict(self.headers), body))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        for item in owner.events(len(owner.posts)):
            self.event(item)

    def do_GET(self):
        owner = self.server.owner
        owner.handshakes.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
        if owner.scenario == "fallback":
            self.send_error(426, "Upgrade unavailable")
            return
        challenge = self.headers["Sec-WebSocket-Key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
        answer = base64.b64encode(hashlib.sha1(challenge.encode()).digest()).decode()
        self.send_response(101)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", answer)
        self.end_headers()
        self.close_connection = True
        self.connection.settimeout(4)
        try:
            self.messages(owner)
        except (EOFError, BrokenPipeError, ConnectionResetError, TimeoutError):
            pass
        finally:
            owner.closed.set()

    def messages(self, owner):
        while True:
            kind, payload = receive(self.rfile)
            if kind == 10:
                if payload == b"test":
                    owner.pong.set()
                continue
            owner.requests.append((self.path, dict(self.headers), json.loads(payload)))
            turn = len(owner.requests)
            if owner.scenario == "limit" and turn == 1:
                self.wfile.write(frame(b'{"type":"error","error":{"code":"websocket_connection_limit_reached"}}'))
                continue
            if owner.scenario == "missing" and turn == 2:
                self.wfile.write(frame(b'{"type":"error","code":"previous_response_not_found","message":"No id"}'))
                continue
            if owner.scenario == "malformed":
                self.wfile.write(frame(b'{"bad":}'))
                continue
            if owner.scenario == "api":
                self.wfile.write(frame(b'{"type":"error","code":"input_error","message":"Rejected input"}'))
                continue
            if owner.scenario == "stall":
                owner.request_started.set()
                owner.release.wait(7)
                return
            for event in owner.events(1 if turn == 1 and owner.scenario != "limit" else 2):
                data = json.dumps(event, ensure_ascii=False).encode()
                if "✓".encode() in data:
                    index = data.index("✓".encode()) + 1
                    self.wfile.write(frame(data[:index], final=False) + frame(b"test", 9) + frame(data[index:], 0))
                else:
                    self.wfile.write(frame(data))
                if owner.scenario in ("disconnect", "close", "big", "malformed_late") and event["type"] == "response.output_item.added":
                    if owner.scenario == "close":
                        self.wfile.write(frame((1011).to_bytes(2, "big") + b"fixture lost", 8))
                    if owner.scenario == "big":
                        self.wfile.write(frame((1009).to_bytes(2, "big"), 8))
                    if owner.scenario == "malformed_late":
                        self.wfile.write(frame(b'{"bad":}'))
                    return


class WebSockets(Harness):
    scenario = "ok"

    def setUp(self):
        super().setUp()
        self.handshakes, self.posts = [], []
        self.closed = threading.Event()
        self.pong = threading.Event()
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), SocketHandler)
        self.server.owner = self
        threading.Thread(target=self.server.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.endpoint = f"http://127.0.0.1:{self.server.server_port}/backend-api"
        self.configure()

    def configure(self, transport="auto"):
        claims = {"https://api.openai.com/auth": {"chatgpt_account_id": "unit-test"}}
        self.token = "test." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().strip("=") + ".fixture"
        self.provider({"api": "openai-codex-responses", "baseUrl": self.endpoint, "apiKey": self.token,
                       "models": [{"id": "demo", "reasoning": True}]})
        self.settings({"retry": {"enabled": False}, "transport": transport, "websocketConnectTimeoutMs": 1000})

    def events(self, turn):
        for event in providers.Providers.responses(self, turn):
            if event["type"] == "response.completed":
                event["response"].update(end_turn=turn > 1)
            yield event

    def prompt(self):
        result = self.cli("--mode", "json", "--no-session", "--tools", "read", "--system-prompt",
                          "Test instructions", "Read note.txt")
        events = list(map(json.loads, result.stdout.splitlines()))
        if "VAMPYRE_CAPTURE" in os.environ:
            (Path(os.environ["VAMPYRE_CAPTURE"]) / f"codex-{self.scenario}.json").write_text(
                json.dumps({"requests": self.requests or self.posts, "events": events}, ensure_ascii=False))
        self.assertNotIn(self.token, result.stdout + result.stderr)
        answers = [e["message"] for e in events if e["type"] == "message_end" and e["message"]["role"] == "assistant"]
        self.assertTrue(answers, result.stderr)
        starts = [e["message"] for e in events if e["type"] == "message_start" and e["message"]["role"] == "assistant"]
        self.assertEqual(len(starts), len(answers))
        if self.scenario == "api":
            self.assertEqual(starts, answers)
        elif self.scenario == "disconnect":
            self.assertEqual(starts[0]["stopReason"], "pending")
        if self.scenario not in ("disconnect", "api", "close", "big", "malformed", "malformed_late"):
            self.assertEqual(answers[-1]["stopReason"], "stop", answers[-1].get("errorMessage"))
            self.assertEqual(answers[-1]["content"][-1]["text"], "Done ✓")
            self.assertTrue(answers[-1]["endTurn"])
        return answers

    def test_continuation(self):
        self.prompt()
        self.assertEqual(len(self.handshakes), 1)
        path, headers = self.handshakes[0]
        self.assertEqual(path, "/backend-api/codex/responses")
        self.assertEqual(headers["authorization"], "Bearer " + self.token)
        self.assertEqual(headers["chatgpt-account-id"], "unit-test")
        self.assertEqual(headers["openai-beta"], "responses_websockets=2026-02-06")
        self.assertEqual(headers["originator"], "vampyre")
        self.assertTrue(headers["session-id"])
        self.assertEqual(headers["session-id"], headers["x-client-request-id"])
        self.assertFalse(self.posts)
        first, second = [body for _, _, body in self.requests]
        self.assertEqual(first["type"], "response.create")
        self.assertEqual(second["previous_response_id"], "resp_1")
        self.assertEqual(second["input"], [{"type": "function_call_output", "call_id": "call_ONE", "output": "a note\n"}])
        self.assertTrue(self.pong.wait(.5))
        self.assertTrue(self.closed.wait(.5))

    def test_full_transport_reuses_socket_but_not_prefix(self):
        self.configure("websocket")
        self.prompt()
        self.assertEqual(len(self.handshakes), 1)
        self.assertNotIn("previous_response_id", self.requests[1][-1])
        self.assertGreater(len(self.requests[1][-1]["input"]), 3)

    def test_missing_continuation_retries_full_history(self):
        self.scenario = "missing"
        self.prompt()
        self.assertEqual(len(self.handshakes), 2)
        self.assertEqual(self.requests[1][-1]["previous_response_id"], "resp_1")
        self.assertNotIn("previous_response_id", self.requests[2][-1])
        self.assertEqual(self.requests[2][-1]["input"][-1]["output"], "a note\n")
        self.assertFalse(self.posts)

    def test_limit_reconnects_once(self):
        self.scenario = "limit"
        self.prompt()
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(len(self.handshakes), 2)
        self.assertFalse(self.posts)

    def test_sse_fallback_once(self):
        self.scenario = "fallback"
        first, second = self.prompt()
        self.assertEqual(len(self.handshakes), 1)
        self.assertEqual(len(self.posts), 2)
        self.assertNotIn("previous_response_id", self.posts[1][-1])
        self.assertNotIn("diagnostics", second)
        diag = first["diagnostics"][0]
        self.assertEqual(diag["type"], "provider_transport_failure")
        self.assertEqual(diag["details"]["fallbackTransport"], "sse")

    def test_sse_explicit(self):
        self.configure("sse")
        self.prompt()
        self.assertEqual(len(self.posts), 2)
        self.assertFalse(self.handshakes)

    def test_malformed_response_is_never_reissued_over_http(self):
        for scenario in ("malformed", "malformed_late"):
            with self.subTest(scenario=scenario):
                self.scenario = scenario
                self.requests.clear()
                answer, = self.prompt()
                self.assertEqual(answer["stopReason"], "error")
                self.assertIn("Invalid Codex WebSocket JSON", answer["errorMessage"])
                self.assertNotIn("diagnostics", answer)
                self.assertEqual(len(self.requests), 1)
                self.assertFalse(self.posts)

    def test_websocket_close_keeps_diagnostics_and_never_falls_back_after_output(self):
        for scenario, code, reason in (("close", 1011, "fixture lost"), ("big", 1009, "message too big")):
            with self.subTest(scenario=scenario):
                self.scenario = scenario
                self.requests.clear()
                answer, = self.prompt()
                self.assertEqual(answer["stopReason"], "error")
                self.assertEqual(answer["errorMessage"], f"WebSocket closed {code} {reason}")
                diag = answer["diagnostics"][0]
                self.assertEqual(diag["error"]["name"], "WebSocketCloseError")
                self.assertEqual(diag["error"]["code"], code)
                self.assertTrue(diag["details"]["eventsEmitted"])
                self.assertNotIn("fallbackTransport", diag["details"])
                self.assertEqual(len(self.requests), 1)
                self.assertFalse(self.posts)

    def test_no_retry_after_start(self):
        self.scenario = "disconnect"
        answer, = self.prompt()
        self.assertEqual(answer["stopReason"], "error")
        self.assertTrue(answer["diagnostics"][0]["details"]["eventsEmitted"])
        self.assertEqual(len(self.requests), 1)
        self.assertFalse(self.posts)

    def test_provider_error_blocks_fallback(self):
        self.scenario = "api"
        answer, = self.prompt()
        self.assertEqual(answer["stopReason"], "error")
        self.assertIn("Rejected input", answer["errorMessage"])
        self.assertFalse(self.posts)

    def test_abort_while_waiting(self):
        self.scenario = "stall"
        with self.rpc("--no-session") as rpc:
            rpc.call("prompt", message="hello")
            self.assertTrue(self.request_started.wait(2))
            before = time.monotonic()
            rpc.abort_turn()
            self.assertLess(time.monotonic() - before, 2)
            self.assertEqual(rpc.call("get_messages")["messages"][-1]["stopReason"], "aborted")
        self.assertFalse(self.posts)

    def secure(self, host):
        openssl = shutil.which("openssl")
        if not openssl or b"OpenSSL 3" not in subprocess.check_output([openssl, "version"]):
            self.skipTest("OpenSSL 3 is required to build a temporary TLS endpoint")
        cert, key = self.dir / "local.pem", self.dir / "local.key"
        subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=IP:" + host, "-days", "1", "-nodes", "-keyout", key, "-out", cert],
                       check=True, capture_output=True)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        self.server.socket = ctx.wrap_socket(self.server.socket, server_side=True)
        self.env["SSL_CERT_FILE"] = str(cert)
        self.endpoint = self.endpoint.replace("http:", "https:")
        self.configure()

    def test_tls(self):
        self.secure("127.0.0.1")
        self.test_continuation()

    def test_tls_rejects_wrong_host(self):
        self.secure("127.0.0.2")
        self.cli("--no-session", "-p", "hello", ok=False)
        self.assertFalse(self.handshakes)
        self.assertFalse(self.posts)


if __name__ == "__main__":
    unittest.main(verbosity=2)
