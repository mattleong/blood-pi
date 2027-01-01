"""Protocol compatibility through several replacements in a single live server."""
import json
import os
import unittest
from unittest.mock import patch

from cli import BIN, Harness


COMMANDS = [
    ("get_state", {}),
    ("get_session_stats", {}),
    ("get_last_assistant_text", {}),
    ("get_tree", {}),
    ("get_entries", {}),
    ("get_entries", {"since": "bogus"}),
    ("get_commands", {}),
    ("get_available_thinking_levels", {}),
    ("set_thinking_level", {"level": "xhigh"}),
    ("cycle_thinking_level", {}),
    ("get_available_models", {}),
    ("cycle_model", {}),
    ("set_model", {"provider": "otherxyz","modelId": "bad"}),
    ("set_model", {"provider": "lab","modelId": "demo-alpha"}),
    ("set_model", {"provider": "lab","modelId": "demo"}),
    ("set_steering_mode", {"mode": "all"}),
    ("set_follow_up_mode", {"mode": "all"}),
    ("clear_queue", {}),
    ("steer", {"message": "steered"}),
    ("follow_up", {"message": "followed up"}),
    ("get_state", {}),
    ("clear_queue", {}),
    ("bash", {"command": "echo hey"}),
    ("bash", {"command": "echo yes >&2; exit 21","excludeFromContext": True}),
    ("get_messages", {}),
    ("set_session_name", {"name": "  "}),
    ("set_session_name", {"name": "Demo"}),
    ("get_state", {}),
    ("prompt", {"message": "hello"}),
    ("get_state", {}),
    ("get_last_assistant_text", {}),
    ("get_session_stats", {}),
    ("get_fork_messages", {}),
    ("get_entries", {}),
    ("get_tree", {}),
    ("get_messages", {}),
    ("clone", {}),
    ("get_state", {}),
    ("fork", {"entryId": "bad"}),
    ("new_session", {}),
    ("get_state", {}),
    ("compact", {}),
    ("abort_bash", {}),
    ("abort_retry", {}),
    ("abort", {}),
    ("set_auto_compaction", {"enabled": False}),
    ("set_auto_retry", {"enabled": False}),
    ("get_state", {}),
    ("bogus", {})
]


def normalize(value, field=None):
    if field in {"timestamp", "durationMs", "id", "leafId", "parentId", "sessionId", "entryId", "sessionFile"}:
        return "<generated>" if value is not None else None
    if field == "preamble" and isinstance(value, str):
        return value.replace("inside Vampyre, a coding agent harness.", "inside pi, a coding agent harness.")
    if field == "docs":
        return "<local documentation>"
    if isinstance(value, list):
        return [normalize(item) for item in value]
    if isinstance(value, dict):
        return {key: normalize(item, key) for key, item in value.items()}
    return value


class Protocol(Harness):
    pi_compat = True

    def scenario(self, binary):
        trace = []
        self.settings({"retry": {"enabled": False}})
        with patch("cli.BIN", binary), self.rpc("--no-session", "--offline") as rpc:
            for command, args in COMMANDS:
                start = len(rpc.events)
                rpc.send(command, **args)
                reply = rpc.until(lambda e: e["type"] == "response" and e.get("id") == command)
                if command == "prompt" and reply["success"]:
                    rpc.until(lambda e: e["type"] == "agent_settled")
                trace.append((normalize(reply), [e["type"] for e in rpc.events[start:]]))
        return trace

    @unittest.skipUnless(os.getenv("VAMPYRE_REFERENCE_BINARY"), "set VAMPYRE_REFERENCE_BINARY for live RPC comparisons")
    def test_pi_responses_and_event_sequences(self):
        actual = self.scenario(BIN)
        reference = self.scenario(os.environ["VAMPYRE_REFERENCE_BINARY"])
        for (command, args), observed, expected in zip(COMMANDS, actual, reference):
            with self.subTest(command=command, args=args):
                self.assertEqual(observed, expected)

    def test_new_diagnostic_appears_once_on_stderr(self):
        with self.rpc("--no-session") as rpc:
            rpc.call("new_session")
            self.settings({"enabledModels": ["lab/demo", "github-copilot/missing-model"]})
            rpc.call("new_session")
            rpc.call("new_session")
            self.assertNotIn("No models match pattern", json.dumps(rpc.events))
            rpc.proc.stdin.close()
            self.assertEqual(rpc.proc.wait(timeout=5), 0)
            output = rpc.proc.stderr.read()
        self.assertEqual(output.count('Warning: No models match pattern "github-copilot/missing-model"'), 1, output)

    def test_replacement_rereads_preferences_and_preserves_history(self):
        self.settings({"defaultThinkingLevel": "low", "retry": {"enabled": True, "maxRetries": 3}})
        with self.rpc("--no-session") as rpc:
            rpc.call("set_thinking_level", level="high")
            rpc.call("set_model", provider="lab", modelId="demo")
            self.assertEqual(rpc.call("get_state")["thinkingLevel"], "low")
            rows = rpc.call("get_entries")["entries"]
            self.assertEqual([row["modelId"] for row in rows if row["type"] == "model_change"], ["demo", "demo"])
            before = rpc.call("get_state")["sessionId"]
            self.assertEqual(rpc.call("fork", entryId=rows[0]["id"], ok=False), "Invalid entry ID for forking")
            self.assertEqual(rpc.call("get_state")["sessionId"], before)
            rpc.call("set_steering_mode", mode="all")
            rpc.call("set_follow_up_mode", mode="all")
            rpc.call("set_auto_compaction", enabled=False)
            rpc.call("set_auto_retry", enabled=False)
            file = self.agent / "settings.json"
            saved = json.loads(file.read_text())
            self.assertEqual(saved["retry"], {"enabled": False, "maxRetries": 3})
            self.settings({**saved, "defaultThinkingLevel": "high"})
            rpc.call("new_session")
            state = rpc.call("get_state")
            self.assertNotEqual(state["sessionId"], before)
            self.assertEqual(state["thinkingLevel"], "high")
            self.assertFalse(state["autoCompactionEnabled"])
            self.assertEqual((state["steeringMode"], state["followUpMode"]), ("all", "all"))


if __name__ == "__main__":
    unittest.main()
