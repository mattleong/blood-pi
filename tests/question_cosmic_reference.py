"""Run the same native dialog exchange with both RPC hosts on loopback."""
import json
import os
import re
import sys
import time
from pathlib import Path
import unittest

from cli import BIN, ROOT
import questionnaires
from questionnaires import asynchronous, question, request

sys.path.insert(0, str(ROOT / 'bench'))
import pty_session
sys.path.pop(0)


def dialogs():
    multi = question("multiple", "bases")
    text = question("text", "reason", choices=[])
    titled = question("multiple", title="A question with a VERY long description", prompt="Tab\tthen\nnewline")
    titled["choices"][0].update(label="a\tone", description="Part 1\nPart 2")
    titled["choices"][1]["preview"] = "\x1b[30mTabbed\t\x1b[0m\n" + "b" * 660
    duplicates = [dict(value="x", label=item, description="hi") for item in ("One", "Two")]
    # Integers are option indices and None dismisses the current dialog.
    return [
        ("single", request(), [0, 0, 0]),
        ("edit", request(question(), multi, text, askedBy="Steve"),
         [1, 1, " active branch ", 0, "1,apple", "2,1,2", 0, " ", "👌" * 2001, " do this last ",
          0, 1, 2, " custom ", 0, 0]),
        ("cancel", request(askedBy=" "), [2, None, 0, 0, 2]),
        ("numbers", request(multi), [0, None, 0, ".", "3", "1. 2. 1.", 1, None, 1, "", 0]),
        ("controls", request(question("text", title="Long\nTitle", prompt="Choose\nthis"), askedBy="  Ask\nName  "),
         ["a\nb\tokay", 1, "c\nd", 1, "new", 1, "edited", 0]),
        ("preview", request(titled, askedBy="A" * 63),
         [1, None, 0, "0 broken", "00000000000000000000000001", 0, 0]),
        ("large", request(titled), [0, "18446744073709551616", "1", 1, "0" * 2001, "My note", 0]),
        ("wide", request(question("text", title="🔥" * 23, prompt="Name\tplus \x1bPdo not show\x1b\\")),
         ["\t\n  ", "Okay\tß  ", 1, "Note\t\t", 0]),
        ("invalid", request(question(title=" ")), []),
        ("duplicate", request(question(choices=duplicates)), []),
        ("anonymous", request(text, askedBy=None), ["v", 0, 0]),
    ]


@unittest.skipUnless(os.environ.get("VAMPYRE_REFERENCE_BINARY") and os.environ.get("VAMPYRE_COSMIC_REFERENCE_DIR"),
                     "set VAMPYRE_REFERENCE_BINARY and VAMPYRE_COSMIC_REFERENCE_DIR for the questionnaire oracle")
