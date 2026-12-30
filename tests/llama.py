"""Exercise the bundled router manager without llama.cpp, GGUFs, or network accounts."""

import http.server
import json
import threading
import time
import unittest
from urllib.parse import parse_qs, urlparse

from cli import Harness, Model
import terminal


class Router(Model):
    def respond_json(self, data):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        owner = self.server.owner
        owner.reads.append((self.path, self.headers.get("authorization")))
        url = urlparse(self.path)
        if url.path == "/models/sse":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.event({"model": "blue", "event": "status_change",
                        "data": {"progress": {"stage": "load_tensors", "value": .3}}})
            owner.release.wait(4)
        elif url.path == "/models":
            self.respond_json({"data": list(owner.models.values())})
        elif url.path == "/props":
            model = parse_qs(url.query).get("model", [""])[0]
            if model == "tiny":
                self.respond_json({"chat_template_caps": {"reasoning_effort_levels": ["medium", "high", "none"]}})
            elif model:
                self.respond_json({"chat_template": "{% if enable_thinking %}"})
            else:
                self.respond_json({"models_autoload": True})
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path == "/v1/chat/completions":
            return super().do_POST()
        owner = self.server.owner
        model = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["model"]
        owner.changes.append((self.path, model))
        if self.path == "/models/load" and model == "blue":
            status = owner.target.copy()
        else:
            status = {"value": "loaded" if self.path == "/models/load" else "unloaded"}
        owner.models[model]["status"].update(status)
        self.respond_json({"success": True})


