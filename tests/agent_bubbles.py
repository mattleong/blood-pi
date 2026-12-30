"""Main-directed updates in a disposable terminal, with the loopback model."""
import json
import re
import time
import unittest

import terminal
from interaction import click, row_of
from questionnaires import asynchronous, request
from subagents import Tree, content, launch, start


class AgentBubbles(Tree):
    terminal = terminal.TerminalTests.terminal

    def test_findings_and_messages_queue_and_open_the_sender_with_draft_intact(self):
        self.scripts = [start(launch(name="Scout"))]
        self.child_steps = [
            ("agent_contact_parent", {"kind": "progress", "message": "Two writes race."}),
            ("agent_send", {"to": "main", "message": "A lock fixes this."}),
        ]
        with self.terminal("--no-session", "--approve", columns=106) as tty:
            tty.send("inspect\r")
            tty.wait("Scout · Finding")
            tty.wait("Two writes race.")
            tty.wait("Open Scout ›")
            tty.wait("1 to review")
            self.assertNotIn("Scout · Message", terminal.CONTROL.sub(b"", tty.log).decode(errors="replace"))
            tty.send("main draft")
            tty.wait("main draft")
            tty.send(click(40, row_of(tty, "Dismiss", history=True)))
            tty.wait("Scout · Message")
            tty.wait("A lock fixes this.")
            tty.send("\x1bo")
            tty.wait("Scout › ")
            tty.wait("Enter resume")
            tty.send(click(5, 2))
            tty.wait("main draft")
            tty.send("\x15")

    def start_agent(self, tty):
        self.scripts = [start(launch(name="Scout"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Parent, ready?"})]
        tty.send("inspect\r")
        tty.wait("Parent, ready?")
        tty.wait("Done ✓")
        self.assertNotIn(b"Reopen /ask-user", terminal.CONTROL.sub(b"", tty.log))

    def test_open_blocking_user_question_by_click_on_narrow_screen(self):
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            self.start_agent(tty)
            self.scripts = [("ask_user", request(askedBy="Scout"))]
            tty.send("ask me\r")
            tty.wait("Scout asks")
            tty.wait("Which branch?")
            tty.wait("Later")
            tty.wait("Reopen /ask-user")
            screen = terminal.CONTROL.sub(b"", tty.log[tty.start:])
            self.assertNotIn(b"Preview", screen)
            self.assertNotIn(b"Hidden; /ask-user", screen)
            tty.send("still writing")
            tty.wait("still writing")
            tty.send(click(7, row_of(tty, "Answer", history=True)))
            tty.wait("Preview")
            tty.send("2")
            # Closing the form also repaints prior "Done" messages. Wait
            # for the actual tool result before inspecting the next turn.
            tty.until(lambda: "dev (Dev)" in content(self.roots[-1]), "blocking answer delivered")
            tty.wait("Done ✓")
            tty.wait("still writing")
            tty.send("\x15")
            self.assertIn("dev (Dev)", content(self.roots[-1]))
            self.assertNotIn("still writing", content(self.roots[-1]))

    def test_narrow_later_keeps_one_reminder_and_resumes_without_consuming_a_multiline_draft(self):
        self.scripts = [start(launch(name="Scout"))]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("review\r")
            tty.wait("1 to review")
            tty.until(lambda: len(self.roots) >= 3, "parent received the report")
            self.scripts = [("ask_user", request(askedBy="Scout"))]
            tty.send("ask me\r")
            tty.wait("Scout asks")
            tty.wait("Later")
            tty.send("\x1b[200~First line\nSecond line\nKeep this!\x1b[201~\x1b[D")
            tty.wait("Keep this!")
            tty.send(click(34, row_of(tty, "Later", history=True)))
            tty.wait("Ctrl+R → /ask-user")
            tty.resize(39, 24)
            tty.wait("Keep this!")
            screen = terminal.CONTROL.sub(b"", tty.log[tty.start:]).decode(errors="replace")
            for label in ("ask user Branch", "Scout · Branch", "1 to review", "Ctrl+R → /ask-user",
                          "Esc interrupt", "First line", "Second line"):
                self.assertIn(label, screen)
            for label in ("Waiting for input", "? 1 ·", "Scout asks"):
                self.assertNotIn(label, screen)
            tty.send("\x12/ask-user\r")
            tty.wait("Preview")
            tty.send("2")
            tty.until(lambda: "dev (Dev)" in content(self.roots[-1]), "resumed answer delivered")
            self.assertNotIn("Keep this!", content(self.roots[-1]))
            tty.wait("Keep this!")
            tty.send(" draft\r")
            tty.until(lambda: "Keep this draft!" in content(self.roots[-1]), "restored draft submitted")
            tty.wait("Done ✓")
        self.assertEqual(self.roots[-1]["messages"][-1]["content"][0]["text"],
                         "First line\nSecond line\nKeep this draft!")

    def test_later_keeps_async_question_in_activity_and_honors_remaps(self):
        (self.agent / "keybindings.json").write_text(json.dumps({
            "app.agent.openUpdate": "ctrl+q", "app.agent.dismissUpdate": "ctrl+z",
            "app.suspend": [],
        }))
        with self.terminal("--no-session", "--approve", columns=106) as tty:
            self.start_agent(tty)
            self.scripts = [("ask_user_async", asynchronous(askedBy="Scout"))]
            tty.send("ask me\r")
            tty.wait("Scout asks")
            tty.wait("Ctrl+Q Answer")
            tty.wait("Ctrl+Z Later")
            tty.resize(92, 26)
            tty.wait("Ctrl+Z Later")
            screen = terminal.CONTROL.sub(b"", tty.log[tty.start:])
            self.assertNotIn(b"ask user Branch", screen)
            self.assertNotIn(b"Needs your input", screen)
            tty.send("\x1a")
            tty.wait("/ask-user to resume")
            tty.send("/activity\r")
            tty.wait("Activity")
            tty.wait("Branch")
            tty.send("u")
            tty.wait("Scout asks")
            tty.send("1")
            tty.until(lambda: "main (Main)" in content(self.roots[-1]), "async answer delivered")
            tty.wait("Done ✓")

    def test_question_quiets_only_its_sender_and_restores_the_receipt_after_later(self):
        self.scripts = [start(launch(name="Token audit", task="Review the token cache."),
                              launch(name="Race review", task="Check for races."))]
        with self.terminal("--no-session", "--approve", columns=105) as tty:
            tty.send("inspect\r")
            tty.wait("2 to review")
            tty.wait("Done ✓")
            self.scripts = [("ask_user", request(askedBy="Token audit"))]
            tty.send("confirm\r")
            tty.wait("Token audit asks")
            tty.wait("1 to review")
            tty.resize(38, 34)
            tty.wait("Review the token cache.")
            tty.wait("Token audit asks")
            tty.wait("Later")
            screen = terminal.CONTROL.sub(b"", tty.log[tty.start:]).decode(errors="replace")
            self.assertIn("1 to review", screen)
            self.assertIn("↳ start 2 subagents", screen)
            self.assertIn("/ask-user", screen)
            for label in ("ask user Branch", "Waiting for input", "Needs your input", "Esc interrupt", "cach…"):
                self.assertNotIn(label, screen)
            tty.send("\x1bx")
            tty.wait("/ask-user to resume")
            tty.wait("2 to review")
            tty.wait("ask user Branch")
            tty.send("/ask-user\r")
            tty.wait("Preview")
            tty.send("1")
            tty.until(lambda: "main (Main)" in content(self.roots[-1]), "answer delivered after deferral")
            tty.wait("Done ✓")

    def test_async_wait_is_represented_by_its_question_until_answered(self):
        def wait_for_request(_peer, req):
            rid = re.search(r"Request (\S+) ·", content(req))[1]
            return "ask_user_async_control", {"action": "await", "requestId": rid}

        with self.terminal("--no-session", "--approve", columns=106) as tty:
            self.start_agent(tty)
            self.scripts = [("ask_user_async", asynchronous(askedBy="Scout")), wait_for_request]
            tty.send("ask me\r")
            tty.wait("Reopen /ask-user")
            tty.until(lambda: "Request " in content(self.roots[-1]), "await tool requested")
            settled = time.monotonic() + .25
            tty.until(lambda: time.monotonic() >= settled, "drain the tool's streaming preview")
            tty.resize(78, 30)
            tty.wait("Later")
            screen = terminal.CONTROL.sub(b"", tty.log[tty.start:]).decode(errors="replace")
            for label in ("ask user Branch", "questionnaire await", "Running ask_user_async_control", "Esc interrupt"):
                self.assertNotIn(label, screen)
            tty.send("\x1bo")
            tty.wait("Preview")
            tty.send("2")
            tty.until(lambda: "delivery status waiter" in content(self.roots[-1]), "async tool resumed")
            tty.wait("Done ✓")

    def test_only_native_cosmic_displays_updates(self):
        self.scripts = [start(launch(name="Scout")), ("ask_user", request(askedBy="Scout"))]
        self.child_steps = [("agent_contact_parent", {"kind": "progress", "message": "Ready to deploy."})]
        with self.terminal("--no-session", "--approve", "--plugins", "ask-user,subagents") as tty:
            tty.send("inspect\r")
            tty.wait("Preview")
            tty.wait("Which branch?")
            tty.send("2")
            tty.wait("Done ✓")
            screen = terminal.CONTROL.sub(b"", tty.log).decode(errors="replace")
            self.assertNotIn("Scout · Finding", screen)
            self.assertNotIn("Reopen /ask-user", screen)


if __name__ == "__main__":
    unittest.main()
