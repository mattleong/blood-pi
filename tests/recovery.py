"""Recovery controls from real terminal events, with offline, disposable fixtures."""
import json
import sys

import interaction
import mcp
import provider_failures
import subagents
import terminal
from cli import Harness

NEXT = "\x1bn]e"
PREVIOUS = "\x1bn[e"


class Recovery(Harness):
    terminal = terminal.TerminalTests.terminal
    serve_model = provider_failures.ProviderFailures.serve_model
    configure = provider_failures.ProviderFailures.configure
    executable = interaction.Interaction.executable

    def setUp(self):
        super().setUp()
        self.responses = []
        self.configure()
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        self.env.update(PATH=f"{self.bin}:/usr/bin:/bin", WAYLAND_DISPLAY="fixture", TERM_PROGRAM="Rex")
        for command in ("pbcopy", "wl-copy"):
            self.executable(command, 'cat > "$HOME/copied"')

    def test_stacked_controls_follow_vim_keys_and_reflow_without_sending(self):
        self.responses = [(429, "rate limit")]
        with self.terminal("--no-session", columns=38) as tty:
            tty.send("check\r")
            tty.wait("Retry now")
            tty.send("my draft" + NEXT)
            tty.wait("Enter retry now")
            tty.wait("Esc Normal")
            tty.wait("? more")
            draft = interaction.row_of(tty, "Draft  my draft")
            self.assertEqual(interaction.label_cell(tty, "Enter retry now", history=True), (2, draft - 1))
            self.assertEqual(interaction.row_of(tty, "Esc Normal", history=True), draft - 1)
            self.assertEqual(interaction.row_of(tty, "j/k move", history=True), draft - 2)
            self.assertGreater(draft - 2, interaction.row_of(tty, "Details", history=True) + 1)
            tty.send("?")
            tty.wait("? less")
            tty.wait("y copy error")
            self.assertEqual(interaction.row_of(tty, "Esc back", history=True), draft - 1)
            self.assertEqual(interaction.row_of(tty, "y copy error", history=True), draft - 3)
            self.assertEqual(interaction.row_of(tty, "Draft  my draft", history=True), draft)
            self.assertNotIn(b"[e ]e errors", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("j")
            tty.wait("› Switch model")
            tty.wait("Enter switch")
            tty.send("\x1b")
            tty.wait("? more")
            tty.resize(104, 28)
            tty.wait_frame("h/l move")
            draft = interaction.row_of(tty, "Draft  my draft")
            self.assertEqual(interaction.row_of(tty, "h/l move", history=True), draft - 1)
            self.assertEqual(interaction.label_cell(tty, "Enter switch model", history=True), (11, draft - 1))
            x, y = interaction.label_cell(tty, "h/l move", history=True)
            tty.send(interaction.click(x, y))
            tty.wait_frame("› Retry now")
            tty.send(interaction.click(x + 2, y))
            tty.wait_frame("› Switch model")
            # Both pairs of Vim keys still work without looking down.
            tty.send("j")
            tty.wait("› Details")
            tty.wait("Enter show")
            tty.send("k")
            tty.wait("› Switch model")
            tty.wait("Enter switch")
            tty.send("h")
            tty.wait("› Retry now")
            tty.send("i kept")
            tty.wait("my draft kept")
            tty.send("\x15")
        self.assertEqual(len(self.requests), 1)

    def test_parked_multiline_draft_and_edit_target_restore_the_caret_from_error_help(self):
        for columns in (38, 104):
            self.responses = [(429, "rate limit")]
            with self.subTest(columns=columns), self.terminal("--no-session", columns=columns, rows=24) as tty:
                tty.send("check\r")
                tty.wait("Retry now")
                tty.send("\x1b[200~first\nlast!\x1b[201~\x1b[D")
                tty.wait("last!")
                for label, suffix in (("Draft  first…", "1"), ("i edit", "12")):
                    tty.send("\x1bej?")
                    tty.wait("› Switch model")
                    tty.wait("y copy error")
                    tty.wait(label)
                    tty.send(interaction.click(*interaction.label_cell(tty, label, history=True)))
                    tty.send(suffix[-1])
                    tty.wait("last" + suffix + "!")
                tty.send("\x03")
        self.assertEqual(len(self.requests), 2)

    def test_palette_only_focuses_an_error_without_retrying(self):
        self.responses = [(429, "rate limit")]
        with self.terminal("--no-session", columns=38) as tty:
            tty.send("a request\r")
            tty.wait("Retry now")
            tty.send("held\x12")
            tty.wait("Command palette")
            tty.send("review error")
            tty.wait("Review latest error")
            tty.send("\r")
            tty.wait("Enter retry now")
            tty.send("i draft")
            tty.wait("held draft")
            tty.send("\x15")
        self.assertEqual(len(self.requests), 1)

    def test_scrolling_off_an_error_requires_review_before_retry(self):
        self.responses = [(429, "rate limit")]
        with self.terminal("--no-session", columns=82, rows=16) as tty:
            tty.send("/hotkeys --text\r")
            tty.wait("Clear draft")
            tty.send("one failed request\r")
            tty.wait("Retry now")
            tty.send("keep draft" + NEXT)
            tty.wait("Enter retry")
            tty.send("\x15")
            tty.wait("Enter return")
            tty.send(interaction.click(*interaction.label_cell(tty, "Enter return", history=True)))
            tty.wait("› Retry now")
            tty.wait("Enter retry")
            self.assertEqual(len(self.requests), 1)
            tty.send("\x15")
            tty.wait("Enter return")
            tty.send("\r")
            tty.wait("› Retry now")
            tty.wait("Enter retry")
            self.assertEqual(len(self.requests), 1)
            tty.send("\r")
            tty.wait("Request recovered")
            tty.send(" intact")
            tty.wait("keep draft intact")
            tty.send("\x15")
        self.assertEqual(len(self.requests), 2)
        self.assertNotIn("keep draft", str(self.requests[1][2]["messages"]))

    def test_remapped_help_collapse_keeps_the_selected_recovery_action(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"tui.select.cancel": "ctrl+g"}))
        self.responses = [(429, "rate limit")]
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("check\r")
            tty.wait("Retry now")
            tty.send("keep draft" + NEXT + "j?")
            tty.wait("› Switch model")
            tty.wait("Ctrl+G back")
            tty.wait("? less")
            tty.wait("y copy error")
            self.assertNotIn(b"Esc back", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\x1b")
            tty.wait("Ctrl+G Normal")
            tty.send("?")
            tty.wait("Ctrl+G back")
            tty.send("\x07")
            tty.wait("Ctrl+G Normal")
            tty.send("k")
            tty.wait("› Retry now")
            tty.send("\x07")
            tty.wait_frame("Space actions")
            tty.send("i intact")
            tty.wait("keep draft intact")
            tty.send("\x15")
        self.assertEqual(len(self.requests), 1)

    def test_direct_error_focus_by_key_and_click_preserves_cursor_and_requires_confirmation(self):
        self.responses = [(429, "rate limit")]
        hint = "Option+E actions" if sys.platform == "darwin" else "Alt+E actions"
        with self.terminal("--no-session", columns=104, rows=28) as tty:
            tty.send("original request\r")
            tty.wait(hint)
            tty.send("edit me\x1b[D\x1b[D\x1be")
            tty.wait("› Retry now")
            tty.wait("Enter retry")
            self.assertEqual(len(self.requests), 1)
            tty.send("iwith ")
            tty.wait(hint)
            tty.resize(38, 24)
            row = interaction.row_of(tty, hint)
            tty.send(interaction.click(22, row))
            tty.wait("› Retry now")
            tty.wait("j/k move")
            tty.wait("Enter retry now")
            self.assertEqual(len(self.requests), 1)
            key_x, key_row = interaction.label_cell(tty, "Enter retry now", history=True)
            tty.send(interaction.click(key_x + 8, key_row))
            tty.wait("Request recovered")
            tty.wait("Done ✓")
            tty.send("\x05 again")
            tty.wait("edit with me again")
            tty.send("\x15")
        self.assertEqual(len(self.requests), 2)
        self.assertNotIn("edit me", str(self.requests[1][2]["messages"]))

    def test_touch_recovery_help_changes_focus_and_copies_without_retrying(self):
        self.responses = [(429, "rate limit\nretry in 30 seconds")]
        with self.terminal("--no-session", columns=38, rows=28) as tty:
            def tap(label, offset=0):
                x, y = interaction.label_cell(tty, label, history=True)
                tty.send(interaction.click(x + offset, y))

            tty.send("request\r")
            tty.wait("Retry now")
            tty.send("still typing" + NEXT)
            tty.wait("j/k move")
            tap("j/k move")
            tty.wait("Enter switch")
            tap("j/k move", 2)
            tty.wait("Enter retry now")
            tap("? more")
            tty.wait("d details")
            tap("d details")
            tty.wait("retry in 30 seconds")
            tap("y copy error")
            copy = self.home / "copied"
            tty.until(lambda: copy.exists() and "retry in 30 seconds" in copy.read_text(), "copied diagnostics")
            tap("Esc back")
            tty.wait("Esc Normal")
            tap("Esc Normal")
            tty.wait_frame("Space actions")
            tty.send("i more")
            tty.wait("still typing more")
            tty.send("\x15")
        self.assertEqual(len(self.requests), 1)

    def test_direct_error_binding_tracks_user_keymap_and_disabled_key(self):
        keys = self.agent / "keybindings.json"
        keys.write_text(json.dumps({"app.recovery.focus": "ctrl+q", "tui.select.confirm": "ctrl+y"}))
        self.responses = [(429, "rate limit")]
        with self.terminal("--no-session", columns=38) as tty:
            tty.send("check\r")
            tty.wait("Ctrl+Q actions")
            tty.send("draft\x1be kept")
            tty.wait("draft kept")
            tty.send("\x11")
            tty.wait("Ctrl+Y retry now")
            tty.send("\rj")
            tty.wait("› Switch model")
            tty.send("i\x15")
        self.assertEqual(len(self.requests), 1)
        keys.write_text(json.dumps({"app.recovery.focus": []}))
        self.responses = [(429, "rate limit")]
        with self.terminal("--no-session") as tty:
            tty.send("check\r")
            tty.wait("Retry now")
            self.assertNotIn(b"+E actions", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("draft\x1be kept")
            tty.wait("draft kept")
            tty.send(NEXT)
            tty.wait("› Retry now")
            tty.send("i\x15")
        self.assertEqual(len(self.requests), 2)

    def test_missing_credentials_restore_the_unsent_prompt(self):
        self.provider({"baseUrl": self.url, "api": "openai-completions", "models": [{"id": "demo"}]})
        with self.terminal("--no-session") as tty:
            tty.send("draft with no credentials\r")
            tty.wait("Your draft is still in the editor.")
            tty.send(" intact")
            tty.wait("draft with no credentials intact")
            tty.send("\x15")
        self.assertFalse(self.requests)

    def test_regular_mode_can_inspect_and_retry_without_mouse_support(self):
        self.responses = [(429, "rate limit")]
        with self.terminal("--no-session", mode="regular") as tty:
            tty.send("check\r")
            tty.wait("Retry now")
            tty.send("\x1bnd")
            tty.wait("Hide details")
            tty.send("\r")
            tty.wait("Done ✓")
        self.assertEqual(len(self.requests), 2)

    def test_regular_recovery_keeps_the_current_issue_visible_beyond_scrollback(self):
        self.responses = [(429, "rate limit")]
        (self.agent / "keybindings.json").write_text(json.dumps({"tui.select.confirm": "ctrl+y"}))
        with self.terminal("--no-session", columns=52, rows=14, mode="regular") as tty:
            tty.send("check\r")
            tty.wait("Retry now")
            tty.send("/hotkeys\r")
            tty.wait("Keyboard Shortcuts")
            tty.send("unsent\x1bn")
            tty.wait("› Retry now · Rate limit reached")
            tty.wait("Ctrl+Y retry now")
            tty.send("?")
            # The action stays in place. Only the guide redraws.
            tty.wait("Esc back")
            tty.wait("? less")
            tty.wait("y copy")
            tty.send("?")
            tty.wait("Esc draft")
            tty.wait("? more")
            tty.send("l")
            tty.wait("› Switch model · Rate limit reached")
            tty.wait("Ctrl+Y switch model")
            tty.send("\rh")
            tty.wait("› Retry now · Rate limit reached")
            tty.wait("Ctrl+Y retry now")
            self.assertEqual(len(self.requests), 1)
            tty.send("\x19")
            tty.wait("Done ✓")
            tty.send(" preserved")
            tty.wait("unsent preserved")
            tty.send("\x15")
        self.assertEqual(len(self.requests), 2)
        self.assertNotIn("unsent", str(self.requests[1][2]["messages"]))

    def test_retry_after_a_tool_does_not_repeat_the_tool(self):
        self.tool = ("bash", {"command": "echo once >> tool-runs"})
        original = self.serve_model

        def serve(peer, request):
            if len(self.requests) == 2:
                self.responses = [(503, "server error")]
            original(peer, request)

        self.serve_model = serve
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("run\r")
            tty.wait("Retry now")
            tty.send(NEXT + "\r")
            tty.wait("Done ✓")
        self.assertEqual((self.cwd / "tool-runs").read_text(), "once\n")
        self.assertEqual(len(self.requests), 3)

    def test_retry_keeps_draft_and_sends_the_original_request_once(self):
        self.responses = [(429, "rate limit\nAuthorization: Bearer sk-sensitive\nreset in 30s")]
        with self.terminal("--no-session") as tty:
            tty.send("original request\r")
            tty.wait("Retry now ")
            tty.send("draft ]e")
            tty.wait("draft ]e")
            tty.send(NEXT + "?")
            tty.wait("y copy")
            tty.send("?")
            tty.wait("Enter retry")
            tty.send("\x1b[O\x1b[Id")
            tty.wait("reset in 30s")
            tty.send("y")
            copy = self.home / "copied"
            tty.until(lambda: copy.exists() and "reset in" in copy.read_text(), "copied diagnostics")
            self.assertIn("[REDACTED]", copy.read_text())
            self.assertNotIn("sk-sensitive", copy.read_text())
            tty.send("\r")
            tty.wait("Request recovered")
            tty.wait("Done ✓")
            tty.send(" and more")
            tty.wait("draft ]e and more")
            tty.send("\x15")
            self.assertNotIn(b"sk-sensitive", tty.log)
        self.assertEqual(len(self.requests), 2)
        messages = self.requests[1][2]["messages"]
        self.assertEqual(sum(m["role"] == "user" for m in messages), 1)
        self.assertIn("original request", str(messages))
        self.assertNotIn("draft", str(messages))

    def test_click_to_cancel_then_switch_model_and_retry(self):
        self.configure(2, 9000)
        self.responses = [(429, "rate limit exceeded")]
        with self.terminal("--no-session") as tty:
            tty.send("original\r")
            row = interaction.row_of(tty, "Cancel retry ")
            tty.send(interaction.click(7, row))
            tty.wait("Automatic retries stopped")
            self.assertEqual(len(self.requests), 1)
            tty.send(PREVIOUS + "l\r")
            tty.wait("demo-alpha")
            tty.send("demo-alpha\r")
            tty.wait("Model: demo-alpha")
            tty.send(PREVIOUS + "\r")
            tty.wait("Done ✓")
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.requests[1][2]["model"], "demo-alpha")

    def test_automatic_retry_coalesces_and_resolves(self):
        self.configure(2, 220)
        self.responses = [(429, "first rate limit"), (503, "server error")]
        with self.terminal("--no-session") as tty:
            tty.send("original\r")
            tty.wait("Automatic retry 1 of 2")
            tty.wait("Automatic retry 2 of 2")
            tty.wait("Request recovered")
            tty.wait("Done ✓")
            tty.send("[]e")
            tty.wait("[]e")
            tty.send("\x15")
        self.assertEqual(len(self.requests), 3)

    def test_switch_during_backoff_stops_old_model_before_opening_picker(self):
        self.configure(2, 9000)
        self.responses = [(429, "rate limit")]
        with self.terminal("--no-session") as tty:
            tty.send("hello\r")
            tty.wait("Cancel retry ")
            tty.send(PREVIOUS + "l\r")
            tty.wait("demo-alpha")
            tty.send("demo-alpha\r")
            tty.wait("Model: demo-alpha")
            self.assertEqual(len(self.requests), 1)
            tty.send(PREVIOUS + "\r")
            tty.wait("Done ✓")
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(self.requests[1][2]["model"], "demo-alpha")

    def test_retry_that_reaches_an_auth_error_keeps_the_sign_in_action(self):
        self.configure(1, 80)
        self.responses = [(429, "rate limit"), (401, "unauthorized")]
        with self.terminal("--no-session") as tty:
            tty.send("original\r")
            tty.wait("Automatic retry 1 of 1")
            tty.wait("Sign in ")
            tty.send(PREVIOUS + "\r")
            tty.wait("API key")
            tty.send("\x1b")
            tty.wait("Login cancelled")
        self.assertEqual(len(self.requests), 2)

    def test_login_offers_retry_without_submitting_the_draft(self):
        self.responses = [(401, "unauthorized")]
        with self.terminal("--no-session") as tty:
            tty.send("original\r")
            tty.wait("Sign in ")
            tty.send("draft" + PREVIOUS + "\r")
            tty.wait("API key")
            tty.send("test-fixture-only\r")
            tty.wait("Ready to retry")
            self.assertEqual(len(self.requests), 1)
            tty.send(PREVIOUS + "\r")
            tty.wait("Done ✓")
            tty.send(" intact")
            tty.wait("draft intact")
            tty.send("\x15")
            self.assertNotIn(b"test-fixture-only", tty.log)
        self.assertEqual(len(self.requests), 2)

    def test_expired_auth_does_not_replay_on_login_cancel(self):
        self.responses = [(401, "unauthorized")]
        with self.terminal("--no-session") as tty:
            tty.send("original\r")
            tty.wait("Sign in ")
            tty.send("draft" + PREVIOUS + "\r")
            tty.wait("API key")
            tty.send("\x1b")
            tty.wait("Login cancelled")
            self.assertEqual(len(self.requests), 1)
            tty.send(" intact")
            tty.wait("draft intact")
            tty.send("\x15")

    def test_tool_output_cannot_define_a_rerun_and_confirmation_defaults_to_cancel(self):
        self.executable("pnpm", 'echo run >> "$HOME/runs"\necho "suite failed"\nexit 1')
        with self.terminal("--no-session", "--approve", rows=38) as tty:
            tty.send("!printf 'pnpm test'; exit 2\r")
            tty.wait("Full output ")
            self.assertNotIn(b"Rerun ", tty.log)
            tty.send("!pnpm test\r")
            tty.wait("Rerun ")
            tty.send(PREVIOUS + "h\r")
            tty.wait("Run this command")
            tty.send("\r")
            tty.wait_editor(38)
            self.assertEqual((self.home / "runs").read_text(), "run\n")
            tty.send(PREVIOUS + "h\r")
            tty.wait("Run this command")
            tty.send("\x1bnjl")
            tty.wait("› Run pnpm test")
            tty.send("k")
            tty.wait("› Cancel")
            self.assertEqual((self.home / "runs").read_text(), "run\n")
            tty.send("\x1b[B\r")
            tty.until(lambda: (self.home / "runs").read_text() == "run\nrun\n", "one explicit rerun")
            tty.send("draft")
            tty.wait("draft")
            tty.send("\x15")
        self.assertFalse(self.requests)

    def test_image_warning_can_change_models_without_losing_the_attachment(self):
        image = self.home / "image"
        image.write_bytes(interaction.attachments.tile())
        self.executable("osascript", 'printf image:; /usr/bin/base64 < "$HOME/image" | tr -d "\\n"')
        self.executable("wl-paste", 'cat "$HOME/image"')
        with self.terminal("--no-session") as tty:
            tty.send("inspect\x16")
            tty.wait("Choose compatible model ")
            tty.send(PREVIOUS + "\r")
            tty.wait("Models that accept images")
            tty.send("\r")
            tty.wait("Model: demo-alpha")
            self.assertFalse(self.requests)
            tty.send("\r")
            tty.wait("Done ✓")
        user = self.requests[0][2]["messages"][-1]["content"]
        self.assertEqual(user[0]["text"], "inspect")
        self.assertEqual(user[1]["type"], "image_url")
        self.assertFalse(list(self.dir.rglob("blood-pi-clipboard-*")))

    def test_remove_images_preserves_editor(self):
        image = self.cwd / "tile.png"
        image.write_bytes(interaction.attachments.tile())
        with self.terminal("--no-session") as tty:
            tty.send("inspect" + interaction.drop(str(image)))
            tty.wait("Remove images ")
            tty.send(PREVIOUS + "l\r")
            tty.wait("\x1b_Ga=d")
            tty.send("\r")
            tty.wait("Done ✓")
        self.assertEqual(self.requests[0][2]["messages"][-1]["content"], [{"type": "text", "text": "inspect"}])
        self.assertTrue(image.exists())

    def test_stderr_from_disconnected_mcp_is_folded_until_inspected(self):
        log = self.dir / "peer.log"
        server = {"command": sys.executable, "args": [str(mcp.FIXTURE.resolve()), str(log)],
                  "env": {"MCP_TEST_NOISE": "fail"}, "exposure": "direct"}
        (self.agent / "mcp.json").write_text(json.dumps({"mcpServers": {mcp.SERVER: server}}))
        with self.terminal("--approve", "--no-session", rows=40) as tty:
            tty.send("check configured tools\r")
            tty.wait("MCP disconnected")
            tty.wait("Done ✓")
            self.assertNotIn(b"failed to bind", tty.log)
            tty.send(PREVIOUS + "d")
            tty.wait("failed to bind")
            tty.send("h\r")
            tty.wait("Dismissed")
            tty.send("draft")
            tty.wait("draft")
            tty.send("\x15")
        self.assertEqual(len(self.requests), 1)

    def test_mcp_interrupted_call_only_reconnects(self):
        log = self.dir / "peer.log"
        server = {"command": sys.executable, "args": [str(mcp.FIXTURE.resolve()), str(log)], "exposure": "direct"}
        (self.agent / "mcp.json").write_text(json.dumps({"mcpServers": {mcp.SERVER: server}}))
        self.tool = (mcp.TOOL, {"key": "drop"})
        with self.terminal("--approve", "--no-session", rows=40) as tty:
            tty.send("fetch\r")
            tty.wait("outcome is unknown")
            tty.wait("Done ✓")
            tty.send(PREVIOUS + "\r")
            tty.wait("Reconnected to MCP server")
            tty.wait("Connected to demo-server")
        calls = [json.loads(line).get("method") for line in log.read_text().splitlines()]
        self.assertEqual(calls.count("tools/call"), 1)
        self.assertEqual(calls.count("initialize"), 2)
        self.assertEqual(len(self.requests), 2)


class AgentRecovery(subagents.Tree):
    terminal = terminal.TerminalTests.terminal

    def serve_model(self, peer, request):
        if "agent_contact_parent" in subagents.tools(request) and not self.children:
            self.children.append(request)
            peer.send_response(400)
            peer.end_headers()
            peer.wfile.write(b'{"error":{"message":"fixture failed"}}')
            return
        super().serve_model(peer, request)

    def test_failed_child_opens_then_resumes_the_same_assignment(self):
        self.scripts = [subagents.start(subagents.launch(name="Scout"))]
        with self.terminal("--no-session", "--approve", rows=52) as tty:
            tty.send("launch\r")
            tty.wait("Subagent failed")
            tty.wait("Resume ")
            tty.send("main draft!\x1b[D" + PREVIOUS + "l\r")
            tty.wait("Scout › ")
            tty.wait("Esc Normal")
            tty.send("\x1b")
            tty.wait("Esc chat")
            tty.send("\x1b")
            tty.wait("main draft!")
            tty.send(" kept")
            tty.wait("main draft kept!")
            self.assertEqual(len(self.children), 1)
            tty.send(PREVIOUS + "\r")
            tty.wait("Resume Scout")
            tty.send("continue this")
            tty.wait("continue this")
            tty.send("\x1b")
            tty.wait("main draft")
            self.assertEqual(len(self.children), 1)
            tty.send(PREVIOUS + "\r")
            tty.wait("Resume Scout")
            tty.wait("continue this")
            tty.send(" task\r")
            tty.until(lambda: len(self.children) >= 2, "second child request")
            tty.wait("main draft")
            self.assertIn("continue this task", subagents.content(self.children[1]))
            self.assertNotIn("main draft", subagents.content(self.children[1]))
            tty.send("\x15\x0b")  # Clear both sides of the saved caret before shutdown.
