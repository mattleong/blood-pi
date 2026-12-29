"""Run only against the fixture binary built by scripts/check-plugins.py."""
import unittest
from native import Native


class Probe(Native):
    def test_command_and_tool_share_one_state_slot(self):
        with self.rpc("--plugin", "probe") as rpc:
            rpc.call("prompt", message="/probe")
            event = self.prompt(rpc, "probe_count", {})
            self.settled(rpc)
            self.assertFalse(event["isError"], event)
            self.assertEqual(event["result"]["content"][0]["text"], "Count: 1")
            self.assertIn("probe_count", [t["function"]["name"] for t in self.requests[0][2]["tools"]])

    def test_disabled_or_excluded_tool_cannot_be_called(self):
        for flags in [(), ("--plugin", "probe", "--exclude-tools", "probe_count")]:
            with self.subTest(flags=flags):
                event, = self.invoke("probe_count", {}, *flags)
                self.assertTrue(event["isError"], event)
                self.assertNotIn("probe_count", [t["function"]["name"] for t in self.requests[-1][2]["tools"]])


if __name__ == "__main__":
    unittest.main()
