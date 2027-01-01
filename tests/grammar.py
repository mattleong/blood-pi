"""Custom tool streaming, strict JSON-schema projection and replay."""

import json
import os
from pathlib import Path
import unittest

from cli import Harness
import providers


class Grammar(Harness):
    pi_compat = True

    code = 'const msg = "a\\\\π"\nreturn msg + " ✓"'
    broken = False
    incomplete = False

    def serve_model(self, server, request):
        server.send_response(200)
        server.send_header("Content-Type", "text/event-stream")
        server.end_headers()
        first = len(self.requests) == 1
        if self.chat:
            server.chunk({"role": "assistant", "content": ""})
            if first:
                server.chunk({"tool_calls": [{"index": 0, "id": "call_ONE", "type": "custom",
                                              "custom": {"name": "codemode", "input": ""}}]})
                for part in (self.code[:14], self.code[14:]):
                    server.chunk({"tool_calls": [{"index": 0, "custom": {"input": part}}]})
                server.chunk({}, "tool_calls")
            else:
                server.chunk({"content": "Done ✓"})
                server.chunk({}, "stop")
            server.wfile.write(b"data: [DONE]\r\n\r\n")
        elif first:
            item = {"type": "custom_tool_call", "call_id": "call_ONE", "id": "ctc_111", "name": "codemode",
                    "status": "in_progress", "input": ""}
            response = {"id": "r1", "model": "demo", "status": "in_progress"}
            server.event({"type": "response.created", "response": response})
            server.event({"type": "response.output_item.added", "output_index": 0, "item": item})
            for part in (self.code[:14], self.code[14:-4]):
                server.event({"type": "response.custom_tool_call_input.delta", "output_index": 0, "delta": part})
            item.update(input="bad" if self.broken else self.code, status="completed")
            server.event({"type": "response.custom_tool_call_input.done", "output_index": 0, "input": item["input"]})
            if not self.incomplete:
                server.event({"type": "response.output_item.done", "output_index": 0, "item": item})
            response.update(output=[item], status="completed")
            server.event({"type": "response.completed", "response": response})
        else:
            for event in providers.Providers.responses(self, 2):
                server.event(event)

    def run_case(self, chat):
        self.chat = chat
        api = "openai-completions" if chat else "openai-responses"
        self.provider({"baseUrl": self.url, "api": api, "apiKey": "test-fixture", "models": [
            {"id": "demo", "compat": {"supportsOpenAIGrammarTools": True, "supportsStrictMode": True}},
        ]})
        result = self.cli("--no-session", "--mode", "json", "--tools", "+codemode",
                          "--system-prompt", "Test instructions", "Run some code")
        events = [json.loads(line) for line in result.stdout.splitlines()]
        if "VAMPYRE_CAPTURE" in os.environ and not self.broken and not self.incomplete:
            (Path(os.environ["VAMPYRE_CAPTURE"]) / f"grammar-{api}.json").write_text(
                json.dumps({"requests": self.requests, "events": events}, ensure_ascii=False))
        if self.broken or self.incomplete:
            self.assertEqual(len(self.requests), 1)
            self.assertFalse(any(e["type"] == "tool_execution_start" for e in events))
            self.assertIn("unfinished tool call" if self.incomplete else "non-monotonically", result.stdout)
            return
        self.assertEqual(len(self.requests), 2)
        tools = self.requests[0][-1]["tools"]
        read = tools[0]["function"] if chat else tools[0]
        self.assertTrue(read["strict"])
        self.assertFalse(read["parameters"]["additionalProperties"])
        self.assertEqual(read["parameters"]["properties"]["limit"]["anyOf"][1], {"type": "null"})
        self.assertEqual(tools[-1]["type"], "custom")
        definition = tools[-1]["custom"] if chat else tools[-1]
        grammar = definition["format"]["grammar"] if chat else definition["format"]
        self.assertEqual(grammar["syntax"], "lark")
        self.assertIn("options_source", grammar["definition"])
        deltas = [event["assistantMessageEvent"]["delta"] for event in events
                  if event["type"] == "message_update" and event["assistantMessageEvent"]["type"] == "toolcall_delta"]
        self.assertEqual(json.loads("".join(deltas)), {"code": self.code})
        invocation = next(e for e in events if e["type"] == "tool_execution_start")
        self.assertEqual(invocation["args"], {"code": self.code})
        done = next(e for e in events if e["type"] == "tool_execution_end")
        self.assertFalse(done["isError"], done)
        self.assertIn("a\\π ✓", done["result"]["content"][-1]["text"])
        second = self.requests[1][-1]
        if chat:
            replay = second["messages"][-2]["tool_calls"][0]
            self.assertEqual(replay, {"type": "custom", "id": "call_ONE",
                                      "custom": {"name": "codemode", "input": self.code}})
        else:
            replay = second["input"][-2]
            self.assertEqual(replay["id"], "ctc_111")
            self.assertEqual((replay["type"], replay["input"]), ("custom_tool_call", self.code))
            self.assertEqual(second["input"][-1]["type"], "custom_tool_call_output")

    def test_chat(self):
        self.run_case(True)

    def test_responses(self):
        self.run_case(False)

    def test_unfinished_call(self):
        self.incomplete = True
        self.run_case(False)

    def test_reject_changed_source(self):
        self.broken = True
        self.run_case(False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
