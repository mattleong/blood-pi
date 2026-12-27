"""Portable Pi viewer export through CLI, RPC and a pseudo-terminal."""

from base64 import b64decode, b64encode
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import unittest

import terminal
from cli import BIN, Harness
from fixtures.oauth import mock_tls
from fixtures.viewer import TITLE, transcript


def payload(text):
    match = re.search(r'<script id="session-data" type="application/json">([^<]*)</script>', text)
    return json.loads(b64decode(match.group(1), validate=True))


class Export(Harness):
    def setUp(self):
        super().setUp()
        self.source = self.cwd / "sample.jsonl"
        self.fixture = transcript(self.source, self.cwd)
        self.file = self.cwd / "viewer.html"

    def export(self, *args, ok=True):
        result = subprocess.run([BIN, "--export", str(self.source), *args], text=True,
                                cwd=self.cwd, env=self.env, capture_output=True, timeout=7)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return result.stdout if ok else result.stderr

    def test_offline_archive_is_pi_compatible_and_scripts_are_pinned(self):
        self.export(self.file)
        html = self.file.read_text()
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(TITLE, html)
        self.assertNotIn("<script>window.__untrusted", html)
        self.assertIn("default-src 'none'", html)
        self.assertIn("img-src data:", html)
        policy = re.search(r"script-src ([^\"]+)", html).group(1)
        hashes = {"'sha256-" + b64encode(sha256(s.encode()).digest()).decode() + "'"
                  for s in re.findall(r"<script>(.*?)</script>", html, re.S)}
        self.assertEqual(set(policy.split()), hashes)
        self.assertEqual(len(hashes), 4)
        self.assertIn('id="tree-search"', html)
        self.assertEqual(html.count("<article "), len(self.fixture) - 1)
        data = payload(html)
        self.assertEqual(data["header"], self.fixture[0])
        self.assertEqual(data["entries"], self.fixture[1:])
        self.assertEqual(data["leafId"], self.fixture[-1]["id"])

    def share_source(self):
        self.fixture[0]["parentSession"] = "/private/other-project/parent-session.jsonl"
        self.source.write_text("".join(json.dumps(row) + "\n" for row in self.fixture))
        return [e for i, e in enumerate(self.fixture) if i and i not in (5, 6)]

    def share(self, receipt):
        with terminal.TerminalTests.terminal(self, "--approve", "--session", str(self.source), rows=40, ready="Reference image") as tty:
            tty.send("/share\r")
            tty.wait("Current branch only")
            tty.wait("may contain secrets")
            tty.send("\x1b[B\r")
            tty.wait(receipt)

    def test_gist_omits_other_branches_in_readable_and_embedded_data(self):
        branch = self.share_source()
        self.env.update(PATH=str(self.dir) + os.pathsep + self.env["PATH"],
                        BPI_SHARE_VIEWER_URL="https://viewer.test/", PI_SHARE_VIEWER_URL="https://legacy.test/")
        (self.agent / "settings.json").write_text('{"sessionShareDestination":"gist"}')
        stub = self.dir / "gh"
        stub.write_text("""#!/bin/sh
if [ "$1 $2" = 'auth status' ]; then exit 0; fi
[ "$1 $2 $3" = 'gist create --public=false' ] || exit 1
cp "$4" "$HOME/uploaded"
printf '%s' "$4" > "$HOME/temporary"
echo "https://gist.github.com/fixture/$BPI_TEST_ID"
""")
        stub.chmod(0o700)
        self.env.update(BPI_TEST_ID="abc123")
        self.share("https://viewer.test/#abc123")
        self.assertFalse(Path((self.home / "temporary").read_text()).parent.exists())
        html = (self.home / "uploaded").read_text()
        self.assertIn("blood pi &nbsp;", html)
        for excluded in ("Rejected branch", "fixed 512 byte", "parent-session.jsonl"):
            self.assertNotIn(excluded, html)
        self.assertIn("Reference image", html)
        data = payload(html)
        self.assertEqual(data["entries"], branch)
        self.assertNotIn("parentSession", data["header"])
        self.assertEqual(data["leafId"], branch[-1]["id"])
        self.assertIn("You are", data["systemPrompt"])
        self.export(self.file)
        self.assertEqual(payload(self.file.read_text())["entries"], self.fixture[1:])
        self.env.update(BPI_TEST_ID="")
        self.share("Failed to parse gist ID")
        self.assertFalse(Path((self.home / "temporary").read_text()).parent.exists())

    def test_radius_omits_other_branches_and_appends_viewer_metadata(self):
        branch = self.share_source()
        uploaded = []

        def receive(method, headers, path, raw):
            uploaded.append((method, headers, path, raw))
            return 200, {"artifact": {"canonical_url": "https://radius.pi.dev/test-saved"}}

        mock_tls(self, ["radius.pi.dev"], receive)
        (self.agent / "settings.json").write_text('{"sessionShareDestination":"radius"}')
        token = dict(type="oauth", access="local-fixture", refresh="offline",
                     gateway="https://radius.pi.dev", expires=9999999999000)
        (self.agent / "auth.json").write_text(json.dumps(dict(radius=token)))
        self.share("https://radius.pi.dev/test-saved")
        (method, headers, path, raw), = uploaded
        self.assertEqual((method, path), ("POST", "/v1/artifacts?visibility=organization&title=blood+pi+session"))
        self.assertEqual(headers["Content-Type"], "application/x-ndjson")
        self.assertEqual(headers["Authorization"], "Bearer local-fixture")
        header, *entries, extra = map(json.loads, raw.splitlines())
        self.assertNotIn("parentSession", header)
        self.assertEqual(entries, branch)
        self.assertEqual(extra["parentId"], entries[-1]["id"])
        self.assertEqual(extra["customType"], "pi.share")
        self.assertIn("You are", extra["data"]["systemPrompt"])
        self.assertIn("read", {tool["name"] for tool in extra["data"]["tools"]})

    def test_alias_and_default_name(self):
        original = self.source.read_bytes()
        self.file.symlink_to(self.source)
        self.export(self.file, ok=False)
        self.assertEqual(self.source.read_bytes(), original)
        self.export(self.source.name, ok=False)
        self.assertEqual(self.source.read_bytes(), original)
        self.export()
        self.assertTrue((self.cwd / "blood-pi-session-sample.html").exists())

    def test_rpc_requires_persisted_history(self):
        with self.rpc("--no-session") as client:
            self.assertIn("in-memory", client.call("export_html", outputPath=str(self.file), ok=False))
        self.assertFalse(self.file.exists())
        with self.rpc() as client:
            self.assertIn("Nothing to export", client.call("export_html", outputPath=str(self.file), ok=False))
            client.call("prompt", message="hi")
            client.until(lambda e: e["type"] == "agent_settled")
            name = client.call("export_html", outputPath=str(self.file))["path"]
            self.assertEqual(Path(name), self.file)
            data = payload(self.file.read_text())
            self.assertIn("You are", data["systemPrompt"])
            self.assertIn("read", {t["name"] for t in data["tools"]})
            self.assertEqual(data["entries"], client.call("get_entries")["entries"])

    def test_codemode_presentations_survive_reused_ids_without_unescaped_text(self):
        self.tool = ("codemode", {"code": 'text(await tools.read({path:"note.txt"}))'})
        with self.rpc("--preset", "cosmic", "--approve", "--tools", "+codemode") as client:
            for i in range(2):
                (self.cwd / "note.txt").write_text(f"archived reading {i} </span><script>evil()</script>\n")
                client.call("prompt", message="Review the record")
                client.until(lambda e: e["type"] == "agent_settled")
            client.call("export_html", outputPath=str(self.file))
            data = payload(self.file.read_text())
            self.assertEqual(data["entries"], client.call("get_entries")["entries"])
            results = [e for e in data["entries"] if e.get("message", {}).get("role") == "toolResult"]
            self.assertEqual([r["message"]["toolCallId"] for r in results], ["call_one"] * 2)
            self.assertEqual(set(data["previewsByEntry"]), {r["id"] for r in results})
            for i, result in enumerate(results):
                preview = data["previewsByEntry"][result["id"]]
                self.assertTrue(preview["nested"])
                self.assertIn("codemode", preview["callHtml"])
                full = preview["resultHtmlExpanded"]
                self.assertIn("note.txt", full)
                self.assertIn(f"archived reading {i}", full)
                self.assertIn("&lt;script&gt;evil()", full)
                self.assertNotIn("<script>", full)
                self.assertNotIn("\x1b", full)
            source = client.call("get_state")["sessionFile"]
        self.source = Path(source)
        self.export(self.file)
        self.assertNotIn("previewsByEntry", payload(self.file.read_text()))
        self.export(self.file, "--preset", "cosmic")
        self.assertEqual(payload(self.file.read_text())["previewsByEntry"], data["previewsByEntry"])

    def test_interactive_exports_tree_or_selected_branch(self):
        with terminal.TerminalTests.terminal(self, "--approve", "--session", str(self.source), rows=80) as tty:
            tty.send("/export viewer.html\r")
            tty.wait("Exported to:")
            self.assertEqual(payload(self.file.read_text())["entries"], self.fixture[1:])
            tty.send("/export chosen.jsonl\r")
            branch = self.cwd / "chosen.jsonl"
            tty.wait("Exported to:")
            rows = list(map(json.loads, branch.read_text().splitlines()))
            self.assertNotIn("Rejected branch", branch.read_text())
            self.assertIn("Reference image", branch.read_text())
            self.assertEqual(rows[1]["parentId"], None)
            for older, newer in zip(rows[1:], rows[2:]):
                self.assertEqual(newer["parentId"], older["id"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
