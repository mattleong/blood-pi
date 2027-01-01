"""Main-directed updates in a disposable terminal, with the loopback model."""
import json
import re
import sys
import time
import unittest

import terminal
from interaction import click, hover, label_cell, row_of
from questionnaires import asynchronous, question, request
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
            tty.wait("Open chat")
            tty.wait("Report ready")
            self.assertEqual(row_of(tty, "Report ready"), row_of(tty, "Scout · Finding"))
            self.assertNotIn(b"1 to review", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            self.assertNotIn("Scout · Message", terminal.CONTROL.sub(b"", tty.log).decode(errors="replace"))
            tty.send("main draft")
            tty.wait("main draft")
            tty.send(click(40, row_of(tty, "Dismiss", history=True)))
            tty.wait("Scout · Message")
            tty.wait("A lock fixes this.")
            tty.send("\x1bo")
            tty.wait("Scout › ")
            tty.wait("Enter resume")
            tty.wait_frame("Esc Normal")
            tty.send(click(*label_cell(tty, "Esc Normal", history=True)))
            tty.wait_frame("Esc chat")
            tty.send(click(*label_cell(tty, "Esc chat", history=True)))
            tty.wait("main draft")
            tty.send("\x15")

    def start_agent(self, tty):
        self.scripts = [start(launch(name="Scout"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Parent, ready?"})]
        tty.send("inspect\r")
        tty.wait("Parent, ready?")
        tty.wait("Done ✓")
        self.assertNotIn("Ctrl+R → Answer".encode(), terminal.CONTROL.sub(b"", tty.log))
        self.assertNotIn(b"Reopen /ask-user", terminal.CONTROL.sub(b"", tty.log))

    def test_live_finding_keeps_a_single_count_and_its_sender_remains_accessible(self):
        def hold(_peer, _req):
            self.release.wait(8)

        self.scripts = [start(launch(name="Scout"))]
        self.child_steps = [
            ("agent_contact_parent", {"kind": "progress", "message": "Check both callers."}), hold,
        ]
        with self.terminal("--no-session", "--approve", columns=104, rows=28) as tty:
            tty.send("inspect\r")
            tty.until(lambda: len(self.children) == 2, "sender is still working")
            tty.wait("Done ✓")
            for width, height in [(38, 24), (104, 28)]:
                tty.resize(width, height)
                tty.wait_frame("▸ 1 agent running")
                screen = tty.painted_rows()
                self.assertEqual(screen.count("▸ 1 agent running"), 1)
                self.assertNotIn("Scout · Finding", screen)
                self.assertNotIn("Dismiss", screen)
                self.assertNotIn("+J switch", screen)
            tty.send(click(*label_cell(tty, "▸ 1 agent running", history=True)))
            tty.wait_frame("⡯⢽ Scout  Thinking")
            tty.send(click(*label_cell(tty, "▾ 1 agent running", history=True)))
            tty.wait_frame("▸ 1 agent running")
            tty.send("\x1bj")
            tty.wait("1 dashboard")
            tty.send("\x1b")
            tty.wait("▸ 1 agent running")
            self.release.set()
            tty.wait("Report ready")
            tty.send("\x1bx")
            tty.wait_editor()
            self.assertNotIn("to review", tty.painted_rows())

    def test_a_question_leaves_an_unrelated_task_and_its_output_visible(self):
        self.scripts = [
            ("background_task", {"action": "start", "name": "Retry tests",
                                 "command": "echo 'Running retry cases'; exec sleep 20"}),
            start(launch(name="Scout")),
            ("ask_user", request(askedBy="Scout")),
        ]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("inspect\r")
            tty.wait("task start Retry tests")
            tty.wait("Scout asks")
            tty.wait("Retry tests  Running retry cases")
            tty.send("\x1bx")
            tty.wait("+O Resume")
            tty.resize(39, 24)
            tty.wait("Retry tests  Running retry cases")
            tty.wait_frame("+O Resume")
            tty.wait("Esc interrupt")
            self.assertNotIn(b"Waiting for input", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\x1bo")
            tty.wait("Preview")
            tty.wait("Retry tests  Running retry cases")
            tty.send("2\r")
            tty.until(lambda: "dev (Dev)" in content(self.roots[-1]), "blocking answer delivered")
            tty.wait("Done ✓")

    def test_open_blocking_user_question_by_click_on_narrow_screen(self):
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            self.start_agent(tty)
            self.scripts = [("ask_user", request(askedBy="Scout"))]
            tty.send("ask me\r")
            tty.wait("Scout asks")
            tty.wait("Which branch?")
            tty.wait("Later")
            self.assertEqual(row_of(tty, "Scout asks"), row_of(tty, "Which branch?"))
            self.assertEqual(row_of(tty, "Later"), row_of(tty, "Which branch?") + 1)
            screen = terminal.CONTROL.sub(b"", tty.log[tty.start:])
            self.assertNotIn(b"Preview", screen)
            self.assertNotIn(b"/ask-user", screen)
            tty.send("still writing")
            tty.wait("still writing")
            tty.send(click(7, row_of(tty, "Answer", history=True)))
            tty.wait("Preview")
            tty.send("2\r")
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
            tty.until(lambda: len(self.roots) >= 3, "parent received the report")
            prompt = "Which branch should we refresh?"
            self.scripts = [("ask_user", request(question(title="Refresh", prompt=prompt), askedBy="Scout"))]
            tty.send("ask me\r")
            tty.wait_frame("Later")
            actions = row_of(tty, "Later")
            self.assertEqual(actions, row_of(tty, "Answer"))
            self.assertEqual(actions, row_of(tty, "Scout"))
            self.assertEqual(actions + 1, row_of(tty, prompt))
            if sys.platform == "darwin":
                self.assertEqual(actions, row_of(tty, "Opt+O Answer"))
                self.assertEqual(actions, row_of(tty, "Opt+X Later"))
            else:
                self.assertEqual(actions, row_of(tty, "Alt+O Answer"))
                self.assertEqual(actions, row_of(tty, "Alt+X Later"))
            tty.send("\x1b[200~First line\nSecond line\nKeep this!\x1b[201~\x1b[D")
            tty.wait("Keep this!")
            tty.send(click(34, row_of(tty, "Later", history=True)))
            tty.wait_frame("+O Resume")
            resume = row_of(tty, "+O Resume")
            self.assertEqual(resume, row_of(tty, "Scout asks"))
            self.assertEqual(resume + 1, row_of(tty, prompt, history=True))
            shortcut = "Option+O Resume" if sys.platform == "darwin" else "Alt+O Resume"
            self.assertEqual(resume, row_of(tty, shortcut))
            # Hovering the action or tapping its trailing space cannot
            # reopen the form. Tapping the question always does.
            tty.send(hover(22, resume) + click(37, resume) + click(15, resume + 1))
            tty.wait("? Refresh · Scout asks")
            tty.wait("Preview only  Main branch")
            tty.wait("Draft held")
            tty.send("b")
            tty.wait("+O Resume")
            tty.resize(39, 24)
            # The last bytes of the old 38-column frame can still contain
            # the whole draft. Wait for its newly sized row instead.
            tty.wait("│    Keep this!".ljust(38) + "│")
            screen = terminal.CONTROL.sub(b"", tty.log[tty.start:]).decode(errors="replace")
            for label in ("Scout asks", prompt, "+O Resume", "First line", "Second line"):
                self.assertIn(label, screen)
            for label in ("ask user Refresh", "Waiting", "? 1 ·", "1 question ·", "? Refresh",
                          "Report ready", "Report ›", "Esc interrupt",
                          "/ask-user", "✓ Scout", "1 to review", "+O Resume question"):
                self.assertNotIn(label, screen)
            tty.send("\x1bn")
            tty.wait("ask user Refresh")
            tty.wait("deferred")
            tty.send("i")
            tty.wait("Keep this!")
            tty.send("\x1bo")
            tty.wait("Preview")
            tty.wait("Draft held")
            screen = terminal.CONTROL.sub(b"", tty.log[tty.start:])
            self.assertNotIn(b"to resume", screen)
            self.assertNotIn(b"+O Resume", screen)
            tty.send("b")
            tty.wait("+O Resume")
            tty.resize(104, 28)
            tty.wait("+O Resume")
            tty.wait("Keep this!")
            screen = terminal.CONTROL.sub(b"", tty.log[tty.start:])
            self.assertIn("Report ›".encode(), screen)
            self.assertIn(b"+O Resume", screen)
            self.assertNotIn(b"+O Resume question", screen)
            self.assertIn(f"Scout asks  {prompt}".encode(), screen)
            self.assertIn(shortcut.encode(), screen)
            self.assertNotIn(b"Waiting", screen)
            self.assertNotIn(b"Esc interrupt", screen)
            self.assertEqual(row_of(tty, "Report ›"), row_of(tty, "+O Resume"))
            self.assertEqual(row_of(tty, prompt) + 1, row_of(tty, "+O Resume"))
            self.assertNotIn(b"1 new report", screen)
            self.assertNotIn(b"1 to review", screen)
            self.assertNotIn(b"/ask-user", screen)
            self.assertNotIn(b"Waiting for input", screen)
            tty.send(click(7, row_of(tty, "+O Resume")))
            tty.wait("? Refresh · Scout asks")
            tty.wait("#1 Preview only  Main branch")
            tty.wait("Draft held")
            screen = terminal.CONTROL.sub(b"", tty.log[tty.start:])
            self.assertNotIn(b"to resume", screen)
            self.assertNotIn(b"+O Resume", screen)
            tty.send("2\r")
            tty.until(lambda: "dev (Dev)" in content(self.roots[-1]), "resumed answer delivered")
            self.assertNotIn("Keep this!", content(self.roots[-1]))
            tty.wait("Keep this!")
            tty.send(" draft\r")
            tty.until(lambda: "Keep this draft!" in content(self.roots[-1]), "restored draft submitted")
            tty.wait("Done ✓")
        self.assertEqual(self.roots[-1]["messages"][-1]["content"][0]["text"],
                         "First line\nSecond line\nKeep this draft!")

    def test_parked_report_opens_the_sender_without_answering_or_losing_the_draft(self):
        self.scripts = [start(launch(name="Scout"))]
        with self.terminal("--no-session", "--approve", columns=104, rows=28) as tty:
            tty.send("review\r")
            tty.until(lambda: len(self.roots) >= 3, "parent received the report")
            self.scripts = [("ask_user", request(askedBy="Scout"))]
            tty.send("ask me\r")
            tty.wait_frame("Later")
            tty.send("\x1bx")
            tty.wait_frame("Report ›")
            x, y = label_cell(tty, "Report ›")
            self.assertEqual(y, row_of(tty, "+O Resume"))
            # The gap and an ordinary hover leave keyboard focus on main.
            tty.send(hover(x, y) + click(x - 1, y) + "main draft")
            tty.wait_frame("main draft")
            self.assertNotIn(b"Preview", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send(click(x, y))
            tty.wait("Scout › ")
            tty.wait_frame("Esc Normal")
            tty.send(click(*label_cell(tty, "Esc Normal", history=True)))
            tty.wait_frame("Esc chat")
            tty.send(click(*label_cell(tty, "Esc chat", history=True)))
            tty.wait_frame("+O Resume")
            tty.wait("main draft")
            # Returning from the conversation restores the cached editor
            # before the next activity refresh publishes the read receipt.
            tty.until(lambda: "Report ›" not in tty.painted_rows(), "read report cleared")
            self.assertIn("+O Resume", tty.painted_rows())
            self.assertIn("main draft", tty.painted_rows())
            tty.send("\x1bo")
            tty.wait("Preview")
            tty.send("2\r")
            tty.until(lambda: "dev (Dev)" in content(self.roots[-1]), "answer delivered after reading report")
            self.assertNotIn("main draft", content(self.roots[-1]))
            tty.wait("main draft")
            tty.send("\x15")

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
            tty.wait("? Ctrl+Q Answer")
            tty.wait("Ctrl+Z Later")
            tty.resize(92, 26)
            tty.wait("Ctrl+Z Later")
            screen = terminal.CONTROL.sub(b"", tty.log[tty.start:])
            self.assertNotIn(b"ask user Branch", screen)
            self.assertNotIn(b"Needs your input", screen)
            tty.send("\x1a")
            tty.wait("Ctrl+Q Resume")
            self.assertEqual(row_of(tty, "Ctrl+Q Resume"), row_of(tty, "? Branch · Scout"))
            tty.send("\x11")
            # A final status repaint can be queued before the open key is read.
            # Check the completed question frame, including any retained rows.
            tty.wait_frame("Preview")
            tty.wait_frame("waiting for reply")
            screen = tty.painted_rows()
            self.assertIn("Preview", screen)
            self.assertIn("waiting for reply", screen)
            self.assertNotIn("Ctrl+Q Resume", screen)
            tty.send("b")
            tty.wait("Ctrl+Q Resume")
            tty.send("/activity\r")
            tty.wait("Activity")
            tty.wait("Branch")
            tty.send("u")
            tty.wait("Scout asks")
            tty.send("1\r")
            tty.until(lambda: "main (Main)" in content(self.roots[-1]), "async answer delivered")
            tty.wait("Done ✓")

    def test_unbound_resume_uses_the_palette_without_consuming_a_draft(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"app.agent.openUpdate": []}))
        self.scripts = [start(launch(name="Scout")), ("ask_user", request(askedBy="Scout"))]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("inspect\r")
            tty.wait("Scout asks")
            tty.wait("Ctrl+R → Answer")
            tty.send("main draft")
            tty.wait("main draft")
            tty.send("\x12")
            tty.wait_frame("Answer question")
            tty.wait("From Scout")
            self.assertNotIn(b"ask user Branch", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("answer question\r")
            tty.wait("Preview")
            tty.wait("Draft held")
            tty.send("b")
            tty.wait("Ctrl+R → Resume")
            tty.resize(39, 24)
            tty.wait("Ctrl+R → Resume")
            screen = terminal.CONTROL.sub(b"", tty.log[tty.start:])
            self.assertEqual(screen.count("Ctrl+R → Resume".encode()), 1)
            self.assertEqual(row_of(tty, "Ctrl+R → Resume"), row_of(tty, "Scout asks"))
            self.assertEqual(row_of(tty, "Ctrl+R → Resume") + 1, row_of(tty, "Which branch?"))
            self.assertNotIn(b"/ask-user", screen)
            self.assertNotIn(b"+O Resume", screen)
            tty.send("\x12")
            tty.wait_frame("Resume question")
            tty.wait("Branch · Scout")
            self.assertNotIn(b"Hidden", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("resume question")
            tty.wait_frame("resume question")
            tty.resize(104, 28)
            tty.wait_frame("Resume question")
            tty.wait("Branch · Scout")
            screen = terminal.CONTROL.sub(b"", tty.log[tty.start:])
            for label in (b"ask user Branch", b"Hidden", b"/ask-user to resume", b"Open the pending question"):
                self.assertNotIn(label, screen)
            tty.send("\r")
            tty.wait("Preview")
            tty.wait("Draft held")
            tty.send("b")
            tty.wait("Ctrl+R → Resume")
            tty.resize(39, 24)
            tty.wait_frame("Ctrl+R → Resume")
            tty.send("\x12")
            tty.wait("Command palette")
            tty.send("/ask-user")
            tty.wait_frame(" /ask-user▏")
            tty.wait("› /ask-user")
            tty.send("\r")
            tty.wait("Preview")
            tty.wait("Draft held")
            self.assertNotIn(b"to resume", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("1\r")
            tty.until(lambda: "main (Main)" in content(self.roots[-1]), "answer delivered")
            tty.wait("main draft")
            tty.send("\x15")

    def test_later_keeps_its_shortcut_and_click_target_ahead_of_a_new_finding(self):
        def update(_peer, req):
            if "release review" in content(req):
                self.release.wait(5)
                return "agent_contact_parent", {"kind": "progress", "message": "Release is ready."}

        self.scripts = [start(launch(name="Scout", task="branch review"),
                              launch(name="Pilot", task="release review")),
                        ("ask_user", request(askedBy="Scout"))]
        self.child_steps = [update, update]
        with self.terminal("--no-session", "--approve", columns=104) as tty:
            tty.send("inspect\r")
            tty.wait("Scout asks")
            tty.send("main draft")
            tty.wait("main draft")
            tty.send("\x1bx")
            tty.wait("+O Resume")
            self.release.set()
            tty.until(lambda: len(self.children) >= 3, "Pilot delivered its update")
            tty.until(lambda: "agent running" not in tty.painted_rows() and "agents running" not in tty.painted_rows(),
                      "Pilot and Scout finished")
            self.assertNotIn("to review", tty.painted_rows())
            tty.resize(38, 24)
            tty.wait("+O Resume")
            self.assertEqual(row_of(tty, "+O Resume"), row_of(tty, "Scout asks"))
            self.assertNotIn(b"2 to review", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            self.assertNotIn("Pilot · Finding".encode(), terminal.CONTROL.sub(b"", tty.log))
            self.assertNotIn("Ctrl+R → Resume".encode(), terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            self.assertNotIn("Ctrl+R → /ask-user".encode(), terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\x1bo")
            tty.wait("Scout asks")
            tty.wait("Preview")
            tty.wait("Draft held")
            tty.send("b")
            tty.wait("+O Resume")
            tty.resize(104, 28)
            tty.send(click(9, row_of(tty, "+O Resume")))
            tty.wait("Scout asks")
            tty.wait("Preview")
            self.assertNotIn("Pilot · Finding".encode(), terminal.CONTROL.sub(b"", tty.log))
            tty.send("2\r")
            tty.until(lambda: "dev (Dev)" in content(self.roots[-1]), "correct question answered")
            tty.wait("Pilot · Finding")
            tty.wait("Release is ready.")
            tty.send("\x1bo")
            tty.wait("Pilot › ")
            tty.wait_frame("Esc Normal")
            tty.send(click(*label_cell(tty, "Esc Normal", history=True)))
            tty.wait_frame("Esc chat")
            tty.send(click(*label_cell(tty, "Esc chat", history=True)))
            tty.wait("main draft")
            tty.send("\x15")

    def test_phone_question_retains_the_receipt_in_history_without_review_counts(self):
        self.scripts = [start(launch(name="Token audit", task="Review the token cache."),
                              launch(name="Race review", task="Check for races."))]
        with self.terminal("--no-session", "--approve", columns=105) as tty:
            tty.send("inspect\r")
            # Both completions can arrive in a single turn or independently.
            tty.wait_frame("Done ✓")
            tty.until(lambda: len(self.children) == 2 and len(self.roots) >= 3 and
                      "agent running" not in tty.painted_rows() and "agents running" not in tty.painted_rows()
                      and "Esc interrupt" not in tty.painted_rows(), "parent settled after both reports")
            self.assertNotIn("to review", tty.painted_rows())
            self.scripts = [("ask_user", request(askedBy="Token audit"))]
            tty.send("confirm\r")
            tty.wait("Token audit asks")
            self.assertNotIn("to review", tty.painted_rows())
            tty.resize(38, 34)
            tty.wait("▸ start 2 subagents")
            tty.wait("Token audit asks")
            tty.wait("Later")
            screen = terminal.CONTROL.sub(b"", tty.log[tty.start:]).decode(errors="replace")
            self.assertNotIn("1 to review", screen)
            self.assertIn("▸ start 2 subagents", screen)
            self.assertNotIn("Review the token cache.", screen)
            self.assertNotIn("Check for races.", screen)
            self.assertNotIn("▸ ↳ start 2 subagents", screen)
            self.assertNotIn("/ask-user", screen)
            for label in ("ask user Branch", "Waiting for input", "Needs your input", "Esc interrupt", "cach…"):
                self.assertNotIn(label, screen)
            tty.send("\x1bx")
            tty.wait("+O Resume")
            tty.wait("Which branch?")
            self.assertNotIn(b"2 to review", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            self.assertNotIn(b"Report ready", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\x1bn")
            tty.wait("ask user Branch")
            tty.send("i/ask-user\r")
            tty.wait("Preview")
            tty.send("1\r")
            tty.until(lambda: "main (Main)" in content(self.roots[-1]), "answer delivered after deferral")
            tty.wait("Done ✓")
            self.assertNotIn("to review", tty.painted_rows())

    def test_async_wait_is_represented_by_its_question_until_answered(self):
        def wait_for_request(_peer, req):
            rid = re.search(r"Request (\S+) ·", content(req))[1]
            return "ask_user_async_control", {"action": "await", "requestId": rid}

        with self.terminal("--no-session", "--approve", columns=106) as tty:
            self.start_agent(tty)
            self.scripts = [("ask_user_async", asynchronous(askedBy="Scout")), wait_for_request]
            tty.send("ask me\r")
            tty.wait("Scout asks")
            tty.until(lambda: "Request " in content(self.roots[-1]), "await tool requested")
            settled = time.monotonic() + .25
            tty.until(lambda: time.monotonic() >= settled, "drain the tool's streaming preview")
            tty.resize(78, 30)
            tty.wait("Later")
            screen = terminal.CONTROL.sub(b"", tty.log[tty.start:]).decode(errors="replace")
            for label in ("ask user Branch", "questionnaire await", "Running ask_user_async_control", "Esc interrupt"):
                self.assertNotIn(label, screen)
            tty.send("\x1bx")
            tty.wait("+O Resume")
            tty.send("\x1bo")
            tty.wait("Preview")
            tty.resize(104, 28)
            tty.wait("Preview")
            tty.wait("waiting for reply")
            screen = terminal.CONTROL.sub(b"", tty.log[tty.start:]).decode(errors="replace")
            for label in ("ask user Branch", "questionnaire await", "+O Resume", "/ask-user"):
                self.assertNotIn(label, screen)
            tty.send("2\r")
            tty.until(lambda: "delivery status waiter" in content(self.roots[-1]), "async tool resumed")
            tty.wait("Done ✓")

    def test_only_native_cosmic_displays_updates(self):
        self.scripts = [start(launch(name="Scout")), ("ask_user", request(askedBy="Scout"))]
        self.child_steps = [("agent_contact_parent", {"kind": "progress", "message": "Ready to deploy."})]
        with self.terminal("--no-session", "--approve", "--plugins", "ask-user,subagents") as tty:
            tty.send("inspect\r")
            tty.wait("Preview")
            tty.wait("Which branch?")
            tty.send("2\r")
            tty.wait("Done ✓")
            screen = terminal.CONTROL.sub(b"", tty.log).decode(errors="replace")
            self.assertNotIn("Scout · Finding", screen)
            self.assertNotIn("Reopen /ask-user", screen)
            self.assertNotIn("Ctrl+R → Answer", screen)


if __name__ == "__main__":
    unittest.main()
