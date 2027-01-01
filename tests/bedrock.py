"""Bedrock ConverseStream over a loopback server. Uses only synthetic credentials."""

import json
import os
from pathlib import Path
import struct
import time
import unittest
import zlib

from cli import Harness


def integer(i):
    return struct.pack(">I", i)


def frame(name, body, message_type="event"):
    headers = bytearray()
    for k, v in ((":message-type", message_type), (":content-type", "application/json"),
                 (":event-type" if message_type == "event" else ":exception-type", name)):
        headers += bytes([len(k)]) + k.encode() + struct.pack(">BH", 7, len(v)) + v.encode()
    payload = json.dumps(body, ensure_ascii=False).encode()
    prelude = integer(16 + len(headers) + len(payload)) + integer(len(headers))
    packet = prelude + integer(zlib.crc32(prelude)) + headers + payload
    return packet + integer(zlib.crc32(packet))


class Bedrock(Harness):
    damage = ""

    def serve_model(self, server, request):
        server.send_response(200)
        server.send_header("Content-Type", "application/vnd.amazon.eventstream")
        server.send_header("x-amzn-requestid", f"request-{len(self.requests)}")
        server.end_headers()
        tool = len(self.requests) == 1
        events = [frame("messageStart", {"role": "assistant"})]
        if tool:
            events.extend([
                frame("contentBlockDelta", {"contentBlockIndex": 0,
                    "delta": {"reasoningContent": {"text": "Look first."}}}),
                frame("contentBlockDelta", {"contentBlockIndex": 0,
                    "delta": {"reasoningContent": {"signature": "proof"}}}),
                frame("contentBlockStop", {"contentBlockIndex": 0}),
                frame("contentBlockStart", {"contentBlockIndex": 1,
                      "start": {"toolUse": {"toolUseId": "call_1", "name": "read"}}}),
                frame("contentBlockDelta", {"contentBlockIndex": 1, "delta": {"toolUse": {"input": '{"path":'}}}),
                frame("contentBlockDelta", {"contentBlockIndex": 1, "delta": {"toolUse": {"input": '"note.txt"}'}}}),
                frame("contentBlockStop", {"contentBlockIndex": 1}),
            ])
        else:
            events.extend([
                frame("contentBlockDelta", {"contentBlockIndex": 0, "delta": {"text": "Done ✓"}}),
                frame("contentBlockStop", {"contentBlockIndex": 0}),
            ])
        events += [
            frame("messageStop", {"stopReason": "tool_use" if tool else "end_turn"}),
            frame("metadata", {"usage": {"inputTokens": 21, "outputTokens": 7, "cacheReadInputTokens": 10,
                   "cacheWriteInputTokens": 5, "cacheDetails": [{"ttl": "1h", "inputTokens": 5}],
                   "totalTokens": 43}}),
        ]
        data = bytearray(b"".join(events))
        if self.damage == "crc":
            data[len(events[0]) - 1] ^= 1
        elif self.damage == "length":
            data[:4] = integer(2**32 - 1)
        elif self.damage == "short":
            data = data[:-4]
        elif self.damage == "error":
            data = frame("validationException", {"message": "invalid parameter"}, "exception")
        if self.damage:
            server.wfile.write(data)
            return
        for packet in events:
            for i in range(0, len(packet), 17):
                server.wfile.write(packet[i:i+17])
            server.wfile.flush()
            time.sleep(0.015)

    def run_model(self, *, name="Demo", auth="test-fixture"):
        self.env.update(AWS_REGION="us-east-1", AWS_EC2_METADATA_DISABLED="true", AWS_BEDROCK_FORCE_HTTP1="1")
        self.provider({"baseUrl": self.url, "apiKey": auth, "api": "bedrock-converse-stream",
                       "models": [{"id": "demo", "name": name, "reasoning": True, "input": ["text", "image"]}]})
        result = self.cli("--mode", "json", "--no-session", "--tools", "read", "--system-prompt",
                          "Test instructions", "Read note.txt")
        output = list(map(json.loads, result.stdout.splitlines()))
        if "VAMPYRE_CAPTURE" in os.environ and not self.damage and auth:
            (Path(os.environ["VAMPYRE_CAPTURE"]) / f"bedrock-{name}.json").write_text(
                json.dumps({"requests": self.requests, "events": output}, indent=2, ensure_ascii=False))
        return [e["message"] for e in output if e["type"] == "message_end"]

    def test_bedrock_budget(self):
        self.settings(dict(thinkingBudgets=dict(medium=2345)))
        self.run_model(name="Claude Sonnet 4.5")
        for _, _, body in self.requests:
            self.assertEqual(body["additionalModelRequestFields"]["thinking"]["budget_tokens"], 2345)

    def test_stream(self):
        rows = self.run_model()
        self.assertEqual([m["role"] for m in rows], ["system", "user", "assistant", "toolResult", "assistant"])
        self.assertEqual(rows[-1]["content"][0]["text"], "Done ✓")
        self.assertEqual(rows[2]["content"][0]["thinkingSignature"], "proof")
        self.assertEqual(rows[2]["usage"]["cacheWrite1h"], 5)
        self.assertEqual(rows[2]["stopReason"], "toolUse")
        path, headers, body = self.requests[-1]
        self.assertEqual({k.lower(): v for k, v in headers.items()}["authorization"], "Bearer test-fixture")
        self.assertTrue(path.endswith("/model/demo/converse-stream"))
        self.assertEqual(body["messages"][-1]["content"][0]["toolResult"]["toolUseId"], "call_1")

    def test_claude(self):
        self.run_model(name="Anthropic Claude Opus 4.6")
        body = self.requests[-1][2]
        self.assertEqual(body["additionalModelRequestFields"]["thinking"]["type"], "adaptive")
        self.assertEqual(body["toolConfig"]["tools"][0]["toolSpec"]["name"], "read")

    def test_signed_request(self):
        self.env.update(AWS_ACCESS_KEY_ID="FAKEID", AWS_SECRET_ACCESS_KEY="example-test-secret",
                        AWS_SESSION_TOKEN="example-test-session")
        rows = self.run_model(auth="")
        headers = {k.lower(): v for k, v in self.requests[-1][1].items()}
        self.assertIn("AWS4-HMAC-SHA256 Credential=FAKEID/", headers["authorization"])
        self.assertIn("/us-east-1/bedrock/aws4_request", headers["authorization"])
        self.assertEqual(headers["x-amz-security-token"], "example-test-session")
        self.assertNotIn("example-test-secret", json.dumps(headers))
        self.assertNotIn("example-test-", json.dumps(rows))

    def test_corrupt_stream(self):
        for issue, expected in [("length", "length"), ("crc", "CRC"), ("short", "truncated"), ("error", "invalid parameter")]:
            self.damage = issue
            self.requests.clear()
            messages = self.run_model()
            self.assertIn(expected, messages[-1]["errorMessage"])
            self.assertEqual(messages[-1]["stopReason"], "error")
            self.assertEqual(len(self.requests), 1)


if __name__ == "__main__":
    unittest.main()
