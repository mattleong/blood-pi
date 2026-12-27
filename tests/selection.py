"""Model references, implicit auth, fallbacks, scoped cycling and inline keys."""

import json
import subprocess
import unittest

from cli import BIN, Harness


class Selection(Harness):
    def command(self, *args, ok=True):
        result = subprocess.run([BIN, "--no-session", "--mode", "rpc", *args], cwd=self.cwd, env=self.env,
                                capture_output=True, text=True, timeout=6, input='{"type":"get_state"}\n')
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        if not ok:
            self.assertEqual(result.stdout, "")
            return result.stderr
        response = json.loads(result.stdout.splitlines()[0])
        self.assertTrue(response["success"])
        return response["data"], result.stderr

    def test_custom_id(self):
        state, warning = self.command("--model", "lab/custom/unknown:high")
        self.assertEqual(state["model"]["id"], "custom/unknown")
        self.assertEqual(state["model"]["name"], "custom/unknown")
        self.assertEqual(state["model"]["provider"], "lab")
        self.assertEqual(state["model"]["baseUrl"], self.url)
        self.assertEqual(state["thinkingLevel"], "high")
        self.assertIn('Model "custom/unknown" not found for provider "lab". Using custom model id.', warning)
        state, _ = self.command("--provider", "LAB", "--model", "lab/unknown:high", "--thinking", "low")
        self.assertEqual(state["model"]["id"], "unknown:high")
        self.assertEqual(state["thinkingLevel"], "low")

    def test_unknown(self):
        self.assertIn('Model "bad/not-a-model-902" not found', self.command("--model", "bad/not-a-model-902", ok=False))
        self.assertIn('Unknown provider "nonesuch"', self.command("--provider", "nonesuch", "--model", "m", ok=False))

    def test_scope(self):
        self.settings({"defaultProvider": "lab", "defaultModel": "demo"})
        state, _ = self.command("--models", "lab/demo-alpha,lab/demo:high")
        self.assertEqual(state["model"]["id"], "demo")
        self.assertEqual(state["thinkingLevel"], "high")
        state, warning = self.command("--models", "lab/demo:impossible")
        self.assertIn('Invalid thinking level "impossible"', warning)
        self.assertEqual(state["thinkingLevel"], "medium")

    def test_api_key_does_not_choose_provider(self):
        self.env.update(OPENAI_API_KEY="stored-key")
        state, _ = self.command("--model", "gpt-5.5")
        self.assertEqual(state["model"]["provider"], "openai")
        err = self.command("--model", "gpt-5.5", "--api-key", "one-shot", ok=False)
        self.assertIn("ambiguous across providers", err)
        self.assertIn("--api-key does not choose a provider.", err)
        self.assertNotIn("one-shot", err)
        self.assertNotIn("stored-key", err)
        auth = self.agent / "auth.json"
        if auth.exists():
            self.assertNotIn("one-shot", auth.read_text())
        self.assertIn("--api-key requires a model", self.command("--models", "zero/x/00z", "--api-key", "a", ok=False))

    def test_explicit_or_scoped_key(self):
        state, _ = self.command("--models", "lab/demo:high,lab/demo-alpha", "--api-key", "one-shot")
        self.assertEqual(state["thinkingLevel"], "high")
        self.assertNotIn("one-shot", json.dumps(state))
        self.expected_key = "one-shot"
        run = self.cli("-p", "--no-session", "--api-key", "one-shot", "Test")
        self.assertEqual(run.stdout.strip(), "Done ✓")
        self.assertEqual({k.lower(): v for k, v in self.requests[0][1].items()}["authorization"], "Bearer one-shot")
        auth = self.agent / "auth.json"
        if auth.exists():
            self.assertNotIn("one-shot", auth.read_text())

    def test_qualified_id_with_slash(self):
        self.provider({"baseUrl": self.url, "api": "openai-completions", "apiKey": "x",
                       "models": [{"id": "qwen-20260302"}, {"id": "qwen-20261003"}, {"id": "qwen-agate"},
                                  {"id": "a/b:low", "reasoning": True}, {"id": "a/b", "reasoning": True}]})
        for text, expected in [("lab/qwen", "qwen-agate"), ("LAB / qwen-2", "qwen-20261003"),
                               ("lab/a/b:low", "a/b:low")]:
            state, _ = self.command("--model", text)
            self.assertEqual(state["model"]["id"], expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
