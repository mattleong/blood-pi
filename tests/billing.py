"""Billing headers from an isolated Pi Messages endpoint."""

import unittest

from cli import Harness
import providers
import terminal


class Billing(Harness):
    def setUp(self):
        super().setUp()
        self.provider({"baseUrl": self.url, "api": "pi-messages", "apiKey": "test-fixture",
                       "models": [{"id": "demo"}, {"id": "second"}]})
        self.pool = "plan"

    def serve_model(self, peer, request):
        peer.send_response(502 if self.retry else 200)
        peer.send_header("Content-Type", "text/event-stream")
        if self.pool:
            peer.send_header("X-Radius-Credit-Pool", self.pool)
        peer.end_headers()
        if self.retry:
            return
        if self.pause:
            self.release.wait(5)
        for event in providers.Providers.pi_messages(self, 2):
            peer.event(event, event["type"])

    def test_switches_reset_on_missing_headers_or_model_change(self):
        with self.rpc("--no-session") as r:
            def send(pool, count, fail=False):
                self.pool = pool
                self.retry = fail
                r.call("prompt", message="turn")
                r.until(lambda e: e["type"] == "agent_settled")
                warnings = [e for e in r.events if e.get("notifyType") == "warning"
                            and "pay-as-you-go credits" in e.get("message", "")]
                self.assertEqual(len(warnings), count)
            send("plan", 0)
            send("payg", 0, fail=True)
            send("payg", 1)
            send("payg", 1)
            send("plan", 1)
            send("", 1)
            send("payg", 1)
            send("plan", 1)
            r.call("set_model", provider="lab", modelId="second")
            send("payg", 1)
            send("plan", 1)
            send("payg", 2)

    def test_footer_changes_before_first_token(self):
        for preset in ("classic", "cosmic"):
            with self.subTest(preset=preset), terminal.TerminalTests.terminal(
                    self, "--preset", preset, "--no-session", "--approve", columns=140) as tty:
                self.pause = True
                self.pool = "plan"
                self.release.clear()
                tty.send("first\r")
                tty.wait("(sub)", 2)
                self.assertNotIn("Done ✓".encode(), tty.log[tty.start:])
                self.release.set()
                tty.wait("Done ✓")
                self.pool = "payg"
                tty.send("again\r")
                tty.wait("(payg)")
                tty.wait("pay-as-you-go credits")
                tty.wait("Done ✓")


if __name__ == "__main__":
    unittest.main(verbosity=2)
