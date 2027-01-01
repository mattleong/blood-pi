"""Recorded-shape streaming tests for provider protocols against a loopback server."""

import json
import os
from pathlib import Path
import unittest

from cli import Harness


class Providers(Harness):
    def serve_model(self, server, request):
        server.send_response(200)
        server.send_header("Content-Type", "text/event-stream")
        server.end_headers()
        for event in self.events(len(self.requests)):
            name = event.get("type", "") if "messages" in server.path else ""
            server.event(event, name)

    def exercise(self, api, events, *, compat=None, reasoning=True):
        self.events = events
        model = {"id": "demo", "name": "Demo", "reasoning": reasoning, "input": ["text", "image"]}
        if compat:
            model["compat"] = compat
        config = {"baseUrl": self.url, "apiKey": "test-fixture", "api": api, "models": [model]}
        if api == "google-interactions":
            config["authHeader"] = True
            config["headers"] = {"X-Test-Client": "Bearer $INTERACTIONS_TOKEN", "X-Override": "before"}
            model["headers"] = {"X-Override": "after", "X-Test-Model": "${MODEL_SECRET}"}
            self.env.update(INTERACTIONS_TOKEN="client-value", MODEL_SECRET="model-value")
        self.provider(config)
        result = self.cli("--mode", "json", "--no-session", "--tools", "read", "--system-prompt",
                          "Test instructions", "Read note.txt")
        output = list(map(json.loads, result.stdout.splitlines()))
        if "VAMPYRE_CAPTURE" in os.environ:
            (Path(os.environ["VAMPYRE_CAPTURE"]) / f"{api}.json").write_text(
                json.dumps({"requests": self.requests, "events": output}, indent=2, ensure_ascii=False))
        messages = [e["message"] for e in output if e["type"] == "message_end"]
        self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "toolResult", "assistant"],
                         [m.get("errorMessage") for m in messages])
        self.assertEqual(messages[2]["stopReason"], "toolUse")
        self.assertEqual(messages[2]["content"][-1]["arguments"], {"path": "note.txt"})
        self.assertEqual(messages[3]["content"][0]["text"], "a note\n")
        self.assertEqual(messages[4]["stopReason"], "stop")
        self.assertEqual(messages[4]["content"][-1]["text"], "Done ✓")
        self.assertEqual(len(self.requests), 2)
        return messages

    def pi_messages(self, turn):
        yield {"type": "start"}
        usage = {"input": 60, "output": 20, "cacheRead": 0, "cacheWrite": 0, "totalTokens": 80,
                 "cost": {"input": 0.01, "output": 0.02, "cacheRead": 0, "cacheWrite": 0, "total": 0.03}}
        if turn == 1:
            yield {"type": "toolcall_start", "contentIndex": 0, "toolName": "read", "id": "call_1"}
            yield {"type": "toolcall_delta", "contentIndex": 0, "delta": '{"path":"note.txt"}'}
            yield {"type": "toolcall_end", "contentIndex": 0,
                   "toolCall": {"type": "toolCall", "name": "read", "id": "call_1", "arguments": {"path": "note.txt"}}}
        else:
            yield {"type": "text_start", "contentIndex": 0}
            yield {"type": "text_delta", "contentIndex": 0, "delta": "Done ✓"}
            yield {"type": "text_end", "contentIndex": 0, "content": "Done ✓", "contentSignature": "sig"}
        yield {"type": "done", "reason": "toolUse" if turn == 1 else "stop", "usage": usage,
               "responseId": f"pi-{turn}", "providerThinkingLevel": "low", "responseModel": "test-snapshot",
               "rewrite": {"policyId": "example", "policyVersion": 1, "changed": False, "tokenCountChange": 0,
                           "messageCountChange": 0, "systemPromptChanged": False}}

    def test_pi_messages(self):
        messages = self.exercise("pi-messages", self.pi_messages)
        path, headers, body = self.requests[-1]
        self.assertTrue(path.endswith("/messages"))
        self.assertEqual(body["options"]["reasoning"], "medium")
        self.assertEqual(body["context"]["messages"][0]["role"], "system")
        self.assertEqual(messages[2]["providerThinkingLevel"], "low")
        self.assertEqual(messages[-1]["content"][0]["textSignature"], "sig")
        self.assertEqual(messages[2]["diagnostics"][0]["type"], "pi_messages_rewrite")

    def interactions(self, turn):
        yield {"event_type": "interaction.start", "interaction": {"status": "in_progress"}}
        yield {"event_type": "step.start", "index": 4, "step": {"type": "thought", "signature": "prefix"}}
        yield {"event_type": "step.delta", "index": 4, "delta": {"type": "thought_summary",
               "content": {"type": "text", "text": "Checking"}}}
        yield {"event_type": "step.delta", "index": 4,
               "delta": {"type": "thought_signature", "signature": "-suffix"}}
        yield {"event_type": "step.stop", "index": 4}
        if turn == 1:
            yield {"event_type": "step.start", "index": 9, "step":
                   {"type": "function_call", "name": "read", "id": "call_1"}}
            for text in ['{"path":', '"note.txt"}']:
                yield {"event_type": "step.delta", "index": 9,
                       "delta": {"type": "arguments_delta", "arguments": text}}
        else:
            yield {"event_type": "step.start", "index": 9, "step": {"type": "model_output"}}
            yield {"event_type": "step.delta", "index": 9, "delta": {"type": "text", "text": "Done ✓"}}
        yield {"event_type": "step.stop", "index": 9}
        yield {"event_type": "interaction.completed",
               "interaction": {"id": f"run-{turn}", "status": "requires_action" if turn == 1 else "completed",
                               "usage": {"total_input_tokens": 111, "total_output_tokens": 7,
                                         "total_thought_tokens": 4, "total_cached_tokens": 11, "total_tokens": 122}}}

    def test_interactions(self):
        messages = self.exercise("google-interactions", self.interactions)
        path, headers, body = self.requests[-1]
        headers = {k.lower(): v for k, v in headers.items()}
        self.assertTrue(path.endswith("/interactions:createPerUserQuota"))
        self.assertEqual(headers["authorization"], "Bearer test-fixture")
        self.assertEqual(headers["x-test-client"], "Bearer client-value")
        self.assertEqual(headers["x-test-model"], "model-value")
        self.assertEqual(headers["x-override"], "after")
        self.assertEqual(body["generation_config"]["thinking_level"], "medium")
        self.assertEqual(body["input"][1]["signature"], "prefix-suffix")
        self.assertEqual(body["input"][-1]["result"], "a note\n")
        self.assertEqual(messages[2]["usage"]["output"], 11)
        self.assertNotIn("model-value", json.dumps(messages))

    def mistral(self, turn):
        def part(delta, finish=None, usage=None):
            result = {"id": f"resp_{turn}", "object": "chat.completion.chunk", "created": 1, "model": "demo",
                      "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
            if usage:
                result["usage"] = usage
            return result

        yield part({"role": "assistant", "content": ""})
        yield part({"content": [{"type": "thinking", "thinking": [{"type": "text", "text": "Look"}]}]})
        yield part({"content": ""})
        yield part({"content": [{"type": "thinking", "thinking": [{"type": "text", "text": " now."}]}]})
        if turn == 1:
            yield part({"content": [{"type": "text", "text": "Checking."}]})
            yield part({"tool_calls": [{"index": 0, "type": "function", "id": "read1note",
                       "function": {"name": "read", "arguments": '{"path":'}}]})
            yield part({"tool_calls": [{"index": 0, "function": {"arguments": '"note.txt"}'}}]})
        else:
            yield part({"content": "Done ✓"})
        yield part({}, "tool_calls" if turn == 1 else "stop",
                   {"prompt_tokens": 111, "completion_tokens": 19, "total_tokens": 130,
                    "prompt_tokens_details": {"cached_tokens": 11}})

    def test_mistral(self):
        messages = self.exercise("mistral-conversations", self.mistral)
        self.assertTrue(self.requests[0][0].endswith("/v1/chat/completions"))
        _, headers, body = self.requests[1]
        self.assertEqual(body["prompt_mode"], "reasoning")
        self.assertEqual({k.lower(): v for k, v in headers.items()}["x-affinity"], body["prompt_cache_key"])
        self.assertEqual(body["messages"][-2]["content"][0]["thinking"][0]["text"], "Look now.")
        self.assertEqual(body["messages"][-1]["tool_call_id"], "read1note")
        self.assertEqual(messages[2]["usage"]["input"], 100)

    def responses(self, turn):
        response = {"id": f"resp_{turn}", "model": "demo", "status": "in_progress"}
        yield {"type": "response.created", "response": response}
        if turn == 1:
            item = {"id": "fc_ONE", "call_id": "call_ONE", "type": "function_call", "name": "read",
                    "arguments": "", "status": "in_progress"}
            yield {"type": "response.output_item.added", "output_index": 0, "item": item}
            args = '{"path":"note.txt"}'
            for delta in [args[:8], args[8:]]:
                yield {"type": "response.function_call_arguments.delta", "output_index": 0, "delta": delta}
            yield {"type": "response.function_call_arguments.done", "output_index": 0, "arguments": args}
            item["arguments"] = args
        else:
            item = {"type": "message", "id": "msg_TWO", "role": "assistant", "content": [], "status": "in_progress"}
            yield {"type": "response.output_item.added", "output_index": 0, "item": item}
            yield {"type": "response.output_text.delta", "output_index": 0, "delta": "Done ✓"}
            item["content"] = [{"type": "output_text", "text": "Done ✓", "annotations": []}]
        item["status"] = "completed"
        yield {"type": "response.output_item.done", "output_index": 0, "item": item}
        response.update(status="completed", output=[item], usage={
            "input_tokens": 100, "input_tokens_details": {"cached_tokens": 40},
            "output_tokens": 9, "output_tokens_details": {"reasoning_tokens": 3}, "total_tokens": 109,
        })
        yield {"type": "response.completed", "response": response}

    def test_responses(self):
        messages = self.exercise("openai-responses", self.responses)
        self.assertEqual(messages[2]["content"][0]["id"], "call_ONE|fc_ONE")
        self.assertEqual(messages[4]["usage"]["cacheRead"], 40)
        self.assertEqual(messages[4]["usage"]["input"], 60)
        self.assertEqual(messages[4]["usage"]["reasoning"], 3)
        self.assertEqual(self.requests[0][0], "/v1/responses")
        items = self.requests[1][-1]["input"]
        self.assertEqual(items[-1], {"type": "function_call_output", "output": "a note\n", "call_id": "call_ONE"})

    def anthropic(self, turn):
        msg = {"id": f"msg_{turn}", "type": "message", "model": "demo", "role": "assistant",
               "content": [], "stop_reason": None, "usage": {"input_tokens": 60, "cache_read_input_tokens": 40,
                                                              "cache_creation_input_tokens": 10, "output_tokens": 1}}
        yield {"type": "message_start", "message": msg}
        if turn == 1:
            block = {"type": "tool_use", "id": "toolu_1", "name": "read", "input": {}}
            deltas = [{"type": "input_json_delta", "partial_json": v} for v in ['{"path":"note', '.txt"}']]
        else:
            block = {"type": "text", "text": ""}
            deltas = [{"type": "text_delta", "text": "Done ✓"}]
        yield {"type": "content_block_start", "index": 0, "content_block": block}
        for delta in deltas:
            yield {"type": "content_block_delta", "index": 0, "delta": delta}
        yield {"type": "content_block_stop", "index": 0}
        yield {"type": "message_delta", "delta": {"stop_reason": "tool_use" if turn == 1 else "end_turn"},
               "usage": {"output_tokens": 9}}
        yield {"type": "message_stop"}

    def test_anthropic(self):
        messages = self.exercise("anthropic-messages", self.anthropic)
        self.assertEqual(messages[4]["usage"]["totalTokens"], 119)
        request = self.requests[1][-1]
        self.assertEqual(request["messages"][-1]["content"][0]["type"], "tool_result")
        self.assertEqual(request["messages"][-1]["content"][0]["tool_use_id"], "toolu_1")

    def google(self, turn):
        part = {"text": "Done ✓"}
        if turn == 1:
            part = {"functionCall": {"name": "read", "args": {"path": "note.txt"}, "id": "g_1"},
                    "thoughtSignature": "c2ln"}
        yield {"candidates": [{"content": {"role": "model", "parts": [part]}, "finishReason": "STOP", "index": 0}],
               "modelVersion": "demo", "responseId": f"g_{turn}", "usageMetadata": {
                   "promptTokenCount": 100, "cachedContentTokenCount": 40, "candidatesTokenCount": 9,
                   "thoughtsTokenCount": 4, "totalTokenCount": 113,
               }}

    def test_google_budget(self):
        self.settings(dict(thinkingBudgets=dict(medium=3012)))
        self.exercise("google-generative-ai", self.google, compat={"requiresToolCallId": True})
        for _, _, body in self.requests:
            self.assertEqual(body["generationConfig"]["thinkingConfig"]["thinkingBudget"], 3012)

    def test_anthropic_budget(self):
        self.settings(dict(thinkingBudgets=dict(medium=3512)))
        self.exercise("anthropic-messages", self.anthropic)
        for _, _, body in self.requests:
            self.assertEqual(body["thinking"]["budget_tokens"], 3512)

    def test_google(self):
        messages = self.exercise("google-generative-ai", self.google, compat={"requiresToolCallId": True})
        self.assertEqual(messages[4]["usage"]["cacheRead"], 40)
        self.assertEqual(messages[4]["usage"]["input"], 60)
        self.assertEqual(messages[4]["usage"]["output"], 13)
        contents = self.requests[1][-1]["contents"]
        self.assertEqual(contents[-2]["parts"][-1]["thoughtSignature"], "c2ln")
        self.assertEqual(contents[-1]["parts"][0]["functionResponse"]["name"], "read")


if __name__ == "__main__":
    unittest.main(verbosity=2)
