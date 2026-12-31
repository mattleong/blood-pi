"""Agent conversations keep their own editor and transcript when changing focus."""
import json
import unittest

import terminal
from interaction import click, label_cell, row_of
from subagents import Tree, content, launch, start


ESC = "\x1b[27u"


class AgentModes(Tree):
    terminal = terminal.TerminalTests.terminal

    def launch_pair(self, tty, *, long=False):
        def ask(_peer, req):
            branch = "alpha" if "first task" in content(req) else "beta"
            return "agent_contact_parent", {"kind": "question", "message": f"Continue {branch}?"}

        task = "first task"
        if long:
            task += "".join(f"\n\nTrace line {n:02d}" for n in range(50))
        self.scripts = [start(launch(name="Token audit", task=task),
                              launch(name="Race review", task="second task"))]
        self.child_steps = [ask, ask]
        tty.send("review both\r")
        tty.wait("Continue alpha?")
        tty.wait("Continue beta?")
        tty.send("/subagents\r")
        tty.wait_frame("Enter open")
        tty.send("\r")
        tty.wait_frame("Enter reply")
        self.assertIn("Token audit · explorer", tty.painted_rows())
        self.assertIn("Esc Normal", tty.painted_rows())

    def assert_unsent(self):
        self.assertEqual(len(self.children), 2)
        self.assertFalse(any("Parent reply:" in content(child) for child in self.children))

    def test_phone_normal_owns_the_list_until_i_returns_to_the_original_recipient(self):
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            self.launch_pair(tty)
            tty.send("drft\x1b[D\x1b[D" + ESC)
            tty.wait_frame("Esc Agents")
            self.assertIn("i edit", tty.painted_rows())
            self.assertNotIn("Enter reply", tty.painted_rows())
            tty.send("?")
            tty.wait_frame("? less")
            tty.send(" ")
            tty.wait_frame("All actions")
            tty.send(ESC)
            tty.wait_frame("? less")
            self.assertIn("drft", tty.painted_rows())
            tty.send(ESC)
            tty.wait_frame("Esc Agents")
            tty.send("\t")
            tty.wait_frame("Enter open Token audit")
            tty.send("j")
            tty.wait_frame("↵ switch to Race review")
            marked = tty.painted_rows()
            for label in ("✓ ⡯⢽ Token audit", "› ⡯⢽ Race review", "Token audit · explorer",
                          "To Token audit", "drft", "Esc Normal", "demo via lab", "Shell/MCP may write"):
                self.assertIn(label, marked)
            self.assertNotIn("To Race review", marked)
            self.assertNotIn("Enter reply", marked)
            tty.send(click(*label_cell(tty, "Esc Normal", history=True)))
            tty.wait_frame("Esc Agents")
            self.assertIn("Token audit · explorer", tty.painted_rows())
            tty.send("i")
            tty.wait_frame("Enter reply")
            tty.send("a")
            tty.wait_frame("draft")
            self.assertIn("Tab list 1/2", tty.painted_rows())
            self.assert_unsent()
            tty.send(ESC)
            tty.wait_frame("Esc Agents")
            tty.send(ESC)
            tty.wait_frame("Enter open")
            tty.send("q")
            tty.wait_editor(24)

    def test_local_agent_actions_switch_without_sending_or_retargeting_the_draft(self):
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            self.launch_pair(tty)
            tty.send("only drft\x1b[D\x1b[D" + ESC)
            tty.wait_frame("Esc Agents")
            tty.send(" as")
            tty.wait_frame("Enter open Token audit")
            tty.send("j")
            tty.wait_frame("↵ switch to Race review")
            self.assertIn("To Token audit", tty.painted_rows())
            tty.send(ESC)
            tty.wait_frame("Esc Agents")
            self.assertIn("only drft", tty.painted_rows())
            tty.send(" an")
            tty.wait_frame("Race review · explorer")
            self.assertNotIn("only drft", tty.painted_rows())
            tty.send(" ap")
            tty.wait_frame("Token audit · explorer")
            self.assertIn("only drft", tty.painted_rows())
            tty.send(click(*label_cell(tty, "Space", history=True)))
            tty.wait_frame("All actions")
            self.assertEqual(tty.painted_rows().splitlines()[-1].strip(), "Normal")
            tty.send("a")
            tty.wait_frame("Previous agent")
            self.assertEqual(tty.painted_rows().splitlines()[-1].strip(), "Normal")
            tty.send(click(*label_cell(tty, "Switch agent")))
            tty.wait_frame("Enter open Token audit")
            tty.send(ESC)
            tty.wait_frame("Esc Agents")
            tty.send("ia")
            tty.wait_frame("only draft")
            self.assert_unsent()
            tty.send(ESC)
            tty.wait_frame("Esc Agents")
            tty.send(ESC)
            tty.wait_frame("Enter open")
            tty.send("q")
            tty.wait_editor(24)

    def test_insert_roster_owns_space_motions_and_unknown_chords_without_eating_prose(self):
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            self.launch_pair(tty)
            tty.send("drft\x1b[D\x1b[D\t")
            tty.wait_frame("Enter open Token audit")
            tty.send(" ")
            tty.wait_frame("Back to draft")
            self.assertEqual(tty.painted_rows().splitlines()[-1].strip(), "Insert")
            self.assertNotIn("All actions", tty.painted_rows())
            self.assertNotIn("Edit current draft", tty.painted_rows())
            tty.send(ESC + "G")
            tty.wait_frame("↵ switch to Race review")
            tty.send("gg")
            tty.wait_frame("Enter open Token audit")
            # Neither Enter nor a paste is a roster chord. Both must be
            # consumed before the next half-page motion is interpreted.
            tty.send(" \r\x04")
            tty.wait_frame("↵ switch to Race review")
            tty.send(" \x1b[200~unused\x1b[201~\x15")
            tty.wait_frame("Enter open Token audit")
            tty.send(" ")
            tty.wait_frame("Last agent")
            tty.send(click(*label_cell(tty, "Last agent")))
            tty.wait_frame("↵ switch to Race review")
            self.assertIn("To Token audit", tty.painted_rows())
            tty.send("i")
            tty.wait_frame("drift")
            self.assertIn("Token audit · explorer", tty.painted_rows())
            self.assert_unsent()
            tty.send(ESC)
            tty.wait_frame("Esc Agents")
            tty.send(ESC)
            tty.wait_frame("Enter open")
            tty.send("q")
            tty.wait_editor(24)

    def test_normal_roster_edits_the_original_draft_with_direct_and_remapped_keys(self):
        (self.agent / "keybindings.json").write_text(json.dumps({
            "app.leader": ",", "leader.roster.next": "x", "leader.roster.edit": "e",
            "leader.roster.last": [],
        }))
        with self.terminal("--no-session", "--approve", columns=104, rows=28) as tty:
            self.launch_pair(tty)
            tty.send("drft\x1b[D\x1b[D" + ESC)
            tty.wait_frame("Esc Agents")
            tty.send("\t")
            tty.wait_frame("Enter open Token audit")
            tty.send(" ,")
            tty.wait_frame("Edit current draft")
            self.assertEqual(tty.painted_rows().splitlines()[-1].strip(), "│ Normal")
            self.assertNotIn("Last agent", tty.painted_rows())
            tty.send("x")
            tty.wait_frame("Enter switch to Race review")
            tty.send("i")
            tty.wait_frame("Enter reply")
            tty.send("a")
            tty.wait_frame("Token audit › draft")
            tty.send(ESC)
            tty.wait_frame("Esc Agents")
            tty.send("\tG")
            tty.wait_frame("Enter switch to Race review")
            tty.send(",e")
            tty.wait_frame("Enter reply")
            self.assertIn("Token audit › draft", tty.painted_rows())
            self.assert_unsent()
            tty.send(ESC)
            tty.wait_frame("Esc Agents")
            tty.send(ESC)
            tty.wait_frame("Enter open")
            tty.send("q")
            tty.wait_editor(28)

    def test_desktop_switch_and_reopen_restore_the_reading_position_and_caret(self):
        with self.terminal("--no-session", "--approve", columns=104, rows=28) as tty:
            self.launch_pair(tty, long=True)
            tty.send("drft\x1b[D\x1b[D" + ESC)
            tty.wait_frame("Esc Agents")
            tty.send("gg")
            tty.wait_frame("Trace line 01")
            line = row_of(tty, "Trace line 01", history=True)
            tty.send("\x1b[1;3B")
            tty.wait_frame("Race review · explorer")
            self.assertIn("Esc Agents", tty.painted_rows())
            self.assertNotIn("drft", tty.painted_rows())
            tty.send("\x1b[1;3A")
            tty.wait_frame("Trace line 01")
            self.assertEqual(row_of(tty, "Trace line 01", history=True), line)
            self.assertIn("Token audit · explorer", tty.painted_rows())
            tty.send(ESC)
            tty.wait_frame("Enter open")
            tty.send("\r")
            tty.wait_frame("Esc Normal")
            self.assertEqual(row_of(tty, "Trace line 01"), line)
            self.assertIn("Token audit › drft", tty.painted_rows())
            tty.send("a")
            tty.wait_frame("Token audit › draft")
            self.assert_unsent()
            tty.send(ESC)
            tty.wait_frame("Esc Agents")
            tty.send("q")
            tty.wait_frame("Enter open")
            tty.send("q")
            tty.wait_editor(28)


if __name__ == "__main__":
    unittest.main(verbosity=2)
