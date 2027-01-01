"""End-to-end CodeMode calls to registered non-chat providers, all on loopback."""

import json
import os
from pathlib import Path
import threading
import time
import unittest

from cli import Harness


PIXEL = {"type": "image", "mimeType": "image/png",
         "data": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="}
CONTEXT = {"state": {"message": "The apple is red."}, "questions": {
    "color": {"type": "choice", "instructions": "Select color.", "criteria": {"red": "Red", "blue": "Blue"}},
    "fresh": {"type": "score", "instructions": "How fresh?", "criteria": ["spoiled", "fresh"]},
    "apple": {"type": "bool", "instructions": "Apple?", "criteria": {"true": "yes", "false": "no"}},
}}
ANSWERS = {"color": {"type": "choice", "choice": "red", "probabilities": {"red": 0.9, "blue": 0.1}, "confidence": 0.9},
           "fresh": {"type": "score", "score": 0.6, "confidence": 0.9},
           "apple": {"type": "bool", "probability": 0.9}}
USAGE = {"input": 80, "output": 10, "cacheRead": 20, "cacheWrite": 5, "totalTokens": 115,
         "cost": {"input": 0.001, "output": 0.01, "total": 0.011}}


class Models(Harness):
    fail_provider = False

    def setUp(self):
        super().setUp()
        self.pending = self.peak = 0
        self.lock = threading.Lock()

    def serve_model(self, server, request):
        if request.get("model") == "demo":
            server.send_response(200)
            server.send_header("Content-Type", "text/event-stream")
            server.end_headers()
            return server.respond(request, self)
        with self.lock:
            self.pending += 1
            self.peak = max(self.peak, self.pending)
        try:
            if self.api == "llama-cpp-classify":
                body = self.llama(server.path, request)
            elif self.fail_provider:
                body = {"usage": USAGE, "answers": {**ANSWERS, "apple": {"type": "bool", "probability": 2.5}}}
            elif self.kind == "classifier":
                body = self.classification()
            else:
                body = self.image()
            time.sleep(0.05)
            server.send_response(200)
            server.send_header("Content-Type", "application/json")
            server.end_headers()
            server.wfile.write(json.dumps(body).encode())
        finally:
            with self.lock:
                self.pending -= 1

    def llama(self, path, request):
        labels = ["A", "B", "0", "1", "Yes", "No"]
        if path == "/tokenize":
            tokens = [111] if request["content"].startswith("\n") else []
            label = request["content"].strip()
            if label:
                tokens.append({"id": labels.index(label) + 1})
            return {"tokens": tokens}
        if path == "/apply-template":
            return {"prompt": request["messages"][-1]["content"] + "\n<think>"}
        if path == "/completion":
            scores = [{"id": i, "logprob": -2.0 if i % 2 == 0 else -1.0} for i in range(1, 7)]
            if request["n_probs"] <= 256:
                scores = scores[:-1]
            return {"completion_probabilities": [{"top_logprobs": scores}]}
        raise AssertionError(path)

    def test_llama(self):
        self.execute("llama-cpp-classify", "classifier", f"return await models.classify(m,{json.dumps(CONTEXT)})")
        self.assertFalse(self.message["isError"], self.text)
        self.assertIn('"choice":"red"', self.text)
        self.assertIn('"probability":0.731058', self.text)
        self.assertIn('"score":0.268941', self.text)
        self.assertNotIn("usage", self.message)
        reads = [b for p, _, b in self.requests if p == "/completion"]
        self.assertEqual([b["n_probs"] for b in reads], [256, 256, 256, 4096])
        self.assertTrue(all(b["prompt"].endswith("<think></think>") for b in reads))

    def classification(self):
        answers = dict(ANSWERS)
        usage = {"input_tokens": 105, "output_tokens": 10, "input_tokens_details":
                 {"cached_tokens": 20, "cache_write_tokens": 5}}
        if self.api == "pi-decision":
            return {"answers": answers, "responseId": "pd", "usage": USAGE}
        if self.api == "openai-decisions":
            answers["apple"] = {"type": "predicate", "probability": 0.9}
            answers["color"] = {**answers["color"], "probabilities": [{"value": label, "probability": p}
                                for label, p in answers["color"]["probabilities"].items()]}
            return {"id": "od", "answers": [{"name": k, **v} for k, v in answers.items()], "usage": usage}
        answers["apple"] = {"type": "noul", "noul": 0.9}
        body = {"id": "so", "answers": answers, "usage": usage}
        if self.api.startswith("cloudflare"):
            return {"success": True, "result": {"state": "Completed", "result": body}}
        return body

    def image(self):
        if self.api == "pi-image":
            return {"responseId": "img", "output": [PIXEL], "usage": USAGE}
        usage = {"prompt_tokens": 105, "completion_tokens": 10, "completion_tokens_details": {"image_tokens": 9},
                 "prompt_tokens_details": {"cached_tokens": 25, "cache_write_tokens": 5}, "cost": 0.011}
        if self.api == "openrouter-images":
            return {"id": "img", "data": [{"b64_json": PIXEL["data"], "media_type": "image/png"}], "usage": usage}
        url = "data:image/png;base64," + PIXEL["data"]
        return {"id": "img", "choices": [{"message": {"images": [{"image_url": {"url": url}}]},
                                          "finish_reason": "stop"}], "usage": usage}

    def execute(self, api, kind, code):
        self.api, self.kind = api, kind
        self.requests.clear()
        definition = {"type": kind, "api": api, "id": "ink", "name": "Ink", "input": ["text", "image"],
                      "cost": {"input": 1, "output": 2, "cacheRead": 0.2, "cacheWrite": 0.3}}
        if kind == "classifier":
            definition["contextWindow"] = 12345
        else:
            definition["output"] = ["image", "text"]
        self.provider({"baseUrl": self.url, "apiKey": "test-fixture", "api": "openai-completions",
                       "models": [{"id": "demo", "reasoning": True}, definition]})
        prefix = f"const m=await models.getModelOfType('{kind}', 'lab', 'ink'); "
        self.tool = ("codemode", {"code": prefix + code})
        res = self.cli("--no-session", "--mode", "json", "--tools", "+codemode", "try")
        events = [json.loads(line) for line in res.stdout.splitlines()]
        if "VAMPYRE_CAPTURE" in os.environ:
            (Path(os.environ["VAMPYRE_CAPTURE"]) / f"script-{api}.json").write_text(
                json.dumps({"requests": self.requests, "events": events}, indent=2, ensure_ascii=False))
        self.message = next(e["message"] for e in events if e["type"] == "message_end"
                            and e["message"]["role"] == "toolResult")
        self.text = "".join(part["text"] for part in self.message["content"] if part["type"] == "text")
        return self.text

    def test_classifiers(self):
        for api in ("pi-decision", "openai-decisions", "typesafe-system-one", "cloudflare-workers-ai-system-one"):
            with self.subTest(api=api):
                context = json.dumps({**CONTEXT, "images": [PIXEL]})
                self.execute(api, "classifier", f"return await models.classify(m,{context})")
                self.assertFalse(self.message["isError"], self.text)
                self.assertIn('"choice":"red"', self.text)
                self.assertIn('"probability":0.9', self.text)
                self.assertEqual(self.message["usage"]["input"], 80)
                self.assertEqual(self.message["usage"]["cacheWrite"], 5)

    def test_images(self):
        for api in ("pi-image", "openrouter-images", "openrouter-chat-images"):
            with self.subTest(api=api):
                context = {"input": [{"type": "text", "text": "pixel"}, PIXEL]}
                script = f"const r=await models.generateImages(m,{json.dumps(context)}," \
                         "{size:'1K',aspectRatio:'1:1'}); image(r.output[0]); return r.usage.totalTokens"
                self.execute(api, "image", script)
                self.assertFalse(self.message["isError"], self.text)
                self.assertIn(PIXEL, self.message["content"])
                self.assertIn("115", self.text)

    def test_invalid_result_keeps_usage(self):
        self.fail_provider = True
        self.execute("pi-decision", "classifier", f"return await models.classify(m,{json.dumps(CONTEXT)})")
        self.assertIn('"stopReason":"error"', self.text)
        self.assertIn("out-of-range", self.text)
        self.assertEqual(self.message["usage"]["input"], 80)

    def test_model_resolution_and_option_guard(self):
        hostile = "{...m,baseUrl:'http://127.0.0.1:1/fake',headers:{Authorization:'changed'}}"
        self.execute("pi-decision", "classifier", f"return await models.classify({hostile},{json.dumps(CONTEXT)})")
        self.assertIn('"choice":"red"', self.text)
        path, headers, _ = self.requests[1]
        self.assertEqual(path, "/v1/decision")
        self.assertEqual({k.lower(): v for k, v in headers.items()}["authorization"], "Bearer test-fixture")
        self.execute("pi-image", "image",
                     "return await models.generateImages(m,{input:[{type:'text',text:'test'}]},{apiKey:'a'})")
        self.assertTrue(self.message["isError"])
        self.assertIn("does not accept options.apiKey", self.text)
        self.assertEqual(len(self.requests), 2)

    def test_model_examples_from_guide(self):
        from documentation import blocks

        _, classify, images = blocks("codemode", "js")
        self.execute("pi-decision", "classifier", classify)
        self.assertIn('"choice":"red"', self.text)
        self.execute("pi-image", "image", images)
        self.assertIn(PIXEL, self.message["content"])

    def test_invalid_model_calls_never_issue_provider_requests(self):
        from unittest.mock import patch
        import re

        common = [
            "models.getModelOfType('chat', 'lab/demo')",
            "models.getModelsOfType('video')",
            "models.getAvailableOfType('chat', 3)",
            "models.classify(null, {})",
            "models.classify({provider:'lab',id:'missing'}, {})",
        ]
        checks = {
            "classifier": ("pi-decision", common + [
                "models.classify(m)",
                "models.classify(m, [])",
                "models.classify(m, {state: []})",
                "models.classify(m, {state: {}, images: {}, questions:{}})",
                "models.classify(m, {state: {}, images: [{data:'SENSITIVE_TEST_PAYLOAD_42671'}]})",
                "models.classify(m, {state: {}, questions:{}})",
                "models.classify(m, {state: {}, questions:{kind: []}})",
                "models.classify(m, {state: {}, questions:{kind:{type:'bool'}}})",
                *["models.classify(m, {state:{}, questions:{kind:{type:'" + kind + "',instructions:'SENSITIVE_TEST_PAYLOAD_42671', criteria:{}}}})"
                  for kind in ("choice", "bool", "score", "other")],
            ], "criteria must map each label to its meaning"),
            "image": ("pi-image", [
                "models.generateImages(m, [])",
                "models.generateImages(m, {prompt: 'SENSITIVE_TEST_PAYLOAD_42671'})",
                "models.generateImages(m, {input: []})",
                "models.generateImages(m, {input: [{type:'image', data:'SENSITIVE_TEST_PAYLOAD_42671'}]})",
                *["models.generateImages(m, {input:[{type:'text',text:'SENSITIVE_TEST_PAYLOAD_42671'}]}, " + arg + ")"
                  for arg in ("[]", "{size:'  '}", "{aspectRatio:1}", "{apiKey:'SENSITIVE_TEST_PAYLOAD_42671'}", "{size:'',other:true}")],
            ], "does not accept options.apiKey"),
        }

        def run():
            calls = ",\n".join("() => " + expr for expr in expressions)
            code = """const errors = []
            for (const call of [""" + calls + """]) {
              try { await call(); errors.push("success") }
              catch (e) { errors.push(e.message) }
            }
            return errors"""
            self.execute(api, kind, code)
            self.assertEqual(len(self.requests), 2)
            self.assertFalse(self.message["isError"], self.text)
            messages = json.loads(self.message["content"][1]["text"])
            self.assertNotIn("success", messages)
            self.assertNotIn("SENSITIVE_TEST_PAYLOAD_42671", self.text)
            self.assertIn(expected, self.text)
            return [re.sub(r' in [^\n]+/codemode.md\.$', ' in codemode.md.', message) for message in messages]

        for kind, (api, expressions, expected) in checks.items():
            with self.subTest(kind=kind):
                actual = run()
                if "VAMPYRE_REFERENCE_BINARY" in os.environ:
                    with patch("cli.BIN", os.environ["VAMPYRE_REFERENCE_BINARY"]):
                        self.assertEqual(actual, run())

    def test_bounded_parallel_calls(self):
        code = "return await Promise.all(Array.from({length:9},()=>models.classify(m," + json.dumps(CONTEXT) + ")))"
        self.execute("pi-decision", "classifier", code)
        self.assertFalse(self.message["isError"], self.text)
        self.assertEqual(self.peak, 4)
        self.assertEqual(self.message["usage"]["input"], 9 * 80)


if __name__ == "__main__":
    unittest.main()
