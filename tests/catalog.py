"""Interoperability with Pi's sparse, per-provider model store."""

import json
import os
from pathlib import Path
import select
import terminal
import threading
import subprocess
import time
import unittest

from cli import BIN, Harness
from fixtures.oauth import mock_tls


STAMP = 1798223509425


class Catalog(Harness):
    def setUp(self):
        super().setUp()
        self.store = self.agent / "models-store.json"
        self.env["OPENAI_API_KEY"] = "test-fixture"

    def model(self, name="catalog-only", provider="openai", **extra):
        return dict(provider=provider, id=name, name=name.upper(), api="openai-completions", baseUrl=self.url,
                    contextWindow=4096, **extra)

    def listing(self):
        return self.cli("--list-models").stdout

    def selected(self, name):
        result = self.cli("--mode", "rpc", "--no-session", "--model", name, data='{"type":"get_state"}\n')
        return json.loads(result.stdout)["data"]["model"]

    def test_newer_public_overlay_and_cached_inference(self):
        for stamp in (0, STAMP, STAMP + 1):
            entry = dict(models=[self.model(), self.model("foreign", "lab"), self.model("novel", type="future")],
                         lastModified=stamp)
            self.store.write_text("\ufeff" + json.dumps({"openai": entry, "other": False}))
            items = self.listing()
            self.assertIn("gpt-4.1", items)
            self.assertNotIn("foreign", items)
            self.assertNotIn("novel", items)
            self.assertEqual("catalog-only" in items, stamp > STAMP)
        self.assertEqual(self.selected("openai/catalog-only")["contextWindow"], 4096)
        self.cli("-p", "--model", "openai/catalog-only", "hello")
        self.assertEqual(self.requests[0][2]["model"], "catalog-only")

    def test_empty_personal_fallback_and_config_overlay(self):
        self.env["OPENROUTER_API_KEY"] = "local"
        site = self.model("one", "openrouter")
        path = self.agent / "models.json"
        providers = json.loads(path.read_text())["providers"]
        providers["openrouter"] = {"modelOverrides": {"one": {"maxTokens": 30}}}
        path.write_text(json.dumps({"providers": providers}))
        self.store.write_text(json.dumps({"openrouter": {"models": [site]}}))
        self.assertEqual(self.selected("openrouter/one")["maxTokens"], 30)
        self.assertNotIn("openai/gpt-4.1", self.listing())
        self.store.write_text(json.dumps({"openrouter": {"models": []}}))
        self.assertIn("openai/gpt-4.1", self.listing())

    def test_gateway_origin_and_local_only_providers(self):
        self.env["RADIUS_API_KEY"] = "test-fixture"
        for origin in ("https://another.invalid", "", "https://radius.pi.dev"):
            entry = dict(source=origin, models=[self.model("gateway-only", "radius")])
            fake = dict(lastModified=STAMP + 1, models=[self.model("injected", "lab")])
            self.store.write_text(json.dumps({"radius": entry, "lab": fake}))
            text = self.listing()
            self.assertNotIn("injected", text)
            self.assertEqual("gateway-only" in text, origin == "https://radius.pi.dev")


