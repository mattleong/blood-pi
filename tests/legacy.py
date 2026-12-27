"""Compatibility with older profile layouts, including mixed-version profiles."""
import json
import os
import unittest

import auth
import terminal
from cli import Harness
from fixtures.viewer import WHEN


class Legacy(Harness):
    terminal = terminal.TerminalTests.terminal
    auth = auth.AuthTests.auth

    def setUp(self):
        super().setUp()
        self.keys = self.agent / "auth.json"
        self.oauth = self.agent / "oauth.json"
        self.preferences = self.agent / "settings.json"

    def test_credentials_read_only_until_explicit_update(self):
        prefs = {"theme": "light", "apiKeys": {"lab": "old", "openai": "legacy",
                                               "anthropic": "other", "noise": 42}}
        credentials = {"lab": {"access": "wins", "expires": 4000000000000, "refresh": "refresh",
                               "future": {"extra": True}}, "broken": False}
        self.preferences.write_text("\ufeff" + json.dumps(prefs))
        self.oauth.write_text("\ufeff" + json.dumps(credentials))
        self.expected_key = "wins"
        self.cli("--no-session", "-p", "one")
        self.assertEqual(self.auth("print-api-key", "--provider", "openai"), "legacy")
        self.assertFalse(self.keys.exists())
        self.auth("logout", "openai")
        new = json.loads(self.keys.read_text())
        self.assertEqual(set(new), {"lab", "anthropic"})
        self.assertEqual(new["lab"], {"type": "oauth", **credentials["lab"]})
        self.assertEqual(new["anthropic"], {"type": "api_key", "key": "other"})
        self.assertEqual(self.keys.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.auth("check", "--provider", "openai", status=1), "not_ready")
        self.assertEqual(self.oauth.read_text(), "\ufeff" + json.dumps(credentials))
        self.assertEqual(self.preferences.read_text(), "\ufeff" + json.dumps(prefs))

    def test_modern_empty_store_and_project_key_do_not_resurrect_credentials(self):
        self.settings({"apiKeys": {"openai": "old"}})
        self.keys.write_text("\ufeff{}")
        self.assertEqual(self.auth("check", "--provider", "openai", status=1), "not_ready")
        self.keys.unlink()
        self.settings({})
        project = self.cwd / ".blood-pi"
        project.mkdir()
        (project / "settings.json").write_text(json.dumps({"apiKeys": {"lab": "untrusted"}}))
        self.cli("--approve", "--no-session", "-p", "check")
        self.assertFalse(self.keys.exists())

    def test_prompt_fallback_respects_trust_and_newer_folder(self):
        for base, name in [(self.agent, "glob"), (self.cwd / ".blood-pi", "local")]:
            commands = base / "commands"
            commands.mkdir(parents=True)
            (commands / f"{name}.md").write_text(f"older {name} $1")
        self.cli("--no-approve", "--no-session", "-p", "/glob word")
        self.cli("--no-approve", "--no-session", "-p", "/local word")
        self.cli("--approve", "--no-session", "-p", "/local word")
        self.cli("--approve", "--no-session", "--no-prompt-templates", "-p", "/glob word")
        modern = self.agent / "prompts"
        modern.mkdir()
        self.cli("--approve", "--no-session", "-p", "/glob word")
        self.assertEqual([r[-1]["messages"][-1]["content"][0]["text"] for r in self.requests],
                         ["older glob word", "/local word", "older local word", "/glob word", "/glob word"])
        self.assertTrue((self.agent / "commands" / "glob.md").is_file())

    def session(self, name, cwd=None):
        path = self.agent / f"{name}.jsonl"
        events = [dict(type="session", version=3, id=name, cwd=str(cwd or self.cwd), timestamp=WHEN),
                  dict(type="message", id="10000000", parentId=None, timestamp=WHEN,
                       message=dict(role="user", content=f"remember {name}", timestamp=100000)),
                  dict(type="session_info", id="20000000", parentId="10000000", timestamp=WHEN, name=name)]
        path.write_text("\ufeff" + "".join(json.dumps(e) + "\n" for e in events))
        return path

    def test_discovery_does_not_relocate_or_cross_projects(self):
        here = self.session("previous")
        other = self.session("another", self.home)
        (self.agent / "broken.jsonl").write_text("not a session")
        with self.rpc("-c") as rpc:
            self.assertEqual(rpc.call("get_state")["sessionId"], "previous")
        with self.rpc("-c", "--session-dir", str(self.dir / "separate")) as rpc:
            self.assertNotEqual(rpc.call("get_state")["sessionId"], "previous")
        self.assertTrue(here.is_file() and other.is_file())
        with self.terminal("--resume") as tty:
            tty.wait("previous")
            self.assertNotIn(b"another", tty.log)
            tty.send("\r")
            tty.wait("remember previous")
        with self.rpc("--fork", "another") as rpc:
            self.assertNotEqual(rpc.call("get_state")["sessionId"], "another")
            self.assertIn("remember another", str(rpc.call("get_messages")))

    def test_current_session_path_shadows_old_name(self):
        path = self.session("original")
        canonical = self.agent / "sessions" / ("--" + str(self.cwd).lstrip("/").replace("/", "-") + "--")
        canonical.mkdir(parents=True)
        modern = canonical / path.name
        modern.write_text(path.read_text().replace("original", "current"))
        os.utime(path, None)
        with self.rpc("-c") as rpc:
            self.assertEqual(rpc.call("get_state")["sessionId"], "current")


if __name__ == "__main__":
    unittest.main(verbosity=2)
