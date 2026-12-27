"""Exercise configuration, command templates, CodeMode discovery, and session resets."""
import json
from pathlib import Path
import unittest

import terminal
from subagents import Tree, content, launch, tools


class AgentSettings(Tree):
    terminal = terminal.TerminalTests.terminal

    def command(self, r, text):
        r.events.clear()
        r.call("prompt", message=f"/subagents {text}")
        notice, = [e for e in r.events if e.get("method") == "notify"]
        return notice["message"]

    def test_scopes_doctor_and_session_reset(self):
        settings = self.configure("subagents", {"version": 6, "nesting": {"maxDepth": 2}, "custom": [1]})
        with self.rpc("--approve") as r:
            self.assertIn("Profile routes", self.command(r, "doctor"))
            self.assertIn("explorer", self.command(r, "profiles explorer"))
            self.assertNotIn("\n\nworker", self.command(r, "profiles explorer"))
            self.assertIn("orchestration", self.command(r, "settings delegation orchestration"))
            self.command(r, "settings maxDepth 0")
            self.command(r, "settings global maxActiveRuns 30")
            self.command(r, "settings project maxDirectChildren 4")
            status = self.command(r, "settings status")
            self.assertIn("maxDepth  0", status)
            self.assertIn("maxActiveRuns  16", status)
            self.assertIn("maxDirectChildren  12", status)
            row, = self.call_start(r, launch())
            self.assertEqual(row["failure"]["code"], "nesting_depth_limit")
            self.assertIn("Delegate by default", content(self.roots[0]))
            self.assertIn("<subagent_delegation>", content(self.roots[0]))
            self.assertEqual(json.loads(settings.read_text()), {"version": 6, "custom": [1],
                             "nesting": {"maxDepth": 2, "maxActiveRuns": 30}})
            self.assertEqual(json.loads((self.cwd / ".blood-pi/pi-subagents.json").read_text()),
                             {"version": 6, "nesting": {"maxDirectChildren": 4}})
            self.command(r, "settings session maxDepth inherit")
            self.assertIn("maxDepth  2", self.command(r, "settings status"))
            r.call("new_session")
            self.assertIn("delegation  normal", self.command(r, "settings status"))

    def test_host_and_writer_defaults_target_the_nearest_trusted_scope(self):
        settings = self.configure("subagents", {"version": 6, "custom": [1]})
        local = self.cwd / ".blood-pi/pi-subagents.json"
        with self.rpc("--approve") as r:
            self.assertIn("Saved project", self.command(r, "settings writerWorkspace worktree"))
            self.assertIn("Saved project", self.command(r, "settings sessionHost rex"))
            self.assertEqual(json.loads(local.read_text()), {"version": 6, "sessionHost": "rex", "writerWorkspaceMode": "worktree"})
            self.assertEqual(json.loads(settings.read_text()), {"version": 6, "custom": [1]})
            self.assertIn("Later launches use rex", self.command(r, "settings global sessionHost headless"))
            self.assertIn("sessionHost  rex", self.command(r, "settings status"))
            self.assertIn("Later launches use headless", self.command(r, "settings project sessionHost inherit"))
        with self.rpc("--no-approve") as r:
            self.assertIn("Saved global", self.command(r, "settings writerWorkspace shared-checkout"))
            self.assertEqual(json.loads(settings.read_text())["writerWorkspaceMode"], "shared-checkout")
            self.assertEqual(json.loads(local.read_text())["writerWorkspaceMode"], "worktree")

    def test_workflows_and_user_overrides(self):
        self.cli("-p", "/parallel-review src/main.blood")
        self.assertIn("parallel reviewer subagents: src/main.blood", content(self.roots[-1]))
        self.cli("-p", "/gather-context")
        self.assertIn("the task we have been discussing", content(self.roots[-1]))
        prompts = self.agent / "prompts"
        prompts.mkdir(exist_ok=True)
        (prompts / "review-loop.md").write_text("My template $@")
        self.cli("-p", "/review-loop X")
        self.assertIn("My template X", content(self.roots[-1]))
        self.cli("-p", "--no-prompt-templates", "/review-loop")
        self.assertIn("/review-loop", content(self.roots[-1]))

    def test_script_namespaces_and_exposure(self):
        self.settings({"codemode": {"mode": "only"}})
        program = """
        const ns=await describeNamespace('subagents')
        const names=ns.tools.slice().sort()
        const start=await describeTool("agent_start")
        return [names,"agent_send" in tools,start.includes("launches")]
        """
        outer, = self.invoke("codemode", {"code": program}, "--tools", "+codemode")
        self.assertFalse(outer["isError"], outer)
        result = json.loads(outer["result"]["content"][-1]["text"])
        self.assertEqual(result, [["agent_await", "agent_lifecycle", "agent_profiles", "agent_read", "agent_start"], False, True])
        self.assertEqual(set(tools(self.roots[0])), {"codemode", "agent_send"})
        self.assertIn("agent_start(args:", content(self.roots[0]))
        self.assertNotIn("tools.agent_send(args:", content(self.roots[0]))

    def edit_tier(self, tty):
        tty.send("/subagents profiles explorer\r")
        tty.wait("Primary")
        tty.send("\r")
        tty.wait("Candidate 1")
        tty.send("\r")
        tty.wait("OpenAI tier")
        tty.send("/OpenAI tier\r")

    def test_tier_options_follow_the_actual_parent_model(self):
        file = self.agent / "models.json"
        data = json.loads(file.read_text())
        data["providers"]["openai-codex"] = {
            "baseUrl": self.url, "apiKey": "test-fixture", "api": "openai-completions",
            "models": [{"id": "gpt-6.2-sol", "reasoning": True}]}
        file.write_text(json.dumps(data))
        with self.terminal("--no-session", "--approve", model="openai-codex/gpt-6.2-sol") as tty:
            self.edit_tier(tty)
            tty.wait("ultrafast")
            tty.send("/ultrafast\r")
            tty.wait("Use this candidate")
            tty.send("/Model\r")
            tty.wait("Parent model")
            tty.send("/lab/demo\r")
            tty.wait("Ultrafast mode turned off")
            tty.send("/Use this candidate\r")
            tty.wait("lab/demo")
            tty.send("/Apply to this session\r")
            tty.wait("─")
            tty.send("/subagents doctor\r")
            tty.wait("lab/demo")
        self.assertFalse(self.requests)

    def test_unavailable_saved_tier_can_be_kept_or_cleared(self):
        candidate = {"model": "openai-codex/gpt-6.2-sol", "context": "auto", "writeIntent": "read-only",
                     "effort": "default", "openaiFastMode": "ultrafast"}
        self.configure("subagents", {"version": 6, "defaultProfileSet": "one",
                                     "profileSets": {"one": {"profiles": {"explorer": candidate}}}})
        with self.terminal("--no-session", "--approve") as tty:
            self.edit_tier(tty)
            tty.wait("Esc keeps the current setting")
            tty.send("\x1b")
            tty.wait("ultrafast")
            tty.send("/OpenAI tier\r")
            tty.wait("normal")
            tty.send("\r")
            tty.wait("Use this candidate")
            tty.send("/Use this candidate\r")
            tty.wait("Apply to this session")
            tty.send("/Apply to this session\r")
            tty.wait("─")

    def saved_profiles(self, tty):
        tty.send("/subagents profiles\r")
        tty.wait("Subagent profiles")
        tty.send("/Saved profiles\r")
        tty.wait("global")
        tty.send("\r")
        tty.wait("Saved global profiles")
        tty.send("/Studio\r")
        tty.wait("Use in this session")

    def test_saved_route_undo_keeps_explicit_and_implicit_declarations(self):
        candidate = {"model": "parent", "context": "auto", "effort": "default", "writeIntent": "read-only"}
        data = {"version": 6, "profileSets": {"Studio": {"profiles": {"explorer": candidate}}}}
        file = self.configure("subagents", data)
        with self.terminal("--no-session", "--approve") as tty:
            self.saved_profiles(tty)
            tty.send("/Edit\r")
            tty.wait("Edit global · Studio")
            for profile in ("explorer", "worker"):
                tty.send(f"/{profile}\r")
                tty.wait("Disable this profile")
                tty.send("/Disable\r")
                tty.wait("disabled")
                saved = json.loads(file.read_text())["profileSets"]["Studio"]["profiles"]
                self.assertEqual(saved[profile], "disabled")
                tty.send("\r")
                tty.wait("Undo edits")
                tty.send("/Undo\r")
                tty.wait("Edit global · Studio")
                self.assertEqual(json.loads(file.read_text()), data)
            for title in ("Saved global profiles", "Subagent profiles"):
                tty.send("\x1b")
                tty.wait(title)
            tty.send("\x1b")
            tty.wait("─")

    def test_saved_routes_can_be_pinned_and_reset(self):
        data = {"version": 6, "profileSets": {"Studio": {"profiles": {"explorer": "disabled"}}}}
        file = self.configure("subagents", data)
        with self.terminal("--no-session", "--approve") as tty:
            self.saved_profiles(tty)
            tty.send("\r")
            tty.wait("Use global · Studio")
            tty.send("j\r")
            tty.wait("Subagent profiles · Studio")
            tty.wait("disabled")
            tty.send("/Return to configured\r")
            tty.wait("Subagent profiles · Built-in")
            tty.send("\x1b")
            tty.wait("─")
        self.assertEqual(json.loads(file.read_text()), data)

    def test_conflict_while_selecting_default_leaves_the_other_editor_intact(self):
        data = {"version": 6, "profileSets": {"Studio": {"profiles": {}}}}
        file = self.configure("subagents", data)
        with self.terminal("--no-session", "--approve") as tty:
            self.saved_profiles(tty)
            data["delegation"] = "encouraged"
            file.write_text(json.dumps(data))
            tty.send("/Make default\r")
            tty.wait("Settings changed elsewhere")
            tty.send("\x1b")
            tty.wait("─")
        self.assertEqual(json.loads(file.read_text()), data)

    def test_dashboard_disable_and_reenable(self):
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("/subagents profiles\r")
            tty.wait("Subagent profiles")
            tty.send("\r")
            tty.wait("Disable this profile")
            tty.send("/Disable\r")
            tty.wait("disabled")
            tty.send("\r")
            tty.wait("Clear this session")
            tty.send("/Clear\r")
            tty.wait("Subagent profiles")
            tty.send("\x1b")
            tty.wait("─")
            tty.send("/subagents settings\r")
            tty.wait("Subagents settings")
            tty.send("\r")
            tty.wait("orchestration")
            tty.send("j\r")
            tty.wait("Session delegation")
            tty.send("\x1b")
            tty.wait("─")


if __name__ == "__main__":
    unittest.main()