class DialogReference(unittest.TestCase):
    def exchange(self, harness, rpc, label, arguments, replies):
        harness.scripts.append(("ask_user", arguments))
        rpc.call("prompt", message=label)
        trace = []
        while True:
            item = rpc.until(lambda e: e["type"] in ("extension_ui_request", "tool_execution_end", "agent_settled"))
            if item["type"] == "agent_settled":
                self.assertFalse(replies, label)
                self.assertEqual(sum("result" in e for e in trace), 1, label)
                return trace
            if item["type"] == "tool_execution_end":
                self.assertEqual(item["toolName"], "ask_user")
                trace.append(dict(isError=item["isError"], result=item["result"]))
                continue
            trace.append({k: v for k, v in item.items() if k != "id"})
            if item["method"] == "notify":
                continue
            self.assertTrue(replies, (label, item))
            reply = replies.pop(0)
            if reply is None:
                rpc.send("extension_ui_response", id=item["id"], cancelled=True)
            else:
                value = item["options"][reply] if isinstance(reply, int) else reply
                rpc.send("extension_ui_response", id=item["id"], value=value)

    def play(self, executable, extensions):
        harness = questionnaires.Questions()
        harness.setUp()
        try:
            harness.settings({"extensions": extensions, "retry": {"enabled": False}})
            results = {}
            with harness.rpc("--no-session", executable=executable) as rpc:
                rpc.send("get_state")
                rpc.until(lambda e: e.get("command") == "get_state", timeout=25)
                for args in ("", " help", " foo   extra", " status", " z" + "y" * 29):
                    pos = len(rpc.events)
                    rpc.call("prompt", message="/ask-user" + args)
                    results["command" + args] = [(e["message"], e["notifyType"]) for e in rpc.events[pos:]
                                                  if e.get("method") == "notify"]
                self.assertFalse(harness.requests)
                for name, arguments, replies in dialogs():
                    results[name] = self.exchange(harness, rpc, name, arguments, replies)
            return results
        finally:
            harness.doCleanups()

    def test_rpc_prompts_answers_dismissals_and_validation(self):
        extension = Path(os.environ["VAMPYRE_COSMIC_REFERENCE_DIR"]) / "packages/pi-ask-user/index.ts"
        expected = self.play(os.environ["VAMPYRE_REFERENCE_BINARY"], [str(extension)])
        observed = self.play(BIN, [])
        self.assertEqual(observed.keys(), expected.keys())
        for name, trace in expected.items():
            with self.subTest(case=name):
                self.assertEqual(observed[name], trace)


    @staticmethod
    def sequences():
        control = "ask_user_async_control"
        status = control, dict(action="status")
        start = "ask_user_async", asynchronous()

        def refer(action, index):
            def step(_peer, request):
                tools = (m["content"] for m in request["messages"] if m["role"] == "tool")
                found = dict.fromkeys(rid for text in tools for rid in re.findall(r"Request (\S+) ·", text))
                return control, dict(action=action, requestId=list(found)[index])
            return step

        invalid = [(control, dict(action=action)) for action in ("await", "cancel")]
        invalid.extend([
            (control, dict(action="status", requestId="   ")),
            ("ask_user_async", dict(asynchronous(), blockedWork="   ")),
            ("ask_user_async", dict(asynchronous(), independentWork="👌" * 370)),
            ("ask_user_async", dict(asynchronous(), independentWork="👌" * 5)),
            refer("cancel", 0), status,
        ])
        yield "validation", invalid, None
        replies = [status]
        replies.extend((control, dict(action=action, requestId="missing")) for action in ("await", "cancel", "status"))
        replies.extend([
            start, ("ask_user_async", asynchronous(question("text", "version", prompt="Choose version"))),
            status, refer("cancel", 1), status, refer("status", 1), refer("await", 0),
            status, refer("status", 0), refer("await", 0), refer("cancel", 0),
        ])
        yield "ownership", replies, 11
        yield "automatic", [start, None, status, refer("status", 0)], 2
        # The full queue must stay full after canceling the second ticket.
        queue = [start] * 16 + [refer("cancel", 1), start]
        queue.extend(refer("cancel", i) for i in range(16))
        yield "capacity", queue + [status], None

    def interact(self, binary, extensions, steps, wait_at):
        harness = questionnaires.Questions()
        harness.setUp()
        try:
            harness.env.update(TERM="xterm-256color", LANG="en_US.UTF-8")
            harness.settings({"extensions": extensions, "retry": {"enabled": False}})
            harness.scripts = list(steps)
            with pty_session.terminal(binary, harness.cwd, harness.env, size=(115, 52)) as tty:
                # Pi may paint the model picker before its command handlers attach.
                if extensions:
                    tty.drain(.75)
                tty.send(b"check\r")
                end = time.monotonic() + 30
                shown = bytearray()
                while len(harness.roots) < len(steps) + 1:
                    shown.extend(tty.read(.035))
                    if tty.done or time.monotonic() > end:
                        self.fail(f"Stopped after {len(harness.roots)} calls: {pty_session.ANSI.sub(b'', shown)[-500:]!r}")
                    if not harness.roots and b"Startup is still in progress" in shown:
                        tty.drain(.5)
                        tty.send(b"\r")
                        shown.clear()
                    if wait_at and len(harness.roots) == wait_at:
                        tty.drain(.15)
                        # Cosmic sends immediately. In vamp a number only
                        # focuses that row, so the same answer needs Enter.
                        tty.send(b"2" if extensions else b"2\r")
                        wait_at = None
                self.assertIsNone(wait_at)
                tty.drain(.18)
            self.assertEqual(len(harness.roots), len(steps) + 1)
            session, = (harness.agent / "sessions").rglob("*.jsonl")
            events = [json.loads(line) for line in session.read_text().splitlines()]
            delivered = [e for e in events if e.get("customType", "").startswith("pi-ask-user-async-")]
            if None in steps:
                self.assertEqual([e["customType"] for e in delivered],
                                 ["pi-ask-user-async-delivery", "pi-ask-user-async-answer"])
                self.assertEqual(delivered[0]["data"]["deliveryId"], delivered[1]["details"]["deliveryId"])
            else:
                self.assertFalse(delivered)
            trace = []
            for event in events:
                msg = event.get("message", {})
                if msg.get("role") == "toolResult":
                    trace.append({key: msg.get(key) for key in ("toolName", "isError", "content", "details")})
            self.assertEqual(len(trace), sum(step is not None for step in steps))
            trace.extend({k: v for k, v in e.items() if k not in ("id", "parentId", "timestamp")} for e in delivered)
            # Keep the ordinal and delivery suffix intact.
            return json.loads(re.sub(r"[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}", "generation", json.dumps(trace)))
        finally:
            harness.doCleanups()

    def test_terminal_admission_retention_waiter_claim_and_cancellation(self):
        extension = Path(os.environ["VAMPYRE_COSMIC_REFERENCE_DIR"]) / "packages/pi-ask-user/index.ts"
        for name, steps, wait_at in self.sequences():
            with self.subTest(case=name):
                expected = self.interact(os.environ["VAMPYRE_REFERENCE_BINARY"], [str(extension)], steps, wait_at)
                actual = self.interact(BIN, [], steps, wait_at)
                self.assertEqual(len(actual), len(expected))
                for index, (seen, wanted) in enumerate(zip(actual, expected)):
                    self.assertEqual(seen, wanted, (name, index))

    @staticmethod
    def dock(screen):
        rows = []
        for _, line in sorted(screen.items()):
            if line == "Test agent asks":
                rows = [line]
            elif rows:
                if line:
                    rows.append(line)
                # A diff frame can omit the unchanged bottom rule. The last
                # shortcut is present even when the busy row is hidden.
                if line.lower().endswith(("? more", "? less", "editor · esc back", "editor esc back")):
                    return rows
        return []

    def terminal_answers(self, binary, extensions, width):
        import terminal
        import preview_cosmic_reference
        h = questionnaires.Questions()
        h.setUp()
        try:
            h.env.update(TERM="xterm-256color", LANG="en_US.UTF-8")
            h.settings({"extensions": extensions, "retry": {"enabled": False}})
            branch = question()
            branch["choices"][0]["preview"] = "**Use main**\n\n- Check alerts\n- Triage\n\n```sh\ngit status\n```"
            branch["choices"][1]["preview"] = "**Use test**\n\nRun the suite"
            scope = question("multiple", "scope", title="Scope", prompt="Where do we test?")
            message = question("text", "msg", title="Message", prompt="Write a message.")
            h.scripts = [("ask_user", request(branch, scope, message, askedBy="Test agent"))]
            rendered = []
            screen = {}
            with pty_session.terminal(binary, h.cwd, h.env, size=(width, 46)) as tty:
                if extensions:
                    tty.drain(.8)
                for keys, expected in [
                    (b"check\r", "Use main"), (b"j", "Use test"),
                    (b"?", "? Less" if extensions else "? less"),
                    (b"?", "? More") if extensions else (b"\x1b", "? more"),
                    (b"n", "Note for Branch"),
                    (b"my note", "7 / 2,000"), (b"\r", "Edit note"),
                    # Preserve the original Cosmic keystrokes. In vamp use
                    # Enter to commit the branch and Space to toggle each
                    # focused scope. Compare every resulting frame and the
                    # complete submitted answers as before.
                    (b"1" if extensions else b"1\r", "0 selected"),
                    (b"2" if extensions else b"2 ", "1 selected"),
                    (b"1" if extensions else b"1 ", "2 selected"),
                    (b"\t", "0 / 4,000"), (b"bq23 ship this", "14 / 4,000"), (b"\r", "Submit answers")
                ]:
                    tty.send(keys)
                    deadline = time.monotonic() + 6
                    while time.monotonic() < deadline:
                        _, frame = tty.frames(pty_session.END, timeout=6)
                        parts = preview_cosmic_reference.ROW.split(frame)
                        for n, value in zip(parts[1::2], parts[2::2]):
                            plain = " ".join(terminal.CONTROL.sub(b"", value).decode().split())
                            screen[int(n)] = re.sub("─{5,}", "----", plain)
                        dock = self.dock(screen)
                        if any(expected in line for line in dock):
                            rendered.append(dock)
                            break
                    else:
                        self.fail(f"missing {expected} in {list(screen.values())!r}")
                tty.send(b"\r")
                end = time.monotonic() + 6
                while len(h.roots) < 2 and time.monotonic() < end:
                    tty.read(.05)
                tty.drain(.15)
            self.assertEqual(len(h.roots), 2)
            session, = (h.agent / "sessions").rglob("*.jsonl")
            messages = (json.loads(line).get("message", {}) for line in session.read_text().splitlines())
            result, = (m for m in messages if m.get("role") == "toolResult")
            return rendered, result["details"]
        finally:
            h.doCleanups()

    def test_live_docked_form_markdown_selection_notes_and_review(self):
        extension = Path(os.environ["VAMPYRE_COSMIC_REFERENCE_DIR"]) / "packages/pi-ask-user/index.ts"
        for width in (57, 180):
            with self.subTest(columns=width):
                expected, submitted = self.terminal_answers(os.environ["VAMPYRE_REFERENCE_BINARY"], [str(extension)], width)
                shown, actual = self.terminal_answers(BIN, [], width)
                self.assertEqual(submitted, actual)
                self.assertEqual(len(expected), len(shown))
                for reference, row in zip(expected, shown):
                    # Direct choices use the menu focus marker, while only
                    # saved selections carry a check. Compare the full text,
                    # ordering and focus after translating the indicators.
                    reference = [re.sub(r"^(› )?\( \) ([1-6]\. )", r"\1\2",
                                        re.sub(r"^(› )?\[x\] ([1-6]\. )", r"\1[✓] \2", s))
                                 for s in reference]
                    # The color renderer uses a language label and a painted
                    # gutter. Keep the language and every source line under test.
                    if "│ ```sh │" in reference:
                        opening = reference.index("│ ```sh │")
                        closing = reference.index("│ ``` │", opening + 1)
                        reference[opening] = "│ sh │"
                        del reference[closing]
                    if "Note for Branch" in reference:
                        reference.insert(reference.index("Note for Branch") + 1, "Which branch?")
                    start = next(i for i, s in enumerate(reference) if s.startswith(("↑↓", "Enter Save")))
                    body = [re.sub(r"Preview (Main|Dev)", r"Preview only · \1", s) for s in reference[:start]]
                    self.assertEqual(body, row[:start])
                    hints = []
                    for hint in reference[start:]:
                        hint = hint.replace("↑↓ Move · ", "").replace("↑↓/j/k", "j/k/↑↓")
                        hint = hint.replace("←→/Tab/⇧Tab/h/l", "h/l/←→/Tab/⇧Tab").replace("←→ Switch", "h/l Switch")
                        for word in ("Move", "Switch", "Note", "Hide", "Back", "Save", "Newline",
                                     "Editor", "Toggle", "Submit", "More", "Less"):
                            hint = hint.replace(" " + word, " " + word.lower())
                        hint = hint.replace(" Choose", " select").replace("b hide", "b later")
                        hint = hint.replace("Esc Cancel", "Esc back" if reference[-1].endswith("? Less") else "Esc cancel")
                        hints.append(hint)
                    # The primary action leads the native guide. Allow the
                    # layout to wrap at whole shortcuts while comparing all
                    # verbs, bindings and the order within the two groups.
                    actions = [part for hint in hints for part in hint.split(" · ")]
                    if reference[-1].endswith("? More"):
                        actions.insert(1, "j/k move")
                        cancel = actions.index("Esc cancel")
                        actions[cancel:cancel + 1] = ["b later", "Esc cancel request"]
                        self.assertEqual(len(row[start:]), 2 if width == 57 else 1)
                    elif reference[-1].endswith("? Less"):
                        actions[0], actions[1] = actions[1], actions[0]
                        # This branch has exactly two choices. Cosmic uses
                        # the digit as selection, vamp uses it for focus.
                        self.assertEqual(actions[0], "Enter/1–2 select")
                        actions[:1] = ["Enter select", "1–2 focus"]
                    elif "Note for Branch" in reference:
                        actions[0] = actions[0].replace("Enter save", "Enter save note")
                    wanted = " ".join(actions).replace("Enter submit", "Enter send answers")
                    wanted = wanted.replace("⇧Enter newline", "Shift+Enter newline").replace("C-g editor", "Ctrl+G editor")
                    self.assertEqual(wanted, " ".join(row[start:]))
