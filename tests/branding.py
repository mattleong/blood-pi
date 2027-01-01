"""The executable name, the product release and the Pi data formats evolve independently."""
import json
from pathlib import Path
import shutil
import unittest

import auth
from cli import Harness


class Branding(Harness):
    auth = auth.AuthTests.auth

    def test_commands_and_product_release(self):
        self.assertEqual(self.cli("--version").stdout.strip(), "0.0.1")
        self.assertEqual(self.cli("-v").stdout.strip(), "0.0.1")
        help_text = self.cli("--help").stdout
        self.assertIn("Vampyre", help_text.splitlines()[0])
        self.assertIn("vamp [options]", help_text)
        self.assertIn("~/.vampyre/agent", help_text)
        self.assertNotIn("~/.pi/", help_text)
        root = Path(__file__).resolve().parent.parent
        for manifest in (root / "package.blood", root / "runtime/package.blood"):
            self.assertIn('version: "0.0.1"', manifest.read_text())
        self.assertIn("## [0.0.1]", (root / "CHANGELOG.md").read_text())

    def test_profiles_do_not_share_credentials_trust_sessions_or_project_resources(self):
        self.env.pop("VAMPYRE_AGENT_DIR")
        old = self.home / ".pi/agent"
        self.env.update(BPI_AGENT_DIR=str(old), PI_CODING_AGENT_DIR=str(old), BPI_SESSION_DIR="~/retired")
        new = self.home / ".vampyre/agent"
        for folder, allowed, secret, key in ((old, True, "old", "old_template"), (new, False, "new", "current")):
            shutil.copytree(self.agent, folder)
            (folder / "trust.json").write_text(json.dumps({str(self.cwd): allowed}))
            (folder / "auth.json").write_text(json.dumps({"openai": {"type": "api_key", "key": secret}}))
            prompts = self.cwd / folder.parent.name / "prompts"
            prompts.mkdir(parents=True)
            (prompts / f"{key}.md").write_text(f"{key} expanded")
        old_files = {p: p.read_bytes() for p in old.rglob("*") if p.is_file()}
        self.assertEqual(self.auth("print-api-key", "--provider", "openai"), "new")
        self.auth("logout", "openai")
        self.assertEqual(json.loads((new / "auth.json").read_text()), {})
        for options, input_text, expected in [
            ([], "/current", "/current"),
            (["--approve"], "/current", "current expanded"),
            (["--approve"], "/old_template", "/old_template"),
        ]:
            self.cli("-p", *options, input_text)
            messages = self.requests[-1][-1]["messages"]
            self.assertIn("inside Vampyre,", messages[0]["content"])
            self.assertEqual(messages[-1]["content"][0]["text"], expected)
        logs = list((new / "sessions").rglob("*.jsonl"))
        self.assertEqual(len(logs), 3)
        self.assertEqual(json.loads(logs[0].read_text().splitlines()[0])["version"], 3)
        self.assertEqual({p: p.read_bytes() for p in old.rglob("*") if p.is_file()}, old_files)

    def test_profile_and_session_overrides(self):
        custom = self.home / "selected"
        shutil.copytree(self.agent, custom)
        self.env.update(VAMPYRE_AGENT_DIR="~/selected", VAMPYRE_SESSION_DIR="~/records",
                        PI_CODING_AGENT_SESSION_DIR="~/unused")
        (custom / "prompts").mkdir()
        (custom / "prompts/which.md").write_text("custom")
        self.cli("-p", "/which")
        self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"], "custom")
        self.assertEqual(len(list((self.home / "records").glob("*.jsonl"))), 1)
        self.assertFalse((self.home / "unused").exists())
        self.cli("-p", "--agent-dir", str(self.agent), "--session-dir", "~/chosen", "/which")
        self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"], "/which")
        self.assertEqual(len(list((self.home / "chosen").glob("*.jsonl"))), 1)
        self.assertFalse((self.home / ".pi").exists())
        self.assertFalse((self.home / ".vampyre").exists())


if __name__ == "__main__":
    unittest.main()
