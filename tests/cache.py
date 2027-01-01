"""Check warming with a short-lived cache and a loopback provider. No billed traffic."""

import json
import threading
import time
import unittest

from cli import Harness
import terminal


class Cache(Harness):
    def setUp(self):
        super().setUp()
        self.refresh = threading.Event()
        self.failure = False
        self.hold = False
        self.block_main = False
        self.tokens = 12000
        self.served = "lab-concrete"
        self.cached = 0
        self.pricing = dict(input=100, output=50, cacheRead=1, cacheWrite=120)
        self.models()

    def models(self, ttl=11):
        demo = dict(id="demo", name="Demo", cost=self.pricing, contextWindow=100000,
                    maxTokens=500, promptCache=dict(short=ttl, long=3600))
        self.provider(dict(baseUrl=self.url, apiKey="test-fixture", api="openai-completions",
                           models=[demo, dict(id="other", cost=self.pricing)]))

    def serve_model(self, handler, request):
        probe = request.get("max_completion_tokens", request.get("max_tokens")) == 1
        if probe:
            self.refresh.set()
            if self.hold:
                self.release.wait(4)
            if self.failure:
                handler.send_error(503)
                return
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.end_headers()
        if self.block_main and not probe:
            self.release.wait(6)
        handler.event(dict(model=self.served, id="first",
                           choices=[dict(index=0, delta=dict(role="assistant", content="probe" if probe else "main"),
                                         finish_reason="stop")],
                           usage=dict(prompt_tokens=self.tokens, completion_tokens=1,
                                      prompt_tokens_details=dict(cached_tokens=self.tokens if probe else self.cached))))
        handler.wfile.write(b"data: [DONE]\n\n")

    def prompt(self, rpc, message="hello"):
        rpc.call("prompt", message=message)
        rpc.until(lambda e: e["type"] == "agent_settled")

    def entries(self, rpc):
        return [e for e in rpc.call("get_entries")["entries"] if e["type"] == "usage"]

    def receipt(self, rpc, n=1):
        end = time.monotonic() + 4
        while time.monotonic() < end:
            entries = self.entries(rpc)
            if len(entries) >= n:
                return entries[n-1]
            time.sleep(.025)
        self.fail("No cache refresh receipt after %d requests" % len(self.requests))

    def test_billable_probe_is_not_a_message(self):
        with self.rpc() as rpc:
            self.prompt(rpc)
            messages = rpc.call("get_messages")
            self.assertTrue(self.refresh.wait(2.5))
            entry = self.receipt(rpc)
            self.assertEqual(entry["kind"], "cache_warm")
            self.assertEqual(entry["provider"], "lab")
            self.assertEqual(entry["model"], self.served)
            self.assertEqual(entry["usage"]["cacheRead"], self.tokens)
            self.assertEqual(rpc.call("get_messages"), messages)
            self.assertEqual(rpc.call("get_last_assistant_text"), {"text": "main"})
            self.assertEqual(rpc.call("get_session_stats")["tokens"]["total"], 2 * (self.tokens + 1))
            self.receipt(rpc, 2)
            self.assertEqual(len(self.requests), 3)
        original = self.requests[0][2]
        field = "max_tokens" if "max_tokens" in original else "max_completion_tokens"
        self.assertGreater(original[field], 1)
        for _, headers, body in self.requests[1:]:
            self.assertEqual(body, {**original, field: 1})
            self.assertEqual(headers.get("authorization"), "Bearer test-fixture")
        saved, = self.agent.rglob("*.jsonl")
        self.assertEqual(saved.read_text().count('"kind":"cache_warm"'), 2)
        self.assertNotIn("probe", saved.read_text())

    def test_turn_replaces_inflight_refresh(self):
        self.hold = True
        with self.rpc("--no-session") as rpc:
            self.prompt(rpc)
            self.assertTrue(self.refresh.wait(2.5))
            self.prompt(rpc, "new request")
            self.release.set()
            time.sleep(.18)
            self.assertEqual(self.entries(rpc), [])
            self.assertEqual(len(self.requests), 3)
            self.assertNotIn("probe", json.dumps(self.requests[-1][2]["messages"]))
            self.assertEqual(rpc.call("get_session_stats")["tokens"]["total"], 2 * (self.tokens + 1))

    def test_global_off_is_not_overridden_by_trusted_project(self):
        self.settings(dict(cacheWarming="off"))
        project = self.cwd / ".vampyre"
        project.mkdir()
        (project / "settings.json").write_text('{"cacheWarming":"idle"}')
        with self.rpc("--approve", "--no-session") as rpc:
            self.prompt(rpc)
            self.assertFalse(self.refresh.wait(1.45))
            self.assertEqual(len(self.requests), 1)

    def test_streaming_only_warms_while_main_is_busy(self):
        self.settings(dict(cacheWarming="streaming"))
        with self.rpc("--no-session") as rpc:
            self.prompt(rpc)
            self.assertFalse(self.refresh.wait(1.4))
            self.block_main = True
            rpc.call("prompt", message="wait")
            self.assertTrue(self.refresh.wait(2.0))
            time.sleep(.15)
            self.release.set()
            rpc.until(lambda e: e["type"] == "agent_settled")
            self.assertEqual(len(self.entries(rpc)), 1)
            self.assertEqual(len(self.requests), 3)

    def test_failed_probes_are_unbilled_without_retrying_the_turn(self):
        self.failure = True
        with self.rpc("--no-session") as rpc:
            self.prompt(rpc)
            self.assertTrue(self.refresh.wait(2.5))
            time.sleep(.25)
            self.assertEqual(self.entries(rpc), [])
            self.assertEqual(len(self.requests), 2)
            self.assertEqual(rpc.call("get_last_assistant_text"), {"text": "main"})

    def test_switch_while_probe_pending_and_no_late_receipt(self):
        self.hold = True
        with self.rpc("--no-session") as rpc:
            self.prompt(rpc)
            self.assertTrue(self.refresh.wait(2.5))
            rpc.call("set_model", provider="lab", modelId="other")
            self.release.set()
            time.sleep(.25)
            self.assertEqual(self.entries(rpc), [])
            self.assertEqual(rpc.call("get_state")["model"]["id"], "other")

    def test_under_threshold_skips(self):
        self.tokens = 500
        with self.rpc("--no-session") as rpc:
            self.prompt(rpc)
            self.assertFalse(self.refresh.wait(1.4))

    def test_live_cache_miss_survives_replay_without_a_new_message(self):
        self.settings(dict(notices=dict(cacheMisses=True), cacheWarming="off"))
        warning = "Cache miss: 12k tokens re-billed (~$1.19)"
        self.cached = 7000
        with terminal.TerminalTests.terminal(self, "--approve", columns=110, rows=40) as tty:
            tty.send("one\r")
            tty.wait("main")
            self.cached = 0
            tty.send("two\r")
            tty.wait(warning, timeout=3)
            self.assertNotIn("Cache miss", json.dumps(self.requests[-1]))
        saved, = self.agent.rglob("*.jsonl")
        self.assertNotIn("Cache miss", saved.read_text())
        with terminal.TerminalTests.terminal(self, "--continue", "--approve") as tty:
            tty.wait(warning, timeout=2)
            tty.resize(140, 54)
            tty.send("/session\r")
            tty.wait("Cache Re-billed: $1.188 (12,000 tokens, 1 miss)", timeout=2)
            tty.wait("lab/lab-concrete:")
            tty.wait("Cached: 7,000 (29.2%)")

    def test_refresh_receipts_grouped_during_replay(self):
        self.settings(dict(notices=dict(cacheWarming=True)))
        with self.rpc() as rpc:
            self.prompt(rpc)
            self.receipt(rpc, 2)
        with terminal.TerminalTests.terminal(self, "--continue", "--approve") as tty:
            tty.wait("Cache warmed: $0.0241", timeout=2)
            self.assertNotIn(b"Cache warmed: $0.01205", tty.log)
            self.assertNotIn(b"probe", tty.log)

    def test_terminal_decision_and_notice(self):
        self.settings(dict(notices=dict(cacheWarming=True)))
        with terminal.TerminalTests.terminal(self, "--approve", "--no-session", columns=124, rows=40) as tty:
            tty.send("hello\r")
            tty.wait("main")
            tty.send("/session\r")
            tty.wait("Decision in")
            tty.wait("expected savings")
            tty.wait("Cache miss penalty: $1.428")
            tty.wait("Refresh cost: $0.012")
            tty.wait("Cache warmed: $0.01205")
            self.assertNotIn(b"probe", tty.log)

    def test_idle_limit(self):
        self.env.update(VAMPYRE_CACHE_RETENTION="long")
        with terminal.TerminalTests.terminal(self, "--approve", "--no-session") as tty:
            tty.send("hello\r")
            tty.wait("main")
            tty.send("/session\r")
            tty.wait("30-minute idle safety limit reached")
            self.assertEqual(len(self.requests), 1)


if __name__ == "__main__":
    unittest.main()
