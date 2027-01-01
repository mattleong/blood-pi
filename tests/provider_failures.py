"""Compare observable failures without contacting any provider."""

import json
import os
from unittest.mock import patch
import unittest

from cli import Harness, BIN


ADAPTERS = ("openai-completions", "openai-responses", "anthropic-messages",
            "google-generative-ai", "mistral-conversations")
ERRORS = (
    (403, "blocked by gateway WAF"),
    (400, {"error": {"message": "bad input", "code": "invalid_request_error"}}),
    (429, {"error": {"message": "Usage limit reached.", "code": "subscription_sharing_usage_limit_exceeded"}}),
    (502, {"message": "server error", "type": "api_error"}),
    (400, ""),
    (401, {"error": "unauthorized"}),
    (500, {"error": {"message": "Proxy", "metadata": {"raw": "upstream failed"}, "type": "api_error"}}),
)


class ProviderFailures(Harness):
    def setUp(self):
        super().setUp()
        self.responses = []
        self.configure()

    def configure(self, retries=0, delay=1):
        self.settings({"retry": {"enabled": bool(retries), "maxRetries": retries, "baseDelayMs": delay,
                                 "provider": {"maxRetries": 0}},
                       "compaction": {"keepRecentTokens": 1}})

    def serve_model(self, peer, request):
        if self.responses:
            status, body = self.responses.pop(0)
            peer.send_response(status)
            peer.send_header("Content-Type", "text/plain" if isinstance(body, str) else "application/json")
            peer.end_headers()
            text = body if isinstance(body, str) else json.dumps(body, separators=(",", ":"))
            peer.wfile.write(text.encode())
            return
        peer.send_response(200)
        peer.send_header("Content-Type", "text/event-stream")
        peer.end_headers()
        peer.respond(request, self)

    def prompt(self, rpc):
        offset = len(rpc.events)
        rpc.call("prompt", message="request")
        rpc.until(lambda e: e["type"] == "agent_settled")
        return rpc.events[offset:]

    def errors(self, api, binary):
        self.provider({"baseUrl": self.url, "apiKey": "fixture", "api": api, "models": [{"id": "demo"}]})
        results = []
        with patch("cli.BIN", binary), self.rpc("--no-session") as rpc:
            for failure in ERRORS:
                self.responses = [failure]
                events = self.prompt(rpc)
                last = next(e["message"] for e in reversed(events) if e["type"] == "message_end")
                self.assertEqual(last["stopReason"], "error")
                starts = [e["message"] for e in events if e["type"] == "message_start"
                          and e["message"]["role"] == "assistant"]
                self.assertEqual(starts, [last])
                self.assertFalse(any(e["type"] == "message_update" for e in events))
                self.assertEqual(self.responses, [])
                results.append(last["errorMessage"])
        return results

    def test_errors_keep_status_details_and_metadata(self):
        oracle = os.environ.get("VAMPYRE_REFERENCE_BINARY")
        for api in ADAPTERS:
            with self.subTest(api=api):
                actual = self.errors(api, BIN)
                self.assertIn("blocked by gateway WAF", actual[0])
                self.assertIn("invalid_request_error", actual[1])
                self.assertIn("subscription_sharing_usage_limit_exceeded", actual[2])
                self.assertEqual(actual[6].count("upstream failed"), 1)
                if api == "openai-responses":
                    self.assertIn("https://chatgpt.com/settings/usage", actual[2])
                if oracle:
                    self.assertEqual(actual, self.errors(api, oracle))

    def test_retry_guidance_and_hard_limits(self):
        self.configure(1)
        with self.rpc("--no-session") as rpc:
            for status, payload, should_retry in [
                (400, {"message": "Network connection lost."}, True),
                (400, {"message": "You can retry your request."}, True),
                (400, {"message": "Try your request again."}, True),
                (400, {"message": "EAI_AGAIN"}, True),
                (400, {"message": "websocket_connection_limit_reached"}, True),
                (400, {"message": "connection limit reached"}, False),
                (429, {"message": "Quota exceeded. Please retry your request."}, False),
                (429, {"code": "subscription_sharing_usage_limit_exceeded", "message": "Limit reached"}, False),
                (429, {"code": "1308", "message": "Limit reached"}, False),
            ]:
                with self.subTest(payload=payload):
                    self.responses = [(status, {"error": payload})]
                    before = len(self.requests)
                    events = self.prompt(rpc)
                    self.assertEqual(len(self.requests) - before, 1 + int(should_retry))
                    self.assertEqual([e["success"] for e in events if e["type"] == "auto_retry_end"],
                                     [True] if should_retry else [])

    def test_summary_retry_is_visible_without_starting_another_turn(self):
        self.configure(2)
        with self.rpc("--no-session") as rpc:
            self.prompt(rpc)
            start = len(rpc.events)
            self.responses = [(400, {"error": {"message": "Try your request again."}})]
            summary = rpc.call("compact")
            self.assertIn("Done ✓", summary["summary"])
            events = [e for e in rpc.events[start:] if e["type"].startswith("summarization_")]
            self.assertEqual([e["type"] for e in events], ["summarization_retry_scheduled",
                                                         "summarization_retry_attempt_start",
                                                         "summarization_retry_finished"])
            self.assertEqual((events[0]["attempt"], events[0]["maxAttempts"], events[0]["delayMs"]), (1, 2, 1))
            self.assertEqual(events[1]["source"], "compaction")
            self.assertEqual(events[1]["reason"], "manual")
            self.assertFalse(any(e["type"] == "agent_start" for e in rpc.events[start:]))

    def test_cancelled_compaction_backoff_never_reaches_the_provider_again(self):
        self.configure(2, 5000)
        with self.rpc("--no-session") as rpc:
            self.prompt(rpc)
            self.responses = [(400, {"error": {"message": "Try your request again."}})]
            rpc.send("compact")
            rpc.until(lambda e: e["type"] == "summarization_retry_scheduled")
            rpc.send("abort")
            rpc.response("compact", ok=False)
            rpc.response("abort")
            self.assertEqual(len(self.requests), 2)
            retries = [e["type"] for e in rpc.events if e["type"].startswith("summarization_")]
            self.assertEqual(retries, ["summarization_retry_scheduled", "summarization_retry_finished"])
            self.assertFalse(any(e["type"] == "compaction" for e in rpc.call("get_entries")["entries"]))


if __name__ == "__main__":
    unittest.main()
