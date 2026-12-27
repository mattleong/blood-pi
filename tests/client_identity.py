"""Provider-specific routing and attribution on real HTTP requests."""
import json
import unittest

from cli import Harness


class ClientIdentity(Harness):
    def headers(self, provider, headers=None):
        self.base_args = ("--model", provider + "/demo")
        self.requests.clear()
        config = {"providers": {provider: {
            "api": "openai-completions", "apiKey": "test-fixture", "baseUrl": self.url,
            "models": [{"id": "demo", "name": "Demo"}], "headers": headers or {},
        }}}
        (self.agent / "models.json").write_text(json.dumps(config))
        self.cli("--no-tools", "--session-id", "affinity", "hello")
        self.assertEqual(len(self.requests), 1)
        return {k.lower(): v for k, v in self.requests[0][1].items()}

    def test_identity_attribution_and_session_affinity(self):
        for name in ("opencode", "opencode-go"):
            with self.subTest(provider=name):
                h = self.headers(name)
                self.assertEqual(h["x-opencode-session"], "affinity")
                self.assertEqual(h["x-opencode-client"], "blood pi")
                self.assertTrue(h["user-agent"].startswith("blood-pi/0.0.1 ("))
                self.assertIn("Blood", h["user-agent"])
        self.assertEqual(self.headers("nvidia")["x-billing-invoke-origin"], "Blood pi")
        h = self.headers("openrouter")
        self.assertNotIn("http-referer", h)
        self.assertEqual(h["x-openrouter-title"], "blood pi")
        self.assertEqual(h["x-openrouter-categories"], "cli-agent")
        self.assertEqual(h["x-session-id"], "affinity")
        self.assertFalse({"http-referer", "x-openrouter-title", "x-opencode-client",
                          "x-opencode-session", "x-billing-invoke-origin"} & self.headers("lab").keys())

    def test_configured_headers_override_defaults(self):
        h = self.headers("opencode", {"X-OpenCode-Session": "custom-session", "uSer-AGent": "custom-agent"})
        self.assertEqual(h["x-opencode-session"], "custom-session")
        self.assertEqual(h["user-agent"], "custom-agent")


if __name__ == "__main__":
    unittest.main()
