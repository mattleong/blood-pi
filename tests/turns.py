"""Pi's turn, compaction and final-answer boundaries with a local SSE provider."""

import json
from threading import Event
import unittest

from cli import Harness
from fixtures.viewer import transcript
import terminal


class TurnTests(Harness):
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        self.settings({"compaction": {"keepRecentTokens": 1}, "retry": {"enabled": False}})
        self.blocked = Event()
        self.pause_at = -1

    def serve_model(self, peer, request):
        peer.send_response(200)
        peer.send_header("Content-Type", "text/event-stream")
        peer.end_headers()
        if len(self.requests) == self.pause_at:
            peer.chunk({"role": "assistant", "content": ""})
            self.blocked.set()
            self.release.wait(6)
        peer.respond(request, self)

    def start(self, rpc):
        rpc.call("prompt", message="first turn")
        rpc.until(lambda e: e["type"] == "agent_settled")
        self.pause_at = 2

    def test_manual_compact_interrupts_response_and_saves_it_before_summary(self):
        with self.rpc("--no-session") as rpc:
            self.start(rpc)
            rpc.call("prompt", message="interrupted")
            self.assertTrue(self.blocked.wait(3))
            before = len(rpc.events)
            rpc.send("compact", customInstructions="retain the symbol name")
            result = rpc.response("compact")
            self.assertIn("Done ✓", result["summary"])
            events = [e["type"] for e in rpc.events[before:]]
            self.assertLess(events.index("message_end"), events.index("compaction_start"))
            self.assertLess(events.index("compaction_start"), events.index("compaction_end"))
            entries = rpc.call("get_entries")["entries"]
            self.assertEqual(entries[-1]["type"], "compaction")
            self.assertEqual(entries[-2]["message"]["stopReason"], "aborted")
            self.assertEqual(entries[-1]["parentId"], entries[-2]["id"])
            self.assertEqual(sum(e["type"] == "compaction" for e in entries), 1)

    def test_compaction_blocks_another_prompt_before_preflight(self):
        with self.rpc("--no-session") as rpc:
            self.start(rpc)
            rpc.send("compact")
            self.assertTrue(self.blocked.wait(3))
            self.assertTrue(any(e["type"] == "agent_settled" for e in rpc.events))
            for mode in ("", "steer", "followUp"):
                opts = {"streamingBehavior": mode} if mode else {}
                failure = rpc.call("prompt", ok=False, message="must not appear", **opts)
                self.assertIn("compaction is in progress", failure)
            self.release.set()
            rpc.response("compact")
            self.assertNotIn("must not appear", json.dumps(rpc.call("get_entries")))
            self.assertEqual(sum(e["type"] == "agent_start" for e in rpc.events), 1)

    def test_latest_normal_answer_and_newlines_in_session_label(self):
        with self.rpc("--no-session") as rpc:
            rpc.call("set_session_name", name="  alpha\r\n\nbeta\rgamma  ")
            self.assertEqual(rpc.call("get_state")["sessionName"], "alpha beta gamma")
            self.assertEqual([e["name"] for e in rpc.events if e["type"] == "session_info_changed"],
                             ["alpha beta gamma"])
            self.start(rpc)
            rpc.call("prompt", message="halt")
            self.assertTrue(self.blocked.wait(2))
            rpc.abort_turn()
            self.assertEqual(rpc.call("get_last_assistant_text"), {"text": "Done ✓"})

    def test_copy_skips_empty_unfinished_answers_but_honors_empty_normal_reply(self):
        source = self.cwd / "answers.jsonl"
        rows = transcript(source, self.cwd)
        assistant = next(e["message"] for e in rows if e.get("message", {}).get("role") == "assistant")
        for reason, body, expected in [
            ("error", "   ", {"text": "answer"}),
            ("toolUse", "", {"text": "answer"}),
            ("aborted", " partial ", {"text": "partial"}),
            ("stop", "", {}),
        ]:
            with self.subTest(reason=reason):
                records = [rows[0]]
                for n, (text, stop) in enumerate([("  answer\n", "stop"), (body, reason)], 1):
                    msg = dict(assistant, content=[dict(type="text", text=text)], stopReason=stop)
                    records.append(dict(type="message", message=msg, id=f"{n:08x}",
                                        parentId="00000001" if n > 1 else None, timestamp=rows[0]["timestamp"]))
                source.write_text("".join(json.dumps(e) + "\n" for e in records))
                with self.rpc("--session", str(source)) as rpc:
                    self.assertEqual(rpc.call("get_last_assistant_text"), expected)

    def test_terminal_compaction_interrupts_stalled_response(self):
        with self.terminal("--approve", "--no-session") as tty:
            tty.send("first turn\r")
            tty.wait("Done ✓")
            self.pause_at = 2
            tty.send("pause me\r")
            self.assertTrue(self.blocked.wait(3))
            tty.send("/compact\r")
            tty.wait("Context compacted.", timeout=3)
            self.assertFalse(self.release.is_set())


if __name__ == "__main__":
    unittest.main()
