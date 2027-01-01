"""Native plugin composition and user-facing terminal integration."""
import json
import os
import time
import unittest
import terminal
from native import Native


class Plugins(Native):
    terminal = terminal.TerminalTests.terminal

    def list_tools(self, *options):
        self.cli("--no-session", "-p", *options, "hi")
        return [d["function"]["name"] for d in self.requests[-1][2].get("tools", [])]

    def test_explicit_tool_order_and_deferred_declarations(self):
        names = "agent_send,background_task,agent_start,write,codemode,read,agent_await,grep,openai_image"
        self.assertEqual(self.list_tools("--tools", names),
                         ["write", "codemode", "read", "grep", "background_task", "openai_image",
                          "agent_start", "agent_await", "agent_send"])
        tools = self.list_tools("--tools", "+agent_profiles,+agent_worktree,+codemode")
        self.assertNotIn("agent_worktree", tools)
        self.assertNotIn("agent_profiles", tools)
        self.assertIn("codemode", tools)
        names = self.list_tools("--tools", "agent_*,read,codemode")
        self.assertEqual(names, ["read", "codemode", "agent_start", "agent_await",
                                 "agent_lifecycle", "agent_worktree", "agent_read", "agent_send"])

    def test_default_and_selective_activation(self):
        listing = self.cli("--list-plugins").stdout
        self.assertIn("cosmic", listing)
        self.assertIn("off  directory-models", listing)
        self.assertIn("on   cosmic-ui", listing)
        self.assertIn("background_task", self.list_tools())
        builtins = ["read", "bash", "edit", "write"]
        for flags in (["--plugins", "mcp,codemode,llama"], ["--minimal"], ["--no-extensions"]):
            self.assertEqual(self.list_tools(*flags), builtins)
        self.assertEqual(self.list_tools("--plugins", "background-task"), builtins + ["background_task"])
        self.assertEqual(self.list_tools("--no-tools"), [])
        self.assertEqual(self.list_tools("--tools", "background_task"), ["background_task"])
        for flags in (["--tools", "-background_task"], ["--exclude-tools", "background*"], ["--no-plugin", "background-task"]):
            self.assertNotIn("background_task", self.list_tools(*flags))
        self.assertIn("Unknown built-in", self.cli("--plugin", "./local.blood", ok=False).stderr)
        self.assertIn("Unknown built-in", self.cli("--plugin", "pi-background-task", ok=False).stderr)
        self.settings({"vampyre": {"preset": "classic", "plugins": {"background-task": False}}})
        self.assertIn("agent_start", self.list_tools())
        self.assertNotIn("background_task", self.list_tools())
        self.assertNotIn("--preset", self.cli("--help").stdout)
        self.cli("--preset", "classic", "--list-plugins", ok=False)

    def test_disabled_and_excluded_tasks_do_not_load_or_advertise_settings(self):
        settings = self.configure("background-task", {})
        settings.write_text("not json")
        for flags in (("--no-plugin", "background-task"), ("--exclude-tools", "background_task")):
            with self.subTest(flags=flags):
                result = self.cli("--no-session", "-p", *flags, "hi")
                self.assertNotIn(settings.name, result.stderr)
                request = self.requests[-1][2]
                self.assertNotIn("background_task", [tool["function"]["name"] for tool in request["tools"]])
                self.assertNotIn("maxWaitSeconds setting", json.dumps(request["messages"]))

    def test_setting_save_cannot_bypass_code_only_admission(self):
        self.settings({"codemode": {"mode": "only"}})
        with self.rpc("--tools", "write,codemode") as rpc:
            rpc.call("get_state")
            self.settings({"vampyre": {"plugins": {"codemode": False}}})
            rpc.call("set_auto_retry", enabled=False)
            call = self.prompt(rpc, "write", {"path": "note.txt", "content": "unapproved"})
            self.settled(rpc)
            self.assertTrue(call["isError"], call)
            self.assertIn("not available as a direct tool", str(call["result"]))
            self.assertEqual((self.cwd / "note.txt").read_text(), "a note\n")
            self.assertEqual([t["function"]["name"] for t in self.requests[0][2]["tools"]], ["codemode"])

    def test_disabled_plugins_do_not_read_settings_or_contribute_commands(self):
        path = self.configure("background-task", {})
        path.write_text("bad JSON")
        result = self.cli("--minimal", "--no-session", "-p", "hi")
        self.assertNotIn(path.name, result.stderr)
        with self.rpc("--minimal") as rpc:
            self.assertEqual(rpc.call("get_commands")["commands"], [])
        with self.rpc("--plugins", "background-task,cosmic-ui") as rpc:
            names = [c["name"] for c in rpc.call("get_commands")["commands"]]
            self.assertEqual(names, ["tasks", "activity", "cosmic-ui"])

    def test_each_plugin_exposes_only_its_own_rpc_commands(self):
        names = {
            "ask-user": ["ask-user"], "background-task": ["tasks"], "better-openai": ["openai"],
            "code-previews": ["code-previews"], "cosmic-ui": ["activity", "cosmic-ui"],
            "directory-models": ["directory-models"], "intercom": ["intercom"],
            "subagents": ["subagents"], "llama": ["llama"], "mcp": ["mcp"], "codemode": [],
        }
        for owner, expected in names.items():
            source = {"llama": "llama.cpp", "mcp": "mcp"}.get(owner, owner)
            with self.subTest(owner=owner), self.rpc("--plugins", owner, "--no-session") as rpc:
                commands = rpc.call("get_commands")["commands"]
                workflows = ["parallel-review", "review-loop", "gather-context"] if owner == "subagents" else []
                self.assertEqual([c["name"] for c in commands], expected + workflows)
                self.assertEqual([c["source"] for c in commands],
                                 ["extension"] * len(expected) + ["prompt"] * len(workflows))
                for command in commands:
                    self.assertEqual(command["sourceInfo"]["path"], "builtin:" + source)
        self.assertEqual(self.requests, [])

    def test_tasks_have_an_on_demand_view_without_activity(self):
        self.scripts = [("background_task", {"action": "start", "name": "Tracker",
            "command": "echo ready; sleep 30"})]
        with self.terminal("--no-session", "--approve", "--plugins", "background-task") as tty:
            tty.send("run\r")
            tty.wait("Done ✓")
            tty.send("/tasks\r")
            tty.wait("Preview")
            tty.wait("Tracker")
            tty.wait("ready")
            tty.send("xy")
            tty.wait("cancelled")
            tty.send("q")
            tty.wait("Done ✓")
            self.assertIn("▤".encode(), tty.log)

    def test_first_editor_frame_knows_the_active_workflows_and_command_options(self):
        with self.terminal("--no-session", "--no-approve", "--plugins", "subagents") as tty:
            tty.send("/parall")
            tty.wait("parallel-review")
            tty.send("\t")
            tty.wait("/parallel-review")
            tty.send("\x15")
            tty.send("/subagents pro")
            tty.wait("profiles")
            tty.send("\t")
            tty.wait("/subagents profiles")
            tty.send("\x15")
        self.assertFalse(self.requests)

    def test_settings_units_and_project_trust(self):
        path = self.configure("background-task", {"preserve": 1})
        local = self.configure("background-task", {"enabled": False}, True)
        with self.rpc("--no-approve") as rpc:
            for text, level in (("project enabled on", "warning"), ("maxRunning 999", "warning"),
                                ("stopGraceMs 1500ms", "info"), ("maxWaitSeconds 1m 30s", "info"),
                                ("logBufferBytesPerTask 1.5MiB", "info")):
                rpc.events.clear()
                rpc.call("prompt", message=f"/tasks settings {text}")
                notice, = [e for e in rpc.events if e.get("method") == "notify"]
                self.assertEqual(notice["notifyType"], level)
            self.assertEqual(json.loads(local.read_text()), {"enabled": False})
            self.assertEqual(json.loads(path.read_text()), {"preserve": 1, "stopGraceMs": 1500,
                             "maxWaitSeconds": 90, "logBufferBytesPerTask": 1572864})
        with self.rpc("--approve") as rpc:
            event = self.prompt(rpc, "background_task", {"action": "start", "command": "echo hi"})
            self.assertEqual(event["result"]["details"]["failure"]["code"], "disabled")
            self.settled(rpc)
            rpc.call("prompt", message="/tasks settings project enabled inherit")
            self.assertEqual(json.loads(local.read_text()), {})

    def test_activity_preview_on_resize_stop_and_clear(self):
        self.scripts = [("background_task", {"action": "start", "name": "Worker",
            "command": "echo READY; echo API_KEY=private_value; sleep 30"})]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("start\r")
            tty.wait("Done ✓")
            tty.send("/tasks\r")
            tty.wait("Activity")
            tty.wait("Worker")
            tty.wait("[REDACTED]")
            self.assertNotIn(b"private_value", tty.log[tty.start:])
            tty.resize(180, 56)
            tty.wait("│")
            tty.wait("READY")
            tty.resize(57, 46)
            tty.wait("Preview")
            tty.wait("Worker")
            tty.send("/missing\r")
            tty.wait("No matches")
            tty.send("\x1b")
            tty.wait("Worker")
            tty.send("t")
            tty.wait("Technical")
            tty.send("x")
            tty.wait("process group?")
            tty.send("n")
            tty.wait("q close")
            tty.send("xy")
            tty.wait("cancelled")
            tty.send("c")
            tty.wait("Clear finished")
            tty.send("y")
            tty.wait("No session activity")
            tty.send("q")
            tty.wait("Done ✓")

    def test_activity_user_stop_keeps_the_exit_notice(self):
        self.scripts = [("background_task", {"action": "start", "name": "Recorder", "notify": "exit",
                                             "command": "sleep 30"})]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("start\r")
            tty.wait("Done ✓")
            tty.send("/tasks\r")
            tty.wait("Recorder")
            tty.send("x")
            tty.wait("process group?")
            tty.send("y")
            tty.wait("cancelled")
            tty.send("q")
            tty.wait("Done ✓")
            # Keep draining the terminal while the notification starts a turn.
            tty.until(lambda: len(self.requests) >= 3, "background task exit notice", timeout=3)
            self.assertEqual(len(self.requests), 3)
            notice = self.requests[-1][2]["messages"][-1]["content"][0]["text"]
            self.assertIn('type="pi-background-task-finished"', notice)
            self.assertIn("was stopped by the user", notice)

    def test_replay_uses_redacted_task_card(self):
        raw = "API_KEY=synthetic_display_secret"
        result, = self.invoke("background_task", {"action": "start", "name": "Check env", "command": "echo " + raw})
        self.assertNotIn(raw, str(result["result"]))
        saved, = self.agent.rglob("*.jsonl")
        with self.terminal("--session", str(saved), "--approve") as tty:
            tty.wait("Check env")
            tty.wait("[REDACTED]")
            self.assertNotIn(raw.encode(), tty.log)
            tty.send("\x0f")
            tty.resize(101, 35)
            tty.wait("Check env")
            tty.wait("[REDACTED]")
            self.assertNotIn(raw.encode(), tty.log)

    def test_layout_preview_cancel_save_and_reopen(self):
        config = self.agent / "extensions/cosmic-ui.json"
        with self.terminal("--approve", "--no-session") as tty:
            tty.wait("╰─ demo via lab · medium")
            tty.wait("│  › ")
            tty.send("/cosmic-ui settings\r")
            tty.wait("Cosmic UI settings · Global")
            tty.wait("Enter turn off")
            tty.wait("Footer layout")
            tty.send("jj\r")
            tty.wait("Footer layout · Global")
            tty.wait("Enter save")
            tty.wait("Esc cancel")
            tty.wait("✓ Rounded frame")
            tty.send("j")
            tty.wait("✦ demo · medium")
            tty.wait("Footer preview")
            tty.send("k")
            tty.wait("╰─ demo via lab")
            tty.send("jj")
            tty.wait("Model and context beside")
            tty.send("\x1b")
            tty.wait("Footer density")
            tty.wait("╰─ demo via lab")
            self.assertFalse(config.exists())
            tty.send("\rj\r")
            tty.wait("Footer density")
            tty.until(lambda: config.exists() and json.loads(config.read_text())["footer"]["layout"] == "columns",
                      "saved three columns")
            tty.send("q")
            tty.wait_editor()
        with self.terminal("--approve", "--no-session") as tty:
            tty.wait("✦ demo · medium")
            tty.wait("lab ")
            tty.send("/cosmic-ui settings layout unknown\r")
            tty.wait("Footer layout must be rounded, columns, side or single")
            self.assertEqual(json.loads(config.read_text())["footer"]["layout"], "columns")

    def test_footer_location_change_during_preview_cannot_redirect_a_save(self):
        with self.terminal("--approve", "--no-session", columns=104, rows=28) as tty:
            tty.send("/cosmic-ui settings\r")
            tty.wait("Cosmic UI settings · Global")
            tty.send("jj\rj")
            tty.wait("Footer preview")
            local = self.configure("cosmic-ui", {"footer": {"density": "auto"}}, True)
            original = local.read_bytes()
            tty.send("\r")
            tty.wait("Save location changed")
            self.assertEqual(local.read_bytes(), original)
            self.assertFalse((self.agent / "extensions/cosmic-ui.json").exists())
            tty.send("q")
            tty.wait_editor(28)
            tty.send("/cosmic-ui settings\r")
            tty.wait("Cosmic UI settings · Project")
            tty.send("jj\r")
            tty.wait("Footer layout · Project")
            tty.resize(38, 24)
            tty.wait("Footer layout · Project")
            tty.wait("Enter save")
            tty.wait("Esc cancel")
            tty.send("j\r")
            tty.wait("Cosmic UI settings · Project")
            self.assertEqual(json.loads(local.read_text())["footer"]["layout"], "columns")
            self.assertFalse((self.agent / "extensions/cosmic-ui.json").exists())
            tty.send("q")
            tty.wait_editor(24)

    def test_single_line_preview_and_direct_command(self):
        with self.terminal("--approve", "--no-session", columns=80) as tty:
            tty.send("/cosmic-ui settings\r")
            tty.wait("Footer layout")
            tty.send("jj\rjjj")
            tty.wait("Single line")
            tty.wait("demo · lab · medium")
            tty.wait("ctx 0%")
            tty.send("\r")
            tty.wait("Footer density")
            tty.send("q")
            tty.wait_editor()
        with self.terminal("--approve", "--no-session", columns=80) as tty:
            tty.wait("demo · lab · medium")
            tty.wait("ctx 0%")
            tty.resize(38, 24)
            tty.wait("demo · lab · medium")
            tty.wait("ctx 0%")
            tty.send("/cosmic-ui settings layout rounded\r")
            tty.wait("╰─ demo via lab")
            tty.send("/cosmic-ui settings layout single\r")
            tty.wait("Saved Footer layout · single")

    def test_debug_and_exit_transcript_include_only_one_footer(self):
        self.settings({"fullscreenExitOutput": "transcript"})
        with self.terminal("--approve", "--no-session") as tty:
            tty.send("/debug\r")
            tty.wait("Debug log written")
        debug = (self.agent / "vamp-debug.log").read_text()
        transcript = terminal.CONTROL.sub(b"", tty.log.split(b"\x1b[?1049l")[-1]).decode()
        for output in (debug, transcript):
            self.assertEqual(output.count("╰─"), 1)
            self.assertNotIn("▤", output)

    def test_layout_project_override_resize_and_draft(self):
        base = self.configure("cosmic-ui", {"footer": {"layout": "columns"}})
        project = self.configure("cosmic-ui", {"footer": {"density": "auto"}, "other": 13}, True)
        original = base.read_bytes()
        with self.terminal("--approve", "--no-session", columns=80) as tty:
            tty.wait("✦ demo · medium")
            tty.send("/cosmic-ui settings layout side\r")
            tty.wait("Saved Footer layout · side")
            tty.send("Keep this draft")
            tty.wait("Keep this draft")
            tty.resize(38, 24)
            tty.wait("demo via lab")
            tty.wait("Keep this draft")
            tty.resize(80, 28)
            tty.wait("Keep this draft")
            tty.wait("demo            medium")
            tty.send("\r")
            tty.wait("Done ✓")
        self.assertEqual(base.read_bytes(), original)
        self.assertEqual(json.loads(project.read_text()),
                         {"footer": {"density": "auto", "layout": "side"}, "other": 13})
        self.assertEqual(self.requests[0][2]["messages"][-1]["content"][0]["text"], "Keep this draft")

    def test_footer_search_preview_and_revert(self):
        with self.terminal("--approve", "--no-session") as tty:
            tty.resize(57, 46)
            tty.send("/cosmic-ui settings\r")
            tty.wait("compact · 57 columns")
            tty.send("j\r")
            tty.wait("comfortable")
            tty.resize(180, 56)
            tty.wait("comfortable · 180 columns")
            tty.send("jj")
            tty.wait("compact · 180 columns")
            tty.send("\x1b")
            tty.wait("comfortable · 180 columns")
            self.assertFalse((self.agent / "extensions/cosmic-ui.json").exists())
            tty.send("/git changes\r")
            tty.wait("Git changes")
            tty.wait("Pull request")
            tty.wait("Enter turn off")
            tty.send("\r")
            tty.wait("Enter turn on")
            settings = json.loads((self.agent / "extensions/cosmic-ui.json").read_text())
            self.assertEqual(settings["footer"]["hidden"], ["git"])
            tty.send("q")
            tty.wait_editor(56)

    def test_footer_project_inheritance_and_filter_return(self):
        global_file = self.configure("cosmic-ui", {"footer": {"hidden": ["git", 9, "branch"]}})
        local = self.configure("cosmic-ui", {"footer": {"density": "auto", "other": 13}, "untouched": True}, True)
        original = global_file.read_bytes()
        with self.terminal("--approve", "--no-session", columns=57, rows=46) as tty:
            tty.send("/cosmic-ui settings\r")
            tty.wait("Cosmic UI settings · Project")
            tty.wait("Off: Branch · Git changes")
            tty.send("/visible:git\r")
            tty.wait("Workspace · Project")
            tty.wait("Enter turn on")
            tty.wait("› Git changes")
            tty.send("\x1b")
            tty.wait("/ visible:git")
            tty.wait("Enter reveal")
            tty.send("\r")
            tty.wait("Workspace")
            tty.wait("› Git changes")
            self.assertNotIn("hidden", json.loads(local.read_text())["footer"])
            tty.send("\r")
            tty.until(lambda: json.loads(local.read_text())["footer"].get("hidden") == ["branch"], "project visibility")
            tty.send("q")
            tty.wait_editor(46)
            tty.send("/cosmic-ui settings visible:branch on\r")
            tty.wait("Saved Branch")
        self.assertEqual(global_file.read_bytes(), original)
        self.assertEqual(json.loads(local.read_text()),
                         {"footer": {"density": "auto", "other": 13, "hidden": []}, "untouched": True})

    def test_footer_choice_filter_and_malformed_config(self):
        doc = self.configure("cosmic-ui", {})
        doc.write_text("{broken")
        with self.terminal("--approve", "--no-session", rows=34) as tty:
            tty.send("/cosmic-ui settings\r")
            tty.wait("Footer density")
            tty.send("j\r/compact")
            tty.wait("/ compact")
            tty.wait("Footer preview")
            tty.send("\r")
            tty.wait("Could not save Footer density")
            tty.wait("comfortable")
            tty.send("q")
            tty.wait_editor(34)
        self.assertEqual(doc.read_text(), "{broken")

    def test_git_probe_is_async_and_suppressed_when_hidden(self):
        fake = self.dir / "bin"
        fake.mkdir()
        (self.cwd / ".git").mkdir()
        (self.cwd / ".git/HEAD").write_text("ref: refs/heads/example\n")
        commands = self.cwd / "commands"
        git = fake / "git"
        git.write_text("""#!/bin/sh
echo "git $*" >>commands
case " $* " in
    *' status '*) printf '## example...origin/example [ahead 2]\\n?? marker\\nM  tally\\n' ;;
    *' diff '*) printf '42\\t4\\ttally\\n' ;;
    *' branch '*) echo example ;;
esac
""")
        git.chmod(0o700)
        gh = fake / "gh"
        gh.write_text("""#!/bin/sh
echo "gh $*" >>commands
printf '%s\\n' '{"number":42,"url":"https://example.org/demo/42"}'
""")
        gh.chmod(0o700)
        self.env.update(PATH=str(fake) + ":" + self.env["PATH"], TERM_PROGRAM="Rex")
        # Only the local stubs above can run as git and gh.
        self.env.pop("VAMPYRE_OFFLINE")
        self.env["VAMPYRE_SKIP_VERSION_CHECK"] = "1"
        self.settings({"checkForUpdates": False})
        with self.terminal("--approve", "--no-session") as tty:
            tty.resize(180, 56)
            tty.wait("PR #42")
            tty.wait("⇡2")
            tty.wait("+42 −4")
            tty.wait("https://example.org/demo/42")
        self.assertIn("gh pr view", commands.read_text())
        commands.unlink()
        self.configure("cosmic-ui", {"footer": {"hidden": ["pullRequest", "git", "branch"]}})
        with self.terminal("--approve", "--no-session") as tty:
            tty.wait("Context ")
            time.sleep(.22)
        self.assertFalse(commands.exists())

    def test_reload_reaps_the_process_group_if_background_tasks_are_disabled(self):
        ids = self.cwd / "pids"
        self.scripts = [("background_task", {"action": "start", "name": "Watch",
            "command": "sleep 30 & echo $$ $! >pids; wait"})]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("start\r")
            tty.wait("Done ✓")
            tty.until(lambda: ids.exists() and len(ids.read_text().split()) == 2, "watch process IDs")
            pids = [int(s) for s in ids.read_text().split()]
            for pid in pids:
                self.assertGreater(pid, 1)
                os.kill(pid, 0)
            self.settings({"vampyre": {"plugins": {"background-task": False}}})
            tty.send("/reload\r")
            tty.wait("Reloaded")
            for pid in pids:
                with self.assertRaises(ProcessLookupError):
                    os.kill(pid, 0)
            tty.send("/activity\r")
            tty.wait("No session activity.")
            tty.send("q")
            tty.wait("Done ✓")
            self.settings({})
            tty.send("/reload\r")
            tty.wait("Reloaded")
            tty.send("/tasks\r")
            tty.wait("No session activity.")
            tty.send("q")
            tty.wait("Done ✓")

    def test_settings_menu_and_running_tasks_survive_reload(self):
        self.scripts = [("background_task", {"action": "start", "name": "Keep running",
            "command": "echo logline; sleep 20"})]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("start\r")
            tty.wait("Done ✓")
            tty.send("/tasks settings\r")
            tty.wait("Background tasks settings")
            tty.send("\r")
            tty.wait("Running at once")
            tty.send("j\r")
            tty.wait("Custom")
            tty.send("j\r")
            tty.wait("Output per task")
            path = self.agent / "extensions" / "background-task.json"
            self.assertEqual(json.loads(path.read_text())["maxRunning"], 4)
            tty.send("\x1b")
            tty.wait_frame("Every project")
            tty.send("\x1b")
            # The short scope menu can leave both the previous reply and a
            # caret near the editor. Wait for the menu itself to close.
            tty.until(lambda: "Every project" not in tty.painted_rows(), "scope menu dismissed")
            tty.wait_editor()
            tty.send("/reload\r")
            tty.wait("Reloaded")
            tty.send("/activity\r")
            tty.wait("Keep running")
            tty.wait("logline")
            tty.send("q")
            tty.wait("Done ✓")


if __name__ == "__main__":
    unittest.main()
