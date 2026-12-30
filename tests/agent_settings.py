"""Exercise configuration, command templates, CodeMode discovery, and session resets."""
import json
from pathlib import Path
import sys
import unittest

import terminal
from interaction import click, label_cell, row_of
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
            tty.wait("Primary")
            tty.send("/Model\r")
            tty.wait("Parent model")
            # Even the direct Save shortcut must pause for a tier change.
            tty.send("/lab/demo")
            tty.wait("Resets tier. Review before saving.")
            tty.wait_frame("Ctrl+S review reset")
            self.assertNotIn("Ctrl+S save to session", tty.painted_rows())
            tty.send("\x13")
            tty.wait("Ultrafast mode turned off")
            tty.wait("lab/demo")
            tty.wait("Esc discard")
            tty.send("\x13")
            tty.wait_editor()
            tty.send("/subagents doctor\r")
            tty.wait("lab/demo")
        self.assertFalse(self.requests)

    def test_unavailable_saved_tier_can_be_kept_or_cleared(self):
        candidate = {"model": "openai-codex/gpt-6.2-sol", "context": "auto", "writeIntent": "read-only",
                     "effort": "default", "openaiFastMode": "ultrafast"}
        self.configure("subagents", {"version": 6, "defaultProfileSet": "one",
                                     "profileSets": {"one": {"profiles": {"explorer": candidate}}}})
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("/subagents profiles explorer\r")
            tty.wait("OpenAI tier")
            # An unavailable saved tier has no reversible next step.
            # Right opens the explicit picker, leaving the draft unchanged.
            tty.send("jjjj\x1b[C")
            tty.wait("Esc keeps the current setting")
            tty.send("\x1b")
            tty.wait_frame("ultrafast")
            self.assertIn("Esc cancel", tty.painted_rows())
            self.assertNotIn("Unsaved", tty.painted_rows())
            tty.send("/OpenAI tier\r")
            tty.wait("normal")
            tty.send("\r")
            tty.wait("Save to this session")
            # The previous label remains a searchable alias for muscle memory.
            tty.send("/Apply to this session\r")
            tty.wait_editor()

    def saved_profiles(self, tty):
        tty.send("/subagents profiles\r")
        tty.wait("Subagent profiles")
        tty.send("\t")
        tty.wait("Studio")
        tty.send("/Studio\t")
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
            for title in ("Saved profiles", "Subagent profiles ·"):
                tty.send("\x1b")
                tty.wait(title)
            tty.send("\x1b")
            tty.wait_editor()

    def test_saved_routes_can_be_pinned_and_reset(self):
        data = {"version": 6, "profileSets": {"Studio": {"profiles": {"explorer": "disabled"}}}}
        file = self.configure("subagents", data)
        with self.terminal("--no-session", "--approve") as tty:
            self.saved_profiles(tty)
            tty.send("\r")
            tty.wait("Use global · Studio")
            tty.send("j\r")
            tty.wait("Subagent profiles · From Studio")
            tty.wait("disabled")
            tty.send("/Return to configured\r")
            tty.wait("Subagent profiles · Built-in set")
            tty.send("\x1b")
            tty.wait_editor()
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
            tty.wait_editor()
        self.assertEqual(json.loads(file.read_text()), data)

    def test_palette_finds_saved_set_and_commits_whole_draft_once(self):
        before = {"version": 6, "profileSets": {"Deep review": {"profiles": {}}}}
        file = self.configure("subagents", before)
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("\x12deep review")
            tty.wait("Set · Deep review")
            tty.send("\r")
            tty.wait("Edit global · Deep review")
            tty.send("/explorer\r")
            tty.wait("Primary")
            tty.send("jjl")
            tty.wait("fresh")
            tty.send("/Add fallback\r")
            tty.wait("Parent model")
            tty.send("/lab/demo\r")
            tty.wait("Fallback 1")
            tty.send("jjh")
            tty.wait("fork")
            tty.send("\t")
            tty.wait("Primary")
            self.assertEqual(json.loads(file.read_text()), before)
            tty.send("\x13")
            tty.wait("Saved explorer")
            route = json.loads(file.read_text())["profileSets"]["Deep review"]["profiles"]["explorer"]
            self.assertEqual([(c["model"], c["context"]) for c in route], [("parent", "fresh"), ("lab/demo", "fork")])
            tty.send("\t")
            tty.wait("Use global · Deep review in this session?")
            tty.send("j\r")
            tty.wait_editor()
            tty.send("/subagents profiles\r")
            tty.wait("Subagent profiles · From Deep review")
            tty.wait("fresh")
            tty.send("q")
            tty.wait_editor()
        self.assertFalse(self.requests)

    def test_saved_set_scope_filter_cancel_and_reorder(self):
        base = dict(model="parent", effort="default", context="auto", writeIntent="read-only", openaiFastMode=False)
        data = {"version": 6, "profileSets": {"Studio": {"profiles": {
            "planner": [base, dict(base, model="lab/demo"), dict(base, context="fork")]}}}}
        file = self.configure("subagents", data)
        local = self.configure("subagents", data, project=True)
        with self.terminal("--no-session", "--approve", columns=48) as tty:
            tty.send("/subagents profiles saved project Studio\r")
            tty.wait("Studio")
            tty.send("\r")
            tty.wait("Edit project · Studio")
            tty.send("/planner\r")
            tty.wait("Primary")
            tty.send("\t")
            tty.wait("Fallback 1")
            tty.send("/Move earlier\r")
            tty.wait("Primary")
            tty.send("\x1b")
            tty.wait("Edit project · Studio")
            self.assertEqual(json.loads(local.read_text()), data)
            tty.send("\r")
            tty.wait("Primary")
            tty.send("/Remove\r")
            tty.wait("1/2")
            tty.send("\x13")
            tty.wait("Saved planner")
            tty.send("qq")
            tty.wait_editor()
        self.assertEqual(json.loads(file.read_text()), data)
        self.assertEqual(json.loads(local.read_text())["profileSets"]["Studio"]["profiles"]["planner"],
                         data["profileSets"]["Studio"]["profiles"]["planner"][1:])

    def test_role_steps_skip_effort_resets_and_preserve_other_candidates_and_scopes(self):
        primary = dict(model="parent", effort="high", context="fresh", writeIntent="read-only", openaiFastMode=False)
        fallback = dict(primary, model="lab/demo-alpha", effort="off", context="auto")
        data = {"version": 6, "profileSets": {"Studio": {"profiles": {"explorer": [primary, fallback]}}}}
        global_file = self.configure("subagents", data)
        project_file = self.configure("subagents", data, project=True)
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("/subagents profiles saved project Studio\r")
            tty.wait("Saved profiles")
            tty.send("\r")
            tty.wait("Edit project · Studio")
            tty.send("/explorer\r")
            tty.wait_frame("Follows demo via lab at launch.")
            tty.send("l")
            tty.wait_frame("Fixed even if the parent changes.")
            self.assertIn("demo via lab", tty.painted_rows())
            # demo-alpha cannot run with high effort. A second step wraps to Parent.
            tty.send("l")
            tty.wait_frame("Follows demo via lab at launch.")
            self.assertIn("Esc cancel", tty.painted_rows())
            self.assertEqual(json.loads(project_file.read_text()), data)
            tty.send("h\x13")
            tty.wait("Saved explorer")
            tty.send("qq")
            tty.wait_editor(24)
        self.assertEqual(json.loads(global_file.read_text()), data)
        saved = json.loads(project_file.read_text())["profileSets"]["Studio"]["profiles"]["explorer"]
        self.assertEqual(saved, [dict(primary, model="lab/demo"), fallback])

    def test_session_profile_cancel_then_save_with_remapped_key(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"app.models.save": "ctrl+g"}))
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("/settings explorer\r")
            tty.wait("Profile · explorer")
            tty.send("\r")
            tty.wait_frame("Save to this session")
            self.assertRegex(tty.painted_rows(), r"Save to this session +Ctrl\+G")
            self.assertNotIn("Ctrl+S", tty.painted_rows())
            tty.send("jjl")
            tty.wait("fresh")
            tty.send("\x1b")
            tty.wait("edit/write off · Parent")
            self.assertNotIn("Parent · fresh".encode(), tty.log[tty.start:])
            tty.send("\rjjl\x07")
            tty.wait("edit/write off · Parent · fresh")
            tty.send("q")
            tty.wait_editor()
            tty.send("/subagents profiles\r")
            tty.wait("explorer *")
            tty.send("q")
            tty.wait_editor()
        self.assertFalse((self.agent / "pi-subagents.json").exists())

    def test_save_from_model_choice_preserves_the_entire_role(self):
        data = {"version": 6, "profileSets": {"Studio": {"profiles": {}}}}
        file = self.configure("subagents", data)
        (self.agent / "keybindings.json").write_text(json.dumps({"app.models.save": "ctrl+g"}))
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("/subagents profiles saved global Studio\r")
            tty.wait("Saved profiles")
            tty.send("\r")
            tty.wait("Edit global · Studio")
            tty.send("/explorer\r")
            tty.wait("h/l cycle")
            tty.send("jjl")
            tty.wait("Unsaved · global")
            tty.wait("Esc discard")
            tty.send("/Add fallback\r")
            tty.wait("Add fallback")
            tty.wait("global · Studio")
            tty.wait_frame("Enter use in draft")
            self.assertIn("Ctrl+G save to global set", tty.painted_rows())
            tty.send("/lab/demo")
            tty.wait_frame("/ lab/demo")
            self.assertIn("Ctrl+G save to global set", tty.painted_rows())
            self.assertEqual(json.loads(file.read_text()), data)
            tty.send("\x07")
            tty.wait("Saved explorer")
            roles = json.loads(file.read_text())["profileSets"]["Studio"]["profiles"]
            self.assertEqual([(c["model"], c["context"]) for c in roles["explorer"]],
                             [("parent", "fresh"), ("lab/demo", "auto")])
            tty.send("qq")
            tty.wait_editor(24)
        self.assertFalse((self.cwd / ".blood-pi/pi-subagents.json").exists())

    def test_save_from_field_choice_changes_only_the_session(self):
        with self.terminal("--no-session", "--approve", columns=104, rows=28) as tty:
            tty.send("/subagents profiles explorer\r")
            tty.wait("explorer · This session")
            tty.send("/Context\r")
            tty.wait("Context · This session")
            tty.wait("Enter use in draft")
            tty.wait("Ctrl+S save to session")
            tty.send("j\x13")
            tty.wait("Saved explorer · Session only")
            tty.send("/subagents profiles\r")
            tty.wait("explorer *")
            tty.wait("edit/write off · fresh")
            tty.wait("Uses parent model.")
            tty.send("q")
            tty.wait_editor(28)
        self.assertFalse((self.agent / "pi-subagents.json").exists())
        self.assertFalse((self.cwd / ".blood-pi/pi-subagents.json").exists())

    def test_create_the_first_saved_set_without_leaving_saved_profiles(self):
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("/subagents profiles saved\r")
            tty.wait("Save as a set")
            tty.send("\r")
            tty.wait("Save profiles in")
            tty.send("j\r")
            tty.wait("Profile set name · project")
            tty.send("Studio\r")
            tty.wait("Saved Studio · project")
            tty.send("\r")
            tty.wait("Saved profiles")
            tty.wait("Studio")
            tty.send("q")
            tty.wait_editor(24)
        data = json.loads((self.cwd / ".blood-pi/pi-subagents.json").read_text())
        self.assertEqual(len(data["profileSets"]["Studio"]["profiles"]), 5)
        self.assertNotIn("defaultProfileSet", data)
        self.assertFalse((self.agent / "pi-subagents.json").exists())

    def test_manual_model_prompt_distinguishes_save_target_from_draft(self):
        data = {"version": 6, "profileSets": {"Studio": {"profiles": {}}}}
        local = self.configure("subagents", data, project=True)
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("/subagents profiles saved project Studio\r")
            tty.wait("Saved profiles")
            tty.send("\r")
            tty.wait("Edit project · Studio")
            tty.send("/explorer\r")
            tty.wait("h/l cycle")
            tty.send("\r")
            tty.wait("Other provider/model")
            tty.wait("Ctrl+S save to project set")
            tty.send("/Other")
            tty.wait_frame("Ctrl+S type ID to save")
            tty.send("\x13")
            tty.wait("Provider/model  Save project Studio")
            tty.send("\x1b")
            tty.wait("h/l cycle")
            tty.send("qqq")
            tty.wait_editor(24)
            tty.send("/subagents profiles explorer\r")
            tty.wait("h/l cycle")
            tty.send("\r")
            tty.wait("Other provider/model")
            tty.send("/Other\r")
            tty.wait("Provider/model  Draft Session")
            tty.send("\x1b")
            tty.wait("h/l cycle")
            tty.send("q")
            tty.wait_editor(24)
        self.assertEqual(json.loads(local.read_text()), data)

    def test_narrow_profile_shows_save_and_cancel_together(self):
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("/subagents profiles explorer\r")
            tty.wait("OpenAI tier")
            tty.wait("/ search")
            tty.wait("j/k move")
            tty.wait("! Shell commands may change files.")
            tty.wait("h/l cycle")
            tty.wait("Role default · low")
            tty.wait("auto · fresh")
            tty.wait("Follows demo via lab at launch.")
            tty.wait("Enter list")
            tty.wait_frame("Esc cancel")
            self.assertRegex(tty.painted_rows(), r"Model +h/l cycle +‹ *Parent *›")
            self.assertRegex(tty.painted_rows(), r"Save to this session +Ctrl\+S")
            self.assertNotIn("Ctrl+S save role", tty.painted_rows())
            tty.send("\x1b")
            tty.wait_editor()
        self.assertFalse((self.agent / "pi-subagents.json").exists())

    def test_role_steps_by_key_and_tap_are_reversible_and_use_the_save_binding(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"app.models.save": "ctrl+g"}))
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal(
                    "--no-session", "--approve", columns=columns, rows=24) as tty:
                tty.send("/subagents profiles explorer\r")
                tty.wait_frame("Follows demo via lab at launch.")
                self.assertIn("h/l cycle", tty.painted_rows())
                tty.send("?")
                tty.wait_frame("? less")
                self.assertIn("h/l change", tty.painted_rows())
                tty.send("?")
                tty.wait_frame("? more")
                previous = label_cell(tty, "‹", history=True)
                self.assertRegex(tty.painted_rows(), r"Save to this session +Ctrl\+G")
                tty.send("l")
                tty.wait_frame("Fixed even if the parent changes.")
                self.assertIn("Session · Unsaved", tty.painted_rows())
                self.assertRegex(tty.painted_rows(), r"‹ *demo via lab *›")
                tty.send("\x1b[C")
                tty.wait_frame("demo-alpha via lab")
                self.assertIn("Role default · off", tty.painted_rows())
                self.assertEqual(label_cell(tty, "‹", history=True), previous)
                tty.send(click(*previous))
                tty.wait_frame("demo via lab")
                self.assertIn("Role default · low", tty.painted_rows())
                tty.send("h")
                tty.wait_frame("Follows demo via lab at launch.")
                self.assertIn("Esc cancel", tty.painted_rows())
                self.assertNotIn("Unsaved", tty.painted_rows())
                tty.send("ll\x07")
                tty.wait("Saved explorer · Session only")
                tty.wait_editor(24)
                tty.send("/subagents profiles explorer\r")
                # The save receipt may still occupy the description.
                label = "lab/demo-alpha" if columns == 38 else "demo-alpha via lab"
                tty.wait_frame(label)
                self.assertRegex(tty.painted_rows(), rf"(?:Primary model|Model) +h/l cycle +‹ *{label} *›")
                self.assertIn("Esc cancel", tty.painted_rows())
                tty.send("q")
                tty.wait_editor(24)
        self.assertFalse((self.agent / "pi-subagents.json").exists())
        self.assertFalse((self.cwd / ".blood-pi/pi-subagents.json").exists())

    def test_save_remaps_preserve_filter_text_enter_staging_and_escape_discard(self):
        (self.agent / "keybindings.json").write_text(json.dumps({
            "app.models.save": ["escape", "enter", "l", "ctrl+g"],
        }))
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("/subagents profiles explorer\r")
            tty.wait_frame("←/→ cycle")
            self.assertRegex(tty.painted_rows(), r"Save to this session +L\b")
            tty.send("\r")
            tty.wait_frame("L save to session")
            tty.send("/lab/demo-alpha")
            tty.wait_frame("/ lab/demo-alpha")
            self.assertIn("Ctrl+G save to session", tty.painted_rows())
            tty.send("\r")
            tty.wait_frame("Session · Unsaved")
            self.assertIn("Esc discard", tty.painted_rows())
            tty.send("\x1b")
            tty.wait_editor(24)
            tty.send("/subagents profiles explorer\r")
            tty.wait_frame("Follows demo via lab at launch.")
            self.assertNotIn("Saved explorer", tty.painted_rows())
            tty.send("q")
            tty.wait_editor(24)

    def test_tapped_model_can_be_saved_directly_but_an_empty_filter_cannot_save(self):
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal(
                    "--no-session", "--approve", columns=columns, rows=24) as tty:
                tty.send("/subagents profiles explorer\r")
                tty.wait_frame("h/l cycle")
                title = "Model" if columns == 38 else "Primary model"
                tty.send(click(*label_cell(tty, title, history=True)) * 2)
                tty.wait_frame("Ctrl+S save to session")
                self.assertIn("Enter use in draft", tty.painted_rows())
                tty.send("/zzz-no-such-model")
                tty.wait_frame("No matching models")
                self.assertNotIn("Ctrl+S", tty.painted_rows())
                # Save with no choice should leave this picker open.
                tty.send("\x13\x1b[27u")
                tty.wait_frame("Ctrl+S save to session")
                tty.send(click(*label_cell(tty, "demo-alpha via lab", history=True)))
                tty.wait_frame("Fixed · 128k context · images")
                self.assertIn("Ctrl+S save to session", tty.painted_rows())
                self.assertNotIn("Session · Unsaved", tty.painted_rows())
                tty.send("\x13")
                tty.wait("Saved explorer · Session only")
                tty.wait_editor(24)
                tty.send("/subagents profiles explorer\r")
                tty.wait_frame("h/l cycle")
                self.assertIn("demo-alpha", tty.painted_rows())
                self.assertIn("Role default · off", tty.painted_rows())
                self.assertIn("Esc cancel", tty.painted_rows())
                tty.send("q")
                tty.wait_editor(24)
        self.assertFalse((self.agent / "pi-subagents.json").exists())
        self.assertFalse((self.cwd / ".blood-pi/pi-subagents.json").exists())

    def test_model_picker_compares_effective_effort_before_role_save(self):
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal(
                    "--no-session", "--approve", columns=columns, rows=24) as tty:
                tty.send("/subagents profiles explorer\r")
                tty.wait("Role default · low")
                tty.send("\r")
                tty.wait("✓ Parent model")
                tty.wait("Follows parent · demo via lab")
                self.assertEqual(row_of(tty, "Effort") + 1, row_of(tty, "✓ Parent model"))
                tty.wait_frame("Enter use in draft")
                draft = row_of(tty, "Enter use in draft", history=True)
                self.assertIn("Ctrl+S save to session", tty.painted_rows())
                self.assertEqual(row_of(tty, "Ctrl+S save to session", history=True), draft - 1)
                self.assertEqual(row_of(tty, "Esc back"), draft)
                self.assertEqual(row_of(tty, "? more"), draft)
                self.assertEqual(row_of(tty, "demo-alpha via lab"), row_of(tty, "off"))
                self.assertNotIn(b"Effort low", tty.log[tty.start:])
                tty.send("jj")
                tty.wait("Fixed · 128k context · images")
                tty.send("\r")
                tty.wait("Session · Unsaved")
                tty.wait("demo-alpha via lab")
                tty.wait("Role default · off")
                tty.send("\x13")
                tty.wait("Saved explorer · Session only")
                tty.wait_editor(24)
        self.assertFalse((self.agent / "pi-subagents.json").exists())
        self.assertFalse((self.cwd / ".blood-pi/pi-subagents.json").exists())

    def test_profile_draft_marks_a_fixed_model_and_clears_when_inheritance_returns(self):
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal(
                    "--no-session", "--approve", columns=columns, rows=24) as tty:
                tty.send("/subagents profiles explorer\r")
                tty.wait("explorer · This session")
                tty.wait("h/l cycle")
                tty.wait_frame("Save to this session")
                self.assertEqual(row_of(tty, "Save to this session"), row_of(tty, "Ctrl+S"))
                self.assertEqual(tty.painted_rows().count("Ctrl+S"), 1)
                tty.send("\r")
                tty.wait("explorer model · This session")
                tty.wait("✓ Parent model")
                tty.wait_frame("Enter use in draft")
                self.assertIn("Ctrl+S save to session", tty.painted_rows())
                self.assertNotIn("Shell commands may change files.", tty.painted_rows())
                # The same model ID can be a fixed choice or an inherited default.
                tty.send("/lab/demo\r")
                tty.wait("explorer · Session · Unsaved")
                tty.wait("Fixed even if the parent changes.")
                tty.wait("Esc discard")
                tty.send("\r")
                tty.wait("explorer model · Session · Unsaved")
                tty.wait("✓ demo via lab")
                tty.send("/Parent model\r")
                tty.wait("explorer · This session")
                tty.wait("Esc cancel")
                tty.send("q")
                tty.wait_editor(24)
        self.assertFalse((self.agent / "pi-subagents.json").exists())
        self.assertFalse((self.cwd / ".blood-pi/pi-subagents.json").exists())

    def test_write_controls_do_not_promise_a_read_only_workspace(self):
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("/subagents profiles explorer\r")
            tty.wait("explorer · This session")
            tty.wait("! Shell commands may change files.")
            tty.wait("Edit/write tools")
            self.assertNotIn(b"Clear this session", tty.log[tty.start:])
            tty.send("jjj")
            tty.wait("Blocks edit and write.")
            tty.send("l")
            tty.wait("Allows edit and write")
            # Saving a model would commit the pending access edit as well.
            tty.send("kkk\r")
            tty.wait("explorer model · Session · Unsaved")
            tty.wait("! Shell commands may change files.")
            tty.send("\x1b")
            tty.wait("h/l cycle")
            tty.send("jjj")
            tty.wait("Allows edit and write")
            tty.send("h")
            tty.wait("Blocks edit and write.")
            tty.send("\r")
            tty.wait("Edit/write tools")
            tty.wait("! Shell commands may change files.")
            tty.wait("✓ Off")
            tty.send("j")
            tty.wait("Allows edit and write")
            tty.send("\x1b")
            tty.wait("Blocks edit and write.")
            tty.send("jj")
            tty.wait("Enter save")
            tty.send("jj")
            tty.wait("Enter disable")
            tty.send("q")
            tty.wait_editor(24)
        self.assertFalse((self.agent / "pi-subagents.json").exists())

    def test_profile_permission_does_not_restore_tools_excluded_by_the_session(self):
        for tools, reason in (("read", "Neither tool is enabled"),
                              ("read,edit", "Write is unavailable here."),
                              ("read,write", "Edit is unavailable here.")):
            with self.subTest(tools=tools), self.terminal(
                    "--no-session", "--approve", "--tools", tools, columns=38, rows=24) as tty:
                tty.send("/subagents profiles worker\r")
                tty.wait("Edit/write tools")
                tty.wait("Allowed")
                tty.wait_frame("Save to this session")
                self.assertRegex(tty.painted_rows(), r"Save to this session +Ctrl\+S")
                shown = terminal.CONTROL.sub(b"", tty.log[tty.start:])
                self.assertNotIn(b"may change files", shown)
                self.assertNotIn(b"Shell or MCP", shown)
                tty.send("jjj")
                tty.wait(reason)
                tty.send("\r")
                tty.wait("✓ Allowed")
                tty.send("k")
                tty.wait("Blocks edit and write.")
                tty.send("j")
                tty.wait(reason)
                tty.send("\x1b")
                tty.wait("Edit/write tools")
                tty.send("q")
                tty.wait_editor(24)
        self.assertFalse(self.requests)

    def test_profile_warning_only_names_reachable_shell_and_mcp_tools(self):
        server = {"command": sys.executable,
                  "args": [str(Path(__file__).parent.resolve() / "fixtures/mcp_stdio.py"), str(self.dir / "log")]}
        for exposure, tools, warning in (
                ("direct", "bash,mcp__*", "! Shell or MCP may change files."),
                ("deferred", "read,tool_search", "! MCP tools may change files."),
                ("deferred", "read", None)):
            with self.subTest(exposure=exposure, tools=tools):
                server["exposure"] = exposure
                (self.agent / "mcp.json").write_text(json.dumps({"mcpServers": {"demo": server}}))
                with self.terminal("--no-session", "--approve", "--tools", tools, columns=104) as tty:
                    # Wait for discovery and the associated tool selection.
                    tty.send("/mcp reconnect demo\r")
                    tty.wait('Reconnected to MCP server "demo"')
                    tty.send("/subagents profiles explorer\r")
                    tty.wait("Primary model")
                    if warning:
                        tty.wait(warning)
                    else:
                        self.assertNotIn(b"may change files", tty.log[tty.start:])
                    tty.send("q")
                    tty.wait_editor()
        self.assertFalse(self.requests)

    def test_profile_role_access_and_fallback_explanations_at_both_widths(self):
        for columns in (38, 104):
            with self.subTest(columns=columns), self.terminal(
                    "--no-session", "--approve", columns=columns, rows=24) as tty:
                tty.send("/subagents profiles\r")
                tty.wait("! Shell commands may change files.")
                tty.wait("Subagent profiles · Built-in set")
                tty.wait("edit/write off")
                tty.wait("edit/write on")
                tty.wait("Explore code and tests. Uses")
                tty.wait("parent model.")
                tty.wait("Parent · edit/write off")
                tty.send("\r")
                tty.wait("h/l cycle")
                tty.wait("! Shell commands may change files.")
                tty.wait("Role default · low")
                tty.send("/Add fallback")
                tty.wait("At launch, try this")
                tty.send("\r")
                tty.wait("Parent model")
                tty.wait("! Shell commands may change files.")
                tty.wait("Follows parent · demo via lab")
                tty.send("/lab/demo-alpha\r")
                tty.wait("Fallback 1")
                tty.wait("! Shell commands may change files.")
                tty.wait("Role default · off")
                tty.send("/Save to this session")
                tty.wait("Save all models")
                tty.send("\x1b[27uqq")
                tty.wait_editor(24)
        self.assertFalse((self.agent / "pi-subagents.json").exists())

    def test_narrow_settings_distinguish_inheritance_and_launch_scope(self):
        for approval, destination in (("--approve", "project"), ("--no-approve", "global")):
            with self.subTest(approval=approval), self.terminal(
                    "--no-session", approval, columns=38, rows=24) as tty:
                tty.send("/subagents settings\r")
                tty.wait("Normal · inherited")
                tty.wait("Shared · " + destination)
                tty.wait("headless · " + destination)
                tty.send("\t")
                tty.wait("Normal · built-in")
                tty.send("\t\t" if destination == "project" else "\t")
                tty.wait("Subagents settings · session")
                tty.send("/Writer workspace\r")
                tty.wait("Writer workspace · " + destination)
                tty.wait("Shared checkout")
                tty.send("\x1b")
                tty.wait("Subagents settings")
                tty.send("q")
                tty.wait_editor(24)
        self.assertFalse((self.agent / "pi-subagents.json").exists())
        self.assertFalse((self.cwd / ".blood-pi/pi-subagents.json").exists())

    def test_global_toggle_saves_immediately_while_profile_edits_stay_pending(self):
        self.settings({"compaction": {"enabled": True}})
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("/settings\r")
            tty.wait("Global · Saves now.")
            tty.wait("Enter turn off")
            tty.send("\r")
            tty.wait("Auto-compact disabled · Global")
            self.assertFalse(json.loads((self.agent / "settings.json").read_text())["compaction"]["enabled"])
            tty.send("j")
            tty.wait("Edit a draft. Save the role")
            tty.send("\r")
            tty.wait("Subagent profiles")
            tty.send("\r")
            tty.wait("explorer · This session")
            tty.send("jjl")
            tty.wait("Session · Unsaved")
            tty.send("q")
            tty.wait("Subagent profiles")
            self.assertNotIn(b"explorer *", tty.log[tty.start:])
            tty.send("qq")
            tty.wait_editor(24)
        self.assertFalse((self.agent / "pi-subagents.json").exists())

    def test_global_toggle_respects_a_project_override_even_when_values_match(self):
        self.settings({"compaction": {"enabled": True}})
        local = self.cwd / ".blood-pi/settings.json"
        local.parent.mkdir(exist_ok=True)
        local.write_text(json.dumps({"compaction": {"enabled": True}}))
        before = local.read_bytes()
        with self.terminal("--no-session", "--approve", columns=104, rows=28) as tty:
            tty.send("/settings\r")
            tty.wait("On · project")
            tty.wait("Global On · Saves now. Project stays On.")
            tty.wait("Enter turn off")
            tty.send("\r")
            tty.wait("Global Off · project unchanged")
            tty.wait("Enter turn on")
            self.assertFalse(json.loads((self.agent / "settings.json").read_text())["compaction"]["enabled"])
            tty.send("l")
            tty.wait("Global On · project unchanged")
            self.assertTrue(json.loads((self.agent / "settings.json").read_text())["compaction"]["enabled"])
            tty.send("q")
            tty.wait_editor(28)
        self.assertEqual(local.read_bytes(), before)

    def test_warning_toggle_shows_global_choice_and_project_override(self):
        self.settings({"warnings": {"anthropicExtraUsage": True}})
        local = self.cwd / ".blood-pi/settings.json"
        local.parent.mkdir(exist_ok=True)
        local.write_text(json.dumps({"warnings": {"anthropicExtraUsage": False}}))
        before = local.read_bytes()
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("/settings warnings\r")
            tty.wait("Warnings")
            tty.send("\r")
            tty.wait("Warnings · Global")
            tty.wait("✓ Anthropic extra usage")
            tty.wait("Saves now. Project stays off.")
            tty.wait("Enter turn off")
            tty.send("\r")
            tty.wait("Settings · All")
            self.assertFalse(json.loads((self.agent / "settings.json").read_text())["warnings"]["anthropicExtraUsage"])
            tty.send("q")
            tty.wait_editor(24)
        self.assertEqual(local.read_bytes(), before)

    def test_custom_limit_keeps_save_scope_and_reload_timing_until_confirmation(self):
        original = {"version": 6, "nesting": {"maxDepth": 4}}
        global_file = self.configure("subagents", original)
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("/settings max depth\r")
            tty.wait("Session · Levels")
            tty.send("\r")
            tty.wait("Using configured settings.")
            tty.send("\t")
            tty.wait("✓ Custom…")
            tty.wait("Apply with /reload.")
            tty.send("\r")
            tty.wait("Save global · Max depth")
            tty.send("\x1b")
            tty.wait("Settings · All")
            tty.send("q")
            tty.wait_editor(24)
        self.assertEqual(json.loads(global_file.read_text()), original)

    def test_inherit_shows_saved_scope_and_only_removes_its_override(self):
        global_file = self.configure("subagents", {"version": 6, "nesting": {"maxDepth": 4}})
        project = self.configure("subagents", {"version": 6, "nesting": {"maxDepth": 1}}, project=True)
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("/settings max depth\r")
            tty.wait("Session · Levels")
            tty.send("\r")
            tty.wait("✓ Inherit")
            tty.wait("Using configured settings.")
            tty.send("\t")
            tty.wait("Max depth · global")
            tty.wait("✓ Custom…")
            tty.wait("Enter edit value")
            tty.send("\t")
            tty.wait("Max depth · project")
            tty.wait("✓ 1")
            tty.send("gg")
            tty.wait("Clear this override")
            tty.wait("Enter inherit")
            tty.send("\r")
            tty.wait("Settings · All")
            tty.send("q")
            tty.wait_editor(24)
        self.assertEqual(json.loads(global_file.read_text())["nesting"]["maxDepth"], 4)
        self.assertNotIn("maxDepth", json.loads(project.read_text()).get("nesting", {}))

    def test_settings_help_and_per_section_filter(self):
        with self.terminal("--no-session", "--approve", columns=48) as tty:
            tty.send("/settings\r")
            tty.wait("? more")
            tty.send("?")
            tty.wait("gg/G first/last")
            tty.send("?")
            tty.wait("? more")
            tty.send("/reduce motion")
            tty.wait("› Reduce motion")
            tty.send("\t")
            tty.wait("Choose section")
            tty.send("/Subagents\r")
            tty.wait("Settings · Subagents")
            tty.send("\t")
            tty.wait("Choose section")
            tty.send("/All\r")
            tty.wait("Settings · All")
            tty.wait("reduce motion")
            tty.wait("› Reduce motion")
            tty.send("q")
            tty.wait_editor()
        self.assertFalse(self.requests)

    def test_settings_scope_switch_and_plugin_fields(self):
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("/settings\r")
            tty.wait("Auto-compact")
            tty.send("\t")
            tty.wait("Choose section")
            tty.send("/subagents\r")
            tty.wait("Settings · Subagents")
            tty.send("/max depth\r")
            tty.wait("Max depth · session")
            tty.send("\t")
            tty.wait("Max depth · global")
            tty.send("\t")
            tty.wait("Max depth · project")
            tty.send("/2\r")
            tty.wait("Settings · Subagents")
            self.assertEqual(json.loads((self.cwd / ".blood-pi/pi-subagents.json").read_text())["nesting"]["maxDepth"], 2)
            self.assertFalse((self.agent / "pi-subagents.json").exists())
            tty.send("q")
            tty.wait_editor()
            tty.send("/settings running at once\r")
            tty.wait("Running at once")
            tty.send("\r")
            tty.wait("Running at once · Global")
            tty.send("\t")
            tty.wait("Running at once · Project")
            tty.send("/8\r")
            tty.wait("Settings · All")
            task_file = self.cwd / ".blood-pi/extensions/pi-background-task.json"
            self.assertEqual(json.loads(task_file.read_text())["maxRunning"], 8)
            tty.send("q")
            tty.wait_editor()

    def test_settings_search_return_preview_and_choose_footer(self):
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("/settings\r")
            tty.wait("Auto-compact")
            tty.send("/syntax theme\r")
            tty.wait("src/main.blood")
            tty.send("/dracula\r")
            tty.wait("Settings · All")
            self.assertEqual(json.loads((self.agent / "code-previews.json").read_text())["shikiTheme"], "dracula")
            tty.send("/footer layout\r")
            tty.wait("Three columns")
            tty.wait("Footer layout · Global")
            tty.wait("Enter save")
            tty.wait("Esc cancel")
            tty.send("j\r")
            tty.wait("Settings · All")
            self.assertEqual(json.loads((self.agent / "extensions/pi-cosmic-ui.json").read_text())["footer"]["layout"], "columns")
            tty.send("/usage reset times\r")
            tty.wait("Inherit")
            tty.send("\x1b")
            tty.wait("Settings · All")
            tty.send("q")
            tty.wait_editor()
        self.assertFalse(self.requests)

    def test_settings_does_not_expose_disabled_or_untrusted_sources(self):
        self.configure("subagents", {"version": 6, "profileSets": {"NotTrusted": {"profiles": {}}}}, project=True)
        with self.terminal("--no-session", "--no-approve", "--no-plugin", "code-previews") as tty:
            tty.send("/settings NotTrusted\r")
            tty.wait("No matches")
            tty.send("/shikiTheme")
            tty.wait("shikiTheme")
            tty.send("\x1b")
            # Cancelling a temporary search restores the original filter.
            tty.wait_frame("NotTrusted · i edit")
            self.assertIn("No matches", tty.painted_rows())
            tty.send("/")
            tty.wait("Auto-compact")
            self.assertNotIn(b"Syntax theme", tty.log)
            tty.send("max depth\r")
            tty.wait("Max depth · session")
            tty.send("\t")
            tty.wait("Max depth · global")
            tty.send("\t")
            tty.wait("Max depth · session")
            tty.send("\x1b")
            tty.wait("Settings · All")
            tty.send("q")
            tty.wait_editor()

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
            tty.wait_editor()
            tty.send("/subagents settings\r")
            tty.wait("Subagents settings")
            tty.send("\r")
            tty.wait("Orchestration")
            tty.send("j\r")
            tty.wait("Session delegation")
            tty.send("\x1b")
            tty.wait_editor()


if __name__ == "__main__":
    unittest.main()
