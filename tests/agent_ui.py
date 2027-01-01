"""Live native Activity uses the same worker pool as RPC."""
import base64
import json
import re
import sys
import threading
import time
import unittest

import terminal
from interaction import click, label_cell, row_of
from subagents import Tree, content, launch, start, tools


SWITCH = "Option+J switch" if sys.platform == "darwin" else "Alt+J switch"


def leave_agent(tty, destination="Agents", *, tap=False):
    """From Insert, return to the indicated host through Normal."""
    tty.send(click(*label_cell(tty, "Esc Normal", history=True)) if tap else "\x1b[27u")
    label = f"Esc {destination}"
    tty.wait_frame(label)
    tty.send(click(*label_cell(tty, label, history=True)) if tap else "\x1b[27u")


class Activity(Tree):
    terminal = terminal.TerminalTests.terminal

    def test_launch_details_toggle_separately_from_the_live_count(self):
        self.wait_children = True
        self.scripts = [start(launch(name="Scout", task="Review tokens."),
                              launch(name="Pilot", task="Check retries."))]
        with self.terminal("--no-session", "--approve", columns=104, rows=28) as tty:
            tty.send("check both\r")
            tty.wait_draft("▸ 2 agents running")
            tty.send("held draft")
            tty.wait_frame("held draft")
            for columns, rows in [(104, 28), (38, 24)]:
                if columns == 38:
                    tty.resize(columns, rows)
                    tty.wait_frame("held draft")
                heading = "▸ start 2 subagents"
                screen = tty.painted_rows()
                self.assertIn(heading, screen)
                self.assertNotIn("Review tokens.", screen)
                self.assertNotIn("Check retries.", screen)
                tty.send(click(*label_cell(tty, heading, history=True)))
                tty.wait_frame("▾ start 2 subagents")
                screen = tty.painted_rows()
                self.assertIn("Scout", screen)
                self.assertIn("Pilot", screen)
                self.assertIn("Review tokens.", screen)
                self.assertIn("Check retries.", screen)
                self.assertIn("▸ 2 agents running", screen)
                tty.send(click(*label_cell(tty, "▾ start 2 subagents", history=True)))
                tty.wait_frame(heading)
                self.assertNotIn("Check retries.", tty.painted_rows())
                self.assertIn("held draft", tty.painted_rows())
            tty.send(" intact")
            tty.wait_frame("held draft intact")
            tty.send("\x15")
            self.release.set()

    def test_agent_rail_opens_the_right_recipient_above_a_draft_with_a_running_task(self):
        self.wait_children = True
        self.scripts = [
            ("background_task", {"action": "start", "name": "Retry tests",
                                 "command": "echo 'Running retry cases'; exec sleep 20"}),
            start(launch(name="Token audit"), launch(name="Race review")),
        ]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("review both\r")
            tty.wait_draft("▸ 2 agents running")
            tty.wait_frame("Retry tests  Running retry cases")
            self.assertNotIn(SWITCH, tty.painted_rows())
            self.assertNotIn("⡯⢽ Race review", tty.painted_rows())
            tty.send("\x1b[200~First line\nSecond line\x1b[201~")
            tty.wait_frame("Second line")
            tty.send(click(*label_cell(tty, "▸ 2 agents running", history=True)))
            tty.wait_frame("⡯⢽ Race review")
            row = row_of(tty, "▾ 2 agents running", history=True)
            self.assertEqual(row - 1, row_of(tty, "Retry tests  Running retry cases", history=True))
            self.assertEqual(row + 1, row_of(tty, "⡯⢽ Token audit", history=True))
            self.assertEqual(row + 2, row_of(tty, "⡯⢽ Race review", history=True))
            tty.send(" intact")
            tty.wait_frame("Second line intact")
            tty.send(click(*label_cell(tty, "⡯⢽ Race review", history=True)))
            tty.wait_frame("Esc Normal")
            self.assertIn("Race review", tty.painted_rows().splitlines()[0])
            self.assertIn("Tab list 2/2", tty.painted_rows())
            leave_agent(tty, "chat")
            tty.wait_frame("Second line intact")
            self.assertFalse(any("Second line" in content(req) for req in self.roots))
            tty.send("\x03")
            self.release.set()

    def test_agent_rail_toggles_from_normal_and_leader_without_taking_the_caret(self):
        self.wait_children = True
        self.scripts = [start(launch(name="Alpha"), launch(name="Beta"))]
        with self.terminal("--no-session", "--approve", columns=104, rows=28) as tty:
            tty.send("launch both\r")
            tty.wait_draft("▸ 2 agents running")
            tty.send("draft!\x1b[D\x1bnA")
            tty.wait_frame("▾ 2 agents running")
            screen = tty.painted_rows()
            self.assertRegex(screen, r"⡯⢽ Alpha +Thinking")
            self.assertRegex(screen, r"⡯⢽ Beta +Thinking")
            self.assertNotIn("1 dashboard", screen)
            tty.send(" al")
            tty.wait_frame("▸ 2 agents running")
            self.assertNotIn("⡯⢽ Alpha", tty.painted_rows())
            tty.send("i held")
            tty.wait_frame("draft held!")
            tty.send("\x03")
            self.release.set()

    def test_agent_rail_reflows_in_place_and_collapses_when_the_last_run_finishes(self):
        self.wait_children = True
        self.scripts = [start(launch(name="Alpha"), launch(name="Beta"))]
        with self.terminal("--no-session", "--approve", columns=104, rows=28) as tty:
            tty.send("launch both\r")
            tty.wait_draft("▸ 2 agents running")
            tty.send(click(*label_cell(tty, "▸ 2 agents running", history=True)))
            tty.wait_frame("▾ 2 agents running")
            tty.send("keep this")
            tty.wait_frame("keep this")
            for columns in (38, 50, 104):
                tty.resize(columns, 24)
                tty.wait_frame("▾ 2 agents running")
                screen = tty.painted_rows()
                self.assertIn("keep this", screen)
                self.assertIn("⡯⢽ Alpha", screen)
                self.assertIn("⡯⢽ Beta", screen)
            tty.send(click(*label_cell(tty, "▾ 2 agents running", history=True)))
            tty.wait_frame("▸ 2 agents running")
            self.assertNotIn("⡯⢽ Alpha", tty.painted_rows())
            self.release.set()
            tty.until(lambda: len(self.roots) >= 3 and "agents running" not in tty.painted_rows() and
                      "agent running" not in tty.painted_rows(), "last live assignment finished")
            self.assertNotIn("to review", tty.painted_rows())
            tty.send(" draft")
            tty.wait_frame("keep this draft")
            tty.send("\x15")

    def test_phone_more_tasks_opens_activity_without_sending_the_draft(self):
        names = ("Build", "Check", "Lint")
        self.scripts = [
            ("background_task", {"action": "start", "name": name, "command": "echo ready; exec sleep 20"})
            for name in names
        ]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("check project\r")
            tty.wait("Done ✓")
            tty.wait_frame("2 more tasks")
            tty.send("main draft")
            tty.wait_frame("main draft")
            row = row_of(tty, "2 more tasks", history=True)
            self.assertEqual(row, row_of(tty, "/activity", history=True))
            tty.send(click(32, row))
            for name in names:
                tty.wait(name)
            tty.wait("Esc chat")
            tty.send("q")
            tty.wait_frame("main draft")
            tty.wait("2 more tasks")
            self.assertFalse(any("main draft" in content(req) for req in self.roots))
            tty.send("\x15")

    def test_agent_lanes_keyboard_reflow_and_click_keep_the_main_draft(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"app.navigation": "ctrl+y"}))

        def ask(_peer, req):
            branch = "alpha" if "first task" in content(req) else "beta"
            return "agent_contact_parent", {"kind": "question", "message": f"Continue {branch}?"}

        self.scripts = [start(launch(name="Alpha", task="first task"), launch(name="Beta", task="second task"))]
        self.child_steps = [ask, ask]
        with self.terminal("--no-session", "--approve", columns=104) as tty:
            tty.send("launch both\r")
            tty.wait("Continue alpha?")
            tty.wait("Continue beta?")
            tty.wait("2 questions")
            tty.wait("▸ 2 agents waiting")
            tty.send("main draft\x19")
            tty.wait_frame(" Normal   Space actions")
            tty.send("?")
            tty.wait("a agents")
            tty.send("?")
            tty.wait_frame(" Normal   Space actions")
            tty.send("a")
            tty.wait("Agents  1/2")
            tty.wait_frame("Enter open chat")
            screen = tty.painted_rows()
            self.assertRegex(screen, r"Alpha +waiting for reply +Continue alpha\?")
            self.assertRegex(screen, r"Beta +waiting for reply +Continue beta\?")
            self.assertNotIn("Events/s", screen)
            tty.send("j")
            tty.wait_frame("Agents  2/2")
            tty.send("g?")
            tty.wait_frame("? less")
            self.assertIn("Agents  2/2", tty.painted_rows())
            tty.send("?")
            tty.wait_frame("? more")
            for key, position in (("gg", 1), ("G", 2), ("\x15", 1), ("\x04", 2)):
                tty.send(key)
                tty.wait_frame(f"Agents  {position}/2")
                self.assertIn("main draft", tty.painted_rows())
            tty.resize(38, 24)
            tty.wait("Agents  2/2")
            tty.wait("Esc Normal")
            tty.wait("› ⡯⢽ Beta")
            tty.wait("waiting for reply")
            tty.wait_frame("Esc Normal   ? more")
            tty.wait("Asks  Continue beta?")
            tty.wait("Enter chat")
            tty.wait("1 dashboard")
            self.assertEqual(row_of(tty, "1 dashboard"), row_of(tty, "Agents  2/2"))
            self.assertEqual(row_of(tty, "Enter chat"), row_of(tty, "Esc Normal"))
            self.assertNotIn("j/k", tty.painted_rows().rsplit("Agents  2/2", 1)[1])
            # The final desktop paint can straddle the resize event.
            narrow = terminal.CONTROL.sub(b"", tty.log[tty.start:]).rsplit(b"Agents  2/2", 1)[-1]
            self.assertNotIn("Events/s · 8s".encode(), narrow)
            tty.resize(104, 28)
            # Both widths say "Agents  2/2". A queued phone paint is not
            # the desktop baseline for checking a stationary action bar.
            tty.wait_frame("Enter open chat")
            desktop = tty.painted_rows()
            self.assertIn("Agents  2/2", desktop)
            self.assertNotIn("Events/s", desktop)
            footer = row_of(tty, "Esc Normal   ? more")
            self.assertEqual(row_of(tty, "1 dashboard"), footer)
            self.assertNotIn("t times", desktop)
            tty.send("t")
            tty.wait_frame("Events/s · 8s  Last event   Elapsed")
            self.assertEqual(footer, row_of(tty, "Esc Normal   ? more", history=True), (desktop, tty.painted_rows()))
            timing = label_cell(tty, "t summary")
            tty.send("?")
            tty.wait_frame("? less")
            self.assertEqual(footer, row_of(tty, "Esc back"))
            self.assertEqual(footer, row_of(tty, "j/k move"))
            self.assertIn("gg first   G last   i edit draft", tty.painted_rows())
            self.assertIn("t summary", tty.painted_rows())
            tty.send("\x1b")
            tty.wait_frame("Esc Normal   ? more")
            self.assertIn("Events/s · 8s  Last event   Elapsed", tty.painted_rows())
            self.assertEqual(timing, label_cell(tty, "t summary", history=True))
            self.assertIn("› ⡯⢽ Beta", tty.painted_rows())
            tty.send("\r")
            tty.wait("Beta › ")
            tty.wait("Enter reply")
            tty.wait_frame("Esc Normal")
            leave_agent(tty, "switcher", tap=True)
            tty.wait("main draft")
            tty.send("i")
            # A finishing parent turn can repaint the disclosure while
            # Normal mode still owns a row. Read the editor's redraw
            # before using the new disclosure's screen coordinates.
            tty.wait("main draft")
            tty.wait_frame("▸ 2 agents waiting")
            tty.send("\x1bj")
            header = row_of(tty, "Agents  1/2")
            tty.send(click(6, header + 1))
            tty.wait("Alpha › ")
            # The previous switcher also had an Esc Normal target at
            # a different column. Use the completed chat frame.
            tty.wait_frame("Esc Normal")
            leave_agent(tty, "switcher", tap=True)
            tty.wait("Agents  1/2")
            tty.wait("main draft")
            tty.send("\x1b")
            tty.wait("▸ 2 agents waiting")
            tty.send("\x15")
            self.assertFalse(any("Parent reply:" in content(child) for child in self.children))

    def test_switcher_returns_to_its_recipient_from_chat_and_both_filters(self):
        def ask(_peer, req):
            branch = "alpha" if "first task" in content(req) else "beta"
            return "agent_contact_parent", {"kind": "question", "message": f"Continue {branch}?"}

        self.scripts = [start(launch(name="Alpha", task="first task"), launch(name="Beta", task="second task"))]
        self.child_steps = [ask, ask]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("launch both\r")
            tty.wait("Continue alpha?")
            tty.wait("Continue beta?")
            tty.send("main 12\x1bj")
            tty.wait("Agents  1/2")
            tty.wait_frame("Esc draft   ? more")
            tty.wait("1 dashboard")
            self.assertNotIn("j/k", tty.painted_rows().rsplit("Agents  1/2", 1)[1])
            more = label_cell(tty, "? more")
            tty.send(click(*more))
            tty.wait_frame("? less")
            self.assertEqual(more, label_cell(tty, "? less"))
            self.assertEqual(more[1], row_of(tty, "j/k"))
            self.assertIn("t times", tty.painted_rows())
            tty.send(click(*label_cell(tty, "G last")))
            tty.wait_frame("Asks  Continue beta?")
            tty.send(click(*label_cell(tty, "gg first", history=True)))
            tty.wait_frame("Asks  Continue alpha?")
            ask = row_of(tty, "Asks  Continue alpha?", history=True)
            timing = label_cell(tty, "t times", history=True)
            tty.send(click(*timing))
            tty.wait_frame("t summary")
            self.assertEqual(timing, label_cell(tty, "t summary"))
            self.assertEqual(row_of(tty, "Asks  Continue alpha?", history=True), ask)
            tty.send("j")
            tty.wait_frame("Asks  Continue beta?")
            self.assertEqual(row_of(tty, "Asks  Continue beta?"), ask)
            tty.send(click(*timing))
            tty.wait_frame("t times")
            self.assertEqual(timing, label_cell(tty, "t times"))
            self.assertIn("› ⡯⢽ Beta", tty.painted_rows())
            tty.send(click(*more))
            tty.wait_frame("Esc draft   ? more")
            self.assertNotIn("t times", tty.painted_rows())
            self.assertIn("› ⡯⢽ Beta", tty.painted_rows())
            tty.send("\r")
            tty.wait("Beta")
            tty.wait("⡯⢽ › ")
            tty.wait("Esc Normal")
            tty.send("private 12")
            tty.wait("⡯⢽ › private 12")
            leave_agent(tty, "switcher")
            tty.wait("› ⡯⢽ Beta")
            tty.wait("main 12")
            tty.send("1")
            tty.wait("1 Agents")
            tty.wait("2 All work")
            tty.wait("Esc switcher")
            tty.wait("Continue beta?")
            # Changing the filter leaves the footer in place. Check the
            # retained destination in each completed frame.
            tty.send("2")
            tty.wait_frame("▾ Agents")
            self.assertIn("Esc switcher   ? more", tty.painted_rows().splitlines()[-1])
            tty.send("1")
            tty.wait_frame("Continue beta?")
            self.assertIn("Esc switcher   ? more", tty.painted_rows().splitlines()[-1])
            tty.send("\r")
            tty.wait("Beta")
            tty.wait("⡯⢽ › private 12")
            tty.wait("Esc Normal")
            leave_agent(tty)
            tty.wait("Esc switcher")
            tty.send("\x1b")
            header = row_of(tty, "1 dashboard")
            tty.send(click(32, header))
            tty.wait("2 All work")
            tty.wait("Esc switcher")
            tty.send("\x1b")
            tty.wait("› ⡯⢽ Beta")
            tty.send("\x1b")
            tty.wait("▸ 2 agents waiting")
            tty.send(" intact")
            tty.wait("main 12 intact")
            tty.send("\x15")
            self.assertEqual(len(self.children), 2)
            self.assertFalse(any("Parent reply:" in content(child) for child in self.children))

    def test_phone_position_opens_the_list_without_sending_or_losing_the_recipient(self):
        def ask(_peer, req):
            branch = "alpha" if "first task" in content(req) else "beta"
            return "agent_contact_parent", {"kind": "question", "message": f"Continue {branch}?"}

        self.scripts = [start(launch(name="Token audit", task="first task"),
                              launch(name="Race review", task="second task"))]
        self.child_steps = [ask, ask]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("launch both\r")
            tty.wait("Continue alpha?")
            tty.wait("Continue beta?")
            tty.send("main draft\x1bj")
            tty.wait("Agents  1/2")
            tty.send("j\r")
            tty.wait("Race review")
            tty.wait("Esc Normal")
            tty.wait("Tab list 2/2")
            tty.wait("edit/write off · Shell/MCP may write")
            tty.send("drft\x1b[D\x1b[D")
            tty.wait("drft")
            tty.send(click(35, row_of(tty, "Tab list 2/2", history=True)))
            tty.wait("Tab hide list")
            tty.wait_frame("Esc draft")
            self.assertIn("Enter open Race review", tty.painted_rows())
            self.assertIn("To Race review", tty.painted_rows())
            self.assertNotIn("Enter reply", tty.painted_rows())
            self.assertEqual(row_of(tty, "›✓⡯⢽ Race review", history=True), 3)
            self.assertNotIn("← Switch agents".encode(), terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\t")
            tty.wait_frame("Tab list 2/2")
            self.assertIn("Esc Normal", tty.painted_rows())
            tty.send("a")
            tty.wait("draft")
            leave_agent(tty, "switcher")
            tty.wait_frame("Agents  2/2")
            tty.send("\x1b")
            # The switcher also paints the parent's draft behind it.
            # Wait for the collapsed control before expecting editor input.
            tty.wait("▸ 2 agents waiting")
            tty.send(" intact")
            tty.wait("main draft intact")
            tty.send("\x15")
            self.assertEqual(len(self.children), 2)
            self.assertFalse(any("Parent reply:" in content(child) for child in self.children))

    def test_switcher_parked_draft_tap_restores_editing_at_the_original_caret(self):
        self.scripts = [start(launch(name="Scout"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which file?"})]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("start\r")
            tty.wait("Which file?")
            tty.wait("▸ 1 agent waiting")
            tty.send("\x1b[200~First line\nlast!\x1b[201~\x1b[D")
            tty.wait("last!")
            for columns, chord, back, insert in [(38, "\x1bj", "draft", "1"), (104, "\x1bna", "Normal", "2")]:
                if columns == 104:
                    tty.resize(columns, 28)
                    tty.wait_frame("last1!")
                tty.send(chord)
                tty.wait_frame("Esc " + back)
                row = row_of(tty, "Draft  First line…", history=True)
                tty.send(click(5, row) + insert)
                tty.wait_frame("last" + "12"[:int(insert)] + "!")
            self.assertEqual(len(self.children), 1)
            self.assertFalse(any("Parent reply:" in content(child) for child in self.children))
            tty.send("\x03")

    def test_switch_from_palette_returns_to_draft_without_replying(self):
        self.scripts = [start(launch(name="Scout"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which file?"})]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("start\r")
            tty.wait("Which file?")
            tty.wait("▸ 1 agent waiting")
            tty.send("held\x12")
            tty.wait("Command palette")
            tty.send("switch agents")
            tty.wait("Switch agents")
            tty.send("\r")
            tty.wait("Enter open")
            tty.wait("Esc draft")
            tty.send("q")
            tty.wait("▸ 1 agent waiting")
            tty.send("\x1bj")
            tty.wait("1 dashboard")
            tty.wait("Esc draft")
            tty.send("i draft")
            tty.wait("held draft")
            tty.send("\x1bn")
            tty.wait_frame(" Normal   Space actions")
            tty.send("\x12")
            tty.wait("Command palette")
            tty.send("switch agents")
            tty.wait("Switch agents")
            tty.send("\r")
            tty.wait("1 dashboard")
            tty.wait("Esc Normal")
            tty.send("\x1b")
            tty.wait_frame(" Normal   Space actions")
            # From the same origin, i bypasses Normal and edits the draft.
            tty.send("a")
            tty.wait("1 dashboard")
            tty.wait("Esc Normal")
            tty.send("i!")
            tty.wait("held draft!")
            tty.resize(39, 24)
            tty.wait_frame("▸ 1 agent waiting")
            tty.send(click(*label_cell(tty, "▸ 1 agent waiting", history=True)))
            row = row_of(tty, "⡯⢽ Scout  waiting for reply")
            tty.send(click(9, row))
            tty.wait("Scout")
            tty.wait("Enter reply")
            tty.wait("Esc Normal")
            leave_agent(tty, "chat")
            tty.wait("held draft!")
            tty.send("\x15")
            self.assertFalse(any("Parent reply:" in content(child) for child in self.children))

    def test_agent_lanes_phone_disclosure_and_remapped_back_restore_editing(self):
        (self.agent / "keybindings.json").write_text(json.dumps({
            "tui.select.confirm": "ctrl+y", "tui.select.cancel": "ctrl+t",
            "app.agent.switcher": "alt+h",
        }))
        self.scripts = [start(launch(name="Scout"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which file?"})]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("start\r")
            tty.wait("Which file?")
            tty.wait_draft("▸ 1 agent waiting")
            tty.send("hold\x1bh")
            tty.wait("1 dashboard")
            tty.wait("hold")
            tty.send("\x1bh")
            tty.wait_frame("▸ 1 agent waiting")
            tty.wait_frame("1 question")
            tty.send("\x1bh")
            actions = row_of(tty, "Ctrl+Y open")
            tty.wait("Ctrl+T draft")
            tty.wait("waiting for reply")
            tty.send(click(6, actions))
            tty.wait("Scout")
            tty.wait("⡯⢽ › ")
            tty.wait("Ctrl+T Normal")
            tty.send("\x14")
            tty.wait_frame("Ctrl+T switcher")
            tty.send("\x14")
            tty.send(click(*label_cell(tty, "Ctrl+T draft")))
            tty.wait("▸ 1 agent waiting")
            tty.send("\x1bh")
            tty.wait("Ctrl+Y open")
            tty.send("\r\x14")
            tty.wait("▸ 1 agent waiting")
            tty.send(" again")
            tty.wait("hold again")
            tty.send("\x15")

    def test_tapping_chat_controls_never_sends_or_redirects_a_draft(self):
        self.scripts = [start(launch(name="Scout", task="Review the token cache."))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which branch?"})]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("launch\r")
            tty.wait("Which branch?")
            # The first live heading can be replaced while the parent processes
            # the question. Use the resting row beside the waiting agent.
            tty.wait("▸ 1 agent waiting")
            tty.send("main draft")
            tty.wait("main draft")
            tty.send("\x1bj")
            tty.send(click(8, row_of(tty, "1 dashboard") + 1))
            tty.wait("Esc Normal")
            actions = row_of(tty, "Ctrl+R menu")
            self.assertEqual(actions, 24)
            self.assertEqual(actions, row_of(tty, "Esc Normal"))
            tty.send("drft\x1b[D\x1b[D")
            tty.wait("drft")
            # Enter reply is a keyboard hint. Only navigation reacts to touch.
            tty.send(click(4, actions) + click(18, actions))
            tty.wait("Actions · Scout")
            tty.wait("Agent chat")
            tty.send("\x1b")
            tty.send(click(32, row_of(tty, "Tab list")))
            tty.wait("Tab hide list")
            tty.send(click(32, 1))
            tty.wait("Tab list")
            tty.resize(104, 28)
            tty.wait("Tab list")
            actions = row_of(tty, "Ctrl+R actions")
            self.assertEqual(actions, 28)
            self.assertEqual(actions, row_of(tty, "Esc Normal"))
            tty.send(click(44, actions))
            tty.wait("Actions · Scout")
            tty.send("\x1b")
            tty.wait("Ctrl+R actions")
            tty.send(click(15, 1))
            tty.wait_frame("Tab hide list")
            self.assertIn("Enter open Scout", tty.painted_rows())
            self.assertIn("To Scout › drft", tty.painted_rows())
            tty.send("a")
            tty.wait("Scout › draft")
            self.assertEqual(len(self.children), 1)
            leave_agent(tty, "switcher", tap=True)
            tty.wait("1 dashboard")
            tty.send("i!")
            tty.wait("main draft!")
            tty.send("\x15")
            self.assertFalse(any("Parent reply:" in content(child) for child in self.children))

    def test_switcher_yields_to_a_preexisting_navigation_binding(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"app.navigation": "alt+j"}))
        self.scripts = [start(launch(name="Scout"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which file?"})]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("start\r")
            tty.wait("Which file?")
            tty.wait("▸ 1 agent waiting")
            self.assertNotIn(SWITCH.encode(), terminal.CONTROL.sub(b"", tty.log))
            tty.send("draft\x1bj")
            tty.wait_frame(" Normal   Space actions")
            tty.send("?")
            tty.wait("a agents")
            tty.send("?")
            tty.wait_frame(" Normal   Space actions")
            tty.send("a")
            tty.wait("1 dashboard")
            tty.wait("Esc Normal")
            tty.wait("Enter open chat")
            tty.send("i safely")
            tty.wait("draft safely")
            tty.send("\x15")
            self.assertEqual(len(self.children), 1)

    def test_agent_lanes_working_row_toggles_and_a_finished_assignment_cannot_submit(self):
        def watch(_peer, request):
            run = re.search(r"agent-[0-9a-z]{10}", content(request))[0]
            return "agent_await", {"runIds": [run], "timeoutSeconds": 6}

        self.wait_children = True
        self.scripts = [start(launch(name="Waiter")), watch]
        with self.terminal("--no-session", "--approve", columns=104) as tty:
            tty.send("launch\r")
            tty.wait("▸ 1 agent running")
            self.assertTrue(self.arrived.wait(2))
            tty.send("main draft")
            tty.wait("main draft")
            tty.send("\x1bj")
            tty.wait("1 dashboard")
            tty.wait("Esc draft")
            tty.send("\x1b")
            tty.wait("▸ 1 agent running")
            tty.send("\x1bj")
            tty.wait("1 dashboard")
            self.release.set()
            tty.wait_frame(" Normal   Space actions")
            tty.wait("Done ✓")
            tty.send("\ri kept")
            tty.wait("main draft kept")
            tty.send("\x15")

    def test_finished_switcher_target_returns_to_main_without_redirecting_drafts(self):
        self.wait_children = True
        self.scripts = [start(launch(name="Waiter", task="Review docs."))]
        with self.terminal("--no-session", "--approve", columns=104, rows=24) as tty:
            tty.send("launch\r")
            tty.wait("▸ 1 agent running")
            tty.send("main 12\x1bj")
            tty.wait("Enter open")
            tty.send("\r")
            tty.wait("Esc Normal")
            tty.send("private draft")
            tty.wait("Waiter › private draft")
            self.release.set()
            tty.wait("completed")
            # There is no live switcher once this assignment finishes.
            tty.send("\x1b[27u")
            tty.wait_frame("Esc chat")
            self.assertNotIn("← Back to chat", tty.painted_rows())
            tty.send("\x1b")
            tty.wait_frame(" Normal ")
            tty.wait("main 12")
            tty.send("i kept")
            tty.wait("main 12 kept")
            tty.send("\x15/subagents\r")
            tty.wait("Enter open")
            tty.send("\r")
            tty.wait("Waiter › private draft")
            self.assertEqual(len(self.children), 1)
            leave_agent(tty)
            tty.wait("Enter open")
            tty.send("q")
            tty.wait_editor(24)

    def test_click_live_agent_opens_its_conversation_without_consuming_main_draft(self):
        self.scripts = [start(launch(name="Editor"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which file?"}), None]
        with self.terminal("--no-session", "--approve", columns=108) as tty:
            tty.send("launch\r")
            tty.wait("Editor asks: Which file?")
            tty.wait_frame("▸ 1 agent waiting")
            tty.send(click(*label_cell(tty, "▸ 1 agent waiting", history=True)))
            tty.wait("⡯⢽ Editor  waiting for reply")
            tty.send("main draft")
            tty.wait("main draft")
            tty.send(click(4, row_of(tty, "waiting for reply", history=True)))
            tty.wait("Editor › ")
            tty.wait("⡯⢽ Editor › ")
            tty.wait("demo via lab")
            tty.wait("Enter reply")
            tty.send("note.txt\r")
            tty.wait("completed")
            self.assertIn("Parent reply: note.txt", content(self.children[-1]))
            leave_agent(tty, "chat", tap=True)
            tty.wait("main draft")
            tty.send("\x15")  # Leave an empty prompt so Ctrl+D can exit.

    def test_kitty_avatar_follows_the_recipient_and_releases_on_return_to_main(self):
        self.settings({"reducedMotion": True})  # Keep welcome PNGs out of the Kitty transfer count.
        self.env["TERM_PROGRAM"] = "Rex"
        self.scripts = [start(launch(name="Scout"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Branch?"}), None]
        with self.terminal("--no-session", "--approve", columns=98) as tty:
            self.assertNotIn(b"\x1b_Ga=t,", tty.log)
            tty.send("inspect\r")
            tty.wait("Scout asks: Branch?")
            tty.wait_frame("▸ 1 agent waiting")
            tty.send(click(*label_cell(tty, "▸ 1 agent waiting", history=True)))
            tty.wait("c=2,r=1;")
            match = re.search(rb"\x1b_Ga=t,f=100,q=2,i=(\d+),m=0;([a-zA-Z0-9+/=]+)\x1b\\", tty.log)
            self.assertIsNotNone(match)
            image_id = match[1].decode()
            data = base64.b64decode(match[2], validate=True)
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(data[16:24], b"\0\0\0$\0\0\0$")
            tty.send("/subagents\r")
            tty.wait("Agents › Scout")
            tty.wait(f"a=p,i={image_id},")
            tty.send("\r")
            tty.wait("Enter reply")
            tty.wait(f"a=p,i={image_id},")
            tty.resize(38, 24)
            tty.wait("Scout")
            # Kitty replaces the two mask cells with spaces under the PNG.
            tty.wait("│     › ")
            tty.wait(f"a=p,i={image_id},")
            self.assertNotIn("⡯⢽".encode(), tty.log[tty.start:])
            self.assertNotIn(b"a=t,", tty.log[tty.start:])
            tty.send("trunk\r")
            tty.wait("completed")
            leave_agent(tty)
            tty.wait("Esc chat")
            tty.send("q")
            tty.wait(f"d=I,i={image_id},")
            self.assertIn("Parent reply: trunk", content(self.children[-1]))

    def test_dashboard_switches_live_recipients_and_preserves_each_draft(self):
        def ask(_peer, req):
            branch = "alpha" if "first task" in content(req) else "beta"
            return "agent_contact_parent", {"kind": "question", "message": f"Continue {branch}?"}

        self.scripts = [start(launch(name="Alpha", task="first task"), launch(name="Beta", task="second task"))]
        self.child_steps = [ask, ask]
        with self.terminal("--no-session", "--approve", columns=104, rows=32) as tty:
            tty.send("launch both\r")
            tty.wait("Continue alpha?")
            tty.wait("Continue beta?")
            tty.send("/subagents\r")
            tty.wait("Agents › Alpha")
            tty.send("\r")
            tty.wait("Enter reply")
            tty.send("first draft")
            tty.wait("first draft")
            tty.send("\x1b[D" * 5 + "\t")  # Leave the caret before "draft".
            tty.wait_frame("Enter open Alpha")
            self.assertIn("To Alpha › first draft", tty.painted_rows())
            tty.send("\t")
            tty.wait("Tab list 1/2")
            tty.wait("first draft")
            tty.send("\x1b[1;3B")  # Alt+Down while collapsed
            tty.wait("Tab list 2/2")
            tty.wait("Beta › ")
            tty.send("second draft")
            tty.wait("second draft")
            tty.send("\t")
            tty.wait("Tab hide list")
            # Normal mode survives both pointer and keyboard switches. A
            # navigation sequence must not send either recipient's draft.
            tty.send("\x1bn?")
            # The open 25-column sidebar leaves a 79-column reader.
            tty.wait("Esc back   ? less")
            tty.wait("j/k scroll")
            tty.send(click(6, 3))  # Alpha in the sidebar
            tty.wait("Alpha › ")
            tty.wait("first draft")
            # The 79-column reader puts secondary shortcuts in its guide.
            tty.wait_frame("Esc Agents")
            tty.send("?")
            tty.wait_frame("Esc back   ? less")
            self.assertIn("v select", tty.painted_rows())
            tty.send("?")
            tty.wait_frame("Esc Agents")
            tty.send("\x1b[1;3B")
            tty.wait("Beta › ")
            tty.wait("second draft")
            tty.send("J\r?")
            tty.wait("Esc back   ? less")
            self.assertFalse(any("Parent reply:" in content(child) for child in self.children))
            tty.send("\x1b[1;3A")
            tty.wait("Alpha › ")
            tty.wait("first draft")
            tty.send("irevised \r")
            tty.wait("completed")
            self.assertIn("Parent reply: first revised draft", content(self.children[-1]))
            self.assertIn("first task", content(self.children[-1]))
            tty.send("\x1b[1;3A")
            tty.wait("Beta › ")
            tty.wait("second draft")
            tty.send("\r")
            tty.wait("completed")
            self.assertIn("Parent reply: second draft", content(self.children[-1]))
            self.assertIn("second task", content(self.children[-1]))
            tty.send(click(6, 2))  # Back to chat
            tty.wait("Done ✓")

    def test_sidebar_reflows_around_a_live_editor_and_restores_after_resize(self):
        self.scripts = [start(launch(name="Scout"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Branch?"}), None]
        with self.terminal("--no-session", "--approve", columns=80) as tty:
            tty.send("start\r")
            tty.wait("Branch?")
            tty.send("/subagents\r")
            tty.wait("Agents › Scout")
            tty.send(click(6, 2))
            tty.wait("Enter reply")
            tty.send("trnk")
            tty.wait("trnk")
            tty.send(click(42, row_of(tty, "trnk", history=True)) + "u")
            tty.wait("trunk")
            tty.resize(48, 19)
            tty.wait("Scout")
            tty.wait("Esc Normal")
            tty.wait("Tab list")
            tty.wait("trunk")
            tty.send("\t")
            tty.wait("← Back to chat")
            tty.wait_frame("Esc draft")
            # Prose returns to the parked caret without activating a row.
            tty.send("!")
            tty.wait_frame("tru!nk")
            self.assertIn("Tab list", tty.painted_rows())
            tty.send("\x7f")
            tty.wait("trunk")
            self.assertEqual(len(self.children), 1)
            tty.resize(100, 32)
            tty.wait("← Back to chat")
            tty.wait("trunk")
            tty.send("\r")
            tty.wait("completed")
            self.assertIn("Parent reply: trunk", content(self.children[-1]))
            leave_agent(tty)
            tty.wait_frame("Enter open")
            tty.send("q")
            tty.wait_editor(32)

    def test_phone_list_switches_with_down_enter_without_sending_either_draft(self):
        def ask(_peer, req):
            branch = "alpha" if "first task" in content(req) else "beta"
            return "agent_contact_parent", {"kind": "question", "message": f"Continue {branch}?"}

        self.scripts = [start(launch(name="Token audit", task="first task"),
                              launch(name="Race review", task="second task"))]
        self.child_steps = [ask, ask]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("launch\r")
            tty.wait("Continue alpha?")
            tty.wait("Continue beta?")
            tty.send("/subagents\r")
            tty.wait_frame("Enter open")
            tty.send("\r")
            tty.wait_frame("Tab list 1/2")
            tty.send("drft\x1b[D\x1b[D\t")
            tty.wait_frame("Esc draft")
            self.assertIn("Enter open Token audit", tty.painted_rows())
            self.assertIn("›✓⡯⢽ Token audit", tty.painted_rows())
            self.assertNotIn("Enter reply", tty.painted_rows())
            tty.send("\x1b[B")
            tty.wait_frame("› ⡯⢽ Race review")
            self.assertIn("Token audit · explorer", tty.painted_rows())
            self.assertIn("✓ ⡯⢽ Token audit", tty.painted_rows())
            self.assertIn("To Token audit", tty.painted_rows())
            self.assertNotIn("To Race review", tty.painted_rows())
            self.assertIn("↵ switch to Race review", tty.painted_rows())
            self.assertIn("drft", tty.painted_rows())
            tty.send("\r")
            tty.wait_frame("Tab list 2/2")
            self.assertIn("Race review · explorer", tty.painted_rows())
            self.assertIn("Enter reply", tty.painted_rows())
            self.assertNotIn("drft", tty.painted_rows())
            tty.send("jk second\tk")
            tty.wait_frame("› ⡯⢽ Token audit")
            self.assertIn("✓ ⡯⢽ Race review", tty.painted_rows())
            self.assertIn("To Race review", tty.painted_rows())
            self.assertIn("↵ switch to Token audit", tty.painted_rows())
            tty.send("\x1b")
            tty.wait_frame("Tab list 2/2")
            self.assertIn("jk second", tty.painted_rows())
            tty.send("\tk")
            tty.wait_frame("› ⡯⢽ Token audit")
            tty.send("\r")
            tty.wait_frame("Tab list 1/2")
            tty.send("a")
            tty.wait_frame("draft")
            tty.send("\tj")
            tty.wait_frame("› ⡯⢽ Race review")
            tty.send("ed")
            tty.wait_frame("draedft")
            self.assertIn("Token audit · explorer", tty.painted_rows())
            self.assertIn("Tab list 1/2", tty.painted_rows())
            self.assertEqual(len(self.children), 2)
            self.assertFalse(any("Parent reply:" in content(child) for child in self.children))
            leave_agent(tty)
            tty.wait_frame("Enter open")
            tty.send("q")

    def test_explicit_desktop_list_preserves_remapped_choice_across_resize(self):
        def ask(_peer, req):
            branch = "alpha" if "first task" in content(req) else "beta"
            return "agent_contact_parent", {"kind": "question", "message": f"Continue {branch}?"}

        (self.agent / "keybindings.json").write_text(json.dumps({
            "tui.select.down": "ctrl+n", "tui.select.confirm": "ctrl+y", "tui.select.cancel": "ctrl+g",
        }))
        self.scripts = [start(launch(name="Alpha", task="first task"), launch(name="Beta", task="second task"))]
        self.child_steps = [ask, ask]
        with self.terminal("--no-session", "--approve", columns=104, rows=28) as tty:
            tty.send("launch\r")
            tty.wait("Continue alpha?")
            tty.wait("Continue beta?")
            tty.send("/subagents\r")
            tty.wait_frame("Ctrl+Y open chat")
            tty.send("\x19")
            tty.wait_frame("Enter reply")
            # The initially docked list never takes focus away from chat.
            tty.send("jk first")
            tty.wait_frame("Alpha › jk first")
            tty.send("\t")
            tty.wait_frame("Ctrl+G draft")
            self.assertIn("Ctrl+Y open Alpha", tty.painted_rows())
            tty.send("\x0e")
            tty.wait_frame("› ⡯⢽ Beta")
            self.assertIn("✓ ⡯⢽ Alpha", tty.painted_rows())
            self.assertIn("To Alpha › jk first", tty.painted_rows())
            self.assertIn("Ctrl+Y switch to Beta", tty.painted_rows())
            tty.send("\x07")
            tty.wait_frame("Enter reply")
            self.assertIn("✓ ⡯⢽ Alpha", tty.painted_rows())
            self.assertIn("Tab list", tty.painted_rows())
            self.assertNotIn("Tab hide list", tty.painted_rows())
            tty.send("\t\x0e")
            tty.wait_frame("Ctrl+Y switch to Beta")
            tty.resize(38, 24)
            tty.wait_frame("Ctrl+G draft")
            self.assertIn("› ⡯⢽ Beta", tty.painted_rows())
            self.assertIn("To Alpha", tty.painted_rows())
            self.assertIn("Ctrl+Y switch to Beta", tty.painted_rows())
            self.assertIn("jk first", tty.painted_rows())
            # Enter is still Send in chat, but it is unbound in this list.
            tty.send("\r\x07")
            tty.wait_frame("Tab list 1/2")
            self.assertIn("jk first", tty.painted_rows())
            tty.send("\t\x0e")
            tty.wait_frame("› ⡯⢽ Beta")
            tty.send("\x19")
            tty.wait_frame("Tab list 2/2")
            self.assertIn("Beta · explorer", tty.painted_rows())
            self.assertNotIn("jk first", tty.painted_rows())
            self.assertEqual(len(self.children), 2)
            self.assertFalse(any("Parent reply:" in content(child) for child in self.children))
            tty.send("\x07")
            tty.wait_frame("Ctrl+G Agents")
            tty.send("\x07")
            tty.wait_frame("Ctrl+Y open")
            tty.send("q")

    def test_phone_agent_list_stays_above_chat_and_uses_the_remapped_toggle(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"tui.input.tab": "ctrl+y"}))

        def ask(_peer, req):
            branch = "alpha" if "first task" in content(req) else "beta"
            return "agent_contact_parent", {"kind": "question", "message": f"Continue {branch}?"}

        self.scripts = [start(launch(name="Alpha", task="first task"), launch(name="Beta", task="second task"))]
        self.child_steps = [ask, ask]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("start\r")
            tty.wait("Continue alpha?")
            tty.wait("Continue beta?")
            tty.send("/subagents\r")
            tty.wait("Enter open")
            tty.send("\r")
            tty.wait("Alpha")
            tty.wait("⡯⢽ › ")
            tty.wait("Ctrl+Y list")
            tty.send("first\x19")
            tty.wait("Ctrl+Y hide list")
            tty.wait("← Back to chat")
            tty.wait("Alpha")
            tty.wait_frame("⡯⢽ › first")
            self.assertEqual(row_of(tty, "← Back to chat", history=True), 1)
            self.assertEqual(row_of(tty, "Ctrl+Y hide list", history=True), 1)
            self.assertEqual(row_of(tty, "⡯⢽ Beta", history=True), 3)
            # Between return and hide, a tap must leave the list alone.
            tty.send(click(18, 1) + click(7, 3))
            tty.wait_frame("Ctrl+Y list 2/2")
            self.assertIn("Beta", tty.painted_rows())
            tty.send("second")
            tty.wait("⡯⢽ › second")
            tty.send("\x1b[1;3A")
            tty.wait("Alpha")
            tty.wait("⡯⢽ › first")
            tty.send("\x19")
            tty.wait_frame("Ctrl+Y hide list")
            tty.send(click(*label_cell(tty, "Ctrl+Y hide list", history=True)))
            tty.wait("Ctrl+Y list")
            tty.send("\x1b[1;3B")
            tty.wait("Beta")
            tty.wait("⡯⢽ › second")
            tty.send("\x19")
            tty.wait_frame("← Back to chat")
            tty.send(click(5, 1))
            tty.wait_editor(24)
            self.assertFalse(any("Parent reply:" in content(child) for child in self.children))

    def test_agents_all_work_returns_to_the_list_and_keeps_the_chat_draft(self):
        self.scripts = [start(launch(name="Scout"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which file?"})]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("start\r")
            tty.wait("Which file?")
            tty.send("/subagents\r")
            tty.wait("1 Agents")
            tty.wait("2 All work")
            tty.wait("Esc chat")
            tty.send("A")
            tty.wait("2 All work")
            tty.wait("Esc Agents")
            tty.send("\r")
            tty.wait("Esc Normal")
            tty.send("a draft")
            tty.wait_frame("a draft")
            leave_agent(tty, "All work")
            tty.wait("Esc Agents")
            tty.send("\x1b")
            tty.wait("1 Agents")
            tty.wait("2 All work")
            tty.wait("Esc chat")
            tty.send(click(18, 1))
            tty.wait_frame("▾ Agents")
            self.assertIn("Esc chat   ? more", tty.painted_rows().splitlines()[-1])
            tty.send(click(6, 1))
            tty.wait_frame("1 Agents   2 All work")
            # The filters share a retained footer. Its help target must
            # not close the list or activate the selected agent.
            self.assertRegex(tty.painted_rows().splitlines()[-1], r"Enter open +Esc chat   \? more")
            self.assertEqual(row_of(tty, "Enter open", history=True), 24)
            self.assertEqual(row_of(tty, "Esc chat", history=True), 24)
            tty.send(click(35, 24))
            tty.wait("Agent actions")
            tty.wait("m Reply")
            tty.send("\x1b")
            tty.wait("Esc chat   ? more")
            self.assertNotIn(b"Back to chat", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\r")
            tty.wait("Scout")
            tty.wait("⡯⢽ › a draft")
            tty.wait("Esc Normal")
            self.assertEqual(len(self.children), 1)
            leave_agent(tty)
            tty.wait("Esc chat")
            tty.send("q")
            tty.wait_editor(24)

    def test_dashboard_restores_filter_and_selection(self):
        self.scripts = [start(launch(name="Alpha"), launch(name="Beta"))]
        self.wait_children = True
        with self.terminal("--no-session", "--approve", columns=106) as tty:
            tty.send("inspect\r")
            tty.wait_frame("▸ 2 agents running")
            self.assertTrue(self.arrived.wait(2))
            tty.send("/subagents\r")
            tty.wait("Agents › Alpha")
            tty.send("/Beta\r")
            tty.wait("1 match")
            tty.wait("Agents › Beta")
            tty.send("q")
            tty.wait_editor()
            tty.send("/subagents\r")
            tty.wait("1 match")
            tty.wait("Agents › Beta")
            tty.send("\x1b")
            tty.wait("Alpha")
            tty.send("q")
            tty.wait_editor()
            self.release.set()

    def test_completed_review_badge_clears_after_opening_the_conversation(self):
        self.scripts = [start(launch(name="Reviewer"))]
        with self.terminal("--no-session", "--approve", columns=105) as tty:
            tty.send("inspect\r")
            tty.wait_answers(2)
            self.assertNotIn("to review", tty.painted_rows())
            tty.send("/subagents\r")
            tty.wait("Reviewer •")
            tty.send("\r")
            tty.wait("Enter resume")
            leave_agent(tty)
            tty.wait("Enter open")
            self.assertNotIn("Reviewer •", terminal.CONTROL.sub(b"", tty.log[tty.start:]).decode(errors="replace"))
            tty.send("q")
            tty.wait_editor()

    def test_filtered_conversation_keeps_its_recipient_when_the_run_finishes(self):
        self.scripts = [start(launch(name="Scout"))]
        self.wait_children = True
        with self.terminal("--no-session", "--approve", columns=105) as tty:
            tty.send("inspect\r")
            tty.wait_frame("▸ 1 agent running")
            self.assertTrue(self.arrived.wait(2))
            tty.send("/subagents\r")
            tty.wait("Agents › Scout")
            tty.send("/running\r")
            tty.wait("1 match")
            tty.send("\r")
            tty.wait_frame("Esc Normal")
            self.assertNotIn("Enter send", tty.painted_rows())
            tty.send("quietly check the tests")
            tty.wait("quietly check the tests")
            self.release.set()
            tty.wait("Enter resume")
            tty.send(click(23, 1))
            done = re.compile("›✓⡯⢽ Scout[ •]+completed".encode())
            tty.until(lambda: done.search(terminal.CONTROL.sub(b"", tty.log[tty.start:])), "completed Scout in sidebar")
            tty.wait_frame("Esc draft")
            self.assertIn("quietly check the tests", tty.painted_rows())
            self.assertIn("Enter open Scout", tty.painted_rows())
            # Choosing the same recipient only refocuses the draft. It
            # must neither count as consent nor re-address this message.
            tty.send("\r")
            tty.wait_frame("Enter resume")
            self.assertIn("quietly check the tests", tty.painted_rows())
            self.assertNotIn("Agent changed", tty.painted_rows())
            self.assertEqual(len(self.children), 1)
            tty.send("\r")
            tty.wait("Agent changed")
            self.assertEqual(len(self.children), 1)
            tty.wait_frame("Esc cancel")
            tty.send("\x1b[27u")
            tty.wait_frame("Esc Normal")
            self.assertIn("quietly check the tests", tty.painted_rows())
            leave_agent(tty)
            tty.wait_frame("Enter open")
            tty.send("q")

    def test_dashboard_guidance_dropped_on_interrupt_is_marked_undelivered(self):
        self.scripts = [start(launch(name="Inspector"))]
        self.wait_children = True
        with self.terminal("--no-session", "--approve", columns=108) as tty:
            tty.send("inspect\r")
            # Drain repaints while waiting for the mock child request.
            tty.until(self.arrived.is_set, "Inspector request", timeout=2)
            tty.send("/subagents\r")
            tty.wait("Agents › Inspector")
            tty.wait("Edit/write tools off")
            tty.wait("Shell or MCP may still change files if enabled.")
            tty.send("o")
            tty.wait_frame("Esc Normal")
            self.assertNotIn("Enter send", tty.painted_rows())
            tty.send("pending direction\r")
            tty.wait("Message · Queued")
            tty.send("\x03")
            tty.wait("Undelivered")
            self.release.set()
            tty.send("new assignment\r")
            tty.wait("resumed")
            tty.wait("Acknowledged")
            self.assertIn("new assignment", content(self.children[-1]))
            self.assertNotIn("pending direction", content(self.children[-1]))
            leave_agent(tty)
            tty.wait("Undelivered · pending direction")
            tty.send("q")

    def test_live_wait_tracks_child_without_opening_activity(self):
        self.wait_children = True

        def watch(_peer, request):
            run = re.search(r"agent-[0-9a-z]{10}", content(request))[0]
            return "agent_await", {"runIds": [run], "timeoutSeconds": 6}

        self.scripts = [start(launch(name="Waiter")), watch]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("launch\r")
            tty.wait("▸ 1 agent running")
            self.assertTrue(self.arrived.wait(2))
            tty.send(click(*label_cell(tty, "▸ 1 agent running", history=True)))
            tty.wait_frame("⡯⢽ Waiter  Thinking")
            tty.send(click(4, row_of(tty, "⡯⢽ Waiter  Thinking", history=True), 8))
            caption = row_of(tty, "Click to open the conversation")
            # The spinner changes several times without changing the assignment.
            until = time.monotonic() + .48
            tty.until(lambda: time.monotonic() >= until, "live activity redraws")
            tty.send("draft")
            tty.wait("draft")
            self.assertIn(f"\x1b[{caption};1H".encode(), tty.log[tty.start:])
            tty.send("\x15")
            self.release.set()
            tty.wait("Done ✓")
            self.assertEqual(len(self.children), 1)

    def test_selective_subagents_keep_conversation_and_reply_without_cosmic_ui(self):
        self.scripts = [start(launch(name="Navigator"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which branch?"}), None]
        with self.terminal("--no-session", "--approve", "--plugins", "subagents", rows=52) as tty:
            tty.send("launch\r")
            tty.wait("Which branch?")
            tty.send("/subagents\r")
            tty.wait("Question for parent")
            self.assertNotIn(b"All work", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            self.assertNotIn(b"1 Agents", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("o")
            tty.wait("Assigned task:")
            tty.wait("Enter reply")
            tty.send("trunk\r")
            tty.wait("completed")
            self.assertIn("Parent reply: trunk", content(self.children[-1]))
            leave_agent(tty)
            tty.wait("Agents")
            tty.send("q")
            tty.wait("Done ✓")
            self.assertIn("▤".encode(), tty.log)

    def test_reply_receipts_follow_the_selected_branch(self):
        self.scripts = [start(launch(name="Scout"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which branch?"}), None]
        sessions = self.dir / "sessions"
        with self.terminal("--session-dir", str(sessions), "--approve", rows=68) as tty:
            tty.send("investigate\r")
            tty.wait("Scout asks: Which branch?")
            tty.send("/subagents\r")
            tty.wait("Agents")
            tty.send("o")
            tty.wait("Enter reply")
            tty.send("trunk\r")
            tty.wait("completed")
            leave_agent(tty)
            tty.wait("Agents")
            tty.send("q")
            tty.wait("agent question Scout · answered")
            self.assertIn("Parent reply: trunk", content(self.children[-1]))
        path, = sessions.glob("*.jsonl")
        records = [json.loads(line) for line in path.read_text().splitlines()]
        answer, = [row for row in records if row.get("customType") == "pi-subagents-question-answer"]
        self.assertEqual(answer["type"], "custom")
        self.assertEqual(set(answer["data"]), {"questionId"})
        with self.terminal("--session", str(path), "--approve", rows=68) as tty:
            tty.wait("agent question Scout · answered")
            self.assertNotIn(b"Scout asks:", tty.log)
        # Keep the answered branch in the log, moving the leaf to a sibling.
        with path.open("a") as stream:
            stream.write(json.dumps(dict(answer, id="bca45678", customType="unrelated", data={})) + "\n")
        with self.terminal("--session", str(path), "--approve", rows=68) as tty:
            tty.wait("agent question Scout")
            self.assertNotIn(b"Scout asks:", tty.log)
            self.assertNotIn(b"answered", tty.log)

    def test_reload_stops_workers_without_a_second_turn(self):
        self.scripts = [start(launch(name="Unfinished"))]
        self.wait_children = True
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Ship?"})]
        with self.terminal("--approve", rows=65) as tty:
            tty.send("launch\r")
            # Make the question its own parent turn. Otherwise the first
            # "Done" can still be on screen while that request is in flight.
            tty.wait("Done ✓")
            self.assertEqual(len(self.roots), 2)
            tty.start = len(tty.log)
            self.release.set()
            tty.wait("Unfinished asks: Ship?")
            tty.until(lambda: len(self.roots) == 3, "question delivered to the parent")
            self.assertIn("Question from agent-", content(self.roots[-1]))
            tty.wait("Done ✓")
            before = len(self.roots)
            tty.send("/reload\r")
            tty.wait("Reloaded skills")
            tty.wait("subagents stopped Unfinished · on reload")
            self.assertEqual(len(self.roots), before)
            tty.send("what happened?\r")
            tty.wait("Done ✓")
            self.assertIn("Reloading Vampyre stopped 1 subagent", content(self.roots[-1]))
            self.assertEqual(len(self.roots), before + 1)

    def test_live_question_view_and_draft(self):
        self.scripts = [start(launch(name="Inspector"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which branch?"}), None]
        with self.terminal("--no-session", "--approve", rows=52) as tty:
            tty.send("investigate\r")
            tty.wait("Which branch?")
            tty.send("/subagents\r")
            tty.wait("Agents")
            tty.wait("Inspector")
            tty.send("o")
            tty.wait("Enter reply")
            tty.wait("Assigned task:")
            tty.send("trunk")
            tty.wait("trunk")
            leave_agent(tty)
            tty.wait("Agents")
            tty.send("o")
            tty.wait("trunk")
            tty.send("\r")
            tty.wait("completed")
            tty.wait("Done ✓")
            self.assertIn("Parent reply: trunk", content(self.children[-1]))
            tty.send("\x0f")
            tty.wait("Reply")
            tty.wait("trunk")
            leave_agent(tty)
            tty.wait("Agents")
            tty.send("e")
            tty.wait("Rename")
            tty.send("\x15Analyst\r")
            tty.wait("Renamed to Analyst")
            tty.wait("Analyst")
            tty.send("q")
            tty.wait("Done ✓")

    def test_guidance_typed_before_completion_needs_review_to_resume(self):
        self.scripts = [start(launch(name="Guide"))]
        self.wait_children = True
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("inspect\r")
            tty.wait_frame("▸ 1 agent running")
            self.assertTrue(self.arrived.wait(2))
            tty.send("/subagents\r")
            tty.wait("Agents")
            tty.send("o")
            tty.wait_frame("Esc Normal")
            self.assertNotIn("Enter send", tty.painted_rows())
            tty.send("inspect one more file")
            tty.wait("inspect one more file")
            self.release.set()
            tty.wait("Enter resume")
            tty.send("\r")
            tty.wait("Agent changed")
            self.assertEqual(len(self.children), 1)
            tty.send("\r")
            tty.wait("resumed")
            # The new assignment can still show the prior run's completed
            # event while its request is starting. Wait for actual delivery.
            tty.until(lambda: len(self.children) == 2, "confirmed resume request")
            tty.wait("Acknowledged")
            tty.wait("completed")
            self.assertEqual(len(self.children), 2)
            self.assertIn("inspect one more file", content(self.children[-1]))
            tty.send("\x04")
            tty.wait("Agents")
            tty.send("q")
            tty.wait("Done ✓")

    def test_parent_keeps_consuming_while_conversation_is_open(self):
        held = threading.Event()
        def slow_parent(_response, _body):
            held.set()
            self.release.wait(8)
            return "write", {"path": "advanced", "content": "foreground complete"}
        after_tool = threading.Event()
        def finished(_response, _body):
            after_tool.set()
        self.scripts = [start(launch(name="Scout")), slow_parent, finished]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Branch name?"}), None]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("run in parallel\r")
            tty.wait_frame("▸ 1 agent waiting")
            self.assertTrue(held.wait(2))
            self.assertTrue(self.arrived.wait(2))
            tty.send("/subagents\r")
            tty.wait("Agents")
            tty.wait("Branch name?")
            tty.send("o")
            tty.wait("Enter reply")
            tty.send("pending")
            tty.wait("pending")
            self.release.set()
            self.assertTrue(after_tool.wait(3))
            self.assertEqual((self.cwd / "advanced").read_text(), "foreground complete")
            tty.send(" reply\r")
            tty.wait("completed")
            self.assertIn("pending reply", content(self.children[-1]))
            tty.send("\x04")
            tty.wait("Agents")
            tty.send("q")
            tty.wait("Done ✓")

    def test_completion_wakes_idle_editor_with_partial_input(self):
        self.scripts = [start(launch(name="Background inspector")), None, None, ("read", {"path": "note.txt"})]
        self.wait_children = True
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("start\r")
            tty.wait("Done ✓")
            self.assertTrue(self.arrived.wait(4))
            tty.send("keep this")
            tty.wait("keep this")
            self.release.set()
            # This must work with no further input on stdin. A notification
            # can arrive on the second poller token while stdin is empty.
            tty.wait("report Background inspector")
            tty.wait("Done ✓")
            tty.send(" draft")
            tty.wait("keep this draft")
            tty.send("\r")
            tty.wait("note.txt")
            self.assertTrue(any("keep this draft" in content(req) for req in self.roots))

    def test_interrupt_resume_and_stop(self):
        self.scripts = [start(launch(name="Runner"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": q})
                            for q in ["First question?", "Follow up?"]]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("start\r")
            tty.wait("First question?")
            tty.send("/activity\r")
            tty.wait("Activity")
            tty.send("i")
            tty.wait("Interrupt Runner?")
            tty.send("y")
            tty.wait("paused")
            tty.send("u")
            tty.wait("Resume Runner")
            tty.send("try again\r")
            tty.wait("Follow up?")
            tty.send("x")
            tty.wait("Stop Runner and its subagents?")
            tty.send("y")
            tty.wait("cancelled")
            tty.send("q")
            tty.wait("Done ✓")

    def test_writer_access_stays_explicit_across_views_and_footer_back_keeps_the_draft(self):
        self.scripts = [start(launch("worker", name="Writer", context="fresh"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which file?"})]
        with self.terminal("--no-session", "--approve", columns=104, rows=28) as tty:
            tty.send("launch\r")
            tty.wait("Which file?")
            tty.send("/subagents\r")
            tty.wait("Agents › Writer")
            tty.wait("edit/write allowed")
            tty.wait("Availability depends on enabled tools.")
            tty.wait("Esc chat")
            self.assertNotIn(b"edit/write off", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("\r")
            tty.wait("Enter reply")
            tty.wait("edit/write allowed · This agent may change files with enabled tools.")
            tty.send("keep draft")
            tty.wait("keep draft")
            tty.resize(38, 24)
            tty.wait("Esc Normal")
            tty.wait("edit/write allowed · May change files")
            tty.wait("keep draft")
            leave_agent(tty)
            tty.wait("Enter open")
            tty.resize(104, 28)
            tty.wait("Agents › Writer")
            self.assertEqual(row_of(tty, "Esc chat   ? more"), 28)
            tty.send(click(90, 28))
            tty.wait_editor()
            tty.send("/subagents\r")
            tty.wait("Agents › Writer")
            tty.send("\r")
            tty.wait("keep draft")
            self.assertEqual(len(self.children), 1)
            leave_agent(tty)
            tty.wait("Enter open")
            tty.send("q")

    def test_read_only_stream_shows_response_and_recent_work_before_model(self):
        original = self.serve_model
        recent = re.compile(rb"Token audit +Responding +(?:now|[0-9]+s ago)")

        def check_observed_event(tty):
            tty.until(lambda: recent.search(terminal.CONTROL.sub(b"", tty.log[tty.start:])),
                      "latest model or tool event beside the active worker")

        def stream(peer, request):
            if "agent_contact_parent" not in tools(request):
                return original(peer, request)
            peer.send_response(200)
            peer.send_header("Content-Type", "text/event-stream")
            peer.end_headers()
            peer.chunk({"role": "assistant", "content": "Checking the refresh path."})
            self.release.wait(8)
            peer.chunk({}, "stop")
            peer.event({"id": "chatcmpl-1", "created": 123, "object": "chat.completion.chunk",
                        "model": "demo", "choices": [],
                        "usage": {"prompt_tokens": 2048, "completion_tokens": 12, "total_tokens": 2060}})
            peer.wfile.write(b"data: [DONE]\r\n\r\n")

        self.serve_model = stream
        self.scripts = [start(launch(name="Token audit", task="Review the token cache."))]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("launch\r")
            tty.wait_frame("▸ 1 agent running")
            tty.send(click(*label_cell(tty, "▸ 1 agent running", history=True)))
            tty.wait("⡯⢽ Token audit  Responding")
            self.assertRegex(terminal.CONTROL.sub(b"", tty.log[tty.start:]), rb"Token audit +Responding")
            tty.send("\x1bj")
            tty.wait("1 dashboard")
            tty.wait("Esc draft")
            tty.wait_frame("Enter open chat")
            self.assertRegex(tty.painted_rows(), r"Agents +1 dashboard")
            self.assertNotIn(b"j/k move", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            self.assertIn("Task  Review the token cache.", tty.painted_rows())
            self.assertIn("Esc draft   ? more", tty.painted_rows())
            self.assertRegex(tty.painted_rows(), r"› ⡯⢽ Token audit +Responding *\n")
            tty.send("?")
            tty.wait_frame("? less")
            self.assertIn("i edit draft", tty.painted_rows())
            self.assertRegex(tty.painted_rows(), r"Agents +t times +1 dashboard")
            self.assertNotRegex(tty.painted_rows(), r"Token audit +Responding +(?:now|[0-9]+s ago)")
            tty.send("?")
            tty.wait_frame("Esc draft   ? more")
            tty.send("t")
            tty.wait_frame("t summary")
            tty.wait("› ⡯⢽ Token audit  Responding")
            check_observed_event(tty)
            tty.resize(41, 24)
            check_observed_event(tty)
            tty.resize(50, 24)
            tty.wait("Token audit   explorer   Responding")
            tty.resize(38, 24)
            check_observed_event(tty)
            tty.send("\x1b")
            tty.wait("▸ 1 agent running")
            tty.send("/activity\r")
            tty.wait("2 All work")
            tty.wait("Responding")
            check_observed_event(tty)
            tty.wait("Review the token cache.")
            tty.wait("Checking the refresh path.")
            tty.wait("Edit/write tools off")
            tty.wait("Shell or MCP may write if enabled.")
            tty.wait("demo via lab")
            self.assertNotIn(b"read-only", terminal.CONTROL.sub(b"", tty.log[tty.start:]).lower())
            self.assertNotIn(b"Writing", terminal.CONTROL.sub(b"", tty.log))
            tty.wait("Enter open")
            tty.wait("Esc chat   ? more")
            tty.send("?")
            tty.wait("m Quick note")
            tty.send("\x1b")
            tty.wait("Enter open")
            tty.send("l")
            tty.wait("Edit/write tools off")
            tty.wait("Recent activity")
            tty.resize(104, 28)
            tty.wait("Responding")
            tty.wait("Edit/write tools off")
            tty.wait("Shell or MCP may still change files if enabled.")
            self.assertNotIn(b"o Open", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("q")
            tty.wait_editor()
            tty.send("/subagents\r")
            tty.wait("Agents › Token audit")
            tty.wait("Activity")
            tty.wait("1 Agents")
            tty.wait("2 All work")
            tty.wait("Enter open")
            tty.wait("l details")
            tty.wait("m quick note")
            tty.wait("? more")
            tty.wait("Shell or MCP may still change files if enabled.")
            self.assertNotIn(b"read-only", terminal.CONTROL.sub(b"", tty.log[tty.start:]).lower())
            tty.send("\r")
            for columns, rows in ((104, 28), (38, 24)):
                if columns == 38:
                    tty.resize(columns, rows)
                tty.wait("Token audit")
                tty.wait("Responding")
                tty.wait("demo via lab")
                tty.wait("edit/write off" if columns == 38 else "Edit/write tools off")
                tty.wait_frame("Esc Normal")
                tty.wait_frame("⡯⢽ › " if columns == 38 else "Token audit › ")
                painted = terminal.CONTROL.sub(b"", tty.log[tty.start:])
                self.assertIn(b"Ctrl+R actions", painted)
                self.assertNotIn(b"Enter send", painted)
                self.assertNotIn("↑↓ switch".encode(), painted)
                if columns == 38:
                    self.assertIn("Token audit · explorer      Tab list".encode(), painted)
                    self.assertEqual(row_of(tty, "Tab list"), 1)
                    self.assertEqual(row_of(tty, "Responding"), row_of(tty, "⡯⢽ › ") - 1)
                    self.assertNotIn("Token audit › ".encode(), painted)
                    self.assertIn(b"Tab list", painted)
                    self.assertIn("edit/write off · Shell/MCP may write".encode(), painted)
                    self.assertEqual(row_of(tty, "edit/write off"), row_of(tty, "Shell/MCP may write"))
                else:
                    self.assertIn("Token audit · explorer".encode(), painted)
                    self.assertIn("● Responding".encode(), painted)
                    self.assertIn("Token audit      ● │".encode(), painted)
                    self.assertNotIn(b"Token audit active", painted)
                    self.assertNotIn(b"Agent chat", painted)
                    self.assertNotIn("Agents › Token audit".encode(), painted)
                    self.assertIn("Edit/write tools off · Shell or MCP may still change files if enabled.".encode(), painted)
                self.assertNotRegex(painted, rb"\b(?:Context|ctx) ")
                self.assertNotIn("● running".encode(), painted)
            self.release.set()
            tty.wait("Enter resume")
            tty.wait("completed")
            self.assertRegex(terminal.CONTROL.sub(b"", tty.log[tty.start:]), rb"\b(?:Context|ctx) [^%]*\d+%")
            leave_agent(tty)
            tty.wait("Enter open")
            tty.send("q")

    def test_quick_reply_keeps_draft_and_caret_across_the_full_conversation(self):
        self.scripts = [start(launch(name="Scout"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which branch?"}), None]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("start\r")
            tty.wait("Which branch?")
            tty.send("/subagents\r")
            tty.wait("Esc chat   ? more")
            tty.send("m")
            tty.wait("Reply to Scout")
            tty.wait("edit/write off")
            tty.send("trnk")
            tty.wait("trnk")
            tty.send("\x1b[D\x1b[D\x1b")
            tty.wait("Draft saved")
            tty.send("\r")
            tty.wait("trnk")
            tty.send("u")
            tty.wait("trunk")
            leave_agent(tty)
            tty.wait("Esc chat   ? more")
            tty.send("m")
            tty.wait("trunk")
            self.assertEqual(len(self.children), 1)
            tty.send("\r")
            tty.wait("completed")
            self.assertIn("Parent reply: trunk", content(self.children[-1]))
            tty.send("q")

    def test_phone_activity_open_inspect_and_back_preserve_the_same_agent_draft(self):
        (self.agent / "keybindings.json").write_text(json.dumps({
            "tui.select.confirm": "ctrl+g", "tui.select.cancel": "ctrl+t",
        }))
        self.scripts = [start(launch(name="Scout"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which branch?"}), None]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("start\r")
            tty.wait("Which branch?")
            tty.send("/activity\r")
            tty.wait("Ctrl+G open")
            tty.wait("Ctrl+T chat   ? more")
            self.assertEqual(row_of(tty, "Ctrl+G open"), row_of(tty, "Ctrl+T chat"))
            tty.send("l")
            tty.wait("Question for parent")
            tty.send("\x07")
            tty.wait("Enter reply")
            tty.wait("Scout")
            tty.wait("⡯⢽ › ")
            tty.wait("Ctrl+T Normal")
            tty.send("trnk")
            tty.wait("trnk")
            tty.send("\x1b[D\x1b[D" + click(*label_cell(tty, "Ctrl+T Normal", history=True)))
            tty.wait_frame("Ctrl+T All work")
            tty.send(click(*label_cell(tty, "Ctrl+T All work", history=True)))
            tty.wait("Question for parent")
            tty.send("\x14")
            tty.wait("Ctrl+T chat")
            tty.wait("▾ Agents")
            tty.send("o")
            tty.wait("trnk")
            tty.send("u")
            tty.wait("trunk")
            self.assertEqual(len(self.children), 1)
            tty.send("\r")
            tty.wait("completed")
            self.assertIn("Parent reply: trunk", content(self.children[-1]))
            tty.send("\x14")
            tty.wait_frame("Ctrl+T All work")
            tty.send("\x14")
            tty.wait("Ctrl+G open")
            tty.send(click(22, row_of(tty, "Ctrl+T chat   ? more")))
            tty.wait_editor(24)

    def test_quick_message_requires_fresh_consent_after_completion_and_back(self):
        (self.agent / "keybindings.json").write_text(json.dumps({
            "tui.input.submit": "ctrl+g", "app.navigation": "ctrl+y",
        }))
        self.scripts = [start(launch(name="Scout"))]
        self.wait_children = True
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("start\x07")
            tty.until(self.arrived.is_set, "Scout request")
            tty.send("/subagents\x07")
            tty.wait("Esc chat   ? more")
            tty.send("?")
            tty.wait("Agent actions")
            tty.wait("m Quick note")
            tty.send("\x1b")
            tty.wait("Esc chat   ? more")
            tty.send("m")
            tty.wait("Quick note to Scout")
            tty.wait("edit/write off · Shell/MCP may write")
            tty.send("inspect more")
            tty.wait("inspect more")
            tty.send("\x19")
            tty.wait_frame(" Normal ")
            tty.send("x\x07?")
            tty.wait("Esc back   ? less")
            tty.send("i")
            tty.wait("Ctrl+G send")
            self.release.set()
            tty.wait("Ctrl+G resume")
            tty.send("\x07")
            tty.wait("Agent changed · Ctrl+G to resume")
            tty.send("\x1b")
            tty.wait("Draft saved")
            tty.send("u")
            tty.wait("inspect more")
            tty.send("\x07")
            tty.wait("Agent changed · Ctrl+G to resume")
            self.assertEqual(len(self.children), 1)
            tty.send("\x07")
            tty.until(lambda: len(self.children) == 2, "resumed request")
            self.assertIn("inspect more", content(self.children[-1]))
            self.assertNotIn("inspect morex", content(self.children[-1]))
            tty.send("q")

    def test_narrow_interrupt_requires_an_explicit_yes_and_keeps_focus(self):
        self.scripts = [start(launch(name="Inspector"))]
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which branch?"})]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("start\r")
            tty.wait("Which branch?")
            tty.send("/subagents\r")
            tty.wait("Esc chat   ? more")
            tty.send("i")
            tty.wait("Interrupt Inspector?")
            tty.wait("running.")
            tty.wait("y Yes · n No")
            tty.send("\rn")
            tty.wait("Esc chat   ? more")
            tty.send("i")
            tty.wait("y Yes · n No")
            tty.resize(95, 21)
            tty.wait("Its subagents keep running.")
            tty.wait("y Yes · n No")
            tty.send("y")
            tty.wait("paused")
            tty.send("q")


if __name__ == "__main__":
    unittest.main()
