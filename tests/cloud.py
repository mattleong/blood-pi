"""Cloud provider route selection with isolated mock endpoints and credentials."""

import base64
import json
import os
from pathlib import Path
import subprocess
import time
import unittest
from urllib.parse import parse_qs

from fixtures.oauth import mock_tls

from cli import BIN, Harness
import providers


class Clouds(Harness):
    def serve_model(self, server, request):
        if self.events:
            return providers.Providers.serve_model(self, server, request)
        server.send_response(200)
        server.send_header("Content-Type", "text/event-stream")
        server.end_headers()
        self.tool = ("read", {"path": "note.txt"})
        server.respond(request, self)

    def run_provider(self, api, provider, events, *, url=None, key=None, model="demo", override=None):
        self.events = events.__get__(self) if events else None
        config = {"baseUrl": url or self.url, "api": api, "models": [
            {"id": model, "reasoning": True, "input": ["text", "image"]}]}
        if key:
            config["apiKey"] = key
        if override is not None:
            config = override
        (self.agent / "models.json").write_text(json.dumps({"providers": {provider: config}}))
        result = subprocess.run([BIN, "--model", f"{provider}/{model}", "--mode", "json", "--no-session",
                                 "--tools", "read", "--system-prompt", "Test instructions", "Read note.txt"],
                                capture_output=True, cwd=self.cwd, env=self.env, timeout=15, text=True)
        output = list(map(json.loads, result.stdout.splitlines()))
        if "VAMPYRE_CAPTURE" in os.environ:
            (Path(os.environ["VAMPYRE_CAPTURE"]) / f"{provider}-{api}.json").write_text(
                json.dumps({"requests": self.requests, "events": output}, ensure_ascii=False))
        messages = [e["message"] for e in output if e["type"] == "message_end"]
        self.assertEqual(result.returncode, 0, [result.stderr, [m.get("errorMessage") for m in messages]])
        self.assertEqual(messages[-1]["content"][-1]["text"], "Done ✓")
        self.assertEqual(len(self.requests), 2)
        path, headers, body = self.requests[-1]
        return path, {k.lower(): v for k, v in headers.items()}, body

    def test_azure(self):
        self.env.update(AZURE_OPENAI_BASE_URL=self.url + "/deploy/",
                        AZURE_OPENAI_API_KEY="azure-secret", AZURE_OPENAI_API_VERSION="2025-01-01-preview",
                        AZURE_OPENAI_DEPLOYMENT_NAME_MAP="other=a, demo=custom-name ,x=y")
        path, headers, body = self.run_provider("azure-openai-responses", "azure", providers.Providers.responses)
        self.assertEqual(path, "/v1/deploy/responses?api-version=2025-01-01-preview")
        self.assertEqual(body["model"], "custom-name")
        self.assertEqual(headers.get("api-key"), "azure-secret")
        self.assertNotIn("authorization", headers)

    def test_azure_chat(self):
        self.env.update(AZURE_OPENAI_BASE_URL=self.url + "/deploy/", AZURE_OPENAI_API_KEY="azure-chat",
                        AZURE_OPENAI_DEPLOYMENT_NAME_MAP="demo=deepseek-west")
        path, headers, body = self.run_provider("openai-completions", "azure", None)
        self.assertEqual(path, "/v1/deploy/chat/completions")
        self.assertEqual(body["model"], "deepseek-west")
        self.assertEqual(headers.get("authorization"), "Bearer azure-chat")

    def test_vertex(self):
        self.env.update(GOOGLE_CLOUD_API_KEY="vertex-secret")
        path, headers, body = self.run_provider("google-vertex", "google-vertex", providers.Providers.google)
        self.assertEqual(path, "/v1/publishers/google/models/demo:streamGenerateContent?alt=sse")
        self.assertEqual(headers.get("x-goog-api-key"), "vertex-secret")
        self.assertNotIn("authorization", headers)

    def adc(self, **fields):
        path = self.home / "application-default.json"
        path.write_text(json.dumps(dict(quota_project_id="billing", **fields)))
        self.env.update(GCLOUD_PROJECT="project", GOOGLE_CLOUD_LOCATION="global",
                        GOOGLE_APPLICATION_CREDENTIALS=str(path))
        path, headers, _ = self.run_provider("google-vertex", "google-vertex", providers.Providers.google)
        self.assertEqual(path, "/v1/publishers/google/models/demo:streamGenerateContent?alt=sse")
        self.assertEqual(headers.get("authorization"), "Bearer test-access")
        self.assertEqual(headers.get("x-goog-user-project"), "billing")
        self.assertNotIn("x-goog-api-key", headers)
        for f in self.agent.rglob("*"):
            if f.is_file():
                self.assertNotIn(b"test-access", f.read_bytes())

    def token_endpoint(self):
        calls = []

        def respond(method, headers, path, raw):
            if method != "POST" or path != "/token":
                return 400, {}
            calls.append({k: v[0] for k, v in parse_qs(raw.decode()).items()})
            return 200, {"access_token": "test-access", "expires_in": 3600}

        mock_tls(self, ["oauth2.googleapis.com"], respond)
        return calls

    def test_vertex_user(self):
        calls = self.token_endpoint()
        fields = dict(client_id="user", client_secret="fixture@+&", refresh_token="refresh token")
        self.adc(type="authorized_user", **fields)
        self.assertEqual(calls, [dict(grant_type="refresh_token", **fields)])

    def test_vertex_service(self):
        calls = self.token_endpoint()
        private_key = subprocess.check_output(["openssl", "genrsa", "2048"], stderr=subprocess.PIPE)
        public_key = self.dir / "public.pem"
        subprocess.run(["openssl", "rsa", "-pubout", "-out", public_key], input=private_key,
                       capture_output=True, check=True)
        self.adc(type="service_account", client_email="test@service.example",
                 private_key=private_key.decode(), private_key_id="key-ID")
        call, = calls
        self.assertEqual(call["grant_type"], "urn:ietf:params:oauth:grant-type:jwt-bearer")
        token = call["assertion"]
        header, claims, signature = (base64.urlsafe_b64decode(part + "===") for part in token.split("."))
        self.assertEqual(json.loads(header), {"alg": "RS256", "typ": "JWT", "kid": "key-ID"})
        claims = json.loads(claims)
        self.assertEqual(claims["aud"], "https://oauth2.googleapis.com/token")
        self.assertEqual(claims["iss"], "test@service.example")
        self.assertEqual(claims["scope"], "https://www.googleapis.com/auth/cloud-platform")
        self.assertAlmostEqual(time.time(), claims["iat"], delta=10)
        self.assertEqual(claims["exp"] - claims["iat"], 3600)
        path = self.dir / "signature"
        path.write_bytes(signature)
        subprocess.run(["openssl", "dgst", "-sha256", "-verify", public_key, "-signature", path],
                       input=token.rsplit(".", 1)[0].encode(), check=True, capture_output=True)
        self.assertFalse(list(self.dir.glob("vampyre-oauth*.jwt")))

    def test_vertex_external(self):
        gcloud = self.dir / "gcloud"
        gcloud.write_text('#!/bin/sh\nset -eu\n'
                          'test "$*" = "auth application-default print-access-token --quiet"\n'
                          'test -f "$GOOGLE_APPLICATION_CREDENTIALS"\necho test-access\n')
        gcloud.chmod(0o700)
        self.env["PATH"] = str(self.dir) + os.pathsep + self.env["PATH"]
        self.adc(type="external_account")

    def test_gateway(self):
        self.env.update(CLOUDFLARE_API_KEY="cf-secret", CLOUDFLARE_ACCOUNT_ID="org-id",
                        CLOUDFLARE_GATEWAY_ID="gateway")
        url = self.url + "/{CLOUDFLARE_ACCOUNT_ID}/{CLOUDFLARE_GATEWAY_ID}/openai"
        path, headers, _ = self.run_provider("openai-responses", "cloudflare-ai-gateway",
                                             providers.Providers.responses, url=url)
        self.assertEqual(path, "/v1/org-id/gateway/openai/responses")
        self.assertEqual(headers.get("cf-aig-authorization"), "Bearer cf-secret")
        self.assertNotIn("authorization", headers)
        self.assertNotIn("x-api-key", headers)

    def test_workers(self):
        self.env.update(CLOUDFLARE_API_KEY="cf-secret", CLOUDFLARE_ACCOUNT_ID="org-id")
        url = self.url + "/{CLOUDFLARE_ACCOUNT_ID}/ai/v1"
        path, headers, _ = self.run_provider("openai-completions", "cloudflare-workers-ai", None, url=url)
        self.assertEqual(path, "/v1/org-id/ai/v1/chat/completions")
        self.assertEqual(headers.get("authorization"), "Bearer cf-secret")

    def check(self, name, *args):
        result = subprocess.run([BIN, "auth", "check", "--provider", name, "--json", *args],
                                cwd=self.cwd, env=self.env, capture_output=True, text=True, timeout=8)
        return json.loads(result.stdout)

    def test_credential_requirements(self):
        self.env.update(CLOUDFLARE_API_KEY="cf-secret")
        self.assertEqual(self.check("cloudflare-workers-ai")["status"], "not_ready")
        self.env.update(CLOUDFLARE_ACCOUNT_ID="org-id")
        self.assertEqual(self.check("cloudflare-workers-ai")["status"], "ready")
        self.assertEqual(self.check("cloudflare-ai-gateway")["status"], "not_ready")
        self.env.update(CLOUDFLARE_GATEWAY_ID="gateway")
        self.assertEqual(self.check("cloudflare-ai-gateway")["status"], "ready")
        self.env.update(GOOGLE_CLOUD_PROJECT="plain-demo", GOOGLE_CLOUD_LOCATION="us-central1")
        self.assertEqual(self.check("google-vertex")["status"], "not_ready")
        credentials = self.home / ".config/gcloud/application_default_credentials.json"
        credentials.parent.mkdir(parents=True)
        credentials.write_text("{}")
        self.assertEqual(self.check("google-vertex")["status"], "ready")
        for name in ("google-vertex", "cloudflare-ai-gateway"):
            self.assertEqual(self.check(name, "--credentials")["reason"], "credential_not_available")


if __name__ == "__main__":
    unittest.main(verbosity=2)
