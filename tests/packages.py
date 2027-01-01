"""Resource packages in isolated user and project roots, including Git pins."""

import json
import os
import shutil
import subprocess
import sys
import unittest

from cli import BIN, Harness


class Packages(Harness):
    pi_compat = True

    def setUp(self):
        super().setUp()
        self.pkg = self.dir / "resources"
        self.pkg.mkdir()
        self.cfg = self.agent / "settings.json"
        self.project = self.cwd / ".vampyre"
        self.project.mkdir()
        (self.pkg / "templates").mkdir()
        (self.pkg / "templates/a.md").write_text("Hello $1")
        (self.pkg / "templates/b.md").write_text("Not selected")
        (self.pkg / "templates/c.md").write_text("Filtered by manifest")
        (self.pkg / "docs/demo").mkdir(parents=True)
        (self.pkg / "docs/demo/SKILL.md").write_text("---\nname: demo\ndescription: Example skill\n---\nDo it.")
        self.manifest = {"name": "test", "pi": {"prompts": ["./templates/*.md", "!templates/c.md"], "skills": ["docs/"]}}
        (self.pkg / "package.json").write_text(json.dumps(self.manifest))

    def manage(self, *args, status=0):
        cmd = subprocess.run([BIN, *args], text=True, capture_output=True, env=self.env, cwd=self.cwd, timeout=10)
        self.assertEqual(cmd.returncode, status, cmd.stdout + cmd.stderr)
        return cmd.stdout + cmd.stderr

    def commands(self, *args):
        run = self.cli("--mode", "rpc", "--no-session", *args, data='{"type":"get_commands"}\n')
        commands = json.loads(run.stdout)["data"]["commands"]
        return {c["name"]: c["sourceInfo"] for c in commands if c.get("sourceInfo", {}).get("origin") == "package"}

    def test_local_manifest_and_scope(self):
        self.assertIn("No packages installed.", self.manage("list"))
        self.manage("install", "../resources")
        self.manage("install", self.pkg)
        self.assertEqual(json.loads(self.cfg.read_text())["packages"], ["../resources"])
        self.assertIn("User packages:\n  ../resources", self.manage("list"))
        items = self.commands()
        self.assertEqual(set(items), {"a", "b", "skill:demo"})
        self.assertEqual(items["a"]["baseDir"], str(self.pkg))
        self.assertEqual(items["a"]["scope"], "user")
        self.cli("--no-session", "-p", "/a world")
        self.assertEqual(self.requests[0][-1]["messages"][-1]["content"][0]["text"], "Hello world")
        self.manage("install", "--local", "../resources")
        self.assertIn("Project packages:", self.manage("list", "--approve"))
        self.assertEqual(self.commands("--approve")["a"]["scope"], "project")
        self.assertEqual(self.commands("--no-approve")["a"]["scope"], "user")
        self.assertIn("not trusted", self.manage("remove", "-l", "../resources", "--no-approve", status=1))
        self.manage("remove", "--approve", "-l", "../resources")
        self.manage("uninstall", "../resources")
        self.assertEqual(self.commands(), {})
        self.assertTrue((self.pkg / "templates/a.md").is_file())
        self.assertIn("does not exist", self.manage("install", "./missing", status=1))

    def test_update_selection_without_installing_or_network(self):
        self.env["VAMPYRE_OFFLINE"] = "1"
        self.env["VAMPYRE_SELF_UPDATE_COMMAND"] = "unreachable"
        self.assertIn("Skipped Vampyre update", self.manage("update", "--force"))
        self.assertIn("Skipped Vampyre update", self.manage("update", "vamp"))
        pair = self.manage("update", "--extensions", "--self", "--force")
        self.assertIn("Skipped Vampyre update", pair)
        self.assertIn("Skipped package updates", pair)
        text = self.manage("update", "--extension", "self")
        self.assertNotIn("Vampyre update", text)
        self.assertIn("Skipped package updates", text)
        self.assertIn("requires", self.manage("update", "--extension", status=1))
        self.assertIn("single update target", self.manage("update", "--models", "--all", status=1))
        self.assertIn("Unknown option", self.manage("install", "--force", "example", status=1))

    def test_source_update_runs_configured_command_without_an_upstream_feed(self):
        self.env.pop("VAMPYRE_OFFLINE")
        self.env["VAMPYRE_SELF_UPDATE_COMMAND"] = "/bin/echo local-update"
        self.assertIn("local-update", self.manage("update", "--self"))

    def test_optional_npm_transport_never_used_by_codemode_or_local_packages(self):
        from codemode import CodeMode
        log = self.dir / "argv.jsonl"
        transport = self.dir / "mock npm.py"
        transport.write_text("""
import json, sys, shutil
from pathlib import Path
log, first, *args = sys.argv[1:]
assert first == "--option with spaces"
with open(log, "a") as f:
    f.write(json.dumps(args)+"\\n")
prefix = Path(args[args.index("--prefix")+1])
path = prefix / "node_modules" / "@sample" / "demo"
if args[0] == "install":
    path.mkdir(parents=True, exist_ok=True)
    (path / "package.json").write_text('{"version":"1.1.0","pi":{"prompts":["prompts"]}}')
    (path / "prompts").mkdir(exist_ok=True)
    (path / "prompts/hello.md").write_text("installed")
else:
    assert args[0] == "uninstall"
    shutil.rmtree(path)
""")
        self.env.pop("VAMPYRE_OFFLINE")
        self.env["VAMPYRE_SKIP_VERSION_CHECK"] = "1"
        self.settings({"npmCommand": [sys.executable, str(transport), str(log), "--option with spaces"]})
        self.manage("install", "../resources")
        self.assertIn("a", self.commands())
        self.assertIn("hello from QuickJS", CodeMode.script(self, 'text("hello from QuickJS")', "--no-session"))
        self.assertFalse(log.exists())
        self.manage("install", "npm:@sample/demo@^1.0.0")
        self.assertIn("hello", self.commands())
        self.manage("remove", "npm:@sample/demo")
        first, second = map(json.loads, log.read_text().splitlines())
        self.assertEqual(first[-1], "@sample/demo@^1.0.0")
        self.assertIn("--ignore-scripts", first)
        self.assertEqual(second[-1], "@sample/demo")
        self.assertNotIn("hello", self.commands())

    def test_filters_only_narrow_manifest(self):
        self.settings({"packages": [{"source": "../resources", "skills": [], "prompts": ["templates/*.md", "-templates/b.md", "+templates/c.md"]}]})
        self.assertEqual(set(self.commands()), {"a"})
        self.assertEqual(set(self.commands("--no-prompt-templates")), set())
        (self.project / "settings.json").write_text(json.dumps({"packages": [
            {"source": "../../resources", "autoload": False, "prompts": ["-templates/a.md", "+templates/b.md"]}
        ]}))
        self.assertEqual(set(self.commands("--approve")), {"b"})
        self.assertEqual(set(self.commands("--no-approve")), {"a"})

    def test_explicit_resource_package_ignores_executable_entries(self):
        (self.pkg / "index.js").write_text("throw new Error('do not run')")
        self.manifest["pi"]["extensions"] = ["./index.js"]
        (self.pkg / "package.json").write_text(json.dumps(self.manifest))
        self.assertEqual(set(self.commands("-e", self.pkg)), {"a", "b", "skill:demo"})
        self.assertEqual(self.commands(), {})

    @unittest.skipUnless(shutil.which("git"), "requires git")
    def test_git_package_with_pin_and_dirty_checkout(self):
        def git(*args):
            subprocess.run(["git", *args], cwd=self.pkg, env=self.env, check=True, capture_output=True)

        self.env.pop("VAMPYRE_OFFLINE")
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_COUNT="1",
                        GIT_CONFIG_KEY_0=f"url.{self.pkg.as_uri()}.insteadOf", GIT_CONFIG_VALUE_0="https://example.invalid/org/test",
                        GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.invalid",
                        GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL="fixture@example.invalid")
        git("init", "-b", "main")
        git("add", ".")
        git("commit", "-m", "initial")
        git("tag", "-a", "v1", "-m", "pinned release")
        (self.pkg / "templates/d.md").write_text("New")
        git("add", ".")
        git("commit", "-m", "later")
        git("tag", "v2")
        target = "git:example.invalid/org/test@v1"
        self.manage("install", target)
        self.assertNotIn("d", self.commands())
        self.manage("install", "--offline", target)
        before = self.cfg.read_bytes()
        for ref in ("v2", "main", "missing"):
            with self.subTest(ref=ref):
                other = f"git:example.invalid/org/test@{ref}"
                self.assertIn("offline", self.manage("install", "--offline", other, status=1))
                self.assertEqual(self.cfg.read_bytes(), before)
                commands = self.commands("--offline")
                self.assertIn("a", commands)
                self.assertNotIn("d", commands)
        self.manage("update", target)
        self.assertNotIn("d", self.commands())
        self.manage("install", "https://example.invalid/org/test")
        self.assertIn("d", self.commands())
        checkout = self.agent / "git/example.invalid/org/test"
        (checkout / "extra.txt").write_text("keep")
        self.assertIn("local changes", self.manage("update", "--extensions", status=1))
        self.manage("remove", target)
        self.assertEqual((checkout / "extra.txt").read_text(), "keep")


if __name__ == "__main__":
    unittest.main(verbosity=2)
