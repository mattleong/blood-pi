"""Run examples from the actual guides with a private profile, prefix and local servers."""

import filecmp
import json
import re
import subprocess
import unittest

from cli import BIN, ROOT, Harness


def blocks(name, syntax):
    guide = (ROOT / "docs" / f"{name}.md").read_text()
    return re.findall(rf"^```{syntax}\n(.*?)\n```$", guide, re.M | re.S)


class DocumentationTests(Harness):
    def test_provider_and_settings(self):
        providers, settings = map(json.loads, blocks("configuration", "json"))
        lab = providers["providers"]["lab"]
        lab["baseUrl"] = self.url
        self.provider(lab)
        self.settings(settings)
        self.env.pop("BPI_PRESET")
        self.expected_key = self.env["LAB_API_KEY"] = "from-configuration-example"
        self.base_args = ()
        self.cli("--no-session", "-p", "Which directory?")
        _, headers, request = self.requests[0]
        self.assertEqual({k.lower(): v for k, v in headers.items()}.get("authorization"), "Bearer from-configuration-example")
        self.assertEqual(request["model"], "demo")
        self.assertNotIn("reasoning_effort", request)
        names = {tool["function"]["name"] for tool in request["tools"]}
        self.assertIn("grep", names)
        self.assertIn("agent_start", names)
        self.assertNotIn("session_send", names)

    def install(self, status=0):
        target = self.dir / "stage" / "test prefix"
        result = subprocess.run([ROOT / "scripts" / "install.sh", self.dir / "stage", "/test prefix", BIN.parent],
                                cwd=self.cwd, env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, status, result.stderr)
        return target

    def test_installed_worker_and_prompt(self):
        target = self.install()
        self.install()
        lib = target / "libexec" / "bpi"
        executable = target / "bin" / "bpi"
        self.assertEqual(executable.resolve(), lib / "bpi")
        for name in ("bpi", "bpi-js"):
            self.assertTrue(filecmp.cmp(BIN.parent / name, lib / name, shallow=False), name)
        self.assertEqual(list(executable.parent.iterdir()), [executable])
        (self.cwd / "README.md").write_text("first document")
        (self.cwd / "CHANGELOG.md").write_text("second document")
        body = blocks("codemode", "js")[0]
        self.tool = ("codemode", {"code": body})
        result = subprocess.run([executable, *self.base_args, "--no-session", "--tools", "read,codemode",
                                 "--mode", "json", "-p", "Read the guides."], input="", env=self.env,
                                cwd=self.cwd, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        prompt = self.requests[0][2]["messages"][0]["content"]
        self.assertIn(f"{lib}/README.md", prompt)
        events = [json.loads(line) for line in result.stdout.splitlines()]
        call = next(e for e in events if e["type"] == "tool_execution_end" and e["toolName"] == "codemode")
        self.assertFalse(call["isError"], call)
        for expected in ["first document", "second document"]:
            self.assertIn(expected, str(call["result"]["content"]))

    def test_installed_links_and_code_examples(self):
        root = self.install() / "libexec" / "bpi"
        for page in root.rglob("*.md"):
            for href in re.findall(r"\]\(([^)]+)\)", page.read_text()):
                if not href.startswith(("https:", "http:")):
                    self.assertTrue((page.parent / href.split("#", 1)[0]).exists(), (page.name, href))
            for example in re.findall(r"^```json\n(.*?)\n```$", page.read_text(), re.M | re.S):
                json.loads(example)
        for guide in ["tui", "cosmic", "mcp", "codemode", "configuration", "sdk"]:
            self.assertTrue((root / "docs" / f"{guide}.md").is_file(), guide)

    def test_install_preserves_existing_command(self):
        path = self.dir / "stage" / "test prefix" / "bin" / "bpi"
        path.parent.mkdir(parents=True)
        path.write_text("preexisting application")
        self.install(status=1)
        self.assertEqual(path.read_text(), "preexisting application")


if __name__ == "__main__":
    unittest.main()
