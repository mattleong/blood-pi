"""Drive the native questionnaire in the same terminal as a streaming session."""
import json
import re
import os
import select
import signal
from pathlib import Path
import threading
import time
import unittest

import terminal
from interaction import click, label_cell, row_of
from questionnaires import question, request, asynchronous
from subagents import Tree, content, tools


def followup(action):
    def answer(_server, req):
        receipt = next(m["content"] for m in req["messages"] if m["role"] == "tool")
        rid = re.search(r"Request (\S+) ·", receipt)[1]
        return "ask_user_async_control", {"action": action, "requestId": rid}
    return answer


class QuestionUI(Tree):
    terminal = terminal.TerminalTests.terminal

    def test_description_and_gap_clicks_after_resize_and_hide(self):
        retry = question(key="retry", title="Retry policy", prompt="Which failures should we retry?", choices=[
            dict(value="transient", label="Transient errors", description="Retry timeouts and 5xx responses."),
            dict(value="network", label="Network errors only", description="Stop on any HTTP response."),
            dict(value="never", label="Never retry", description="Return the first error to the caller."),
        ])
        self.scripts = [("ask_user", request(retry))]
        with self.terminal("--no-session", "--approve", columns=104, rows=28) as tty:
            tty.send("choose\r")
            tty.wait_frame("Enter sends #1    Esc cancel   ? more")
            self.assertNotIn("tap to focus", tty.painted_rows())
            self.assertEqual(row_of(tty, "Enter sends #1"), row_of(tty, "Custom answer   n Note   b later") + 2)
            first = row_of(tty, "Retry timeouts")
            second = row_of(tty, "Network errors only")
            self.assertEqual(second, first + 2)
            self.assertEqual(label_cell(tty, "Retry timeouts"), (28, first))
            self.assertEqual(label_cell(tty, "Stop on any HTTP"), (28, second))
            self.assertEqual(label_cell(tty, "Return the first"), (28, second + 2))
            tty.send(click(91, second) + click(31, second))
            tty.wait_frame("Enter sends #2    Esc cancel   ? more")
            tty.send("k")
            tty.wait_frame("Enter sends #1    Esc cancel   ? more")
            tty.send("j")
            tty.wait("› 2. Network errors only")
            tty.wait("Enter sends #2    Esc cancel   ? more")
            tty.send("k")
            tty.wait("› 1. Transient errors")
            tty.wait("Enter sends #1")
            tty.send("b")
            tty.wait("+O Resume")
            tty.send("/ask-user\r")
            tty.wait("› 1. Transient errors")
            tty.resize(38, 24)
            tty.wait_frame("Enter sends #1    Esc cancel   ? more")
            guide = row_of(tty, "Esc cancel   ? more")
            self.assertNotIn("tap to focus", tty.painted_rows())
            self.assertEqual(guide, row_of(tty, "Custom answer   n Note   b later") + 2)
            network = row_of(tty, "2. Network errors only")
            self.assertEqual(network, row_of(tty, "Retry timeouts") + 2)
            self.assertEqual(row_of(tty, "Stop on any HTTP response."), network + 1)
            self.assertEqual(row_of(tty, "3. Never retry"), network + 3)
            self.assertEqual(row_of(tty, "to the caller."), network + 5)
            tty.send(click(8, network))
            tty.wait_frame("Enter sends #2    Esc cancel   ? more")
            self.assertEqual(row_of(tty, "› 2. Network errors only"), network)
            self.assertEqual(row_of(tty, "Esc cancel   ? more"), guide)
            tty.send(click(35, guide))
            tty.wait_frame("Enter sends #2      Esc back   ? less")
            tty.wait("1–3 or tap to focus        j ↓  k ↑")
            tty.wait("/ask-user resumes this question")
            self.assertEqual(row_of(tty, "Retry policy"), row_of(tty, "Shortcuts"))
            self.assertEqual(row_of(tty, "? less"), guide)
            # Help repaints the divider and guide. Reuse the stable answer
            # rows from the completed narrow frame, then verify a tap there.
            self.assertEqual(row_of(tty, "Retry timeouts", history=True), network - 2)
            y = row_of(tty, "caller.", history=True)
            self.assertEqual(row_of(tty, "Custom answer", history=True), y + 2)
            self.assertEqual(row_of(tty, "n Note", history=True), y + 2)
            self.assertEqual(row_of(tty, "Never retry", history=True), network + 3)
            tty.send(click(8, y))
            tty.wait("› 3. Never retry")
            tty.wait("Enter sends #3      Esc back   ? less")
            self.assertEqual(len(self.roots), 1)
            # A movement hint has no target. Confirm must still use the
            # answer focused by tapping the description, even after Esc
            # closes the guide.
            tty.send(click(8, y + 1) + "\x1b")
            tty.wait("Enter sends #3    Esc cancel   ? more")
            self.assertEqual(len(self.roots), 1)
            tty.send("\r")
            tty.wait("Done ✓")
            self.assertIn("never (Never retry)", content(self.roots[-1]))

    def test_tapping_or_typing_a_number_only_focuses_until_confirmed(self):
        self.scripts = [("ask_user", request())]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("choose\r")
            tty.wait_frame("Enter sends #1    Esc cancel   ? more")
            self.assertNotIn("tap to focus", tty.painted_rows())
            position = row_of(tty, "2. Dev")
            preview = row_of(tty, "#1 Preview only")
            later = label_cell(tty, "b later")
            self.assertEqual(later, (31, row_of(tty, "Enter sends #1") - 2))
            self.assertEqual(later[1], preview + 2)
            # The blank before confirmation and the outer margin are inert.
            tty.send(click(later[0], later[1] + 1) + click(38, later[1])
                     + click(*label_cell(tty, "2. Dev")))
            tty.wait_frame("Enter sends #2    Esc cancel   ? more")
            self.assertEqual(row_of(tty, "› 2. Dev"), position)
            self.assertEqual(row_of(tty, "#2 No preview for this choice"), preview)
            # Neither a second tap nor a repeated digit can send. Neither
            # irreversible keyboard label is a click target.
            tty.send(click(*label_cell(tty, "2. Dev")) + click(*label_cell(tty, "Enter sends #2"))
                     + click(*label_cell(tty, "Esc cancel")) + "2211")
            tty.wait_frame("Enter sends #1    Esc cancel   ? more")
            self.assertEqual(row_of(tty, "2. Dev"), position)
            self.assertEqual(row_of(tty, "#1 Preview only"), preview)
            self.assertEqual(len(self.roots), 1)
            tty.send("\r")
            tty.wait("Done ✓")
            self.assertEqual(len(self.roots), 2)
            self.assertIn("main (Main)", content(self.roots[-1]))

    def test_phone_send_hints_respect_remapped_confirmation_and_digit_navigation(self):
        (self.agent / "keybindings.json").write_text(json.dumps({
            "tui.select.confirm": "ctrl+y", "tui.select.down": "2",
        }))
        self.scripts = [("ask_user", request())]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("choose\r")
            tty.wait_frame("Ctrl+Y sends #1   Esc cancel   ? more")
            tty.send("?")
            tty.wait_frame("1 or tap to focus")
            self.assertNotIn("1–2 or tap", tty.painted_rows())
            tty.send("?")
            tty.wait_frame("Ctrl+Y sends #1   Esc cancel   ? more")
            tty.send("\r2")
            tty.wait_frame("Ctrl+Y sends #2   Esc cancel   ? more")
            tty.wait("› 2. Dev")
            self.assertEqual(len(self.roots), 1)
            tty.send("\x19")
            tty.wait("Done ✓")
            self.assertIn("dev (Dev)", content(self.roots[-1]))

    def test_phone_note_tap_keeps_preview_selection_and_cannot_send_an_answer(self):
        self.scripts = [("ask_user", request())]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("choose\r")
            tty.wait("Preview only  Main branch")
            self.assertEqual(row_of(tty, "Preview only"), row_of(tty, "Experiment") + 1)
            actions = row_of(tty, "Custom answer")
            self.assertEqual(label_cell(tty, "n Note"), (22, actions))
            self.assertEqual(label_cell(tty, "b later"), (31, actions))
            tty.send(click(22, actions))
            tty.wait("Note for Branch")
            tty.send("Keep this checkout\r")
            tty.wait("Edit note — Keep this checkout")
            tty.wait("› 1. Main")
            tty.send(click(*label_cell(tty, "b later")))
            tty.wait("+O Resume")
            tty.send("/ask-user\r")
            tty.wait("Edit note — Keep this checkout")
            tty.wait("Preview only  Main branch")
            self.assertEqual(len(self.roots), 1)
            tty.send("\r")
            tty.wait("Done ✓")
            self.assertIn("main (Main)", content(self.roots[-1]))
            self.assertIn("Note: Keep this checkout", content(self.roots[-1]))
            result = next(m["content"] for m in self.roots[-1]["messages"] if m["role"] == "tool")
            self.assertNotIn("Main branch", result)

    def test_compact_custom_reply_and_note_stay_in_place_in_help(self):
        self.scripts = [("ask_user", request())]
        with self.terminal("--no-session", "--approve", columns=38, rows=24) as tty:
            tty.send("choose\r")
            tty.wait_frame("Enter sends #1    Esc cancel   ? more")
            actions = row_of(tty, "Custom answer   n Note   b later")
            tty.send(click(9, actions))
            tty.wait_frame("Enter write")
            self.assertEqual(row_of(tty, "› ✎  Custom answer"), actions)
            tty.send("?")
            tty.wait_frame("Esc back   ? less")
            self.assertEqual(row_of(tty, "j ↓  k ↑"), actions - 1)
            self.assertEqual(row_of(tty, "/ask-user resumes"), actions + 1)
            tty.send(click(24, actions))
            tty.wait("Note for Branch")
            tty.send("Check both branches\r")
            tty.wait("Edit note — Check both branches")
            self.assertEqual(len(self.roots), 1)
            tty.send("\r")
            tty.wait("Enter send answer")
            tty.send("Use a worktree\r")
            tty.wait("Done ✓")
            self.assertIn("Use a worktree", content(self.roots[-1]))
            self.assertIn("Note: Check both branches", content(self.roots[-1]))

    def test_wide_form_tap_targets_preserve_notes_and_only_the_keyboard_can_send(self):
        self.scripts = [("ask_user", request())]
        with self.terminal("--no-session", "--approve", columns=104, rows=28) as tty:
            tty.send("choose\r")
            tty.wait("#1 Preview only  Main branch")
            self.assertEqual(row_of(tty, "Custom answer"), row_of(tty, "n Note"))
            send = label_cell(tty, "Enter sends #1")
            cancel = label_cell(tty, "Esc cancel")
            note = label_cell(tty, "n Note")
            tty.send(click(*send) + click(*cancel) + click(*note))
            tty.wait("Enter save note")
            back = label_cell(tty, "Esc back")
            tty.send("Use this branch")
            tty.wait("Use this branch")
            tty.send(click(*back))
            tty.wait("Resume note — Use this branch")
            tty.wait("Enter select")
            self.assertEqual(len(self.roots), 1)
            tty.send(click(*label_cell(tty, "[n] Resume note")))
            tty.wait("Enter save note")
            tty.send("\r")
            tty.wait("Edit note — Use this branch")
            tty.wait("Enter sends #1   j/k, 1–2 or tap to focus")
            self.assertEqual(len(self.roots), 1)
            tty.send("\r")
            tty.wait("Done ✓")
            self.assertIn("main (Main)", content(self.roots[-1]))
            self.assertIn("Note: Use this branch", content(self.roots[-1]))

    def test_rex_status_question_and_unblock(self):
        self.scripts = [("ask_user", request())]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("\x1b]7501;?\x1b\\")
            tty.wait("7501;state=idle")
            tty.send("choose\r")
            tty.wait("7501;state=blocked:app=vamp:kind=question")
            tty.wait("Which branch?")
            tty.send("2\r")
            tty.wait("7501;state=working")
            tty.wait("7501;state=done")
        self.assertEqual(tty.log.count(b"7501;state=blocked"), 1)

    def test_choice_note_hide_and_resume_while_blocked(self):
        self.scripts = [("ask_user", request(askedBy="Designer"))]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("choose\r")
            tty.wait("Which branch?")
            tty.wait("Designer asks")
            tty.wait("#1 Preview only  Main branch")
            for columns, rows in ((180, 56), (57, 46)):
                tty.resize(columns, rows)
                tty.wait_frame("#1 Preview only  Main branch")
                self.assertEqual(row_of(tty, "› 1. Main"), row_of(tty, "The default"))
                self.assertEqual(row_of(tty, "2. Dev"), row_of(tty, "Experiment"))
                self.assertEqual(row_of(tty, "Custom answer"), row_of(tty, "#1 Preview only") + 2)
                self.assertIn("? Branch · Designer asks", tty.painted_rows())
            tty.send("n")
            tty.wait("Note for Branch")
            tty.send("preserve changes\r")
            tty.wait("Edit note — preserve changes")
            tty.send("b")
            tty.wait("+O Resume")
            tty.send("/ask-user\r")
            tty.wait("Edit note — preserve changes")
            tty.send("2\r")
            tty.wait("Done ✓")
            self.assertIn("dev (Dev)", content(self.roots[-1]))
            self.assertIn("Note: preserve changes", content(self.roots[-1]))

    def test_reload_removes_hidden_questions_when_the_owner_is_disabled(self):
        self.scripts = [("ask_user_async", asynchronous(question("text", "subject",
                         title="Subject", prompt="Write subject")))]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("start\r")
            tty.wait("Write subject")
            tty.send("Unsubmitted draft")
            tty.wait("Unsubmitted draft")
            tty.send("\x1b")
            tty.wait("Resume answer")
            tty.send("b")
            tty.wait("+O Resume")
            self.settings({"vampyre": {"plugins": {"ask-user": False}}})
            tty.send("/reload\r")
            tty.wait("Reloaded")
            tty.send("/activity\r")
            tty.wait("No session activity.")
            tty.send("q")
            tty.wait("Done ✓")
            self.settings({})
            tty.send("/reload\r")
            tty.wait("Reloaded")
            tty.send("/ask-user\r")
            tty.wait("No hidden questionnaire")
        self.assertNotIn("Unsubmitted draft", json.dumps(self.roots))

    def test_async_queue_and_activity_resume(self):
        self.scripts = [
            ("ask_user_async", asynchronous(question("text", "first", title="Subject", prompt="Write subject"))),
            ("ask_user_async", asynchronous(question("text", "second", title="Body", prompt="Write body"))),
        ]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("start\r")
            tty.wait("Write subject")
            tty.wait("1 queued")
            tty.send("Important draft")
            tty.wait("Important draft")
            tty.send("\x1b")
            tty.wait("Resume answer")
            tty.send("?")
            tty.wait("b later, then /activity for queue")
            tty.send("b")
            tty.wait("+O Resume")
            tty.send("/activity\r")
            tty.wait("Activity")
            tty.wait("queued")
            tty.send("u")
            tty.wait("Write subject")
            tty.send("\r")
            tty.wait("Important draft")
            tty.send("\r")
            tty.wait("Write body")
            tty.send("Text body\r")
            tty.wait("Text body")
            tty.wait("Done ✓")
            # The second response must also reach the model, once.
            deadline = time.monotonic() + 3
            while "Text body" not in content(self.roots[-1]) and time.monotonic() < deadline:
                if select.select([tty.fd], [], [], .02)[0]:
                    tty.log += os.read(tty.fd, 65536)
            history = content(self.roots[-1])
            self.assertEqual(history.count("- first: Important draft"), 1)
            self.assertEqual(history.count("- second: Text body"), 1)

    def test_custom_answer_and_note_drafts_survive_hide_independently(self):
        self.scripts = [("ask_user", request())]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("ask\r")
            tty.wait("Which branch?")
            tty.send("jj\rfeature/a")
            tty.wait("feature/a")
            tty.send("\x1b")
            tty.wait("Resume custom answer")
            tty.send("nkeep tests")
            tty.wait("keep tests")
            tty.send("\x1b")
            tty.wait("Resume note")
            tty.send("b")
            tty.wait("+O Resume")
            tty.send("/ask-user\r")
            tty.wait("Resume note")
            tty.wait("Resume custom answer")
            tty.send("\r")
            tty.wait("feature/a")
            tty.send("bc\r")
            tty.wait("Save your note before submitting.")
            tty.wait("keep tests")
            self.assertEqual(len(self.roots), 1)
            tty.send(" green\r")
            tty.wait("Edit note — keep tests green")
            tty.send("\r")
            tty.wait("feature/abc")
            tty.send("\r")
            tty.wait("Done ✓")
        body = content(self.roots[-1])
        self.assertEqual(body.count("feature/abc"), 1)
        self.assertEqual(body.count("Note: keep tests green"), 1)

    def test_review_never_submits_stale_text_or_cleared_note(self):
        self.scripts = [("ask_user", request(
            question("text", "why", title="Reason", prompt="Why?"), question()))]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("ask\r")
            tty.wait("Why?")
            tty.send("stale\r")
            tty.wait("Which branch?")
            tty.send("nold note\r")
            tty.wait("Edit note — old note")
            tty.send("1\r")
            tty.wait("Submit answers")
            tty.send("h")
            tty.wait("Which branch?")
            tty.send("n\x15")
            tty.wait("0 / 2,000")
            tty.send("\x1b")
            tty.wait("Resume note")
            tty.send("h\r\x15fresh")
            tty.wait("fresh")
            tty.send("\x1b")
            tty.wait("Resume answer")
            tty.send("h")
            tty.wait("Answer next question")
            tty.wait("Draft — fresh")
            tty.wait("Note draft")
            tty.send("\r")
            tty.wait("Finish your answer before submitting.")
            self.assertEqual(len(self.roots), 1)
            tty.send(" decision\rl")
            tty.wait("Answer next question")
            tty.send("\r")
            tty.wait("Save your note before submitting.")
            tty.wait("0 / 2,000")
            self.assertEqual(len(self.roots), 1)
            tty.send("\rl")
            tty.wait("Submit answers")
            tty.send("\r")
            tty.wait("Done ✓")
        body = content(self.roots[-1])
        self.assertIn("fresh decision", body)
        self.assertIn("main (Main)", body)
        self.assertNotIn("stale", body)
        self.assertNotIn("old note", body)

    def test_text_external_editor_multiple_review(self):
        editor = self.dir / "my-editor"
        editor.write_text('#!/bin/sh\nprintf "external b123" > "$1"\n')
        editor.chmod(0o700)
        self.env["VISUAL"] = str(editor)
        self.scripts = [("ask_user", request(question("text", "why"), question("multiple", "what")))]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("ask\r")
            tty.wait("0 / 4,000 characters")
            tty.send("\x07")
            tty.wait("external b123")
            tty.send("\r")
            tty.wait("0 selected")
            tty.send("2 1 ")
            tty.wait("2 selected")
            tty.send("jjj\r")
            tty.wait("Submit answers")
            tty.send("\r")
            tty.wait("Done ✓")
            text = content(self.roots[-1])
            self.assertIn("external b123", text)
            self.assertIn("main (Main), dev (Dev)", text)

    def test_editor_failure_preserves_draft_and_cleans_backup(self):
        editor = self.dir / "failing-editor"
        editor.write_text('#!/bin/sh\ncp "$1" "$1~"\nprintf "%s" "$1" > "$HOME/path"\n'
                          'printf "rejected text" > "$1"\nexit 3\n')
        editor.chmod(0o700)
        self.env["VISUAL"] = str(editor)
        self.scripts = [("ask_user", request(question("text")))]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("ask\r")
            tty.wait("0 / 4,000")
            tty.send("preserve\x07")
            tty.wait("External editor exited with status 3.")
            self.assertNotIn(b"rejected text", tty.log)
            self.assertFalse(Path((self.home / "path").read_text()).parent.exists())
            tty.send(" it\r")
            tty.wait("Done ✓")
            self.assertIn("preserve it", content(self.roots[-1]))

    def test_editor_interrupted_and_reaped_before_terminal_shutdown(self):
        editor = self.dir / "hanging-editor"
        editor.write_text('#!/bin/sh\ntrap "" INT TERM\nprintf "%s %s" "$$" "$1" > "$HOME/path"\n'
                          'echo "fixture editor ready"\nexec /bin/sleep 10\n')
        editor.chmod(0o700)
        self.env["VISUAL"] = str(editor)
        self.scripts = [("ask_user", request(question("text")))]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("ask\r")
            tty.wait("0 / 4,000")
            tty.send("draft\x07")
            tty.wait("fixture editor ready")
            pid, path = (self.home / "path").read_text().split(" ", 1)
            self.assertEqual(Path(path).read_text(), "draft")
            tty.proc.send_signal(signal.SIGINT)
            tty.wait("External editor was interrupted.")
            self.assertFalse(Path(path).parent.exists())
            with self.assertRaises(ProcessLookupError):
                os.kill(int(pid), 0)
            tty.send("\x07")
            tty.wait("fixture editor ready")
            pid, path = (self.home / "path").read_text().split(" ", 1)
            self.assertEqual(Path(path).read_text(), "draft")
            tty.proc.terminate()
            tty.shutdown()
        self.assertFalse(Path(path).parent.exists())
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pid), 0)

    def test_async_admission_while_busy_and_delivery(self):
        arrived = threading.Event()
        delivered = threading.Event()
        def independent(_peer, req):
            arrived.set()
            self.release.wait(4)
        def receipt(_peer, req):
            delivered.set()
        self.scripts = [("ask_user_async", asynchronous()), independent, receipt]
        with self.terminal("--approve") as tty:
            tty.send("start\r")
            tty.wait_frame("Which branch?")
            # The preview can exceed a macOS PTY buffer. Drain rendering
            # like a terminal, without sending an answer or extending the wait.
            tty.until(arrived.is_set, "next request before answering", timeout=2)
            self.assertIn("ask_user_async_control", tools(self.roots[0]))
            self.assertIn("delivery status pending", content(self.roots[1]))
            tty.send("1\r")
            # The admission heading can stay on its original row. After
            # the form closes, inspect the full screen including retained rows.
            tty.wait_frame("Waiting for model", 2)
            pending = tty.painted_rows()
            self.assertIn("ⓘ ask user Branch", pending)
            self.assertNotIn("Which branch?", pending)
            self.assertNotIn("answers Branch · 1 answer", pending)
            self.assertFalse(delivered.is_set())
            self.release.set()
            tty.wait_frame("answers Branch · 1 answer")
            self.assertTrue(delivered.wait(2))
            tty.wait("Done ✓")
            self.assertIn("main (Main)", content(self.roots[-1]))
        file, = list((self.agent / "sessions").rglob("*.jsonl"))
        rows = [json.loads(line) for line in file.read_text().splitlines()]
        receipt, = [r for r in rows if r.get("customType") == "pi-ask-user-async-delivery"]
        notice, = [r for r in rows if r.get("customType") == "pi-ask-user-async-answer"]
        self.assertEqual(receipt["data"]["deliveryId"], notice["details"]["deliveryId"])
        self.assertEqual(receipt["data"]["generation"], notice["details"]["generation"])

    def test_async_answer_after_interrupt(self):
        arrived = threading.Event()
        def independent(_peer, req):
            arrived.set()
            self.release.wait(4)
        self.scripts = [("ask_user_async", asynchronous()), independent]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("start\r")
            tty.wait("Which branch?")
            tty.until(arrived.is_set, "next request before interrupt", timeout=2)
            tty.send("b")
            tty.wait("+O Resume")
            tty.send("\x1b[27u\x1b[27u")
            tty.wait("Aborted", 3)
            self.release.set()
            tty.send("/ask-user\r")
            tty.wait("Which branch?")
            tty.send("1\r")
            tty.wait("Done ✓")
            self.assertEqual(content(self.roots[-1]).count("main (Main)"), 1)

    def test_activity_cancel_requires_confirmation(self):
        self.scripts = [("ask_user", request())]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("start\r")
            tty.wait("Which branch?")
            tty.send("b")
            tty.wait("+O Resume")
            tty.send("/activity\r")
            tty.wait("Activity")
            tty.send("x")
            tty.wait("discard its draft")
            tty.send("nx")
            tty.wait("discard its draft")
            tty.send("y")
            tty.wait("Questionnaire cancelled")
            tty.send("q")
            tty.wait("Done ✓")
            self.assertIn("cancelled", content(self.roots[-1]))

    def test_type_long_answer_in_a_single_burst(self):
        self.scripts = [("ask_user", request(question("text", "description")))]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("start\r")
            tty.wait("0 / 4,000 characters")
            text = "review the pending files " * 30 + "and test"
            tty.send(text + "\r")
            tty.wait("Done ✓", 3)
            self.assertIn(text, content(self.roots[-1]))

    def test_async_await_takes_receipt(self):
        self.scripts = [("ask_user_async", asynchronous()), followup("await")]
        with self.terminal("--no-session", "--approve") as tty:
            tty.send("start\r")
            tty.wait("Which branch?")
            time.sleep(.15)
            tty.send("2\r")
            tty.wait("Done ✓")
            self.assertEqual(len(self.roots), 3)
            body = content(self.roots[2])
            self.assertEqual(body.count("dev (Dev)"), 1)
            self.assertIn("delivery status waiter", body)

    def test_cancel_from_script_does_not_leave_visible_form(self):
        self.scripts = [("codemode", {"code": """
          const req = await tools.ask_user_async(%s)
          const requestId=req.request.requestId
          const answers = await tools.ask_user_async_control({action:"status"})
          let denied=false
          try { await tools.ask_user_async_control({action:"await",requestId}) } catch {denied=true}
          const cancel = await tools.ask_user_async_control({action:"cancel",requestId})
          return [answers.requests[0].status, denied, cancel.requests[0].status]
        """ % json.dumps(asynchronous())})]
        with self.terminal("--no-session", "--approve", "--tools", "+codemode") as tty:
            tty.send("try\r")
            tty.wait("Which branch?")
            tty.wait("Done ✓")
            body = self.roots[-1]["messages"]
            responses = [m["content"] for m in body if m["role"] == "tool"]
            self.assertIn('["pending",true,"cancelled"]', responses[-1])


if __name__ == "__main__":
    unittest.main()
