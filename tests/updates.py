"""Replay updated system text, tools and native thinking levels across restarts."""

import json
import os
from pathlib import Path
import unittest

from cli import Harness
import providers


class Updates(Harness):
    def serve_model(self, server, request):
        if self.events:
            return providers.Providers.serve_model(self, server, request)
        server.send_response(200)
        server.send_header("Content-Type", "text/event-stream")
        server.end_headers()
        server.respond(request, self)

    def exercise(self, name, api, **options):
        self.events = (providers.Providers.anthropic if api == "anthropic-messages" else providers.Providers.responses).__get__(self)
        if api == "openai-completions":
            self.events = None
        elif api == "mistral-conversations":
            self.events = providers.Providers.mistral.__get__(self)
        model = dict(id="demo", name="Demo", reasoning=True,
                     compat=dict(supportsMidConvoSystemMessages=True, **options))
        self.provider(dict(baseUrl=self.url, apiKey="test-fixture", api=api, models=[model]))
        events = []
        for index, (prompt, tools, effort) in enumerate([("First", "read", "high"),
                                                        ("Second", "read,ls", "low"),
                                                        ("Second", "ls", "low"),
                                                        ("Fourth", "ls,write", "medium")]):
            args = ["--continue"] if index else []
            result = self.cli("--mode", "json", "--tools", tools, "--system-prompt", prompt, "--thinking", effort,
                              *args, "Read note.txt" if not index else "Continue")
            events.extend(map(json.loads, result.stdout.splitlines()))
        if "VAMPYRE_CAPTURE" in os.environ:
            (Path(os.environ["VAMPYRE_CAPTURE"]) / f"updates-{name}.json").write_text(
                json.dumps({"requests": self.requests, "events": events}, ensure_ascii=False))
        messages = [e["message"] for e in events if e["type"] == "message_end" and e["message"]["role"] == "assistant"]
        self.assertEqual(len(self.requests), 4 if not self.events else 5, [m.get("errorMessage") for m in messages])
        self.assertEqual(messages[-1]["stopReason"], "stop")
        if options.get("supportsMidConvoEffort"):
            self.assertEqual([m.get("providerThinkingLevel") for m in messages],
                             ["high", "high", "low", "low", "medium"])
        return [request[-1] for request in self.requests]

    def test_responses(self):
        requests = self.exercise("responses", "openai-responses", supportsAdditionalTools=True,
                                 supportsMidConvoEffort=True)
        for req in requests:
            self.assertNotIn("tools", req)
            self.assertEqual(req["reasoning"]["effort"], "medium")
        rows = requests[-1]["input"]
        self.assertEqual([r["reasoning"]["effort"] for r in rows if r.get("type") == "configuration_update"],
                         ["high", "high", "low", "low", "medium"])
        self.assertEqual([r["tools"][0]["name"] for r in rows if r.get("type") == "additional_tools"],
                         ["read", "ls", "write"])
        self.assertTrue(any("Still unavailable: read." in str(r.get("content")) for r in rows))

    def test_search(self):
        requests = self.exercise("search", "openai-responses", supportsToolSearch=True)
        self.assertEqual([r["tools"][0]["name"] for r in requests], ["read", "read", "read", "ls", "ls"])
        final = [r for r in requests[-1]["input"] if r.get("type", "").startswith("tool_search_")]
        call, output = final
        self.assertEqual(call["call_id"], output["call_id"])
        self.assertEqual(call["arguments"], {"query": "write", "limit": 1})
        self.assertTrue(output["tools"][0]["defer_loading"])

    def test_chat(self):
        requests = self.exercise("chat", "openai-completions", supportsMidConvoToolAdditions=True)
        self.assertEqual([r["tools"][0]["function"]["name"] for r in requests], ["read", "read", "ls", "ls"])
        (change,) = [m for m in requests[-1]["messages"] if "tools" in m]
        self.assertEqual(change["tools"][0]["function"]["name"], "write")
        self.assertEqual(change["role"], "system")

    def test_mistral(self):
        requests = self.exercise("mistral", "mistral-conversations")
        rows = [r for r in requests[-1]["messages"] if r["role"] == "system"]
        self.assertTrue(rows[0]["content"].startswith("First\n\n<model>"))
        self.assertEqual([r["content"] for r in rows[1:]],
                         [f'Updated system prompt section "preamble":\n\n{label}' for label in ("Second", "Fourth")])
        self.assertEqual([r["function"]["name"] for r in requests[-1]["tools"]], ["ls", "write"])

    def test_anthropic(self):
        requests = self.exercise("claude", "anthropic-messages", supportsMidConvoToolChanges=True,
                                 supportsMidConvoEffort=True, forceAdaptiveThinking=True)
        self.assertEqual([r["name"] for r in requests[-1]["tools"]], ["read", "__pi_deferred_placeholder__"])
        self.assertEqual(requests[-1]["output_config"], {"effort": "low"})
        rows = requests[-1]["messages"]
        self.assertEqual([m["output_config"]["effort"] for m in rows if "output_config" in m],
                         ["high", "high", "low", "low", "medium"])
        changes = [b for m in rows if m["role"] == "system" for b in m["content"] if b["type"].startswith("tool_")]
        self.assertEqual([b["type"] for b in changes], ["tool_addition", "tool_removal", "tool_addition"])
        self.assertEqual(changes[1]["tool"]["name"], "read")


if __name__ == "__main__":
    unittest.main(verbosity=2)
