"""Run real CodeMode programs against local tools, with optional Pi comparisons."""
import json
import os
import subprocess
import sys
import unittest

from cli import BIN, Harness, ROOT


BUILTIN = [
    "api('read')", "api('bash')", "api('edit')", "api('grep')", "api('find')", "api('ls')",
    "api('write')", "api('read','edit')", "api(['read','edit'])", "api('read','read')", "api()",
    "api({query:'file',limit:2})", "api('nothingknown')", "api('READ')", "describeTool('read')",
    "describeTool('edit')", "describeTool('READ')", "describeNamespace('none')", "searchTools('read')",
    "searchTools('read',{limit:2})", "searchTools('')", "searchTools('file',{namespace:'missing'})",
    "ALL_TOOLS.map(t=>t.name)", "api(null)", "api({namespace:'invalid',query:'read'})",
    "api('read','notfound')", "api({query:'path'})", "api({query:'foo',limit:0})",
    "describeTool(22)", "api(3)",
]
SERVER = [
    "api('mcp__demo_server')", "api('demo-server')", "api('get_one')",
    "api('mcp__demo_server__get_one')", "describeNamespace('demo-server')",
    "describeNamespace('mcp__demo_server')", "describeTool('mcp__demo_server__get_one')",
    "describeTool('get_one')", "api({namespace:'demo-server',query:'one'})", "searchTools('demo')",
    "searchTools('one',{namespace:'demo-server'})", "api('list_mcp_resources')",
    "api({namespace:'demo-server'})", "api('mcp.demo_server.get_one')", "api('read_mcp_resource')",
]


class Discovery(Harness):
    def answer(self, names, queries, binary=BIN):
        calls = ["await run(() => " + query + ")" for query in queries]
        self.tool = ("codemode", {"code": """
            const answers = []
            const run = async f => {
                try { answers.push((await f()) ?? null) }
                catch (error) { answers.push({error: error.message}) }
            }
            """ + "\n".join(calls) + "\nreturn {answers}"})
        result = subprocess.run([binary, *self.base_args, "--no-session", "--mode", "json",
                                 "--tools", names, "discover"],
                                cwd=self.cwd, env=self.env, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        end = next(e for e in map(json.loads, result.stdout.splitlines()) if e["type"] == "tool_execution_end")
        self.assertFalse(end["isError"], end["result"])
        text = "".join(item["text"] for item in end["result"]["content"])
        answers = json.loads(text.split("Output:\n", 1)[1])["answers"]
        self.assertEqual(len(answers), len(queries))
        self.assertFalse(all(row is None for row in answers))
        return dict(zip(queries, answers))

    def compare(self, names, queries):
        actual = self.answer(names, queries)
        if os.getenv("VAMPYRE_REFERENCE_BINARY"):
            expected = self.answer(names, queries, os.environ["VAMPYRE_REFERENCE_BINARY"])
            for query in queries:
                with self.subTest(query=query):
                    self.assertEqual(actual[query], expected[query])
        return actual

    def test_builtins(self):
        data = self.compare("read,edit,write,bash,grep,ls,find,codemode", BUILTIN)
        self.assertEqual(data["api(['read','edit'])"], data["api('read','edit')"])
        self.assertEqual(data["api('READ')"], data["api('read')"])
        self.assertIsNone(data["describeTool('READ')"])
        self.assertEqual(data["searchTools('')"], [])
        self.assertEqual(data["ALL_TOOLS.map(t=>t.name)"],
                         ["read", "bash", "edit", "write", "grep", "find", "ls"])

    def test_server(self):
        server = {"command": sys.executable, "exposure": "direct", "toolExposure": {"secret": "hidden"},
                  "args": [str(ROOT / "tests/fixtures/mcp_stdio.py"), str(self.dir / "peer.log")]}
        (self.agent / "mcp.json").write_text(json.dumps({"mcpServers": {"demo-server": server}}))
        data = self.compare("+codemode", SERVER)
        self.assertEqual(data["api('demo-server')"], data["api('mcp.demo_server.get_one')"])
        self.assertIn("type McpContent =", data["api('demo-server')"])
        self.assertEqual(data["describeNamespace('demo-server')"]["tools"], ["mcp__demo_server__get_one"])


if __name__ == "__main__":
    unittest.main()
