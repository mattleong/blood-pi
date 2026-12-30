"""Trust decisions precede model selection and stay scoped to the chosen folder."""

import json
from cli import Harness
import terminal


class Trust(Harness):
    terminal = terminal.TerminalTests.terminal
    prompt = "Trust project folder?"
    editor = "/ commands"

    def setUp(self):
        super().setUp()
        self.settings({"defaultProvider": "lab", "defaultModel": "demo"})
        self.project = self.cwd / ".blood-pi"
        self.project.mkdir()
        (self.project / "settings.json").write_text(json.dumps({"defaultModel": "demo-alpha"}))
        (self.project / "prompts").mkdir()
        (self.project / "prompts" / "probe.md").write_text("CONTENTS FROM LOCAL PROMPT")
        self.store = self.agent / "trust.json"

    def check_turn(self, tty, trusted):
        start = len(self.requests)
        tty.send("/probe\r")
        # Redrawing a resumed session can replay "Done ✓" from an older turn.
        tty.until(lambda: len(self.requests) > start, "new /probe request")
        tty.wait("Done ✓")
        self.assertEqual(len(self.requests), start + 1)
        body = self.requests[-1][-1]
        self.assertEqual(body["model"], "demo-alpha" if trusted else "demo")
        self.assertEqual(body["messages"][-1]["content"][0]["text"],
                         "CONTENTS FROM LOCAL PROMPT" if trusted else "/probe")

    def test_temporary_approval_applies_on_first_request_and_survives_reload(self):
        with self.terminal("--no-session", model="", ready=self.prompt) as tty:
            tty.wait("Trust (this session only)")
            tty.send("\x1b[B\x1b[B\r")
            tty.wait(self.editor)
            self.check_turn(tty, True)
            tty.send("/reload\r")
            tty.wait("Reloaded skills")
            self.check_turn(tty, True)
        self.assertFalse(self.store.exists())
        with self.terminal("--no-session", model="", ready=self.prompt) as tty:
            tty.send("\x1b")
            tty.wait(self.editor)
            self.check_turn(tty, False)
        self.assertFalse(self.store.exists())

    def test_allow_parent_and_forget_child_atomically(self):
        keep = {str(self.dir / "sibling"): False, str(self.home): True}
        self.store.write_text(json.dumps({**keep, str(self.cwd): False}))
        with self.terminal("--no-session", model="") as tty:
            self.check_turn(tty, False)
            tty.send("/trust\r")
            tty.wait("Trust parent folder")
            tty.wait("Saved: untrusted")
            tty.send("\x1b[B\r")
            tty.wait("Saved trust decision")
            self.assertEqual(json.loads(self.store.read_text()), {**keep, str(self.dir): True})
            self.check_turn(tty, False)
        with self.terminal("--no-session", model="") as tty:
            self.check_turn(tty, True)
        with self.terminal("--no-session", model="", ready=self.editor) as tty:
            tty.send("/trust\r")
            tty.wait("Saved: trusted")
            tty.send("\x1b[B\x1b[B\r")
            tty.wait("Saved trust decision")
        self.assertEqual(json.loads(self.store.read_text()), {**keep, str(self.dir): True, str(self.cwd): False})
        with self.terminal("--no-session", model="") as tty:
            self.check_turn(tty, False)

    def test_unattended_ignores_project_resources_without_recording_a_decision(self):
        self.cli("-p", "--no-session", "/probe")
        self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"], "/probe")
        self.assertFalse(self.store.exists())
        with self.terminal("--no-session", model="", ready=self.prompt) as tty:
            tty.send("\r")
            tty.wait(self.editor)
            self.check_turn(tty, True)
        self.assertEqual(json.loads(self.store.read_text()), {str(self.cwd): True})
        with self.terminal("--no-session", "--no-approve", model="") as tty:
            self.check_turn(tty, False)

    def test_switching_projects_never_reuses_another_folders_temporary_choice(self):
        original = self.cwd
        self.cwd = self.dir / "second"
        (self.cwd / ".blood-pi" / "prompts").mkdir(parents=True)
        (self.cwd / ".blood-pi" / "prompts" / "probe.md").write_text("SECOND PROJECT PROMPT")
        self.cli("--no-approve", "-p", "--session-id", "second-id", "previous session")
        other = next(self.agent.rglob("*_second-id.jsonl"))
        self.cwd = original
        with self.terminal("--session-id", "first-id", model="", ready=self.prompt) as tty:
            tty.send("\x1b[B\x1b[B\r")
            tty.wait(self.editor)
            self.check_turn(tty, True)
            previous = next(self.agent.rglob("*_first-id.jsonl"))
            tty.send(f"/resume {other}\r")
            tty.wait(self.prompt)
            tty.send("\x1b")
            tty.wait("previous session")
            self.check_turn(tty, False)
            tty.send(f"/resume {previous}\r")
            tty.wait("demo-alpha")
            self.check_turn(tty, True)
        self.assertFalse(self.store.exists())

    def test_resources_first_appearing_on_reload_require_consent(self):
        hidden = self.cwd / "pending"
        self.project.rename(hidden)
        with self.terminal("--no-session", model="") as tty:
            hidden.rename(self.project)
            tty.send("/reload\r")
            tty.wait(self.prompt)
            tty.send("\x1b")
            tty.wait("Reloaded skills")
            self.check_turn(tty, False)
            tty.send("/reload\r")
            tty.wait("Reloaded skills")
            self.check_turn(tty, False)
        self.assertFalse(self.store.exists())

    def test_explicit_session_directory_skips_untrusted_settings(self):
        path = self.project / "settings.json"
        path.write_text("invalid settings")
        result = self.cli("--session-dir", "logs", "--no-approve", "-p", "/probe")
        self.assertNotIn("settings.json", result.stderr)
        self.assertEqual(len(list((self.cwd / "logs").glob("*.jsonl"))), 1)

    def test_parent_selection_shows_the_selected_folder_at_narrow_widths(self):
        with self.terminal("--no-session", model="", columns=57, rows=46, ready=self.prompt) as tty:
            tty.wait("project")
            tty.wait("› Trust project folder")
            tty.wait("Enter save trust")
            tty.send("\x1b[B")
            tty.wait("Trust parent folder?")
            tty.wait("› Trust parent folder")
            tty.wait(self.dir.name)
            tty.wait("Trust all projects under this folder by default")
            tty.send("\x1b[B")
            tty.wait(self.prompt)
            tty.wait("› Trust (this session only)")
            tty.wait("Enter trust once")
            tty.send("\r")
            tty.wait(self.editor)
            self.check_turn(tty, True)
        self.assertFalse(self.store.exists())

    def test_trust_needs_a_fresh_confirmation_even_with_remapped_keys(self):
        for key, label in (("\r", "Enter"), ("\x19", "Ctrl+Y")):
            with self.subTest(key=label):
                (self.agent / "keybindings.json").write_text(json.dumps({
                    "tui.select.confirm": "ctrl+y" if label == "Ctrl+Y" else "enter",
                }))
                with self.terminal("--no-session", model="", columns=38, rows=24, ready=self.prompt) as tty:
                    tty.wait(label + " save trust")
                    tty.send("\x1b")
                    tty.wait(self.editor)
                    tty.send("/trust\r" + key + "j")
                    tty.wait("Trust parent folder?")
                    tty.wait("› Trust parent folder")
                    tty.wait(label + " save trust")
                    self.assertFalse(self.store.exists())
                    repeat = "\x1b[13;1:2u" if label == "Enter" else "\x1b[121;5:2u"
                    tty.send(repeat + "k")
                    tty.wait("› Trust project folder")
                    self.assertFalse(self.store.exists())
                    tty.send("\x1b")
                    tty.wait_editor(24)
                self.assertFalse(self.store.exists())

    def test_medium_width_trust_never_elides_what_will_load_or_where(self):
        for columns in (59, 80, 104):
            with self.subTest(columns=columns), self.terminal(
                    "--no-session", model="", columns=columns, rows=24, ready=self.prompt) as tty:
                tty.wait("Load project settings, resources and MCP servers")
                tty.wait("Do not trust (this session only)")
                tty.send("j")
                tty.wait("Trust parent folder?")
                tty.wait("› Trust parent folder")
                tty.until(lambda: b"Trust all projects under this folder by default"
                          in terminal.CONTROL.sub(b"", tty.log), "complete parent trust scope")
                tty.send("\x1b")
                tty.wait(self.editor)
        self.assertFalse(self.store.exists())
