"""The admission, live decision and eventual delivery have separate lifetimes."""
import threading

import terminal
from question_ui import followup
from questionnaires import asynchronous, question
from subagents import Tree, content


class QuestionReceipts(Tree):
    terminal = terminal.TerminalTests.terminal

    def assert_retired(self, tty):
        screen = tty.painted_rows()
        self.assertIn("ask user Branch", screen)
        self.assertNotIn("Needs your input", screen)
        self.assertNotIn("needs your input", screen)
        self.assertNotIn("Which branch?", screen)
        self.assertNotIn("+O Resume", screen)

    def test_answers_retire_the_prompt_before_delivery_and_on_replay(self):
        arrived = threading.Event()

        def independent(_peer, _req):
            arrived.set()
            self.release.wait(5)

        self.scripts = [("ask_user_async", asynchronous()), independent]
        with self.terminal("--approve", columns=104, rows=32) as tty:
            tty.send("start\r")
            tty.wait_frame("Which branch?")
            tty.until(arrived.is_set, "independent work in progress")
            tty.send("1\r")
            tty.wait_frame("Waiting for model", 2)
            self.assert_retired(tty)
            self.assertNotIn("answers Branch", tty.painted_rows())
            self.assertEqual(len(self.roots), 2)
            self.release.set()
            tty.wait_frame("answers Branch · 1 answer")
            self.assert_retired(tty)
            tty.wait("Done ✓")
            tty.until(lambda: len(self.roots) == 3, "answer delivered to provider")
            self.assertEqual(content(self.roots[-1]).count("main (Main)"), 1)

        session, = (self.agent / "sessions").rglob("*.jsonl")
        with self.terminal("--approve", "--session", str(session), columns=38, rows=24) as tty:
            tty.wait_frame("answers Branch · 1 answer")
            self.assert_retired(tty)

    def test_later_keeps_the_live_draft_and_await_can_take_the_answer(self):
        self.scripts = [("ask_user_async", asynchronous()), followup("await")]
        with self.terminal("--approve", "--no-session") as tty:
            tty.send("start\r")
            tty.wait_frame("Which branch?")
            tty.until(lambda: len(self.roots) == 2, "await request")
            tty.send("2")
            tty.wait_frame("Enter sends #2")
            tty.send("b")
            tty.wait_frame("+O Resume")
            tty.send("/ask-user\r")
            tty.wait_frame("Enter sends #2")
            tty.send("\r")
            tty.wait_frame("Done ✓")
            self.assert_retired(tty)
            self.assertNotIn("answers Branch", tty.painted_rows())
            self.assertIn("delivery status waiter", content(self.roots[-1]))
            self.assertEqual(content(self.roots[-1]).count("dev (Dev)"), 1)

    def test_one_answer_does_not_retire_a_second_request_with_the_same_title(self):
        self.scripts = [
            ("ask_user_async", asynchronous()),
            ("ask_user_async", asynchronous(question(key="target", prompt="Which target?"))),
        ]
        with self.terminal("--approve", "--no-session", columns=104, rows=36) as tty:
            tty.send("start\r")
            tty.wait("Which branch?")
            tty.wait_frame("1 queued")
            tty.send("1\r")
            tty.wait_frame("Which target?")
            self.assert_retired(tty)
            tty.send("b")
            tty.wait_frame("+O Resume")
            tty.send("/ask-user\r")
            tty.wait_frame("Which target?")
            tty.send("2\r")
            tty.until(lambda: "dev (Dev)" in content(self.roots[-1]), "second answer")
            tty.until(lambda: tty.painted_rows().count("answers Branch · 1 answer") == 2,
                      "separate deliveries")
            self.assert_retired(tty)
            self.assertNotIn("Queued until", tty.painted_rows())
