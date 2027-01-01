"""Cross-provider cache breakpoints, forwarding, accounting and affinity."""

import json
import os
from pathlib import Path
import unittest

from cli import Harness
import providers


class Compatibility(Harness):
    def serve_model(self, server, body):
        if self.api == "openai-completions":
            server.send_response(200)
            server.send_header("Content-Type", "text/event-stream")
            server.end_headers()
            return server.respond(body, self)
        return providers.Providers.serve_model(self, server, body)

    def events(self, turn):
        if self.api == "anthropic-messages":
            yield from providers.Providers.anthropic(self, turn)
            return
        for e in providers.Providers.responses(self, turn):
            if e["type"] == "response.completed":
                e["response"]["service_tier"] = "priority"
            yield e

    def exercise(self, api, **compat):
        self.api = api
        self.tool = ("read", {"path": "note.txt"})
        self.env["VAMPYRE_CACHE_RETENTION"] = "long"
        self.provider(dict(api=api, apiKey="test-fixture", baseUrl=self.url, models=[dict(
            id="demo", reasoning=True, compat=compat, samplingParams={"temperature": 0.4, "repetition_penalty": 1.2},
            samplingParamsByThinkingLevel={"high": {"temperature": 0.6, "top_p": 0.9}},
            cost=dict(input=1, output=10, cacheRead=0.1, cacheWrite=1.2))]))
        result = self.cli("--no-session", "--mode", "json", "--tools", "read,ls", "--system-prompt", "Test",
                          "--thinking", "high", "Read note.txt")
        events = list(map(json.loads, result.stdout.splitlines()))
        if "VAMPYRE_CAPTURE" in os.environ:
            (Path(os.environ["VAMPYRE_CAPTURE"]) / ("compat-" + self._testMethodName + ".json")).write_text(
                json.dumps({"requests": self.requests, "events": events}, ensure_ascii=False))
        answer = [e["message"] for e in events if e["type"] == "message_end"][-1]
        self.assertEqual(answer["stopReason"], "stop", answer.get("errorMessage"))
        self.assertEqual(len(self.requests), 2)
        _, headers, body = self.requests[-1]
        self.headers = {k.lower(): v for k, v in headers.items()}
        self.usage = answer["usage"]
        return body

    def sampling(self, body):
        self.assertEqual(body["temperature"], .6)
        self.assertEqual(body["top_p"], .9)
        self.assertEqual(body["repetition_penalty"], 1.2)

    def test_responses(self):
        body = self.exercise("openai-responses", supportsExplicitPromptCacheMode=True, supportsMaxOutputTokens=False)
        self.assertEqual(body["prompt_cache_options"], {"ttl": "30m"})
        self.assertNotIn("prompt_cache_retention", body)
        self.assertNotIn("max_output_tokens", body)
        self.assertAlmostEqual(self.usage["cost"]["input"], 120 / 1_000_000)
        self.assertAlmostEqual(self.usage["cost"]["total"], 308 / 1_000_000)
        self.sampling(body)

    def test_chat(self):
        body = self.exercise("openai-completions", sendSessionAffinityHeaders=True, cacheControlFormat="anthropic")
        session = body["prompt_cache_key"]
        self.assertEqual(self.headers["session_id"], session)
        self.assertEqual(self.headers["x-client-request-id"], session)
        self.assertEqual(self.headers["x-session-affinity"], session)
        self.assertEqual(body["prompt_cache_retention"], "24h")
        cache = {"type": "ephemeral", "ttl": "1h"}
        self.assertEqual(body["messages"][0]["content"][0]["cache_control"], cache)
        self.assertEqual(body["messages"][-1]["content"][0]["cache_control"], cache)
        self.assertNotIn("cache_control", body["messages"][1]["content"][0])
        self.assertEqual(body["tools"][-1]["cache_control"], cache)
        self.assertNotIn("cache_control", body["tools"][0])
        self.sampling(body)

    def test_short_only(self):
        body = self.exercise("openai-completions", sendSessionAffinityHeaders=True, sessionAffinityFormat="openrouter",
                             cacheControlFormat="anthropic", supportsLongCacheRetention=False, promptCacheKeyMode="disabled")
        self.assertNotIn("prompt_cache_retention", body)
        self.assertNotIn("prompt_cache_key", body)
        self.assertEqual(body["tools"][-1]["cache_control"], {"type": "ephemeral"})
        self.assertTrue(self.headers["x-session-id"])
        self.assertNotIn("session_id", self.headers)

    def test_anthropic(self):
        body = self.exercise("anthropic-messages", sendSessionAffinityHeaders=True, supportsCacheControlOnTools=False)
        self.assertTrue(self.headers["x-session-affinity"])
        self.assertNotIn("cache_control", body["tools"][-1])
        self.assertEqual(body["tools"][-1]["input_schema"]["required"], [])
        self.assertEqual(body["system"][0]["cache_control"]["ttl"], "1h")


if __name__ == "__main__":
    unittest.main(verbosity=2)
