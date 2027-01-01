"""Exercise the native UI in a real PTY with an isolated agent home."""
import json
import unittest

from cli import Harness
import terminal
import previews
from preview_cosmic_reference import background_calls, fixture, nested_calls, remote_calls, sample_calls


class Interface(Harness):
    terminal = terminal.TerminalTests.terminal

    def test_phone_palette_groups_are_navigation_not_search_filters(self):
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("kept draft\x12")
            tty.wait("Type to search actions")
            tty.wait("↑↓ move")
            tty.wait("Quick access")
            tty.wait("Tab section")
            tty.send("\t")
            tty.wait("Sessions")
            tty.send("?")
            tty.wait("Esc back")
            tty.send("?group tool")
            tty.wait("Group tool calls")
            tty.wait("? more")
            tty.send("?")
            tty.wait("Esc back")
            tty.send("\x1b[27u")
            tty.wait("? more")
            tty.send("\r")
            tty.wait("› Group tool calls")
            tty.send("\x1b")
            tty.wait("kept draft")
            tty.send("\x03")
            tty.wait_editor(24)
            self.assertFalse(self.requests)

    def serve_model(self, peer, request):
        peer.send_response(200)
        peer.send_header("Content-Type", "text/event-stream")
        peer.end_headers()
        peer.chunk({"role": "assistant", "content": ""})
        if len(self.requests) == 1:
            for i in range(4):
                peer.chunk({"tool_calls": [{"index": i, "id": f"read_{i}", "type": "function",
                            "function": {"name": "read", "arguments": json.dumps({"path": "note.txt"})}}]})
            peer.chunk({}, "tool_calls")
        else:
            if self.pause:
                peer.chunk({"reasoning_content": "Checking findings"})
                self.release.wait(10)
            peer.chunk({"content": "Research complete."})
            peer.chunk({}, "stop")

    def test_palette_shortcut_keeps_draft_and_settings_requires_confirmation(self):
        self.settings({"theme": "blood", "groupToolCalls": True})
        with self.terminal("--no-session") as tty:
            tty.send("draft text\x12")
            tty.wait("Command palette")
            tty.send("group tool")
            tty.wait("Group tool calls")
            tty.send("\r")
            tty.wait("› Group tool calls")
            tty.send("\x1b")
            tty.wait("› draft text")
            self.assertTrue(json.loads((self.agent / "settings.json").read_text())["groupToolCalls"])
            tty.send("\x12")
            tty.wait("Recent")
            tty.send("\x1b")
            tty.wait("› draft text")
            tty.send("\x03")
            tty.wait_editor()
        self.assertFalse(self.requests)

    def test_palette_selects_exact_model_and_respects_remap(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"app.palette": "alt+k"}))
        with self.terminal("--no-session", mode="regular") as tty:
            tty.send("\x1bk")
            tty.wait("Command palette")
            tty.send("demo-alpha\r")
            tty.wait("Model: demo-alpha")
            tty.send("/palette context\r")
            tty.wait("› /context")
            tty.send("\r")
            tty.wait("Context inspector")
            tty.wait("lab/demo-alpha")
            tty.send("qrestored draft")
            tty.wait("restored draft")
            tty.send("\x03")
            tty.send("/quit\r")
            tty.shutdown()
        self.assertFalse(self.requests)

    def test_narrow_session_keeps_layout_and_never_submits_template(self):
        path = self.agent / "prompts" / "recheck.md"
        path.parent.mkdir()
        path.write_text("Review $1")
        with self.terminal("--no-session", "--minimal", columns=46, rows=14, ready="demo") as tty:
            tty.wait("▤")
            tty.send("/palette recheck\r")
            tty.wait("Insert into editor")
            tty.send("\r")
            tty.wait("/recheck")
            tty.send("\x03/context\r")
            tty.wait("Context inspector")
            tty.wait("Esc close")
            tty.resize(46, 10)
            tty.wait("j/k scroll")
            tty.resize(46, 14)
            tty.wait("Auto-compact")
            tty.send("q")
            tty.wait_editor(14)
        self.assertFalse(self.requests)

    def test_palette_opens_activity_mid_turn_and_returns_to_the_same_draft(self):
        self.pause = True
        self.settings({"reducedMotion": True})
        with self.terminal("--no-session", "--approve", columns=64) as tty:
            tty.send("inspect\r")
            tty.wait("4 reads")
            tty.wait("Thinking")
            tty.send("draft\x12")
            tty.wait("Command palette")
            tty.send("/activity\r")
            tty.wait("Activity")
            self.assertFalse(self.release.is_set())
            self.assertNotIn(b"Queued activity", tty.log)
            tty.send("\x1b")
            tty.wait("draft")
            self.release.set()
            tty.wait("Research complete.")
            tty.send(" intact")
            tty.wait("draft intact")
            tty.send("\x03")
        self.assertEqual(len(self.requests), 2)

    def test_live_stream_context_and_grouping(self):
        self.pause = True
        self.settings({"theme": "cosmic", "reducedMotion": True, "terminal": {"trueColor": True},
                       "compaction": {"reserveTokens": 1234, "keepRecentTokens": 4321}})
        with self.terminal("--no-session", "--approve", columns=94) as tty:
            tty.send("inspect\r")
            tty.wait("4 reads")
            self.assertNotIn(b"Ctrl+O expand", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            self.assertIn(b"\x1b[38;2;184;219;255minspect", tty.log)
            self.assertIn(b"\x1b[38;2;170;183;207mExplored", tty.log)
            tty.wait("◆ Thinking")
            tty.send("\x12")
            tty.wait("Command palette")
            tty.send("context\r")
            tty.wait("Context inspector")
            tty.wait("Reserve 1,234")
            tty.wait("4,321 tokens")
            tty.resize(43, 12)
            tty.wait("Context inspector")
            tty.send("\x1b[B" * 12)
            tty.wait("Auto-compact")
            self.release.set()
            tty.resize(100, 36)
            tty.wait("Research complete.")
            tty.send("\x1b")
            tty.wait_editor(36)
            # A shorter transcript can stay above the inspector. Force a
            # full frame to check it independently of dirty-row updates.
            tty.resize(99, 36)
            tty.wait("4 reads")
            tty.send("\x0f")
            tty.wait("a note")
            self.assertIn("\x1b[38;2;188;163;255m≡ read".encode(), tty.log)
            self.assertIn(b"\x1b[38;2;133;198;255m note.txt", tty.log)
            tty.send("\x0f")
            tty.wait("4 reads")
        self.assertEqual(len(self.requests), 2)

    def test_replayed_completion_burst_keeps_all_results_and_warnings(self):
        runs = [dict(name=name, outcome="completed", text="No defects found.") for name in ("Orion", "Luna")]
        receipts = dict(version=1, kind="completed", total=2, failed=0, warnings=0, runs=runs)
        task = dict(id="job-1", name="Compile", command="build", cwd="/", state="exited",
                    exitCode=0, startedAt=100, endedAt=200, droppedLogBytes=0, logCursor=0)
        log = fixture(self, [
            ("@pi-subagents-completed", {}, "private instructions", receipts),
            ("@pi-background-task-finished", {}, "private instructions", {"task": task}),
            ("@pi-background-task-finished", {}, "private instructions",
             {"task": dict(task, id="job-2", name="Lint failure", exitCode=1)}),
        ])
        with self.terminal("--session", str(log), "--approve", ready="End of items") as tty:
            before = log.read_bytes()
            tty.wait("Completed · 2 agents and 1 task")
            tty.wait("Lint failure")
            self.assertNotIn(b"private instructions", tty.log)
            self.assertNotIn(b"No defects found.", tty.log)
            tty.send("\x0f")
            tty.wait("Orion")
            tty.wait("Compile")
            tty.wait("No defects found.")
        self.assertEqual(before, log.read_bytes())
        self.assertFalse(self.requests)

    def test_replay_respects_warning_boundaries_and_remote_provenance(self):
        base = list(sample_calls())
        change, truncated, failure = base[2], base[10], base[8]
        program = list(nested_calls())[1]
        remote = next(remote_calls())
        calls = base[3:6] + [change] * 3 + [truncated] + [program] * 3 + [remote] * 3 + [failure]
        h = previews.Previews()
        h.setUp()
        self.addCleanup(h.doCleanups)
        h.server("direct")
        log = fixture(h, calls)
        with h.terminal("--session", str(log), "--approve", rows=62, columns=108, ready="End of items") as tty:
            # Opening an older session can append a thinking-level record.
            original = log.read_bytes()
            first = previews.shown(tty)
            for text in ("Explored · 2 searches · 1 listing", "Edited 1 file · 3 operations · +3 −3",
                         "read log.txt", "3 CodeMode runs · 12 calls", "3 MCP results · demo-server/get-one",
                         "File not found"):
                self.assertIn(text, first)
            tty.send("\x0f")
            tty.wait("The content")
            tty.send("/context\r")
            tty.wait("Context inspector")
            tty.send("q")
            tty.wait("End of items")
        self.assertEqual(log.read_bytes(), original)
        self.assertFalse(h.requests)

    def test_command_trail_pairs_only_an_uninterrupted_matching_successful_task(self):
        self.settings({"codePreview": {"toolCallCollapsedStyle": "compact"}})
        calls = list(background_calls())
        start = calls[0]
        waits = [c for c in calls if c[1].get("action") == "wait"]
        success, failure = waits[:2]
        snapshot = start[3]["snapshot"]
        other = (*start[:3], dict(start[3], snapshot=dict(snapshot, id="different")))
        work = ("codemode", {"code": "update()"}, ["Script completed\nWall time 0.1 seconds\nOutput:\n"],
                {"calls": [dict(id="a", name="edit", args='{"path":"a.ts"}', status="ok")]})
        shell = ("bash", {"command": "echo visible"}, "visible")
        for sequence, folded in [([start, success], True), ([start, work, success], False),
                                 ([other, work, success], False), ([start, shell, success], False),
                                 ([start, work, failure], False)]:
            with self.subTest(sequence=sequence):
                log = fixture(self, sequence)
                with self.terminal("--session", log, "--approve", ready="End of items") as tty:
                    screen = previews.shown(tty)
                    if folded:
                        self.assertIn("▸ task Build", screen)
                        self.assertNotIn("task start", screen)
                        tty.send("\x0f")
                        tty.wait("task start")
                        tty.wait("task wait")
                    else:
                        self.assertIn("task start", screen)
                        if work in sequence:
                            self.assertIn("▸ CodeMode  1 call", screen)
                        self.assertIn("task wait", screen)
                        if shell in sequence:
                            self.assertIn("echo visible", screen)
                        if failure in sequence:
                            self.assertIn("Exit 7", screen)
        self.assertFalse(self.requests)

    def test_grouping_can_be_disabled_independently(self):
        self.settings({"theme": "minimal", "groupToolCalls": False})
        with self.terminal("--approve", "--no-session") as tty:
            tty.send("inspect\r")
            tty.wait("Research complete.")
            data = terminal.CONTROL.sub(b"", tty.log)
            self.assertIn(b"note.txt", data)
            self.assertNotIn(b"4 reads", data)


if __name__ == "__main__":
    unittest.main()