class LlamaTests(Harness):
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        self.target = {"value": "loaded"}
        self.changes = []
        self.reads = []
        self.models = {
            "tiny": {"id": "tiny", "source": "preset", "status": {
                "value": "loaded", "args": ["-c", "8192", "--hf-repo", "lab/tiny"]},
                "architecture": {"input_modalities": ["text", "image"]}},
            "blue": {"id": "blue", "status": {"value": "unloaded"}, "context_length": 65536},
            "lab/tiny:Q4": {"id": "lab/tiny:Q4", "source": "cache", "status": {"value": "unloaded"}},
            "choice": {"id": "choice", "status": {"value": "unloaded"},
                       "architecture": {"output_modalities": ["decisions"], "input_modalities": ["image"]}},
            "broken": {"id": "broken", "status": {"value": "unloaded", "failed": True}},
        }
        self.cache = self.agent / "models-store.json"
        self.cache.write_text('{"other":{"models":[]}}')
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Router)
        server.owner = self
        threading.Thread(target=server.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.root = f"http://127.0.0.1:{server.server_port}"
        self.env.update(LLAMA_BASE_URL=self.root + "/v1/?ignore=1#test", LLAMA_API_KEY="test-fixture")

    def open_picker(self, tty):
        tty.send("/llama\r")
        tty.wait("llama.cpp models")
        tty.wait("Download model")

    def close_picker(self, tty):
        tty.send("\x1b")
        time.sleep(.15)

    def test_discovery_cache_and_prompt(self):
        self.assertNotIn("tiny", self.cli("--list-models").stdout)
        self.assertFalse(self.reads)
        with self.terminal("--approve") as tty:
            self.open_picker(tty)
            self.close_picker(tty)
            tty.send("/model llama.cpp/tiny\r")
            tty.wait("Model: tiny")
        store = json.loads(self.cache.read_text())
        self.assertEqual(store["other"], {"models": []})
        self.assertNotIn("test-fixture", self.cache.read_text())
        models = store["llama.cpp"]["models"]
        chats = {m["id"]: m for m in models if m.get("type", "chat") == "chat"}
        classifiers = {m["id"]: m for m in models if m.get("type") == "classifier"}
        self.assertEqual(set(chats), {"tiny", "blue", "lab/tiny:Q4"})
        self.assertEqual(chats["tiny"]["contextWindow"], 8192)
        self.assertEqual(chats["tiny"]["baseUrl"], self.root + "/v1")
        self.assertEqual(chats["tiny"]["thinkingLevelMap"]["off"], "none")
        self.assertEqual(chats["lab/tiny:Q4"]["rank"], 2)
        self.assertEqual(chats["blue"]["maxTokens"], 65536)
        self.assertEqual(classifiers["choice"]["api"], "typesafe-system-one")
        self.assertEqual(classifiers["choice"]["input"], ["text", "image"])
        self.assertEqual(classifiers["tiny"]["api"], "llama-cpp-classify")
        self.assertEqual(classifiers["tiny"]["baseUrl"], self.root)
        self.assertIn(("/props?model=tiny&autoload=false", "Bearer test-fixture"), self.reads)
        self.assertFalse(any("model=blue" in path for path, _ in self.reads))
        self.reads.clear()
        self.assertIn("tiny", self.cli("--list-models").stdout)
        self.assertNotIn("tiny", self.cli("--no-extensions", "--list-models").stdout)
        chats["tiny"]["baseUrl"] = "http://127.0.0.1:1/v1"
        self.cache.write_text(json.dumps(store))
        self.assertEqual(self.cli("--model", "llama.cpp/tiny:high", "-p", "--no-session", "Hello").stdout, "Done ✓\n")
        self.assertFalse(self.reads)
        body = self.requests[-1][-1]
        self.assertEqual(body["chat_template_kwargs"], {"enable_thinking": True, "reasoning_effort": "high"})
        self.assertNotIn("reasoning_effort", body)
        self.assertIn("max_tokens", body)
        self.assertNotIn("store", body)

    def test_change_and_unload(self):
        with self.terminal("--approve") as tty:
            self.open_picker(tty)
            tty.send("blue\r")
            tty.wait("Keep loaded and load")
            tty.send("\r")
            tty.wait("Loaded blue")
            tty.wait("llama.cpp models")
            tty.send("blue\r")
            tty.wait("Unload model?")
            tty.send("\r")
            tty.wait("Unloaded blue")
            tty.wait("llama.cpp models")
            self.close_picker(tty)
        self.assertEqual(self.changes, [("/models/unload", "tiny"), ("/models/load", "blue"),
                                        ("/models/unload", "blue")])
        cached = json.loads(self.cache.read_text())["llama.cpp"]["models"]
        self.assertTrue(next(m for m in cached if m["id"] == "blue")["reasoning"])

    def test_restore_after_load_failure(self):
        self.target = {"value": "unloaded", "failed": True, "exit_code": 42}
        with self.terminal("--approve") as tty:
            self.open_picker(tty)
            tty.send("blue\r")
            tty.wait("Keep loaded and load")
            tty.send("\r")
            tty.wait("Restoring previously loaded models")
            tty.wait("Model exited with code 42")
            tty.wait("llama.cpp models")
            self.close_picker(tty)
        self.assertEqual(self.changes[-1], ("/models/load", "tiny"))
        self.assertEqual(self.models["tiny"]["status"]["value"], "loaded")

    def test_cancel_is_local_and_unloads_target(self):
        self.target = {"value": "loading"}
        with self.terminal("--approve") as tty:
            self.open_picker(tty)
            tty.send("blue\r")
            tty.wait("Keep loaded and load")
            tty.send("\x1b[B\r")
            tty.wait("Loading load tensors")
            # The progress message runs in the live composer. Normal alone
            # must not interrupt it and confirmation still gates unloading.
            tty.send("\x1b[27u")
            tty.wait_frame("Space actions")
            self.assertNotIn("Stop loading?", tty.painted_rows())
            self.assertEqual(self.changes, [("/models/load", "blue")])
            tty.send("\x1b[27u")
            tty.wait("Stop loading?")
            tty.send("\r")
            tty.wait("llama.cpp models")
            self.close_picker(tty)
        self.assertEqual(self.changes, [("/models/load", "blue"), ("/models/unload", "blue")])

    def test_login_without_api_key(self):
        self.env.pop("LLAMA_BASE_URL")
        self.env.pop("LLAMA_API_KEY")
        with self.terminal("--approve") as tty:
            tty.send("/login llama.cpp\r")
            tty.wait("llama.cpp server URL")
            tty.send(self.root + "/v1/\r")
            tty.wait("API key (optional)")
            tty.send("\r")
            tty.wait("Saved API key for llama.cpp")
        auth = json.loads((self.agent / "auth.json").read_text())
        self.assertEqual(auth["llama.cpp"], {"type": "api_key", "env": {"LLAMA_BASE_URL": self.root}})
        self.assertIsNone(self.reads[0][1])
        self.assertIn("tiny", self.cli("--list-models").stdout)


if __name__ == "__main__":
    unittest.main()
