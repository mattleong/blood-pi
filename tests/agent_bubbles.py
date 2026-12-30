"""Main-directed updates in a disposable terminal, with the loopback model."""
import json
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
            tty.wait("Main › Scout")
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
        self.assertNotIn(b"Needs input", terminal.CONTROL.sub(b"", tty.log))

    def test_open_blocking_user_question_by_click_on_narrow_screen(self):
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            self.start_agent(tty)
            self.scripts = [("ask_user", request(askedBy="Scout"))]
            tty.send("ask me\r")
            tty.wait("Scout · Needs input")
            tty.wait("Which branch?")
            tty.wait("Later")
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

    def test_later_keeps_async_question_in_activity_and_honors_remaps(self):
        (self.agent / "keybindings.json").write_text(json.dumps({
            "app.agent.openUpdate": "ctrl+q", "app.agent.dismissUpdate": "ctrl+z",
            "app.suspend": [],
        }))
        with self.terminal("--no-session", "--approve", columns=106) as tty:
            self.start_agent(tty)
            self.scripts = [("ask_user_async", asynchronous(askedBy="Scout"))]
            tty.send("ask me\r")
            tty.wait("Scout · Needs input")
            tty.wait("Ctrl+Q Answer")
            tty.wait("Ctrl+Z Later")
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
            self.assertNotIn("Scout · Needs input", screen)


if __name__ == "__main__":
    unittest.main()
