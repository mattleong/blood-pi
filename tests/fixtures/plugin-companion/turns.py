"""Exercise two independent built-ins in the same compiled host."""
import json
import unittest
from native import Native


class Pair(Native):
    def test_contributions_follow_catalog_not_cli_or_bit_order(self):
        for plugins, expected in [
            ("companion,probe", ["probe_count", "companion_ping"]),
            ("companion", ["companion_ping"]),
            ("probe", ["probe_count"]),
        ]:
            with self.subTest(plugins=plugins):
                event, = self.invoke(expected[-1], {}, "--plugins", plugins, "--no-builtin-tools")
                self.assertFalse(event["isError"], event)
                self.assertEqual([t["function"]["name"] for t in self.requests[-1][2]["tools"]], expected)

    def test_reload_reselects_contributors(self):
        self.settings({"bpi": {"plugins": {"probe": True, "companion": True}}})
        with self.rpc() as rpc:
            rpc.call("prompt", message="/probe")
            self.settings({"bpi": {"plugins": {"companion": True}}})
            rpc.call("prompt", message="/companion")
            self.assertEqual([c["name"] for c in rpc.call("get_commands")["commands"]], ["companion"])
            self.assertFalse(self.prompt(rpc, "companion_ping", {})["isError"])
            self.settled(rpc)
            self.assertNotIn("probe_count", [t["function"]["name"] for t in self.requests[-1][2]["tools"]])
            self.settings({"bpi": {"plugins": {"probe": True}}})
            rpc.call("prompt", message="/companion")
            self.assertEqual([c["name"] for c in rpc.call("get_commands")["commands"]], ["probe"])
            event = self.prompt(rpc, "probe_count", {})
            self.settled(rpc)
            self.assertEqual(event["result"]["content"][0]["text"], "Count: 0")

    def test_all_publishers_stop_before_retirement_on_reload_and_close(self):
        command = json.dumps({"type": "prompt", "message": "/companion"})
        result = self.cli("--mode", "rpc", "--plugins", "probe,companion", data=command + "\n")
        self.assertEqual(result.stderr.splitlines(),
                         ["stop probe", "stop companion", "retire probe", "retire companion"] * 2)


if __name__ == "__main__":
    unittest.main()
