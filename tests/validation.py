"""Black-box schema compatibility. Also runs against Pi via VAMPYRE_TEST_BINARY."""

import json
import unittest

from cli import Harness


class Arguments(Harness):
    def call_tool(self, name, **kwargs):
        self.tool = (name, kwargs)
        result = self.cli("--mode", "json", "--no-session", "test")
        self.events = list(map(json.loads, result.stdout.splitlines()))
        self.end = next(e for e in self.events if e["type"] == "tool_execution_end")
        self.start = next(e for e in self.events if e["type"] == "tool_execution_start")
        return self.end["result"]["content"][0]["text"]

    def test_missing_path(self):
        text = self.call_tool("write", content="do not write")
        self.assertTrue(self.end["isError"])
        self.assertEqual(text, 'Validation failed for tool "write":\n  - path: missing\n\n'
                               'Received arguments:\n{\n  "content": "do not write"\n}')
        self.assertEqual(list(self.cwd.iterdir()), [self.cwd / "note.txt"])

    def test_bad_edit_does_not_modify_file(self):
        text = self.call_tool("edit", path="note.txt", edits=[
            {"oldText": "note", "newText": "change"}, {"oldText": "bad"}])
        self.assertIn("edits.1.newText: missing", text)
        self.assertEqual((self.cwd / "note.txt").read_text(), "a note\n")

    def test_number_arguments_and_optional_null(self):
        text = self.call_tool("read", path="note.txt", limit="1", offset=None)
        self.assertFalse(self.end["isError"], text)
        self.assertIn("a note", text)
        self.assertEqual(self.start["args"]["limit"], "1")
        self.assertIsNone(self.start["args"]["offset"])
        self.assertIn("offset: expected number, got string",
                      self.call_tool("read", path="note.txt", offset="eight"))

    def test_normalize_legacy_and_encoded_edit(self):
        result = self.call_tool("edit", path="note.txt", oldText="note", newText="book")
        self.assertFalse(self.end["isError"], result)
        self.assertEqual((self.cwd / "note.txt").read_text(), "a book\n")
        self.assertNotIn("edits", self.start["args"])
        result = self.call_tool("edit", path="note.txt", edits='{"oldText":"book","newText":"car"}')
        self.assertFalse(self.end["isError"], result)
        self.assertEqual((self.cwd / "note.txt").read_text(), "a car\n")


if __name__ == "__main__":
    unittest.main()
