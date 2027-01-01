"""A persisted Pi session can cross clients without conversion in either direction."""
import json
import os
from pathlib import Path
import unittest

from cli import BIN, Harness
from export import payload


@unittest.skipUnless(os.getenv("VAMPYRE_REFERENCE_BINARY"), "set VAMPYRE_REFERENCE_BINARY for cross-client session tests")
class SessionInterop(Harness):
    def turn(self, rpc, prompt):
        rpc.call("prompt", message=prompt)
        rpc.until(lambda event: event["type"] == "agent_settled")
        self.assertEqual(rpc.call("get_last_assistant_text")["text"], "Done ✓")

    def round_trip(self, creator, editor):
        flags = ("--offline", "--approve", "--no-extensions")
        name = "Résumé · 東京"
        self.tool = ("read", {"path": "note.txt"})
        with self.rpc(*flags, executable=creator) as first:
            self.turn(first, "Read note.txt")
            first.call("set_session_name", name=name)
            state = first.call("get_state")
            path = Path(state["sessionFile"])
            self.assertEqual(state["sessionName"], name)
            messages = first.call("get_messages")["messages"]
            self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "toolResult", "assistant"])
            entries = first.call("get_entries")["entries"]
        initial = path.read_bytes()
        self.assertTrue(initial)
        self.tool = None
        export = self.cwd / "conversation with tools.html"
        with self.rpc(*flags, executable=editor) as second:
            second.call("switch_session", sessionPath=str(path))
            resumed = second.call("get_state")
            self.assertEqual(resumed["sessionId"], state["sessionId"])
            self.assertEqual(resumed["sessionName"], name)
            self.assertEqual(second.call("get_messages")["messages"], messages)
            self.turn(second, "What did it contain?")
            self.assertIn("a note", json.dumps(self.requests[-1][2]["messages"]))
            updated = second.call("get_entries")["entries"]
            self.assertEqual(updated[:len(entries)], entries)
            self.assertGreater(len(updated), len(entries))
            exported = second.call("export_html", outputPath=str(export))
            self.assertEqual(Path(exported["path"]), export)
            self.assertEqual(payload(export.read_text())["entries"], updated)
            conversation = second.call("get_messages")["messages"]
            # Each client records its own system prompt when it takes over.
            self.assertEqual([m["role"] for m in conversation[len(messages):]], ["system", "user", "assistant"])
        self.assertTrue(path.read_bytes().startswith(initial), "continued session rewrote the original entries")
        with self.rpc(*flags, executable=creator) as last:
            last.call("switch_session", sessionPath=str(path))
            self.assertEqual(last.call("get_messages")["messages"], conversation)
            self.assertEqual(last.call("get_entries")["entries"][:len(updated)], updated)
            self.assertEqual(last.call("get_state")["sessionId"], state["sessionId"])

    def test_pi_session_continued_in_vamp(self):
        self.round_trip(os.environ["VAMPYRE_REFERENCE_BINARY"], BIN)

    def test_vamp_session_continued_in_pi(self):
        self.round_trip(BIN, os.environ["VAMPYRE_REFERENCE_BINARY"])