class Refresh(Harness):
    terminal = terminal.TerminalTests.terminal
    model = Catalog.model
    listing = Catalog.listing
    selected = Catalog.selected

    def setUp(self):
        super().setUp()
        self.store = self.agent / "models-store.json"
        self.started = threading.Event()
        self.delayed = False
        self.history = []
        self.status = 200
        self.payload = {"models": [self.model()]}
        self.response = {"ETag": '"a"', "Last-Modified": "Sat, 26 Dec 2026 12:00:00 GMT"}

        def intercept(method, headers, path, raw):
            if path == "/api/latest-version":
                self.history.append((headers["host"], path, headers))
                return 200, {"version": "1.12.0"}
            if self.delayed:
                self.started.set()
                self.release.wait(4)
            host = headers["host"]
            self.history.append((host, path, headers))
            if host == "radius.pi.dev":
                row = dict(id="radio", name="Radio", reasoning=False, maxTokens=4096, contextWindow=40960,
                           cost={}, input=["text"])
                return 200, {"baseUrl": self.url, "models": [row], "images": [dict(row, output=["image"])]}
            if host == "openrouter.ai":
                return 200, {"data": [dict(id="account", top_provider={"context_length": 1234, "max_completion_tokens": 99},
                                           pricing={"prompt": "0.000003"})]}
            if path.startswith("/api/models/providers/openrouter?"):
                return 200, {"custom": self.model("account", "bad")}, self.response
            return self.status, self.payload, self.response

        mock_tls(self, ["pi.dev", "openrouter.ai", "radius.pi.dev"], intercept)
        self.env.pop("VAMPYRE_OFFLINE")
        self.env.update(OPENAI_API_KEY="test-fixture")

    def update(self, ok=True):
        cmd = subprocess.run([BIN, "update", "--models"], env=self.env, cwd=self.cwd, timeout=20,
                             text=True, capture_output=True)
        self.assertEqual(cmd.returncode == 0, ok, cmd.stderr)
        return cmd.stdout + cmd.stderr

    def test_authenticated_catalogs_and_public_overlay(self):
        self.env.update(OPENROUTER_API_KEY="router-test", RADIUS_API_KEY="radius-test")
        self.store.write_text(json.dumps({"extension": {"opaque": 111}}))
        self.assertIn("Model catalogs refreshed", self.update())
        self.assertEqual(len(self.history), 4)
        for host, path, headers in self.history:
            if host == "pi.dev":
                self.assertNotIn("Authorization", headers)
                self.assertTrue(path.endswith("?types=chat%2Cimage%2Cclassifier"))
                self.assertIn("pi/1.12.0", headers["user-agent"])
                self.assertIn("vampyre/0.0.1", headers["user-agent"])
            elif host == "openrouter.ai":
                self.assertEqual(path, "/api/v1/models/user")
                self.assertEqual(headers["authorization"], "Bearer router-test")
            else:
                self.assertEqual(path, "/v1/config")
                self.assertEqual(headers["authorization"], "Bearer radius-test")
        self.assertEqual(self.store.stat().st_mode & 0o777, 0o600)
        value = json.loads(self.store.read_text())
        self.assertEqual(value["extension"], {"opaque": 111})
        self.assertEqual(value["radius"]["source"], "https://radius.pi.dev")
        self.assertEqual([m["api"] for m in value["radius"]["models"]], ["pi-messages", "pi-image"])
        self.assertEqual([m["id"] for m in value["openai"]["models"]], ["catalog-only"])
        self.env["VAMPYRE_OFFLINE"] = "1"
        chosen = self.selected("openrouter/account")
        self.assertEqual(chosen["contextWindow"], 1234)
        self.assertEqual(chosen["maxTokens"], 99)
        self.assertEqual(chosen["cost"]["input"], 3.0)
        self.assertEqual(len(self.history), 4)

    def test_validator_not_modified_and_missing_provider(self):
        self.update()
        self.assertNotIn("If-None-Match", self.history[-1][2])
        old = json.loads(self.store.read_text())["openai"]
        self.assertEqual(old["lastModified"], 1798286400000)
        self.status, self.payload = 304, None
        self.update()
        self.assertEqual(self.history[-1][2]["If-None-Match"], '"a"')
        curr = json.loads(self.store.read_text())["openai"]
        self.assertGreater(curr.pop("checkedAt"), old.pop("checkedAt"))
        self.assertEqual(curr, old)
        self.status = 404
        self.update()
        curr = json.loads(self.store.read_text())["openai"]
        self.assertEqual(curr["lastModified"], 0)
        self.assertNotIn("etag", curr)
        self.assertNotIn("catalog-only", self.listing())

    def test_no_body_no_validator_and_stale_response_retry(self):
        self.store.write_text(json.dumps({"openai": {"etag": "orphan", "models": []}}))
        self.update()
        self.assertNotIn("If-None-Match", self.history[-1][2])
        self.status = 503
        self.assertIn("503", self.update(False))
        self.assertEqual(len(self.history), 4)
        self.assertIn("catalog-only", self.listing())
        self.assertEqual(json.loads(self.store.read_text())["openai"]["etag"], '"a"')

    def test_only_configured_providers_and_no_public_credential_resolution(self):
        self.env.pop("OPENAI_API_KEY")
        self.update()
        self.assertEqual(self.history, [])
        self.assertFalse(self.store.exists())
        (self.agent / "auth.json").write_text(json.dumps({"openai": {"type": "api_key", "key": "!touch not-expected"}}))
        self.update()
        self.assertFalse((self.cwd / "not-expected").exists())
        self.assertEqual(len(self.history), 1)
        self.assertIn("catalog-only", self.listing())

    def test_exact_reference_resolves_when_catalog_arrives(self):
        self.delayed = True
        with self.terminal("--no-session", "--approve", rows=42, columns=118) as tty:
            self.assertTrue(self.started.wait(2))
            tty.send("\x1b[200~/model openai/catalog-only\x1b[201~\r")
            tty.wait("Refreshing model catalogs")
            self.release.set()
            tty.wait("Model: catalog-only")
        self.assertFalse(self.requests)

    def test_catalog_arrival_does_not_overwrite_user_search(self):
        self.delayed = True
        with self.terminal("--no-session", "--approve", rows=42, columns=118) as tty:
            self.assertTrue(self.started.wait(2))
            tty.send("\x1b[200~/model openai/catalog-only\x1b[201~\r")
            tty.wait("Refreshing model catalogs")
            tty.send("\x15demo-alpha")
            tty.wait("demo-alpha")
            self.release.set()
            tty.wait("demo-alpha via lab")
            tty.send("\r")
            tty.wait("Model: demo-alpha")
        self.assertFalse(self.requests)

    def test_picker_refresh_failure_identifies_provider_without_server_body(self):
        self.delayed = True
        self.status = 503
        self.payload = {"error": {"message": "sensitive-fixture-admin-detail"}}
        with self.terminal("--no-session", "--approve", rows=42, columns=118) as tty:
            self.assertTrue(self.started.wait(2))
            tty.send("/model\r")
            tty.wait("Refreshing model catalogs")
            self.release.set()
            tty.wait("Could not refresh openai. Searching cached models.")
            tty.send("lab/demo-alpha\r")
            tty.wait("Model: demo-alpha")
        self.assertNotIn(b"sensitive-fixture-admin-detail", tty.log)
        self.assertFalse(self.requests)

    def test_rpc_live_reload_and_freshness(self):
        self.delayed = True
        with self.rpc("--no-session") as client:
            self.assertTrue(self.started.wait(2))
            self.assertEqual(client.call("get_state")["model"]["id"], "demo")
            self.release.set()
            for i in range(80):
                listing = client.call("get_available_models")["models"]
                if "catalog-only" in {m["id"] for m in listing}:
                    break
                time.sleep(.025)
            else:
                self.fail("No updated catalog while RPC was active")
            self.assertEqual(client.call("get_state")["model"]["id"], "demo")
            client.call("set_model", provider="openai", modelId="catalog-only")
        self.assertEqual(self.selected("openai/catalog-only")["id"], "catalog-only")
        self.assertEqual(len(self.history), 1)

    def test_explicit_uncatalogued_model_survives_refresh(self):
        self.delayed = True
        name = "acme-never-catalogued"
        with self.rpc("--model", "openai/" + name, "--no-session") as client:
            self.assertTrue(self.started.wait(2))
            self.release.set()
            for _ in range(120):
                items = client.call("get_available_models")["models"]
                if any(m["id"] == "catalog-only" for m in items):
                    break
                time.sleep(.015)
            else:
                self.fail("catalog was not refreshed")
            self.assertEqual(client.call("get_state")["model"]["id"], name)

    def test_exit_during_contended_publication(self):
        lock = self.agent / "models-store.json.lock"
        lock.mkdir()
        with self.rpc("--no-session") as client:
            self.assertEqual(client.call("get_state")["model"]["id"], "demo")
            for _ in range(200):
                if self.history:
                    break
                time.sleep(.01)
            self.assertTrue(self.history)
            time.sleep(.08)
            start = time.monotonic()
        self.assertLess(time.monotonic() - start, 1.0)
        self.assertTrue(lock.is_dir())
        self.assertFalse(self.store.exists())

    def test_picker_keeps_query_when_new_catalog_arrives(self):
        self.delayed = True
        with terminal.TerminalTests.terminal(self, "--no-session", "--approve") as tty:
            self.assertTrue(self.started.wait(2))
            tty.send("/model\r")
            tty.wait("Models · /login")
            tty.send("catalog-on")
            tty.wait("catalog-on")
            self.release.set()
            tty.wait("catalog-only via openai")
            tty.send("\r")
            tty.wait("Model: catalog-only")
        self.assertEqual(len([path for _, path, _ in self.history if path.startswith("/api/models/")]), 1)
        self.assertTrue(all(path == "/api/latest-version" or path.startswith("/api/models/")
                            for _, path, _ in self.history), self.history)

    def test_no_automatic_requests_in_print_or_offline(self):
        self.cli("-p", "hello", "--no-session")
        with self.rpc("--offline", "--no-session") as client:
            client.call("get_state")
        self.assertEqual(self.history, [])

    def test_stale_empty_lock_recovered_and_alias_preserved(self):
        target = self.dir / "shared.json"
        target.write_text("{}")
        self.store.symlink_to(target)
        lock = self.dir / "shared.json.lock"
        lock.mkdir()
        os.utime(lock, (1, 1))
        self.update()
        self.assertTrue(self.store.is_symlink())
        self.assertFalse(lock.exists())
        self.assertIn("openai", json.loads(target.read_text()))
        lock.write_text("this is not a lock directory")
        self.assertIn("Unexpected lock file", self.update(False))
        self.assertTrue(lock.is_file())

    @unittest.skipUnless(os.getenv("VAMPYRE_REFERENCE_BINARY"), "set VAMPYRE_REFERENCE_BINARY to exercise Pi's own lock")
    def test_pi_and_vamp_serialize_through_different_aliases(self):
        backend = Path(os.environ["VAMPYRE_REFERENCE_BINARY"]).resolve().parents[1] / "core/auth-storage.js"
        if not backend.is_file():
            self.skipTest("needs the unpacked Pi release with its modules")
        target = self.dir / "shared.json"
        self.store.symlink_to(target)
        script = """
            const { FileAuthStorageBackend } = await import(process.argv[1])
            const storage = new FileAuthStorageBackend(process.argv[2])
            await storage.withLockAsync(async () => {
              console.log("locked")
              await new Promise(done => process.stdin.once("data", done))
              process.stdin.pause()
              return {result: true, next: JSON.stringify({pi: {opaque: "concurrent"}})}
            })
        """
        with subprocess.Popen(["node", "--input-type=module", "-e", script, backend.as_uri(), target],
                              text=True, cwd=self.cwd, env=self.env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as pi:
            try:
                self.assertTrue(select.select([pi.stdout], [], [], 8)[0])
                if pi.stdout.readline().strip() != "locked":
                    self.fail(pi.stderr.read()[:450])
                with subprocess.Popen([BIN, "update", "--models"], env=self.env, cwd=self.cwd,
                                      text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as blood:
                    for _ in range(150):
                        if self.history:
                            break
                        time.sleep(.02)
                    time.sleep(.06)
                    blocked = blood.poll() is None and bool(self.history)
                    pi.communicate("release\n", timeout=5)
                    out, err = blood.communicate(timeout=5)
                    self.assertTrue(blocked)
                    self.assertEqual(blood.returncode, 0, out + err)
            finally:
                if pi.poll() is None:
                    pi.kill()
        self.assertEqual(pi.returncode, 0)
        stored = json.loads(target.read_text())
        self.assertIn("openai", stored)
        self.assertEqual(stored["pi"], {"opaque": "concurrent"})
        self.assertTrue(self.store.is_symlink())

    def test_corrupt_store_never_replaced(self):
        self.store.write_text('{"keeping":')
        self.assertIn("invalid JSON", self.update(False))
        self.assertEqual(self.store.read_text(), '{"keeping":')


class Gateway(Harness):
    """Default and resumed model selection uses one bounded synchronous request."""

    bundled = "deepseek-v4.1-flash"

    def setUp(self):
        super().setUp()
        (self.agent / "models.json").write_text("{}")
        self.env.pop("VAMPYRE_OFFLINE")
        self.env.update(RADIUS_API_KEY="radius-test")
        self.history = []
        self.status = 200
        self.default = "recommended"

        def respond(method, headers, path, raw):
            self.history.append((headers["host"], path, headers.get("authorization")))
            if self.status != 200:
                return self.status, {"error": "private upstream details"}
            models = [dict(id=name, name=name, input=["text"], reasoning=False, cost={},
                           contextWindow=4096, maxTokens=200)
                      for name in ["first", self.bundled, "recommended", "previous"]]
            return 200, dict(baseUrl=self.url, defaultModel=self.default, models=models)

        mock_tls(self, ["radius.pi.dev", "acme.fixture"], respond)

    def state(self, *args, previous=None):
        if previous:
            path = self.cwd / "resume.jsonl"
            stamp = "2026-12-01T12:00:00.000Z"
            rows = [
                dict(type="session", id="a1b2", version=3, cwd=str(self.cwd), timestamp=stamp),
                dict(type="model_change", id="11111111", parentId=None, provider="acme",
                     modelId=previous, timestamp=stamp),
                dict(type="message", id="22222222", parentId="11111111", timestamp=stamp,
                     message=dict(role="user", content="hello", timestamp=1)),
            ]
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            args = (*args, "--session", path)
        else:
            args = (*args, "--no-session")
        result = subprocess.run([BIN, "--mode", "rpc", *args], env=self.env, cwd=self.cwd,
                                input='{"type":"get_state"}\n', text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        model = json.loads(result.stdout.splitlines()[0])["data"]["model"]
        self.assertNotIn("private upstream details", result.stderr)
        self.assertNotIn("radius-test", result.stderr)
        return model["provider"] + "/" + model["id"], result.stderr

    def test_recommended(self):
        self.assertEqual(self.state(), ("radius/recommended", ""))
        self.assertEqual(self.history, [("radius.pi.dev", "/v1/config", "Bearer radius-test")])

    def test_unavailable_recommendation_uses_bundled(self):
        self.default = "unavailable"
        self.assertEqual(self.state(), ("radius/" + self.bundled, ""))
        self.assertEqual(len(self.history), 1)

    def test_failure_fallback_and_redaction(self):
        self.status = 503
        model, warning = self.state()
        self.assertEqual(model, "radius/" + self.bundled)
        self.assertIn("Could not refresh the Radius model catalog. Using " + model, warning)
        self.assertEqual(len(self.history), 1)

    def test_offline_uses_bundled(self):
        self.env["VAMPYRE_OFFLINE"] = "1"
        self.assertEqual(self.state(), ("radius/" + self.bundled, ""))
        self.assertEqual(self.history, [])

    def test_offline_alias_uses_builtin_origin_without_a_radius_login(self):
        self.env.pop("RADIUS_API_KEY")
        self.env["VAMPYRE_OFFLINE"] = "1"
        spec = dict(oauth="radius", baseUrl="https://radius.pi.dev/v1", apiKey="local-test")
        (self.agent / "models.json").write_text(json.dumps({"providers": {"acme": spec}}))
        self.assertEqual(self.state("--model", "acme/" + self.bundled), ("acme/" + self.bundled, ""))
        self.assertEqual(self.history, [])

    def test_configured_and_explicit(self):
        self.settings(dict(defaultProvider="radius", defaultModel=self.bundled))
        self.assertEqual(self.state(), ("radius/" + self.bundled, ""))
        self.settings({})
        self.assertEqual(self.state("--model", "radius/" + self.bundled), ("radius/" + self.bundled, ""))

    def test_interactive_login_waits_for_recommendation_and_keeps_preferences(self):
        self.env.pop("RADIUS_API_KEY")
        for choice in ("", "previous"):
            with self.subTest(choice=choice):
                (self.agent / "auth.json").unlink(missing_ok=True)
                (self.agent / "models-store.json").unlink(missing_ok=True)
                settings = dict(defaultProvider="radius", defaultModel=choice) if choice else {}
                self.settings(settings)
                self.history.clear()
                opts = [] if choice else ["--no-mcp"]
                if choice:
                    server = dict(url="https://radius.pi.dev/mcp", enabled=False)
                    (self.agent / "mcp.json").write_text(json.dumps({"mcpServers": {"radius": server}}))
                with terminal.TerminalTests.terminal(self, "--no-session", "--approve", *opts, model=None) as tty:
                    tty.wait("No models available")
                    tty.send("/login radius\r")
                    tty.wait("Enter API key", timeout=2)
                    tty.send("\x1b[B\r")
                    tty.wait("Enter Radius API key", timeout=2)
                    tty.send("radius-test\r")
                    if choice:
                        tty.wait("Configure the Radius MCP server")
                        tty.send("\r")
                        tty.wait("Updated MCP server")
                    tty.wait("Selected " + (choice or "recommended") + ".", timeout=2)
                    self.assertNotIn(b"radius-test", tty.log)
                self.assertEqual(self.history, [("radius.pi.dev", "/v1/config", "Bearer radius-test")])
                self.assertEqual(json.loads((self.agent / "settings.json").read_text()).get("defaultModel"),
                                 choice or None)

    def test_custom_gateway_and_restore(self):
        self.env.pop("RADIUS_API_KEY")
        spec = dict(oauth="radius", baseUrl="https://acme.fixture/v1", apiKey="local-test")
        (self.agent / "models.json").write_text(json.dumps({"providers": {"acme": spec}}))
        for previous, expected in [(None, "recommended"), ("previous", "previous"), ("gone", "first")]:
            with self.subTest(previous=previous):
                (self.agent / "models-store.json").unlink(missing_ok=True)
                self.history.clear()
                if previous:
                    self.settings(dict(defaultProvider="acme", defaultModel="first"))
                model, err = self.state(previous=previous)
                self.assertEqual(model, "acme/" + expected)
                if previous == "gone":
                    self.assertIn("Could not restore model acme/gone. Using acme/first", err)
                else:
                    self.assertEqual(err, "")
                self.assertEqual(self.history, [("acme.fixture", "/v1/config", "Bearer local-test")])


if __name__ == "__main__":
    unittest.main()
