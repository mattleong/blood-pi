"""Resource precedence, command metadata and provider-visible skill instructions."""

import json
import os
import subprocess
import unittest

from cli import Harness, BIN


class Resources(Harness):
    pi_compat = True

    def setUp(self):
        super().setUp()
        self.project = self.cwd / ".vampyre"
        (self.cwd / ".git").mkdir()
        for root, prefix in [(self.project, "p"), (self.agent, "u"), (self.cwd / ".agents", "cp"),
                             (self.home / ".agents", "hu")]:
            skills = root / "skills"
            for rel in ["root.md", "sub/doc.md", "excluded/SKILL.md", "ignored.md", "rem/SKILL.md",
                        "priority/SKILL.md", "noname/other.md", "sub/kit/SKILL.md", "sub/kit/docs/hidden.md"]:
                path = skills / rel
                path.parent.mkdir(exist_ok=True, parents=True)
                name = prefix + "-" + rel.replace("/", "-").replace(".md", "").lower()
                tag = "pri" if "priority" in rel else name
                field = "" if "noname" in rel or "rem/" in rel else f"name: {tag}\n"
                path.write_text(f"---\n{field}description: {name}\n---\nBody {name}\n")
            (skills / ".gitignore").write_text("excluded/\nignored.md\n")
            if root not in (self.project, self.agent):
                continue
            for name in ["same", "p" + prefix, "excluded", "linked", "sub/nested", "other", "withspace"]:
                f = root / "prompts" / (name + ".md")
                f.parent.mkdir(exist_ok=True, parents=True)
                f.write_text((prefix + " " + name) if name != "withspace" else "\n   \n ## " + "wow" * 27)
            (root / "prompts/link-me.md").symlink_to(root / "prompts/linked.md")
            (root / "prompts/.ignore").write_text("excluded.md\n")

    def commands(self, *args, command=BIN, trust="--approve"):
        result = subprocess.run([command, *self.base_args, trust, "--no-session", "--mode", "rpc", *args],
                                cwd=self.cwd, env=self.env, input='{"type":"get_commands"}\n',
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        commands = json.loads(result.stdout)["data"]["commands"]
        return [c for c in commands if c["source"] in ("skill", "prompt")]

    def test_discovery_and_link_cycles(self):
        (self.project / "skills/sub/cycle").symlink_to(self.project / "skills")
        (self.cwd / ".gitignore").write_text(".vampyre\n.agents\n")
        rows = self.commands()
        self.assertEqual([x["name"] for x in rows], [
            "link-me", "other", "pp", "same", "withspace", "pu", "skill:pri", "skill:rem", "skill:p-root",
            "skill:p-sub-kit-skill", "skill:noname", "skill:cp-sub-doc", "skill:cp-sub-kit-skill",
            "skill:u-root", "skill:u-sub-kit-skill", "skill:hu-sub-doc", "skill:hu-sub-kit-skill"])
        self.assertEqual(rows[3]["description"], "p same")
        self.assertEqual(rows[3]["sourceInfo"]["baseDir"], str(self.project))
        self.assertEqual(rows[6]["description"], "p-priority-skill")
        self.assertEqual(rows[10]["sourceInfo"]["baseDir"], str(self.cwd / ".agents"))
        self.assertEqual(len(rows[4]["description"]), 63)
        self.assertTrue(rows[4]["description"].endswith("..."))
        self.assertEqual([c["description"] for c in self.commands(trust="--no-approve") if c["name"] == "same"],
                         ["u same"])

    def test_override_and_expansion(self):
        self.settings(dict(prompts=["-prompts/pu.md", "prompts/sub"], skills=["-skills/root.md"]))
        rows = self.commands()
        names = [r["name"] for r in rows]
        self.assertNotIn("pu", names)
        self.assertNotIn("skill:u-root", names)
        self.assertIn("skill:p-root", names)
        self.assertEqual(rows[5]["name"], "nested")
        self.assertEqual(rows[5]["sourceInfo"]["source"], "local")
        (self.agent / "prompts/play.md").write_bytes(
            b"---\r\ndescription: test\r\n---\r\n \r\n  Args $1 / ${2:-unset} / ${@:1:2}  \r\n")
        self.cli("--no-session", "-p", '/play "one two"')
        self.assertEqual(self.requests[-1][2]["messages"][-1]["content"][0]["text"], "Args one two / unset / one two")
        self.cli("--no-session", "--approve", "-p", "/skill:noname use it")
        text = self.requests[-1][2]["messages"][-1]["content"][0]["text"]
        self.assertIn('name="noname"', text)
        self.assertTrue(text.endswith("Body cp-noname-other\n</skill>\n\nuse it"))

    def test_indirect_reader(self):
        (self.agent / "skills/visible.md").write_text("---\nname: visible\ndescription: It's <useful> & compact\n---\nHi")
        (self.agent / "skills/secret.md").write_text(
            "---\nname: hidden\ndescription: Hidden skill\ndisable-model-invocation: true\n---\nSecret")
        self.settings(dict(codemode={"mode": "only"}))
        self.cli("--no-session", "--tools", "read,codemode", "-p", "hello")
        prompt = self.requests[-1][2]["messages"][0]["content"]
        self.assertIn("Load a skill's file when the task matches its description.", prompt)
        self.assertIn("It&apos;s &lt;useful&gt; &amp; compact", prompt)
        self.assertNotIn("Hidden skill", prompt)
        self.cli("--no-session", "--tools", "codemode", "-p", "hello")
        self.assertNotIn("<available_skills>", self.requests[-1][2]["messages"][0]["content"])

    @unittest.skipUnless(os.getenv("VAMPYRE_REFERENCE_BINARY"), "set VAMPYRE_REFERENCE_BINARY for live resource comparisons")
    def test_reference(self):
        # Present the same project resource tree under each client's native name.
        original = self.cwd / ".pi"
        original.symlink_to(self.project, target_is_directory=True)
        skill = str(self.agent / "skills/root.md")
        prompt = str(self.agent / "prompts/pu.md")
        for settings, options in [
            ({}, []),
            (dict(prompts=["-prompts/pu.md", "!prompts/other.md", "prompts/sub"], skills=["-skills/root.md"]), []),
            ({}, ["--prompt-template", prompt, "--skill", skill]),
            ({}, ["--no-skills", "--no-prompt-templates", "--skill", skill]),
        ]:
            with self.subTest(settings=settings, options=options):
                self.settings(settings)
                expected = self.commands(*options, command=os.environ["VAMPYRE_REFERENCE_BINARY"])
                paths = json.dumps(expected).replace(str(original), str(self.project))
                self.assertEqual(self.commands(*options), json.loads(paths))
