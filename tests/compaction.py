"""Compaction recovery against a local server with scripted context limits."""

import json
import unittest

from cli import Harness


class RecoveryTests(Harness):
    def setUp(self):
        super().setUp()
        self.settings({"compaction": {"keepRecentTokens": 1}, "retry": {"enabled": False}})
        self.responses = []

    def serve_model(self, handler, request):
        outcome = self.responses.pop(0) if self.responses else "stop"
        if outcome == "overflow":
            handler.send_response(400)
            handler.end_headers()
            handler.wfile.write(b'{"error":{"message":"prompt is too long"}}')
            return
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.end_headers()
        self.finish = "length" if outcome == "length" else "stop"
        handler.respond(request, self)

    def prompt(self, rpc, text):
        rpc.call("prompt", message=text)
        rpc.until(lambda e: e["type"] == "agent_settled")

    def test_context_edit_omits_failed_attempt_and_survives_replay(self):
        self.responses = ["stop", "overflow", "stop", "stop", "stop"]
        with self.rpc() as rpc:
            self.prompt(rpc, "previous")
            self.prompt(rpc, "recover me")
            closed = [e for e in rpc.events if e["type"] == "compaction_end"]
            self.assertEqual([(e["reason"], e["willRetry"]) for e in closed], [("overflow", True)])
            entries = rpc.call("get_entries")["entries"]
            edits = [e for e in entries if e["type"] == "context_edit"]
            self.assertEqual(len(edits), 1)
            self.assertIsNone(edits[0]["replacement"])
            failed = next(e for e in entries if e["id"] == edits[0]["targetId"])
            self.assertEqual(failed["message"]["stopReason"], "error")
            self.assertEqual(len(self.requests), 5)
            # The null edit closes the suffix, so Pi summarizes even the open
            # turn and retains its omitted assistant as the replay anchor.
            result = closed[-1]["result"]
            self.assertEqual(result["firstKeptEntryId"], failed["id"])
            self.assertEqual(result["usage"]["totalTokens"], 218)
            self.assertIn("recover me", json.dumps(self.requests[-2][-1]["messages"]))
            self.assertIn("Turn Context (split turn)", json.dumps(self.requests[-1][-1]["messages"]))
            self.assertNotIn("prompt is too long", json.dumps(self.requests[-1][-1]))
            path = rpc.call("get_state")["sessionFile"]
        with self.rpc("--session", path) as rpc:
            messages = rpc.call("get_messages")["messages"]
            self.assertEqual([m["role"] for m in messages], ["system", "compactionSummary", "assistant"])
            self.prompt(rpc, "again")
            self.assertFalse(any(e["type"] == "compaction_start" for e in rpc.events))
            self.assertEqual(len(self.requests), 6)

    def test_second_summary_failure_is_atomic(self):
        with self.rpc("--no-session") as rpc:
            self.prompt(rpc, "old")
            self.prompt(rpc, "active")
            before = rpc.call("get_entries")
            self.responses = ["stop", "length"]
            self.assertIn("incomplete", rpc.call("compact", ok=False))
            self.assertEqual(before, rpc.call("get_entries"))
            result = rpc.call("compact", customInstructions="retain the API name")
            self.assertIn("Turn Context (split turn)", result["summary"])
            self.assertEqual(result["usage"]["totalTokens"], 218)
            reports = [item[2]["messages"][-1]["content"][0]["text"] for item in self.requests[-2:]]
            self.assertIn("<conversation>\n[User]: old", reports[0])
            self.assertNotIn("[User]: active", reports[0])
            self.assertIn("# Conversation\n[User]: active", reports[1])
            self.assertNotIn("[User]: old", reports[1])
            for prompt in reports:
                self.assertIn("retain the API name", prompt)
            count = len(self.requests)
            self.assertIn("Already compacted", rpc.call("compact", ok=False))
            self.assertEqual(len(self.requests), count)

    def test_followup_merges_previous_summary(self):
        with self.rpc("--no-session") as rpc:
            self.prompt(rpc, "old")
            first = rpc.call("compact")
            self.assertIn("No prior history.", first["summary"])
            self.prompt(rpc, "new")
            second = rpc.call("compact")
            self.assertEqual(second["usage"]["totalTokens"], 218)
            instruction = self.requests[-2][2]["messages"][-1]["content"][0]["text"]
            self.assertIn("<previous-summary>\n" + first["summary"], instruction)

    def test_truncated_recovery_is_bounded(self):
        self.responses = ["stop", "length", "stop", "stop", "length"]
        with self.rpc("--no-session") as rpc:
            self.prompt(rpc, "previous")
            self.prompt(rpc, "retry")
            closed = [e for e in rpc.events if e["type"] == "compaction_end"]
            self.assertEqual(len(self.requests), 5)
            self.assertEqual([e["willRetry"] for e in closed], [True, False])
            self.assertIn("one compact-and-retry", closed[-1]["errorMessage"])

    def test_threshold_does_not_repeat_for_kept_response(self):
        self.provider({"baseUrl": self.url, "apiKey": "test-fixture", "api": "openai-completions",
                       "models": [{"id": "demo", "contextWindow": 32768}]})
        self.settings({"compaction": {"keepRecentTokens": 1, "reserveTokens": 32660}})
        with self.rpc("--no-session") as rpc:
            self.prompt(rpc, "hello")
            closed = [e for e in rpc.events if e["type"] == "compaction_end"]
            self.assertEqual([(e["reason"], e["willRetry"]) for e in closed], [("threshold", False)])
            self.assertEqual(len(self.requests), 2)
            self.assertEqual(rpc.call("get_messages")["messages"][-1]["role"], "assistant")
            self.assertIsNone(rpc.call("get_session_stats")["contextUsage"]["tokens"])
            self.settings({"compaction": {"enabled": False}})

    def test_disabled(self):
        self.settings({"compaction": {"enabled": False, "keepRecentTokens": 1}})
        self.responses = ["stop", "length"]
        with self.rpc("--no-session") as rpc:
            self.prompt(rpc, "previous")
            self.prompt(rpc, "current")
            self.assertEqual(len(self.requests), 2)
            self.assertFalse(any(e["type"].startswith("compaction") for e in rpc.events))


if __name__ == "__main__":
    unittest.main(verbosity=2)
