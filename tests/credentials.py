"""Credential precedence, process scope, and live changes. All keys are local fixtures."""
import json
import os
import unittest

import auth
from model_picker import pasted
import subagents
import terminal


class CredentialTests(subagents.Tree):
    auth = auth.AuthTests.auth
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        self.path = self.agent / "auth.json"
        self.hits = self.cwd / "hits"

    def store(self, key, provider="lab", **extras):
        self.path.write_text(json.dumps({provider: {"type": "api_key", "key": key, **extras}}))

    def sent(self, name="authorization"):
        return [{k.lower(): v for k, v in headers.items()}.get(name) for _, headers, _ in self.requests]

    def add_mirror(self):
        path = self.agent / "models.json"
        doc = json.loads(path.read_text())
        doc["providers"]["mirror"] = dict(doc["providers"]["lab"], models=[{"id": "shared"}],
                                           baseUrl=self.url + "/mirror", apiKey="mirror-key")
        path.write_text(json.dumps(doc))

    def test_reload_keeps_cli_key_bound_to_launch_provider(self):
        self.add_mirror()
        with self.terminal("--no-approve", "--api-key", "launch-key", "--no-session", rows=45) as tty:
            tty.send(pasted("/model mirror/shared"))
            tty.wait("Model: shared")
            tty.send("/reload\r")
            tty.wait("Reloaded skills")
            tty.send("ask the mirror\r")
            tty.wait_answers(1)
            tty.send(pasted("/model lab/demo"))
            tty.wait("Model: demo")
            tty.send("ask the original\r")
            tty.wait_answers(2)
        self.assertIn("/mirror/", self.requests[0][0])
        self.assertNotIn("/mirror/", self.requests[1][0])
        self.assertEqual(self.sent(), ["Bearer mirror-key", "Bearer launch-key"])

    def test_new_session_does_not_rebind_cli_key_to_changed_default(self):
        self.add_mirror()
        self.base_args = ("--models", "lab/demo,mirror/shared", "--api-key", "launch-key")
        self.settings(dict(defaultProvider="lab", defaultModel="demo"))
        with self.rpc() as rpc:
            self.assertEqual(rpc.call("get_state")["model"]["provider"], "lab")
            self.settings(dict(defaultProvider="mirror", defaultModel="shared"))
            rpc.call("new_session")
            self.assertEqual(rpc.call("get_state")["model"]["provider"], "mirror")
            rpc.call("prompt", message="ask the mirror")
            self.settled(rpc)
            rpc.call("set_model", provider="lab", modelId="demo")
            rpc.call("prompt", message="ask the original")
            self.settled(rpc)
        self.assertEqual(self.sent(), ["Bearer mirror-key", "Bearer launch-key"])

    def test_logout_does_not_clear_cli_override(self):
        self.store("stored-key")
        with self.terminal("--no-session", "--api-key", "launch-key") as tty:
            tty.send("/logout lab\r")
            tty.wait("Removed stored API key")
            tty.send("still using the override\r")
            tty.wait("Done ✓")
        self.assertEqual(self.sent(), ["Bearer launch-key"])

    def test_command_cache_is_process_scoped_and_skips_listing(self):
        self.store("!echo .. >> hits; printf fixture")
        self.cli("--no-session", "--list-models", "demo")
        self.assertFalse(self.hits.exists())
        agents = [subagents.launch(name=f"Fixture{i}") for i in range(4)]
        self.code(subagents.batch(agents))
        self.assertEqual(len(self.children), 4)
        self.assertEqual(set(self.sent()), {"Bearer fixture"})
        self.assertEqual(self.hits.read_text(), "..\n")
        self.cli("--no-session", "-p", "new host")
        self.assertEqual(self.hits.read_text(), "..\n..\n")

    def test_command_failure_cache_clears_when_same_value_is_saved(self):
        cmd = "!echo . >>hits; cat fixture.key"
        self.store(cmd)
        with self.terminal("--no-session") as tty:
            tty.send("first\r")
            tty.wait("No usable API key")
            (self.cwd / "fixture.key").write_text("rotated")
            tty.send("second\r")
            tty.wait("No usable API key")
            self.assertEqual(self.hits.read_text(), ".\n")
            tty.send("/login lab\r")
            tty.wait("Enter lab API key")
            tty.send(cmd + "\r")
            tty.wait("Saved API key")
            tty.send("retry\r")
            tty.wait("Done ✓")
        self.assertEqual(self.sent(), ["Bearer rotated"])
        self.assertEqual(self.hits.read_text(), ".\n.\n")

    def test_provider_command_and_header_renew_for_each_request(self):
        self.provider({"baseUrl": self.url, "apiKey": "!echo x >>hits; printf key-$(wc -l <hits|tr -d ' ')",
                       "api": "openai-completions", "headers": {"x-ordinal": "!wc -l <hits"},
                       "models": [{"id": "demo"}]})
        self.scripts = [("read", {"path": "note.txt"})]
        self.cli("--no-session", "-p", "read")
        self.assertEqual(self.sent(), ["Bearer key-1", "Bearer key-2"])
        self.assertEqual(self.sent("x-ordinal"), ["1", "2"])

    def test_rpc_credential_failure_settles_every_admitted_prompt(self):
        for fail_after, expected in ((0, ["error"]), (1, ["toolUse", "error"])):
            with self.subTest(fail_after=fail_after):
                self.requests.clear()
                self.hits.unlink(missing_ok=True)
                self.scripts = [("read", {"path": "note.txt"})] if fail_after else []
                cmd = f"!echo . >>hits; [ $(wc -l <hits) -le {fail_after} ] && printf fixture"
                self.provider({"baseUrl": self.url, "apiKey": cmd, "api": "openai-completions",
                               "models": [{"id": "demo"}]})
                with self.rpc("--no-session") as rpc:
                    rpc.call("prompt", message="try the key")
                    rpc.until(lambda event: event["type"] == "agent_settled")
                    turns = [e["message"] for e in rpc.events if e["type"] == "turn_end"]
                    self.assertEqual([m["stopReason"] for m in turns], expected)
                    self.assertIn("API key auth failed for provider lab", turns[-1]["errorMessage"])
                    self.assertNotIn(cmd, turns[-1]["errorMessage"])
                    kinds = [e["type"] for e in rpc.events]
                    self.assertEqual(kinds.count("agent_end"), 1)
                    self.assertEqual(kinds.count("message_start"), kinds.count("message_end"))
                    self.assertEqual(kinds.count("turn_start"), kinds.count("turn_end"))
                    self.assertEqual(len(self.requests), fail_after)
                    self.assertFalse(rpc.call("get_state")["isStreaming"])
                    self.store("good-key")
                    self.scripts = []
                    rpc.call("prompt", message="try again")
                    rpc.until(lambda event: event["type"] == "agent_settled")
                    self.assertEqual(self.sent()[-1], "Bearer good-key")
                    self.path.unlink()

    def test_rpc_unconfigured_rejects_once_and_new_credentials_are_detected(self):
        self.provider({"baseUrl": self.url, "api": "openai-completions", "headers": {"x-lab": "fixture"},
                       "models": [{"id": "demo"}]})
        with self.rpc("--no-session") as rpc:
            self.assertIn("No API key found", rpc.call("prompt", message="first", ok=False))
            self.assertEqual([e["type"] for e in rpc.events if e["type"] in ("agent_start", "response")], ["response"])
            self.store("good-key")
            rpc.call("prompt", message="ready")
            rpc.until(lambda event: event["type"] == "agent_settled")
            self.assertEqual(self.sent(), ["Bearer good-key"])

    def test_atomic_credential_replacement_between_requests(self):
        self.store("old-key")
        original = self.path.stat()

        def rotate(*_):
            fresh = self.agent / "replacement"
            fresh.write_text(self.path.read_text().replace("old-key", "new-key"))
            os.utime(fresh, ns=(original.st_atime_ns, original.st_mtime_ns))
            fresh.replace(self.path)
            return "read", {"path": "note.txt"}

        self.scripts = [rotate]
        self.cli("--no-session", "-p", "read")
        self.assertEqual(self.sent(), ["Bearer old-key", "Bearer new-key"])

    def test_local_variables_override_host_without_recursive_expansion(self):
        self.env.update(ALPHA="from-host", BETA="other")
        self.store("$ALPHA-$BETA", env={"ALPHA": "$BETA", "BETA": "local"})
        self.provider({"baseUrl": self.url, "apiKey": "skipped", "api": "openai-completions",
                       "headers": {"X-Custom": "${BETA}"}, "models": [{"id": "demo"}]})
        self.cli("--no-session", "-p", "test")
        self.assertEqual(self.sent(), ["Bearer $BETA-local"])
        self.assertEqual(self.sent("x-custom"), ["local"])

    def test_explicit_provider_config_precedes_environment_and_missing_variable_blocks(self):
        self.env["OPENAI_API_KEY"] = "env"
        target = self.agent / "models.json"
        target.write_text(json.dumps({"providers": {"openai": {"apiKey": "explicit"}}}))
        self.assertEqual(self.auth("check", "--provider", "openai", "--credentials"), "explicit")
        target.write_text(json.dumps({"providers": {"openai": {"apiKey": "$MISSING"}}}))
        result = self.auth("check", "--provider", "openai", "--json", status=1)
        self.assertEqual(json.loads(result)["reason"], "credentials_not_configured")
        self.store("$MISSING", "openai")
        self.assertEqual(self.auth("check", "--provider", "openai", "--credentials"), "env")

    def test_no_refresh_does_not_run_stored_command(self):
        cmd = "!echo .. >>hits;printf key"
        self.store(cmd)
        self.assertEqual(self.auth("check", "--provider", "lab", "--credentials", "--no-refresh"), cmd)
        self.assertFalse(self.hits.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
