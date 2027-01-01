"""Managed npm resources. No registry connections, JavaScript or npm required."""
import json
import sys

from cli import Harness
import packages


class PackageVersions(Harness):
    pi_compat = True

    commands = packages.Packages.commands
    manage = packages.Packages.manage

    def setUp(self):
        super().setUp()
        self.env.pop("VAMPYRE_OFFLINE")
        self.env["VAMPYRE_SKIP_VERSION_CHECK"] = "1"
        self.log = self.dir / "commands.jsonl"
        self.registry = self.dir / "registry.json"
        self.tool = None
        script = self.dir / "transport.py"
        self.command = [sys.executable, str(script), str(self.log), str(self.registry)]
        script.write_text("""
from pathlib import Path
import sys, json
log, registry, command, *args = sys.argv[1:]
with open(log, "a") as f:
    f.write(json.dumps([command, *args])+"\\n")
versions = json.loads(Path(registry).read_text())
if command == "view":
    spec = args[0]
    assert args[1:] == ["version", "--json"]
    print(json.dumps(versions[spec]))
else:
    assert command == "install"
    assert "--ignore-scripts" in args
    root = Path(args[args.index("--prefix") + 1]) / "node_modules"
    for spec in args[args.index("--") + 1:]:
        key = spec.removesuffix("@latest")
        value = versions[key]
        version = value[0] if isinstance(value, list) else value
        folder = root / spec.rsplit("@", 1)[0]
        (folder / "prompts").mkdir(parents=True, exist_ok=True)
        for old in (folder / "prompts").glob("*.md"):
            old.unlink()
        (folder / "prompts" / (folder.name + version + ".md")).write_text("hi")
        (folder / "package.json").write_text(json.dumps({"name": folder.name, "version": version, "pi": {"prompts": ["prompts"]}}))
""")

    def capture(self):
        if not self.log.exists():
            return []
        calls = [json.loads(s) for s in self.log.read_text().splitlines()]
        self.log.unlink()
        return calls

    def configure(self, versions, *specs):
        self.settings(dict(npmCommand=self.command, packages=[f"npm:{spec}" for spec in specs]))
        self.registry.write_text(json.dumps(versions))

    def test_selective_resolution(self):
        self.configure({"demo@^1 || >=2 <3": "1.4.0"}, "demo@^1 || >=2 <3")
        self.assertIn("demo1.4.0", self.commands())
        install, = self.capture()
        self.assertEqual(install[-1], "demo@^1 || >=2 <3")
        self.configure({}, "demo@~1.4.0")
        self.assertIn("demo1.4.0", self.commands())
        self.assertEqual(self.capture(), [])
        self.configure({"demo@2.0.1": "2.0.1"}, "demo@2.0.1")
        self.env["VAMPYRE_OFFLINE"] = "1"
        self.assertEqual(self.commands(), {})
        self.assertEqual(self.capture(), [])
        self.env.pop("VAMPYRE_OFFLINE")
        self.assertIn("demo2.0.1", self.commands())
        change, = self.capture()
        self.assertEqual(change[-1], "demo@2.0.1")
        self.manage("update", "--extensions")
        self.assertIn("demo2.0.1", self.commands())
        self.assertEqual(self.capture(), [])

    def test_update_batches_ranges_without_downgrades(self):
        before = {"one": "1.1.0", "two@^1.0": "1.1.0", "three": "2.2.0",
                  "four": "2.1.0", "fixed@1.0.0": "1.0.0"}
        self.configure(before, *before)
        self.assertEqual(len(self.commands()), 5)
        self.capture()
        after = {"one": "1.2.1", "two@^1.0": ["1.5.2", "1.1.0", "2.0.0"],
                 "three": "1.9.9", "four": "2.1.0"}
        self.configure(after, *before)
        self.manage("update", "--extensions")
        events = self.capture()
        self.assertCountEqual([event[1] for event in events if event[0] == "view"], after.keys())
        install, = [event for event in events if event[0] == "install"]
        self.assertCountEqual(install[install.index("--") + 1:], ["one@latest", "two@^1.0"])
        self.assertEqual(set(self.commands()), {"one1.2.1", "two1.5.2", "three2.2.0", "four2.1.0", "fixed1.0.0"})
        self.assertEqual(self.capture(), [])

    def test_temporary_sources_refresh_only_when_outdated(self):
        self.configure({"one": "1.0.0"})
        self.assertIn("one1.0.0", self.commands("-e", "npm:one"))
        self.assertEqual([call[0] for call in self.capture()], ["install"])
        self.assertIn("one1.0.0", self.commands("-e", "npm:one"))
        self.assertEqual([call[0] for call in self.capture()], ["view"])
        self.configure({"one": "1.1.0"})
        self.assertIn("one1.1.0", self.commands("-e", "npm:one"))
        self.assertEqual([call[0] for call in self.capture()], ["view", "install"])
        self.configure({"one@1.1.0": "1.1.0"})
        self.assertIn("one1.1.0", self.commands("-e", "npm:one@1.1.0"))
        self.assertEqual([call[0] for call in self.capture()], ["install"])
        self.assertIn("one1.1.0", self.commands("-e", "npm:one@1.1.0"))
        self.env["VAMPYRE_OFFLINE"] = "1"
        self.assertIn("one1.1.0", self.commands("-e", "npm:one"))
        self.assertEqual(self.capture(), [])
