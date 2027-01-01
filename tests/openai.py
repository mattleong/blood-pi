"""Better OpenAI through isolated model, RPC, CodeMode, and HTTPS fixtures."""
import base64
import json
from pathlib import Path
import threading
import time
import unittest

import providers
import terminal

from fixtures.oauth import mock_tls
from models import PIXEL
from native import Native


def sse(*records):
    return b"".join(b"data: " + json.dumps(item).encode() + b"\r\n\r\n" for item in records)


def completion(output=(), **extra):
    return sse({"type": "response.completed", "response": {
        "id": "resp-test", "output": list(output), "status": "completed", **extra}})


def image(data=PIXEL["data"]):
    return sse({"type": "response.image_generation_call.partial_image", "partial_image_b64": "partial"},
               {"type": "response.output_item.done", "item": {"type": "image_generation_call",
                "id": "../../untrusted", "status": "completed", "revised_prompt": "revised", "result": data}})


class OpenAI(Native):
    terminal = terminal.TerminalTests.terminal

    def subscribe(self, reply=None):
        self.received = []
        self.reply = reply or image()

        def serve(method, headers, path, body):
            self.received.append((method, headers, path, json.loads(body) if body else None))
            return (200, self.reply) if not callable(self.reply) else self.reply(method, path)

        mock_tls(self, ["chatgpt.com"], serve)
        self.account = {"type": "oauth", "access": "test-access", "accountId": "test-acct",
                        "refresh": "not-for-requests", "expires": 4000000000000}
        (self.agent / "auth.json").write_text(json.dumps({"openai-codex": self.account}))

    def provider_fixture(self):
        model_path = self.agent / "models.json"
        config = json.loads(model_path.read_text())
        config["providers"]["openai"] = {"baseUrl": self.url, "apiKey": "fixture", "api": "openai-completions",
                                         "models": [{"id": "custom", "name": "Custom"}]}
        model_path.write_text(json.dumps(config))

    def command(self, r, text):
        r.events.clear()
        r.call("prompt", message="/openai " + text)
        notices = [e["message"] for e in r.events if e.get("method") == "notify"]
        self.assertTrue(notices, [e["type"] for e in r.events])
        return notices[-1]

    def test_flags_persist_and_pause(self):
        self.provider_fixture()
        path = self.configure("better-openai", {"unknown": True})
        args = ["--model", "openai/custom", "-p", "--no-session"]
        self.cli(*args, "--fast", "run")
        self.assertEqual(self.requests[-1][2]["service_tier"], "priority")
        self.assertEqual(json.loads(path.read_text()), {"unknown": True, "desiredActive": True})
        self.cli(*args, "repeat")
        self.assertEqual(self.requests[-1][2]["service_tier"], "priority")
        self.cli(*args, "--ultrafast", "--fast", "go")
        self.assertNotIn("service_tier", self.requests[-1][2])
        self.assertEqual(json.loads(path.read_text())["desiredActive"], "ultrafast")
        self.cli(*args, "--no-plugin", "better-openai", "--fast", "skip")
        self.assertNotIn("service_tier", self.requests[-1][2])
        self.assertEqual(json.loads(path.read_text())["desiredActive"], "ultrafast")

    def test_settings_scope_persistence_and_contributions(self):
        base = self.configure("better-openai", {"persistState": False, "image": {"defaultSave": "none"}})
        override = self.configure("better-openai", {"image": {"outputFormat": "webp", "extra": 7}}, True)
        with self.rpc("--approve") as r:
            self.assertIn("paused", self.command(r, "fast"))
            self.assertNotIn("desiredActive", json.loads(override.read_text()))
            self.command(r, "settings image.enabled off")
            self.command(r, "settings usage.refreshIntervalMs 1m 20s")
            status = self.command(r, "settings status")
            for token in ("1m 20s", "(image.enabled)  off", "(image.defaultSave)  none", "(image.outputFormat)  webp",
                          "Current model: lab/demo", "Service tier: none (priority paused)", "Model eligible: no"):
                self.assertIn(token, status)
            self.command(r, "settings persistState on")
            self.command(r, "ultrafast")
            r.call("prompt", message="Hello")
            self.settled(r)
        self.assertNotIn("openai_image", [t["function"]["name"] for t in self.requests[-1][2]["tools"]])
        self.assertEqual(json.loads(override.read_text()), {"image": {"enabled": False, "outputFormat": "webp", "extra": 7},
                         "persistState": True, "usage": {"refreshIntervalMs": 80000}, "desiredActive": "ultrafast"})
        self.assertIs(json.loads(base.read_text())["persistState"], False)

    def test_usage_command_skips_other_models_and_distinguishes_rejections(self):
        self.subscribe(lambda *_: (403, {"error": "not-for-display"}))
        with self.rpc() as r:
            self.assertEqual(self.command(r, "usage"), "Switch to an OpenAI subscription model to see usage")
            self.assertFalse(self.received)
            self.assertEqual(next(e["notifyType"] for e in r.events if e.get("method") == "notify"), "info")
        with self.rpc("--model", "openai-codex/gpt-6.2-sol") as r:
            text = self.command(r, "usage")
            self.assertIn("Usage unavailable", text)
            self.assertIn("403", text)
            self.assertNotIn("not-for-display", text)
            self.assertEqual(next(e["notifyType"] for e in r.events if e.get("method") == "notify"), "warning")
        self.assertEqual(len(self.received), 1)

    def test_usage_command_reads_and_formats_subscription(self):
        self.subscribe({"rate_limit": {"primary_window": {"used_percent": 22, "reset_after_seconds": 60},
                                       "secondary_window": {"used_percent": 90}}})
        with self.rpc("--model", "openai-codex/gpt-6.2-sol") as r:
            text = self.command(r, "usage")
            self.assertIn("5-hour  78% left · resets", text)
            self.assertIn("7-day   10% left", text)
            self.reply = {"rate_limit": {"primary_window": {"used_percent": 52}}}
            text = self.command(r, "usage")
            self.assertIn("5-hour  not reported", text)
            self.assertIn("7-day   48% left", text)
        method, headers, endpoint, body = self.received[0]
        self.assertEqual((method, endpoint, body), ("GET", "/backend-api/wham/usage", None))
        self.assertEqual(headers["authorization"], "Bearer test-access")
        self.assertEqual(headers["chatgpt-account-id"], "test-acct")
        self.assertEqual(len(self.received), 2)
        self.assertFalse(self.requests)

    def test_single_line_keeps_subscription_windows_in_the_context_details(self):
        from interaction import click, row_of

        self.subscribe({"rate_limit": {"primary_window": {"used_percent": 28},
                                       "secondary_window": {"used_percent": 15}}})
        self.env.pop("VAMPYRE_OFFLINE")
        self.env.update(TERM_PROGRAM="Rex")
        self.configure("cosmic-ui", {"footer": {"layout": "single"}})
        with self.terminal("--no-session", "--approve", model="openai-codex/gpt-6.3-astra", columns=80) as tty:
            tty.wait("Astra 6.3 · OpenAI Codex")
            tty.until(lambda: bool(self.received), "local subscription refresh", timeout=3)
            row = row_of(tty, "ctx 0%")
            self.assertNotIn(b"72%", tty.log)
            tty.send(click(77, row))
            tty.wait("Context window")
            tty.wait("5h 72% left")
            tty.wait("7d 85% left")
            self.assertEqual(len(self.received), 1)

    def test_automatic_refresh_does_not_block_typing(self):
        def slow(method, path):
            self.request_started.set()
            self.release.wait(5)
            return 200, {"rate_limit": {"primary_window": {"used_percent": 40}}}

        self.subscribe(slow)
        self.env.pop("VAMPYRE_OFFLINE")
        with self.terminal("--model", "openai-codex/gpt-6.2-sol", "--no-session", "--approve") as tty:
            self.assertTrue(self.request_started.wait(3))
            tty.send("pending input")
            tty.wait("pending input", timeout=1)
            self.assertFalse(self.release.is_set())
            self.release.set()
            tty.wait("7d ━━━━━━╸─── 60% left")
            self.assertEqual(len(self.received), 1)
            self.assertNotIn(b"test-access", tty.log)
            tty.send("\x03")
            tty.send("\x04")

    def test_hidden_usage_skips_automatic_work_and_discards_late_readings(self):
        def slow(method, path):
            if len(self.received) == 1:
                self.request_started.set()
                self.release.wait(5)
                return 200, {"rate_limit": {"primary_window": {"used_percent": 7}}}
            return 200, {"rate_limit": {"primary_window": {"used_percent": 58}}}

        self.subscribe(slow)
        path = self.configure("cosmic-ui", {"footer": {"hidden": ["openai.usage"]}})
        self.env.pop("VAMPYRE_OFFLINE")
        with self.terminal("--no-session", "--approve", model="openai-codex/gpt-6.2-sol") as tty:
            self.assertFalse(self.request_started.wait(.3))
            tty.send("/cosmic-ui settings openai.usage auto\r")
            tty.until(self.request_started.is_set, "automatic usage request", timeout=3)
            tty.send("/cosmic-ui settings openai.usage off\r")
            tty.until(lambda: "openai.usage" in json.loads(path.read_text()).get("footer", {}).get("hidden", []), "usage hidden")
            self.release.set()
            tty.send("/cosmic-ui settings openai.usage auto\r")
            tty.wait("7d ━━━━╸───── 42% left")
            self.assertNotIn("footer", json.loads(path.read_text()))
            self.assertNotIn(b"93% left", tty.log)
            self.assertEqual(len(self.received), 2)

    def test_usage_staleness_and_recovery_with_local_reformat(self):
        self.subscribe({"rate_limit": {"primary_window": {"used_percent": 13, "reset_after_seconds": 60}}})
        self.env.pop("VAMPYRE_OFFLINE")
        with self.terminal("--no-session", "--approve", model="openai-codex/gpt-6.2-sol") as tty:
            tty.wait("7d ━━━━━━━━╸─ 87% left")
            tty.send("/openai settings usage.showResetTimes off\r")
            tty.wait("Saved Usage reset times")
            self.assertEqual(len(self.received), 1)
            self.reply = lambda *_: (503, {"error": "not-for-display"})
            tty.send("/openai usage\r")
            tty.wait("Usage unavailable")
            tty.wait("stale")
            tty.wait("7d ━━━━━━━━╸─ 87% left")
            self.reply = {"rate_limit": {"primary_window": {"used_percent": 32}}}
            tty.send("/openai usage\r")
            tty.wait("7d ━━━━━━╸─── 68% left")
            tty.resize(105, 34)
            tty.wait("7d ━━━━━━╸─── 68% left")
            self.assertNotIn(b"stale", tty.log[tty.start:])
            self.reply = lambda *_: (401, {"error": "not-for-display"})
            tty.send("/openai usage\r")
            tty.wait("status 401")
            tty.resize(107, 35)
            tty.wait_frame("status 401")
            self.assertNotIn(b"68% left", tty.log[tty.start:].split(b"status 401")[-1])
            self.assertNotIn(b"not-for-display", tty.log)
            self.assertEqual(len(self.received), 4)

    def test_late_subscription_reply_after_auth_store_replacement(self):
        def replaced(method, path):
            # Another session finished signing into a different account.
            new = dict(self.account, accountId="different", access="different-token")
            auth = self.agent / "auth.json"
            tmp = self.agent / "fresh.json"
            tmp.write_text(json.dumps({"openai-codex": new}))
            tmp.replace(auth)
            return 200, {"rate_limit": {"primary_window": {"used_percent": 12}}}

        self.subscribe(replaced)
        with self.rpc("--model", "openai-codex/gpt-6.2-sol") as r:
            text = self.command(r, "usage")
            self.assertIn("account changed", text)
            self.assertNotIn("88%", text)
            self.reply = {"rate_limit": {"primary_window": {"used_percent": 39}}}
            self.assertIn("61% left", self.command(r, "usage"))
            self.assertEqual(self.received[-1][1]["chatgpt-account-id"], "different")
            self.assertEqual(self.received[-1][1]["authorization"], "Bearer different-token")

    def test_pending_model_switch_cannot_restore_old_quota(self):
        def slow(method, path):
            if len(self.received) == 1:
                self.request_started.set()
                self.release.wait(5)
                return 200, {"rate_limit": {"primary_window": {"used_percent": 22}}}
            return 200, {"rate_limit": {"primary_window": {"used_percent": 81}}}

        self.subscribe(slow)
        self.env.pop("VAMPYRE_OFFLINE")
        with self.terminal("--no-session", "--approve", model="openai-codex/gpt-6.2-sol") as tty:
            tty.until(self.request_started.is_set, "initial subscription request", timeout=3)
            tty.send("/model lab/demo\r")
            tty.wait("Model: demo")
            self.release.set()
            tty.send("/model openai-codex/gpt-6.2-sol\r")
            tty.wait("7d ━╸──────── 19% left")
            self.assertNotIn(b"78% left", tty.log)
            self.assertEqual(len(self.received), 2)

    def test_settings_diagnostics_and_safe_interactive_config(self):
        path = self.configure("better-openai", {"access": "fake-secret-value", "usage": {"showResetTimes": True},
             "nested": [{"api_key": {"raw": "hidden-auth-string"}}], "label": "start\x1b]2;hidden-title\x07end"})
        before = path.read_bytes()
        with self.terminal("--no-session", "--approve", columns=110) as tty:
            tty.send("/openai \t")
            tty.wait("usage")
            tty.send("\x15/openai settings\r")
            tty.wait("Better OpenAI settings")
            tty.wait("Diagnostics")
            tty.send("jjjj\r")
            tty.wait("Debug info")
            tty.wait("Redacted config")
            tty.send("jj\r")
            tty.wait("[REDACTED]")
            tty.send("jjjjjjjjjj")
            tty.wait("startend")
            for raw in (b"fake-secret-value", b"hidden-auth-string", b"hidden-title"):
                self.assertNotIn(raw, tty.log)
            tty.send("\x1b")
            tty.wait("Debug info")
            tty.send("kk\r")
            tty.wait("Current model: lab/demo")
            tty.wait("Model eligible: no")
            tty.send("\x1b")
            tty.wait("Redacted config")
            tty.send("\x1b")
            tty.wait_frame("Better OpenAI settings")
            tty.send("\x1b")
            tty.wait_editor()
        self.assertEqual(before, path.read_bytes())

    def test_usage_diagnostics_mask_account_and_track_success_and_failure(self):
        self.subscribe({"rate_limit": {"primary_window": {"used_percent": 15}}})
        with self.rpc("--model", "openai-codex/gpt-6.2-sol") as r:
            self.assertIn("85% left", self.command(r, "usage"))
            self.reply = lambda *_: (503, {"error": "not-for-display"})
            self.assertIn("503", self.command(r, "usage"))
            text = self.command(r, "settings status")
            self.assertIn("Account ID: test…acct", text)
            self.assertIn("Model eligible: yes", text)
            self.assertNotIn("Last update: never", text)
            self.assertIn("Last error: Usage request failed with status 503", text)
            for raw in ("test-acct", "test-access", "not-for-display", "not-for-requests"):
                self.assertNotIn(raw, text)

    def test_canonical_codex_request(self):
        self.subscribe(completion())
        self.settings({"transport": "sse", "retry": {"enabled": False}})
        self.cli("-p", "--no-session", "--model", "openai-codex/gpt-6.2-sol", "--ultrafast", "test")
        method, headers, path, body = self.received[0]
        self.assertEqual((method, path), ("POST", "/backend-api/codex/responses"))
        self.assertEqual(headers["x-codex-routing-hint"], "model=gpt-6.2-sol;tier=ultrafast")
        self.assertEqual(body["service_tier"], "ultrafast")

    def test_images_generate_edit_and_save(self):
        self.subscribe()
        prompt = "  Two hills in the rain  "
        event, = self.invoke("openai_image", {"prompt": prompt, "model": "  ", "action": None,
                              "images": ["", None], "outputFormat": "jpeg"})
        self.assertFalse(event["isError"], str(event)[:680])
        output = event["result"]
        details, contract = output["details"], output["structuredContent"]
        self.assertEqual(contract["contract"], "pi-better-openai/image")
        self.assertEqual(contract["image"], PIXEL)
        self.assertNotIn("data", contract)
        self.assertNotIn("mimeType", contract)
        self.assertEqual(details["prompt"], prompt)
        self.assertEqual(details["outputFormat"], "png")
        self.assertIn("jpeg", details["note"])
        self.assertEqual(output["content"][1], PIXEL)
        path = Path(details["savedPath"])
        self.assertEqual(path.parent, self.cwd / ".vampyre/generated-images")
        self.assertTrue(path.is_file())
        self.assertEqual(path.read_bytes(), base64.b64decode(PIXEL["data"]))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(path.parent.iterdir()), [path])
        _, headers, endpoint, body = self.received[0]
        self.assertEqual(endpoint, "/backend-api/codex/responses")
        self.assertEqual(headers["authorization"], "Bearer test-access")
        self.assertEqual(headers["chatgpt-account-id"], "test-acct")
        self.assertEqual(body["input"][0]["content"], [{"type": "input_text", "text": prompt}])
        self.assertEqual(body["tools"], [{"type": "image_generation", "model": "gpt-image-2.5-sunburst",
                                         "output_format": "jpeg"}])
        alias = self.cwd / "input.png"
        alias.symlink_to(path)
        event, = self.invoke("openai_image", {"prompt": "storm", "images": [str(path), "input.png"],
                              "action": "edit", "model": "openai-codex/test", "save": "none",
                              "imageModel": "gpt-image-2.5-flare"})
        self.assertFalse(event["isError"], str(event)[:480])
        self.assertNotIn("savedPath", event["result"]["details"])
        body = self.received[-1][3]
        self.assertEqual(body["tools"][0]["action"], "edit")
        self.assertEqual(body["model"], "test")
        self.assertEqual(len(body["input"][0]["content"]), 2)
        self.assertEqual(body["input"][0]["content"][1]["image_url"], "data:image/png;base64," + PIXEL["data"])

    def test_codemode_and_command(self):
        self.subscribe()
        result, = self.code('const pic=await tools.openai_image({prompt:"cloud",save:"none"}); text(pic.image.mimeType)')
        self.assertEqual(result["image"], PIXEL)
        with self.rpc() as r:
            self.assertIn("generated", self.command(r, "image snow"))
            messages = r.call("get_messages")["messages"]
        self.assertEqual(messages[-1]["customType"], "openai-image")
        self.assertEqual(messages[-1]["content"][1], PIXEL)
        self.assertEqual(len(self.received), 2)

    def test_argument_errors_identify_field_without_echoing_prompt(self):
        self.subscribe()
        for bad, field in [
            ({"detail": "high"}, "detail"), ({"detail": ""}, "detail"),
            ({"saveDir": "y" * 5000}, "saveDir"), ({"images": ["x" * 5000]}, "images[0]"),
            ({"outputFormat": "gif"}, "outputFormat"), ({"prompt": "  "}, "prompt"),
        ]:
            event, = self.invoke("openai_image", {"prompt": "private wording", **bad})
            self.assertTrue(event["isError"], field)
            reason = event["result"]["content"][0]["text"]
            self.assertIn(field, reason)
            self.assertNotIn("private wording", reason)
            self.assertLess(len(reason), 500)
        self.assertEqual(self.received, [])

    def test_image_abort_during_response_then_reuse_session(self):
        # The model fixture sets request_started for the preceding chat call.
        # Wait for the actual image request before aborting its response.
        image_started = threading.Event()

        def delay(method, path):
            image_started.set()
            return 200, image(), self.release

        self.subscribe(delay)
        self.scripts = [("openai_image", {"prompt": "moving water"})]
        with self.rpc("--approve") as r:
            r.call("prompt", message="generate an image")
            r.until(lambda e: e["type"] == "tool_execution_update" and
                    "Generating image" in str(e.get("partialResult")))
            self.assertTrue(image_started.wait(3))
            self.assertEqual(self.received[0][3]["input"][0]["content"][0]["text"], "moving water")
            r.abort_turn()
            self.release.set()
            self.assertFalse((self.cwd / ".vampyre/generated-images").exists())
            self.assertIn("generated", self.command(r, "image dry land"))
        self.assertEqual(len(self.received), 2)
        self.assertEqual(self.received[1][3]["input"][0]["content"][0]["text"], "dry land")
        self.assertEqual(len(list((self.cwd / ".vampyre/generated-images").iterdir())), 1)

    def test_overlapping_image_command_progress_and_abort_cleanup(self):
        def script(method, path):
            if len(self.received) == 1:
                self.request_started.set()
                return 200, image(), self.release
            return 200, image()

        self.subscribe(script)
        widget = lambda e: e.get("method") == "setWidget" and e.get("widgetKey") == "better-openai.image"
        with self.rpc("--approve") as r:
            r.send("prompt", id="first", message="/openai image clouds")
            self.assertEqual(r.until(widget)["widgetLines"], ["Generating image…"])
            self.assertTrue(self.request_started.wait(3))
            r.send("prompt", id="second", message="/openai image sunshine")
            self.assertEqual(r.until(widget)["widgetLines"], ["Generating image…", "Generating image…"])
            self.assertEqual(r.until(widget)["widgetLines"], ["Generating image…", "Validating image…"])
            self.assertEqual(r.until(widget)["widgetLines"], ["Generating image…", "Saving image…"])
            self.assertEqual(r.until(widget)["widgetLines"], ["Generating image…"])
            r.response("second")
            r.send("abort")
            self.assertEqual(r.until(widget)["widgetLines"], [])
            self.assertIn("abort", r.response("first", ok=False).lower())
            r.response("abort")
            self.release.set()
            messages = r.call("get_messages")["messages"]
            self.assertEqual([m["details"]["prompt"] for m in messages if m.get("customType") == "openai-image"], ["sunshine"])
        self.assertEqual(len(list((self.cwd / ".vampyre/generated-images").iterdir())), 1)

    def test_escape_aborts_image_command_from_terminal(self):
        self.subscribe(lambda method, path: (200, image(), self.release))
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("/openai image autumn\r")
            tty.wait("Generating image…")
            tty.send("\x1b[27u\x1b[27u")
            tty.wait("aborted")
            self.release.set()
            tty.send("/openai image spring\r")
            tty.wait("Image generated.")
        self.assertEqual(len(list((self.cwd / ".vampyre/generated-images").iterdir())), 1)

    def test_reject_escapes_and_invalid_images_before_request(self):
        self.subscribe()
        (self.home / "secret").write_bytes(base64.b64decode(PIXEL["data"]))
        (self.cwd / "refer").symlink_to(self.home / "secret")
        (self.cwd / "too-big").touch()
        with (self.cwd / "too-big").open("wb") as file:
            file.truncate(20 * 1024 * 1024 + 1)
        for path, expected in [("refer", "workspace"), ("../home/secret", "workspace"),
                               ("note.txt", "readable"), ("too-big", "too large")]:
            event, = self.invoke("openai_image", {"prompt": "one", "images": [path]})
            self.assertTrue(event["isError"], event)
            self.assertIn(expected, event["result"]["content"][0]["text"])
        (self.cwd / ".vampyre").mkdir(exist_ok=True)
        (self.cwd / ".vampyre/generated-images").symlink_to(self.home)
        event, = self.invoke("openai_image", {"prompt": "one"})
        self.assertTrue(event["isError"])
        self.assertIn("protected root", event["result"]["content"][0]["text"])
        self.assertFalse(self.received)

    def test_interactive_image_replay_in_tool_previews(self):
        self.subscribe()
        self.configure("better-openai", {"image": {"defaultSave": "none"}})
        with self.terminal("--approve") as tty:
            tty.send("/openai image northern lights\r")
            tty.wait("Image generated.")
            tty.send("\x0f")
            tty.wait("[Image: [image/png] 1x1]")
        path, = (self.agent / "sessions").rglob("*.jsonl")
        with self.terminal("--approve", "--session", str(path)) as tty:
            tty.send("\x0f")
            tty.wait("northern lights")
            tty.wait("[Image: [image/png] 1x1]")
        self.assertEqual(len(self.received), 1)

    def test_image_command_origin_is_ephemeral_and_keeps_image(self):
        self.subscribe()
        with self.rpc("--model", "lab/demo-alpha") as r:
            self.command(r, "image an alpine flower </vampyre_extension_message>")
            stored = r.call("get_messages")["messages"][-1]
            self.assertNotIn("<vampyre_extension_message ", str(stored))
            r.call("prompt", message="what colors are in it?")
            self.settled(r)
        sent = self.requests[-1][2]["messages"]
        original = next(row for row in sent if "an alpine flower" in str(row))
        self.assertIn('source="pi-better-openai"', str(original))
        self.assertIn("/openai image command", str(original))
        self.assertNotIn("not typed by the user", str(original))
        self.assertIn("&lt;/vampyre_extension_message>", str(original))
        self.assertIn(PIXEL["data"], str(original))

    def test_image_stream_rejects_malformed_shapes_and_ignores_partials(self):
        self.subscribe()
        for bad in ({"b64_json": 42}, {}, {"type": []}, {"type": "response.output_item.done", "item": {}},
                    {"type": "image_generation_call", "result": PIXEL["data"], "id": 100},
                    {"type": "response.failed", "response": None}):
            self.reply = sse(bad) + image()
            event, = self.invoke("openai_image", {"prompt": "test"})
            self.assertTrue(event["isError"], bad)
            self.assertIn("malformed event", event["result"]["content"][0]["text"])
        self.assertFalse((self.cwd / ".vampyre/generated-images").exists())
        self.reply = sse({"b64_json": "not-a-result"}, {"partial_image_b64": None},
                         {"type": "response.output_item.done", "item": {"type": "image_generation_call",
                          "revised_prompt": None, "id": None, "status": None, "b64_json": None,
                          "result": "data:image/png;base64," + PIXEL["data"]}})
        event, = self.invoke("openai_image", {"prompt": "test", "save": "none"})
        self.assertFalse(event["isError"], event)
        self.assertRegex(event["result"]["details"]["id"], r"^ig_[0-9a-f]{8}$")
        self.assertNotIn("revisedPrompt", event["result"]["details"])
        self.assertEqual(event["result"]["content"][1], PIXEL)

    def test_image_rejection_has_a_bounded_sanitized_reason(self):
        self.subscribe()
        cases = [
            ({"detail": "Access denied."}, "Access denied (HTTP 403)"),
            ({"error": {"message": "Try later. test-access"}}, "Try later"),
            ({"message": "Rejected Bearer provider-secret"}, "[REDACTED]"),
            ({"error": "filter policy", "trace": "private trace"}, "filter policy"),
            (b"<html>private trace</html>", "OpenAI returned HTTP 403"),
            ({"error": "x" * 20000 + "private trace"}, "OpenAI returned HTTP 403"),
        ]
        for body, expected in cases:
            self.reply = lambda method, path: (403, body)
            event, = self.invoke("openai_image", {"prompt": "a tree"})
            self.assertTrue(event["isError"])
            failure = event["result"]["content"][0]["text"]
            self.assertIn(expected, failure)
            self.assertIn("HTTP 403", failure)
            for secret in ("private trace", "test-access", "provider-secret"):
                self.assertNotIn(secret, failure)
        self.assertFalse((self.cwd / ".vampyre/generated-images").exists())

    def test_rejected_image_timeout_preserves_http_status(self):
        self.subscribe(lambda method, path: (429, {"detail": "still pending"}, self.release))
        start = time.monotonic()
        try:
            event, = self.invoke("openai_image", {"prompt": "acorn"})
            self.assertTrue(event["isError"])
            failure = event["result"]["content"][0]["text"]
            self.assertIn("HTTP 429", failure)
            self.assertNotIn("still pending", failure)
            self.assertLess(time.monotonic() - start, 3)
        finally:
            self.release.set()

    def test_no_partial_results_and_safe_errors(self):
        self.subscribe()
        for reply, expected in [
            (sse({"type": "image_generation_call", "result": PIXEL["data"], "status": "in_progress"}), "no completed image"),
            (image("notvaliddata"), "unreadable"),
            (sse({"type": "image_generation_call", "status": "failed"},
                 {"type": "response.failed", "response": {"error": {"message": "Limit test-access"}}}), "Limit"),
        ]:
            self.reply = reply
            event, = self.invoke("openai_image", {"prompt": "test"})
            self.assertTrue(event["isError"])
            self.assertIn(expected, event["result"]["content"][0]["text"])
            self.assertNotIn("test-access", json.dumps(event))
        self.assertFalse((self.cwd / ".vampyre/generated-images").exists())


