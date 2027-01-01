"""How a session's system messages, settings and CLI flags choose its tools."""
import json
import os
import subprocess
import unittest

from cli import BIN, Harness
import terminal


class Loadout(Harness):
    pi_compat = True

    terminal = terminal.TerminalTests.terminal

    def names(self):
        return [tool["function"]["name"] for tool in self.requests[-1][-1].get("tools", [])]

    def start(self, *args):
        self.cli("--session-id", "toolset-start", *args, "-p", "first message")
        return next(self.agent.rglob("*_toolset-start.jsonl"))

    def resume(self, file, *args, command=BIN):
        result = subprocess.run([command, *self.base_args, "--session", str(file), *args, "-p", "resume now"],
                                cwd=self.cwd, env=self.env, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.names()

    def test_resume_and_cli(self):
        file = self.start("--tools", "read,grep")
        self.settings({"defaultTools": ["bash", "edit"]})
        self.assertEqual(self.resume(file), ["read", "grep"])
        self.assertEqual(self.resume(file, "--tools", "+ls,-read"), ["grep", "ls"])
        self.assertEqual(self.resume(file, "--exclude-tools", "g*"), ["ls"])
        self.assertEqual(self.resume(file, "--tools", "find,read"), ["find", "read"])
        self.assertEqual(self.resume(file, "--no-builtin-tools"), [])
        self.assertEqual(self.resume(file), [])

    @unittest.skipUnless(os.getenv("VAMPYRE_REFERENCE_BINARY"), "set VAMPYRE_REFERENCE_BINARY to exchange live sessions")
    def test_pi_round_trip(self):
        pi = os.environ["VAMPYRE_REFERENCE_BINARY"]
        subprocess.run([pi, *self.base_args, "--tools", "read,grep", "-p", "from pi"],
                       cwd=self.cwd, env=self.env, check=True, text=True, capture_output=True, timeout=10)
        file = next(self.agent.rglob("*.jsonl"))
        self.assertEqual(self.resume(file, "--tools", "+ls,-grep"), ["read", "ls"])
        self.assertEqual(self.resume(file, command=pi), ["read", "ls"])
        self.assertEqual(self.resume(file, "--tools", "read,write", command=pi), ["read", "write"])
        self.assertEqual(self.resume(file), ["read", "write"])

    def test_compaction_and_later_tools(self):
        file = self.start("--tools", "read,grep")
        self.resume(file, "--tools", "-grep,+find")
        rows = [json.loads(s) for s in file.read_text().splitlines()]
        kept = self.user(rows, "resume now")
        changes = {"type": "compaction", "firstKeptEntryId": kept["id"], "id": "ab002244", "summary": "tools",
                   "tokensBefore": 600, "parentId": rows[-1]["id"], "timestamp": rows[-1]["timestamp"]}
        with file.open("a") as stream:
            print(json.dumps(changes), file=stream)
        self.assertEqual(self.resume(file), ["read", "find"])
        names = self.resume(file, "--plugin", "background-task")
        self.assertIn("background_task", names)
        self.assertNotIn("grep", names)
        self.assertNotIn("background_task", self.resume(file))

    @staticmethod
    def user(rows, label):
        return next(r for r in rows if r.get("message", {}).get("role") == "user"
                    and label in str(r["message"]["content"]))

    def test_fork(self):
        file = self.start("--tools", "read,ls")
        self.assertEqual(self.resume(file, "--tools", "-read,+edit"), ["ls", "edit"])
        with self.rpc("--session", str(file)) as proc:
            entry = self.user(proc.call("get_entries")["entries"], "first message")
            proc.call("fork", entryId=entry["id"])
            proc.call("prompt", message="changed course")
            proc.until(lambda event: event["type"] == "agent_settled")
            self.assertEqual(self.names(), ["read", "ls"])

    def test_empty_defaults_replace_rather_than_inherit(self):
        local = self.cwd / ".vampyre"
        local.mkdir()
        for base, project, wanted in [
            (["read", "bash"], [], []),
            ([], ["+grep"], ["grep"]),
            ([], ["-bash"], []),
        ]:
            with self.subTest(base=base, project=project):
                self.settings({"defaultTools": base})
                (local / "settings.json").write_text(json.dumps({"defaultTools": project}))
                self.cli("--no-session", "--approve", "-p", "local")
                self.assertEqual(self.names(), wanted)

    def test_project_modifiers(self):
        self.settings({"defaultTools": ["read", "bash", "+codemode"]})
        local = self.cwd / ".vampyre"
        local.mkdir()
        (local / "settings.json").write_text(json.dumps({"defaultTools": ["-codemode", "+grep", "-bash"]}))
        self.cli("--no-session", "--approve", "-p", "local")
        self.assertEqual(self.names(), ["read", "grep"])
        self.cli("--no-session", "--no-approve", "-p", "global")
        self.assertEqual(self.names(), ["read", "bash", "codemode"])
        self.cli("--no-session", "--approve", "--tools", "+codemode", "-p", "plus")
        self.assertEqual(self.names(), ["read", "grep", "codemode"])

    def test_reload_adds_defaults_without_erasing_current_choices(self):
        self.settings({"defaultTools": ["read"]})
        with self.terminal("--no-session", "--tools", "-edit,+ls") as tty:
            tty.send("before\r")
            tty.wait("Done ✓")
            self.assertEqual(self.names(), ["read", "ls"])
            self.settings({"defaultTools": ["grep", "edit"]})
            tty.send("/reload\r")
            tty.wait("Reloaded skills")
            tty.send("after\r")
            tty.wait("Done ✓")
            self.assertEqual(self.names(), ["read", "ls", "grep"])

    def test_code_only_persists_callable_tools(self):
        self.settings({"codemode": {"mode": "only"}})
        file = self.start("--tools", "read,codemode")
        self.assertEqual(self.names(), ["codemode"])
        rows = [json.loads(s) for s in file.read_text().splitlines()]
        update = next(entry["message"] for entry in rows if entry.get("message", {}).get("role") == "system")
        self.assertEqual([t["name"] for t in update["toolsAdded"]], ["read", "codemode"])
        self.tool = ("codemode", {"code": 'text(await tools.read({path: "note.txt"}))'})
        self.assertEqual(self.resume(file), ["codemode"])
        self.assertIn("a note", str(self.requests[-1][-1]["messages"][-1]))

    def test_windows_powershell_declaration_on_unix(self):
        self.tool = ("powershell", {"command": "echo hello"})
        self.cli("--no-session", "--tools", "powershell", "-p", "shell")
        self.assertEqual(self.names(), ["powershell"])
        self.assertIn("The powershell tool is only available on Windows.", str(self.requests[-1][-1]["messages"][-1]))


if __name__ == "__main__":
    unittest.main()
