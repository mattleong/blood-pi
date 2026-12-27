"""Compare configurable provider request options on the wire."""

import json
import time
import unittest

from cli import Harness


class Options(Harness):
    def send(self, budgets, limit=16000, level="medium"):
        self.settings(dict(thinkingBudgets=budgets))
        config = dict(thinkingTokenBudgetField="thinking_budget", thinkingFormat="chat-template",
                      chatTemplateKwargs={"enable_thinking": {"$var": "thinking.enabled"},
                                          "budget": {"$var": "thinking.budget"}, "static": "yes"})
        model = dict(id="demo", name="Demo", reasoning=True, maxTokens=limit, contextWindow=64000,
                     compat=config)
        self.provider(dict(baseUrl=self.url, apiKey="test-fixture", api="openai-completions", models=[model]))
        self.cli("-p", "--no-session", "--thinking", level, "hello")
        return self.requests[-1][2]

    def test_budget(self):
        cases = [({"medium": 1212}, 12000, "medium", 1212), ({"medium": 5000}, 3024, "medium", 2000),
                 ({"high": 123}, 32768, "low", 2048), ({"medium": 0}, 8192, "medium", None),
                 ({"low": 512}, 1024, "low", None), ({"high": 1024}, 8192, "off", None)]
        for settings, limit, level, expected in cases:
            with self.subTest(budgets=settings, maximum=limit, thinking=level):
                body = self.send(settings, limit, level)
                self.assertEqual(body.get("thinking_budget"), expected)
                template = dict(static="yes", enable_thinking=level != "off")
                if expected is not None:
                    template.update(budget=expected)
                self.assertEqual(body["chat_template_kwargs"], template)


class ProviderRetries(Harness):
    def setUp(self):
        super().setUp()
        self.replies = [(429, {"retry-after-ms": "80"})]
        self.header_delay = 0
        self.body_delay = 0
        self.broken = False
        self.times = []
        self.configure()

    def configure(self, **overrides):
        provider = dict(maxRetries=1, maxRetryDelayMs=2000)
        self.settings(dict(retry=dict(enabled=False, provider={**provider, **overrides})))

    def serve_model(self, server, request):
        self.times.append(time.monotonic())
        if self.replies:
            status, headers = self.replies.pop(0)
            server.send_response(status)
            server.send_header("Content-Type", "application/json")
            for name, value in headers.items():
                server.send_header(name, value)
            server.end_headers()
            server.wfile.write(json.dumps(dict(error=dict(message="simulated upstream failure"))).encode())
            return
        time.sleep(self.header_delay)
        server.send_response(200)
        server.send_header("Content-Type", "text/event-stream")
        server.end_headers()
        if self.broken:
            server.chunk({"role": "assistant", "content": "partial"})
            server.wfile.write(b"data: {broken\n\n")
            return
        time.sleep(self.body_delay)
        server.respond(request, self)

    def run_turn(self, reason):
        with self.rpc("--no-session") as client:
            client.call("prompt", message="hello")
            client.until(lambda e: e["type"] == "agent_settled")
            self.assertFalse(any(e["type"].startswith("auto_retry_") for e in client.events))
            messages = client.call("get_messages")["messages"]
            assistant, = [m for m in messages if m["role"] == "assistant"]
            self.assertEqual(assistant["stopReason"], reason, assistant.get("errorMessage"))
            return assistant

    def test_retry_does_not_append_agent_turn(self):
        self.run_turn("stop")
        self.assertEqual(len(self.requests), 2)
        self.assertGreaterEqual(self.times[1] - self.times[0], .065)
        self.assertEqual(self.requests[1][-1], self.requests[0][-1])

    def test_optout(self):
        self.replies = [(503, {"x-should-retry": "false"})]
        self.run_turn("error")
        self.assertEqual(len(self.requests), 1)

    def test_optin_and_retry_count(self):
        self.configure(maxRetries=2, maxRetryDelayMs=0)
        self.replies = [(400, {"x-should-retry": "true", "retry-after": "0.02"}),
                        (409, {"retry-after": "0.04"})]
        self.run_turn("stop")
        self.assertEqual(len(self.requests), 3)

    def test_retry_delay_limit(self):
        self.replies = [(429, {"retry-after": "12"})]
        message = self.run_turn("error")
        self.assertIn("Server requested 12s retry delay (max: 2s)", message["errorMessage"])
        self.assertEqual(len(self.requests), 1)

    def test_abort_long_backoff(self):
        self.configure(maxRetryDelayMs=0)
        self.replies = [(429, {"retry-after": "500"})]
        with self.rpc("--no-session") as client:
            client.call("prompt", message="hello")
            self.assertTrue(self.request_started.wait(2))
            time.sleep(.1)
            began = time.monotonic()
            client.abort_turn()
            self.assertLess(time.monotonic() - began, .7)
            self.assertEqual(len(self.requests), 1)

    def test_no_retry_of_open_stream(self):
        self.replies.clear()
        self.broken = True
        self.run_turn("error")
        self.assertEqual(len(self.requests), 1)

    def test_provider_timeout_waiting_for_headers(self):
        self.replies.clear()
        self.configure(maxRetries=0, timeoutMs=100)
        self.header_delay = .45
        self.run_turn("error")
        self.assertEqual(len(self.requests), 1)

    def test_provider_timeout_after_headers(self):
        self.replies.clear()
        self.configure(timeoutMs=200)
        self.body_delay = .48
        self.run_turn("stop")
        self.assertEqual(len(self.requests), 1)


if __name__ == "__main__":
    unittest.main()
