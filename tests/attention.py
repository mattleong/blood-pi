"""Prototype C attention routes, using disposable PTYs and a loopback model."""
import intercom
import provider_failures
import terminal
from agent_ui import leave_agent
from cli import Harness
from interaction import click, label_cell
from native import Native
from questionnaires import request
from subagents import Tree, content, launch, start


def from_palette(tty):
    tty.send("\x12")
    tty.wait("Command palette")
    tty.send("attention")
    tty.wait_frame("attention")
    tty.send("\r")
    tty.wait_frame("◆ Attention")


class Attention(Tree):
    terminal = terminal.TerminalTests.terminal

    def test_empty_list_returns_to_the_same_draft_and_caret(self):
        for width in (38, 104):
            with self.subTest(width=width), self.terminal("--no-session", columns=width, rows=24) as tty:
                tty.send("/attention\r")
                tty.wait_frame("Nothing needs attention")
                tty.send("\x1b")
                tty.wait_editor(rows=24)
                # Space is only a leader in Normal. Esc from this
                # snapshot must return to that same mode, so i edits.
                tty.send("\x1b[27u w")
                tty.wait_frame("Nothing needs attention")
                tty.send("\x1b[27ui")
                tty.wait_editor(rows=24)
                tty.send("still here!\x1b[D")
                tty.wait_frame("still here!")
                from_palette(tty)
                tty.wait("Nothing needs attention")
                tty.send("\x1b")
                tty.wait_frame("still here!")
                tty.send(" today")
                tty.wait("still here today!")
                tty.send("\x03")
                tty.wait_editor(rows=24)
        self.assertEqual(self.roots, [])

    def test_hidden_answer_returns_to_its_own_note_without_submitting_the_editor(self):
        self.scripts = [("ask_user", request())]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("choose\r")
            tty.wait("Which branch?")
            tty.send("nlocal note")
            tty.wait("local note")
            tty.send("\x1b")
            tty.wait("Resume note")
            tty.send("b")
            tty.wait("+O Resume")
            tty.send("unsent draft")
            tty.wait("unsent draft")
            from_palette(tty)
            tty.wait("Enter answer")
            screen = tty.painted_rows()
            self.assertIn("Questions", screen)
            self.assertIn("Branch", screen)
            self.assertNotIn("local note", screen)
            self.assertEqual(len(self.roots), 1)
            tty.send(click(*label_cell(tty, "Branch", history=True)) * 2)
            tty.wait_frame("Resume note")
            tty.send("n")
            tty.wait("local note")
            tty.send("\r")
            tty.wait("Edit note")
            tty.send("2\r")
            tty.until(lambda: "dev (Dev)" in content(self.roots[-1]), "answer delivered")
            tty.wait_frame("unsent draft")
            self.assertIn("local note", content(self.roots[-1]))
            self.assertFalse(any("unsent draft" in content(req) for req in self.roots))
            tty.send("\x15")

    def test_selecting_a_running_task_inspects_only_the_chosen_log(self):
        self.scripts = [
            ("background_task", {"action": "start", "name": title, "command": f"echo {line}; exec sleep 20"})
            for title, line in (("Build", "build-output"), ("Verify", "verified-output"))
        ]
        with self.terminal("--no-session", "--approve", columns=104) as tty:
            tty.send("inspect\r")
            tty.wait("Done ✓")
            tty.send("keep draft")
            tty.wait_frame("keep draft")
            from_palette(tty)
            tty.wait("Background tasks")
            tty.wait("Enter view log")
            tty.send("/Verify")
            tty.wait_frame("› Verify")
            tty.send("\r")
            tty.wait_frame("verified-output")
            screen = tty.painted_rows()
            self.assertIn("Output", screen)
            self.assertNotIn("Force stop", screen)
            self.assertNotIn("process group?", screen)
            tty.send("q")
            tty.wait_frame("keep draft")
            self.assertFalse(any("keep draft" in content(req) for req in self.roots))
            tty.send("\x15")

    def test_browsing_and_leaving_updates_does_not_acknowledge_the_report(self):
        self.scripts = [start(launch(name="Reviewer"))]
        with self.terminal("--no-session", "--approve", columns=104) as tty:
            tty.send("inspect\r")
            tty.wait_answers(2)
            self.assertNotIn("to review", tty.painted_rows())
            tty.send("/attention\r")
            tty.wait_frame("Enter open chat")
            self.assertIn("Updates", tty.painted_rows())
            self.assertIn("Reviewer", tty.painted_rows())
            tty.send("\x1b")
            tty.wait_frame("Quote reply")
            self.assertNotIn("to review", tty.painted_rows())
            from_palette(tty)
            tty.wait("Reviewer")
            tty.send("\r")
            tty.wait("Enter resume")
            leave_agent(tty, "chat")
            tty.wait_editor()


class AttentionFailure(Harness):
    terminal = terminal.TerminalTests.terminal
    serve_model = provider_failures.ProviderFailures.serve_model
    configure = provider_failures.ProviderFailures.configure

    def test_review_only_focuses_live_recovery_and_keeps_the_draft(self):
        self.responses = [(429, "rate limit")]
        self.configure()
        with self.terminal("--no-session", columns=38, rows=24) as tty:
            tty.send("do work\r")
            tty.wait("Retry now")
            tty.send("parked")
            tty.wait("parked")
            from_palette(tty)
            tty.wait("Enter review")
            self.assertIn("Failures", tty.painted_rows())
            self.assertIn("Rate limit", tty.painted_rows())
            tty.send("\r")
            tty.wait("Enter retry now")
            tty.send("i safely")
            tty.wait("parked safely")
            tty.send("\x15")
        self.assertEqual(len(self.requests), 1)


class AttentionSessions(Native):
    terminal = terminal.TerminalTests.terminal
    serve_model = intercom.Intercom.serve_model
    registered = intercom.Intercom.registered
    records = intercom.Intercom.records
    run_tool = intercom.Intercom.run_tool

    def test_session_item_opens_the_heading_without_reading_any_peer(self):
        self.sessions = self.agent / "intercom" / "sessions"
        with self.rpc("--name", "Release") as peer, self.terminal("--no-session", "--approve", columns=104) as tty:
            peer_id = self.registered(peer)["sessionId"]
            sid = intercom.eventually(lambda: next((key for key in self.records() if key != peer_id), None))
            self.run_tool(peer, "session_send", {"to": sid, "message": "review this later"})
            tty.wait("1 unread")
            tty.send("/attention\r")
            tty.wait_frame("Session messages")
            tty.wait("Enter view list")
            tty.send("\r")
            tty.wait_frame("› Sessions")
            tty.wait_frame("Release 1")
            tty.send("q")
            tty.wait_frame("1 unread")
            tty.wait_editor()
