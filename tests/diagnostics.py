"""Assistant diagnostics are kept narrow, ordered and separate from inference input."""

import json
import unittest

import providers
import terminal
from cli import Harness


class Diagnostics(Harness):
    serve_model = providers.Providers.serve_model
    exercise = providers.Providers.exercise

    def anth(self, turn):
        for event in providers.Providers.anthropic(self, turn):
            if event["type"] == "message_start":
                event["message"]["input_transformations"] = [dict(type="thinking_dropped", path="early")]
            if event["type"] == "message_delta":
                event["input_transformations"] = [] if turn == 1 else [
                    dict(type="thinking_dropped", path="messages.5", reason="prefix_binding_mismatch", debug="LEAK_IF_RAW_TRANSFORMATION"),
                    dict(type="other", path="messages.6")
                ]
            yield event

    def openai(self, turn):
        for event in providers.Providers.responses(self, turn):
            if event["type"] == "response.completed":
                def removal(reason, index, **fields):
                    data = dict(type="reasoning", action="removed", reason=reason, id="rs_%d" % index, body="LEAK_IF_RAW_TRANSFORMATION")
                    data.update(fields)
                    return data

                rows = [None, {}, removal("turn_boundary", 1),
                        removal("mismatch", 2, type="tool"), removal("mismatch", 3, action="modified"),
                        removal("prefix_mismatch", 4), removal("prefix_mismatch", 5),
                        removal("organization_mismatch", 6)]
                event["response"]["input_transformations"] = rows
            yield event

    def test_anthropic_final_report_replaces_earlier_items(self):
        messages = self.exercise("anthropic-messages", self.anth)
        self.assertNotIn("diagnostics", messages[2])
        diag, = messages[4]["diagnostics"]
        self.assertEqual(diag["type"], "anthropic_input_transformations")
        self.assertEqual(diag["details"]["transformations"], [
            dict(type="thinking_dropped", path="messages.5", reason="prefix_binding_mismatch"),
            dict(type="other", path="messages.6")])
        self.assertGreater(diag["timestamp"], 0)

    def test_openai_ignores_normal_turn_boundaries_and_invalid_entries(self):
        messages = self.exercise("openai-responses", self.openai)
        for m in [messages[2], messages[4]]:
            diag, = m["diagnostics"]
            self.assertEqual(diag["type"], "openai_input_transformations")
            self.assertEqual(diag["details"]["transformations"], [
                dict(type="reasoning", action="removed", id="rs_%d" % i,
                     reason="organization_mismatch" if i == 6 else "prefix_mismatch") for i in (4, 5, 6)])
            self.assertGreater(diag["timestamp"], 0)
        self.assertNotIn("prefix_mismatch", json.dumps(self.requests[1][-1]))
        self.assertNotIn("LEAK_IF_RAW_TRANSFORMATION", json.dumps(messages))

    def test_terminal_deduplicates_repeated_drops(self):
        self.settings(dict(notices=dict(reasoningDrops=True)))
        self.provider(dict(baseUrl=self.url, apiKey="test-fixture", api="openai-responses", models=[dict(id="demo")]))
        self.events = self.openai
        with terminal.TerminalTests.terminal(self, "--no-session", "--approve", columns=124, rows=48) as tty:
            tty.send("read note.txt\r")
            tty.wait("Done ✓")
            tty.wait("OpenAI dropped 3 reasoning items: prefix_mismatch, organization_mismatch (details in session)", timeout=2)
            tty.send("/session\r")
            tty.wait("Session Info")
        self.assertNotIn(b"LEAK_IF_RAW_TRANSFORMATION", tty.log)
        self.assertNotIn(b"turn_boundary", tty.log)
        self.assertEqual(len(self.requests), 2)


if __name__ == "__main__":
    unittest.main()