class Compaction(Native):
    options = ("--model", "openai/custom", "--approve")

    def setUp(self):
        super().setUp()
        self.configure("better-openai", {"compaction": {"enabled": True}, "desiredActive": True})
        self.settings({"compaction": {"keepRecentTokens": 1}, "retry": {"enabled": False}})
        self.checkpoints = 0
        model_path = self.agent / "models.json"
        config = json.loads(model_path.read_text())
        config["providers"]["openai"] = {"baseUrl": self.url, "apiKey": "test-fixture", "api": "openai-responses",
                                         "models": [{"id": "custom", "name": "Custom"}, {"id": "alt"}]}
        model_path.write_text(json.dumps(config))

    def serve_model(self, peer, request):
        if peer.path.endswith("/compact"):
            self.checkpoints += 1
            if self.pause:
                self.release.wait(5)
            item = {"type": "compaction", "encrypted_content": f"opaque-{self.checkpoints}"}
            payload = {"object": "response.compaction", "output": [item], "usage": {
                "input_tokens": 500, "input_tokens_details": {"cached_tokens": 10},
                "output_tokens": 9, "total_tokens": 509}}
            if self.retry:
                payload["output"] = [{"type": "message"}]
            peer.send_response(200)
            peer.send_header("Content-Type", "application/json")
            peer.end_headers()
            peer.wfile.write(json.dumps(payload).encode())
            return
        if peer.path.endswith("/responses"):
            peer.send_response(200)
            peer.send_header("Content-Type", "text/event-stream")
            peer.end_headers()
            for event in providers.Providers.responses(self, 2):
                peer.event(event)
            return
        super().serve_model(peer, request)

    def say(self, r, message):
        r.call("prompt", message=message)
        self.settled(r)
        return self.requests[-1][2]

    def test_reuse_only_on_matching_model_and_unedited_branch(self):
        with self.rpc(*self.options) as r:
            self.say(r, "before-the-checkpoint")
            packed = r.call("compact", customInstructions="remember the weather")
            self.assertEqual(packed["usage"]["input"], 490)
            self.assertEqual(packed["usage"]["cacheRead"], 10)
            self.assertIn("encrypted context checkpoint", packed["summary"])
            checkpoint = packed["details"]["checkpoint"]
            self.assertEqual(checkpoint["model"], "custom")
            self.assertEqual(checkpoint["omittedEntryIds"], [])
            url, headers, body = self.requests[-1]
            self.assertEqual(url, "/v1/responses/compact")
            self.assertEqual(headers["authorization"], "Bearer test-fixture")
            self.assertEqual(body["service_tier"], "priority")
            self.assertIn("remember the weather", body["instructions"])
            self.assertEqual([item["role"] for item in body["input"]], ["user", "assistant"])
            self.assertIn("before-the-checkpoint", str(body["input"]))
            after = self.say(r, "second")["input"]
            self.assertEqual(after[-2:], checkpoint["output"] + [after[-1]])
            self.assertIn("second", str(after[-1]))
            self.assertNotIn("before-the-checkpoint", str(after))
            r.call("compact")
            self.assertIn("opaque-1", str(self.requests[-1][2]["input"]))
            r.call("set_model", provider="openai", modelId="alt")
            restored = self.say(r, "third")["input"]
            self.assertNotIn("opaque-", str(restored))
            self.assertIn("before-the-checkpoint", str(restored))
            self.assertIn("second", str(restored))
        self.assertEqual(self.checkpoints, 2)
        path, = (self.agent / "sessions").rglob("*.jsonl")
        with self.rpc(*self.options, "--session", str(path)) as r:
            replay = self.say(r, "fourth")["input"]
            self.assertIn("opaque-2", str(replay))
            self.assertNotIn("before-the-checkpoint", str(replay))
            self.assertIn("third", str(replay))
        entries = list(map(json.loads, path.read_text().splitlines()))
        target = next(e for e in entries if e.get("message", {}).get("role") == "user")
        with path.open("a") as f:
            f.write(json.dumps({"type": "context_edit", "id": "c1100abc", "parentId": entries[-1]["id"],
                                "timestamp": entries[-1]["timestamp"], "targetId": target["id"],
                                "replacement": {"content": "updated-earlier-turn"}}) + "\n")
        with self.rpc(*self.options, "--session", str(path)) as r:
            edited = self.say(r, "fifth")["input"]
            self.assertNotIn("opaque-", str(edited))
            self.assertIn("updated-earlier-turn", str(edited))
            self.assertNotIn("before-the-checkpoint", str(edited))

    def checkpoint_file(self):
        with self.rpc(*self.options) as r:
            self.say(r, "original first message")
            r.call("compact")
        path, = (self.agent / "sessions").rglob("*.jsonl")
        return path, list(map(json.loads, path.read_text().splitlines()))

    @staticmethod
    def save(path, entries):
        path.write_text("".join(json.dumps(e) + "\n" for e in entries))

    def test_only_prior_retryable_replies_can_be_omitted_on_reload(self):
        path, entries = self.checkpoint_file()
        checkpoint = entries.pop()
        success, user, system = entries[-1], entries[-2], entries[-3]

        def answer(identifier, previous, text):
            return dict(success, id=identifier, parentId=previous["id"],
                        message=dict(success["message"], stopReason="length", content=[{"type": "text", "text": text}]))

        truncated = answer("110b0011", success, "omitted length")
        checkpoint["parentId"] = truncated["id"]
        checkpoint["firstKeptEntryId"] = truncated["id"]
        future = answer("110b0022", checkpoint, "newer length")
        checkpoint["details"]["checkpoint"]["omittedEntryIds"] = [
            x["id"] for x in (system, user, success, truncated, future)] + ["not-on-this-branch"]
        self.save(path, entries + [truncated, checkpoint, future])
        with self.rpc(*self.options, "--session", str(path)) as r:
            r.call("set_model", provider="openai", modelId="alt")
            restored = str(self.say(r, "after a model change")["input"])
            self.assertIn("original first message", restored)
            self.assertIn("Done ✓", restored)
            self.assertIn("newer length", restored)
            self.assertNotIn("omitted length", restored)
            self.assertNotIn("opaque-", restored)
            r.call("set_model", provider="openai", modelId="custom")
            summary = r.call("compact")
            self.assertIn("opaque-1", str(self.requests[-1][2]["input"]))
            self.assertEqual(summary["details"]["checkpoint"]["omittedEntryIds"], [truncated["id"]])

    def test_checkpoint_uses_real_system_and_preserves_later_updates(self):
        path, entries = self.checkpoint_file()
        checkpoint = entries[-1]
        system = entries[-4]
        system["message"]["content"] = "permanent initial prompt"
        update = dict(system, id="f111ee22", parentId=entries[-2]["id"],
                      message={"role": "system", "content": "second revision", "timestamp": 2})
        checkpoint["parentId"] = update["id"]
        checkpoint["firstKeptEntryId"] = update["id"]
        checkpoint["systemMessage"]["content"] = "obsolete host snapshot"
        tail = dict(update, id="f111ee23", parentId=checkpoint["id"],
                    message=dict(update["message"], content="later genuine update", timestamp=3))
        self.save(path, entries[:-1] + [update, checkpoint, tail])
        with self.rpc(*self.options, "--session", str(path)) as r:
            for iteration in range(2):
                body = self.say(r, f"question after reload {iteration}")
                projected = str(body["input"])
                for item in ("permanent initial prompt", "second revision", "later genuine update"):
                    self.assertEqual(projected.count(item), 1, projected[:250])
                self.assertNotIn("obsolete host snapshot", projected)
                self.assertNotIn("original first message", projected)
                self.assertIn(f"opaque-{iteration + 1}", projected)
                r.call("compact")
                request = self.requests[-1][2]
                self.assertIn(f"opaque-{iteration + 1}", str(request["input"]))
                self.assertIn("later genuine update", request["instructions"])
                self.assertNotIn("obsolete host snapshot", request["instructions"])

    def test_disabled_checkpoint_fallback_keeps_only_a_safe_tail(self):
        path, entries = self.checkpoint_file()
        self.settings({"compaction": {"keepRecentTokens": 12000}, "retry": {"enabled": False}})
        self.configure("better-openai", {"compaction": {"enabled": False}})
        with self.rpc(*self.options, "--session", str(path)) as r:
            self.say(r, "new unencrypted turn")
            summary = r.call("compact")
            before = {x["id"] for x in entries}
            self.assertNotIn(summary["firstKeptEntryId"], before)
            self.assertNotIn("checkpoint", summary["details"])
            self.assertEqual(self.checkpoints, 1)
            restored = str(self.requests[-1][2]["input"])
            self.assertNotIn("opaque-", restored)
            self.assertIn("original first message", restored)
            self.assertNotIn("new unencrypted turn", restored)
            projected = str(self.say(r, "after summary")["input"])
            self.assertIn("new unencrypted turn", projected)
            self.assertNotIn("original first message", projected)
            self.assertNotIn("encrypted context checkpoint", projected)

    def test_bad_native_response_falls_back_with_full_restored_history(self):
        with self.rpc(*self.options, "--no-session") as r:
            self.say(r, "original first message")
            r.call("compact")
            self.say(r, "another message")
            self.retry = True
            checkpoint_call = len(self.requests)
            result = r.call("compact")
            self.assertEqual(self.checkpoints, 2)
            self.assertIn("Done ✓", result["summary"])
            # The fallback splits previous history and the current turn,
            # just as Pi does when the kept range starts inside a turn.
            fallback = self.requests[checkpoint_call + 1:]
            self.assertEqual([url for url, _, _ in fallback], ["/v1/responses"] * 2)
            history, prefix = [str(body["input"]) for _, _, body in fallback]
            self.assertIn("original first message", history)
            self.assertNotIn("another message", history)
            self.assertIn("another message", prefix)
            self.assertNotIn("original first message", prefix)
            self.assertNotIn("opaque-", history + prefix)
            self.assertIn("Turn Context (split turn)", result["summary"])

    def test_aborted_compaction_is_atomic(self):
        with self.rpc(*self.options, "--no-session") as r:
            self.say(r, "first")
            before = r.call("get_entries")
            self.request_started.clear()
            self.pause = True
            r.send("compact")
            self.assertTrue(self.request_started.wait(3))
            r.send("abort")
            self.assertIn("cancel", r.response("compact", ok=False).lower())
            r.response("abort")
            self.release.set()
            self.assertEqual(r.call("get_entries"), before)
            self.assertEqual(len(self.requests), 2)


if __name__ == "__main__":
    unittest.main()
