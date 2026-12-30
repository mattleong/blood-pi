"""Trust decisions precede model selection and stay scoped to the chosen folder."""

import json
import re
from cli import Harness
import terminal


class Trust(Harness):
    terminal = terminal.TerminalTests.terminal
    prompt = "Trust project folder?"
    editor = "/ commands"

    def wait_explanation(self, tty, explanation):
        # A wrapped line can be unchanged between two choices. Read the
        # most recent paint of each row, even when only its neighbor changed.
        def visible():
            rows = {}
            for y, row in re.findall(rb"\x1b\[(\d+);1H\x1b\[2K(.*?)(?=\x1b\[\d+;\d+H|$)", tty.log, re.S):
                # The detail rail repeats at the left edge of each wrapped
                # line. Keep all the text, including the scope and warning.
                label = terminal.CONTROL.sub(b"", row).strip()
                rows[int(y)] = label.removeprefix("│ ".encode())
            return explanation.encode() in b" ".join(rows[i] for i in sorted(rows))
        tty.until(visible, explanation)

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
            tty.send("\x1b[B\x1b[B\x1b[B\r")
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
            tty.send("\x1b[B\x1b[B\r")
            tty.wait("Trust parent?")
            tty.wait("› Cancel")
            self.assertEqual(json.loads(self.store.read_text()), {**keep, str(self.cwd): False})
            tty.send("\x1b[B\r")
            tty.wait("Saved trust decision")
            self.assertEqual(json.loads(self.store.read_text()), {**keep, str(self.dir): True})
            self.check_turn(tty, False)
        with self.terminal("--no-session", model="") as tty:
            self.check_turn(tty, True)
        with self.terminal("--no-session", model="", ready=self.editor) as tty:
            tty.send("/trust\r")
            tty.wait("Saved: trusted")
            tty.send("\x1b[B\x1b[B\x1b[B\r")
            tty.wait("Saved trust decision")
        self.assertEqual(json.loads(self.store.read_text()), {**keep, str(self.dir): True, str(self.cwd): False})
        with self.terminal("--no-session", model="") as tty:
            self.check_turn(tty, False)

    def test_unattended_ignores_project_resources_without_recording_a_decision(self):
        self.cli("-p", "--no-session", "/probe")
        self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"], "/probe")
        self.assertFalse(self.store.exists())
        with self.terminal("--no-session", model="", ready=self.prompt) as tty:
            tty.wait("› Skip for now")
            tty.send("\r")
            tty.wait(self.editor)
            self.check_turn(tty, False)
        self.assertFalse(self.store.exists())
        with self.terminal("--no-session", model="", ready=self.prompt) as tty:
            tty.send("j\r")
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
            tty.send("\x1b[B\x1b[B\x1b[B\r")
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
            tty.wait("› Skip for now")
            tty.send("\x1b[B")
            tty.wait("› Trust project folder")
            tty.wait("Enter save project trust")
            tty.send("\x1b[B")
            tty.wait("Review parent")
            tty.wait("› Trust parent folder")
            tty.wait(self.dir.name)
            tty.wait("Enter review scope")
            self.wait_explanation(tty, "Trust would include future siblings. MCP can run commands.")
            tty.send("\x1b[B")
            tty.wait(self.prompt)
            tty.wait("› Trust (this session only)")
            tty.wait("Enter trust once")
            tty.send("\r")
            tty.wait(self.editor)
            self.check_turn(tty, True)
        self.assertFalse(self.store.exists())

    def test_deep_parent_review_distinguishes_the_target_from_the_project(self):
        self.cwd = self.dir / "projects" / "team-workspaces" / "client-services" / "payments" / "reports"
        self.cwd.mkdir(parents=True)
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("/trust\r")
            tty.wait("Trust project folder? · reports")
            tty.send("jj")
            tty.wait("Review parent · payments")
            tty.wait("Enter review scope")
            self.wait_explanation(tty, "Trust would include future siblings. MCP can run commands.")
            tty.send("\r")
            tty.wait("Trust parent? · payments")
            tty.wait("› Cancel")
            tty.wait("Enter cancel")
            self.wait_explanation(tty, "Would trust current and future sibling projects by default.")
            tty.send("\r")
            tty.wait("Trust project folder? · reports")
            tty.send("\x1b")
            tty.wait_editor(24)
        self.assertFalse(self.store.exists())

    def test_trust_needs_a_fresh_confirmation_even_with_remapped_keys(self):
        for key, label in (("\r", "Enter"), ("\x19", "Ctrl+Y")):
            with self.subTest(key=label):
                (self.agent / "keybindings.json").write_text(json.dumps({
                    "tui.select.confirm": "ctrl+y" if label == "Ctrl+Y" else "enter",
                }))
                with self.terminal("--no-session", model="", columns=38, rows=24, ready=self.prompt) as tty:
                    tty.wait(label + " continue")
                    tty.send("\x1b")
                    tty.wait(self.editor)
                    tty.send("/trust\r" + key + "jj")
                    tty.wait("Review parent")
                    tty.wait("› Trust parent folder")
                    tty.wait(label + " review scope")
                    self.assertFalse(self.store.exists())
                    repeat = "\x1b[13;1:2u" if label == "Enter" else "\x1b[121;5:2u"
                    tty.send(repeat + "k")
                    tty.wait("› Trust project folder")
                    tty.send("j" + key + key)
                    tty.wait("Trust parent?")
                    tty.wait("› Cancel")
                    tty.send("j")
                    tty.wait(label + " save parent trust")
                    tty.send(repeat + "k")
                    tty.wait("› Cancel")
                    tty.send(key)
                    tty.wait(self.prompt)
                    tty.wait("› Cancel")
                    self.assertFalse(self.store.exists())
                    tty.send(key)
                    tty.wait_editor(24)
                self.assertFalse(self.store.exists())

    def test_default_trust_picker_ignores_confirmation_carried_from_settings(self):
        settings = self.agent / "settings.json"
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            # Opening bpi may record the last displayed changelog version.
            before = settings.read_bytes()
            tty.send("/settings default project trust\r")
            tty.wait("Enter choose")
            tty.send("\r\rj")
            tty.wait("Default project trust · Global")
            tty.wait("✓ Ask")
            tty.wait("MCP can run commands.")
            tty.wait("Enter save")
            tty.send("\x1b")
            tty.wait("Settings · All")
            tty.send("q")
            tty.wait_editor(24)
        self.assertEqual(settings.read_bytes(), before)
        self.assertFalse(self.store.exists())

    def test_cancel_preserves_an_existing_rule_and_startup_parent_review_is_safe(self):
        self.store.write_text(json.dumps({str(self.cwd): True}))
        saved = self.store.read_bytes()
        with self.terminal("--no-session", model="", columns=38, rows=24) as tty:
            tty.send("/trust\r")
            tty.wait("› Cancel")
            tty.send("\r")
            tty.wait_editor(24)
            self.assertEqual(self.store.read_bytes(), saved)
            self.check_turn(tty, True)
        self.store.unlink()
        with self.terminal("--no-session", model="", columns=38, rows=24, ready=self.prompt) as tty:
            tty.send("jj\r\r")
            tty.wait("Trust parent?")
            tty.wait("› Cancel")
            tty.send("\r")
            tty.wait("› Skip for now")
            tty.send("\r")
            tty.wait(self.editor)
            self.check_turn(tty, False)
        self.assertFalse(self.store.exists())

    def test_medium_width_trust_never_elides_what_will_load_or_where(self):
        for columns in (38, 59, 80, 104):
            with self.subTest(columns=columns), self.terminal(
                    "--no-session", model="", columns=columns, rows=24, ready=self.prompt) as tty:
                tty.wait("› Skip for now")
                self.wait_explanation(tty, "Skip local resources for this run. Save nothing.")
                tty.send("j")
                self.wait_explanation(tty, "Load local settings and resources. MCP can run commands.")
                tty.wait("Enter save project trust")
                tty.send("j")
                tty.wait("Review parent")
                tty.wait("› Trust parent folder")
                tty.wait("Enter review scope")
                self.wait_explanation(tty, "Trust would include future siblings. MCP can run commands.")
                tty.send("\r")
                tty.wait("Trust parent?")
                tty.wait("› Cancel")
                tty.wait(self.dir.name)
                self.wait_explanation(tty, "Would trust current and future sibling projects by default.")
                tty.send("j")
                tty.wait("Enter save parent trust")
                self.wait_explanation(tty, "Replaces this project's rule. MCP can run commands.")
                tty.send("\x1b")
                tty.wait("› Skip for now")
                tty.send("G")
                tty.wait("Skip project resources?")
                tty.wait("Enter save as untrusted")
                self.wait_explanation(tty, "Skip project settings, resources and MCP servers.")
                tty.send("\x1b")
                tty.wait(self.editor)
        self.assertFalse(self.store.exists())
