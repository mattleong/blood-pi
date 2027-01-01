"""Credential and OAuth CLI tests. Every credential and endpoint is local."""

import contextlib
import http.server
import json
import os
import socket
import stat
import subprocess
import sys
import termios
import threading
import time
import unittest
import urllib.parse

from cli import BIN, Harness
from fixtures.oauth import mock_tls
import providers
from terminal import ATTACH_TTY, Driver
import terminal


def mock_signin(case):
    """Capture explicit browser and clipboard actions without touching the desktop."""
    for name, script in {
        "open": 'printf "%s" "$1" > "$HOME/browser"',
        "xdg-open": 'printf "%s" "$1" > "$HOME/browser"',
        "pbcopy": 'cat > "$HOME/copy-url"',
        "wl-copy": 'cat > "$HOME/copy-url"',
    }.items():
        binary = case.dir / name
        binary.write_text("#!/bin/sh\n" + script + "\n")
        binary.chmod(0o755)
    case.env.update(PATH=f"{case.dir}:/usr/bin:/bin", WAYLAND_DISPLAY="vamp-fixture")
    return case.home / "browser", case.home / "copy-url"


class Issuer(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        args = dict(urllib.parse.parse_qsl(body))
        self.server.calls.append((self.path, args))
        if self.path == "/api/oauth/device_authorization":
            response = {"device_code": "private-device-id", "user_code": "ABC-123",
                        "interval": 1, "expires_in": 10, "verification_uri": self.server.url + "/authorize"}
        elif args.get("grant_type") == "refresh_token":
            time.sleep(.1)
            response = {"access_token": "rotated-access", "refresh_token": "rotated-refresh", "expires_in": 3600}
        else:
            response = {"access_token": "from-device", "refresh_token": "refresh-device", "expires_in": 3600}
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(response).encode())


class AuthTests(Harness):
    def setUp(self):
        super().setUp()
        self.path = self.agent / "auth.json"
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Issuer)
        server.url = f"http://127.0.0.1:{server.server_port}"
        self.env["KIMI_CODE_OAUTH_HOST"] = server.url
        server.calls = []
        self.calls = server.calls
        threading.Thread(target=server.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def auth(self, *args, status=0):
        run = subprocess.run([BIN, "auth", *args], cwd=self.cwd, env=self.env, input="",
                             capture_output=True, text=True, timeout=5)
        self.assertEqual(run.returncode, status, run.stderr + run.stdout)
        return run.stdout.strip()

    @contextlib.contextmanager
    def login(self, *args, status=0):
        master, slave = os.openpty()
        before = termios.tcgetattr(master)
        cmd = [sys.executable, "-c", ATTACH_TTY, BIN, "auth", "login", *args]
        with subprocess.Popen(cmd, cwd=self.cwd, env=self.env, stdin=slave, stdout=slave, stderr=slave) as proc:
            driver = Driver(proc, master)
            try:
                yield driver
                driver.shutdown()
                self.assertEqual(proc.wait(timeout=2), status, driver.log)
                self.assertEqual(termios.tcgetattr(master)[3], before[3])
            finally:
                if proc.poll() is None:
                    proc.kill()
                os.close(master)
                os.close(slave)

    terminal = terminal.TerminalTests.terminal

    def test_device_login_interactively_opens_and_copies_only_on_enter(self):
        browser, copied = mock_signin(self)
        with self.terminal("--no-session", rows=44) as tty:
            tty.send("/login kimi-coding\r")
            tty.wait("Sign in with an account")
            tty.send("\r")
            tty.wait("Enter code: ABC-123")
            self.assertFalse(browser.exists() or copied.exists())
            tty.send("\r")
            tty.wait("Code copied")
            self.assertTrue(browser.read_text().endswith("/authorize"))
            self.assertEqual(copied.read_text(), "ABC-123")
            tty.wait("Logged in to Kimi")
            self.assertNotIn(b"private-device-id", tty.log)
            self.assertNotIn(b"from-device", tty.log)
            tty.send("usual prompt\r")
            tty.wait("Done ✓")
        self.assertNotIn("ABC-123", json.dumps(self.requests))

    def test_occupied_callback_suggests_an_available_signin_route(self):
        browser, copied = mock_signin(self)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 53692))
            listener.listen()
            with self.login("anthropic", status=1) as tty:
                tty.wait("Cannot open local sign-in port 53692")
                tty.wait("vamp auth login anthropic --no-browser")
            self.assertFalse(browser.exists() or copied.exists() or self.path.exists())
            self.assertFalse(self.requests)

    def test_login_copy_preserves_masked_editor_and_escape_releases_callback(self):
        browser, copied = mock_signin(self)
        with self.terminal("--no-session", rows=29, columns=55) as tty:
            for attempt in range(2):
                tty.send("/login anthropic\r")
                tty.wait("Sign in with an account")
                tty.send("\r")
                tty.wait("ctrl+x to copy URL")
                tty.send("secret-fixture\x18")
                tty.wait("Copied URL to clipboard")
                page = browser.read_text()
                self.assertEqual(copied.read_text(), page)
                self.assertTrue(page.startswith("https://claude.ai/oauth/authorize?"))
                self.assertIn("code_challenge=", page)
                self.assertNotIn(b"secret-fixture", tty.log)
                if not attempt:
                    tty.send("\x1b[27u")
                    tty.wait("Login cancelled")
                else:
                    tty.send("?code=abc&state=wrong\r")
                    tty.wait("Invalid OAuth state")
                self.assertFalse(self.requests)
            tty.send("after login\r")
            tty.wait("Done ✓")
            self.assertNotIn(b"secret-fixture", tty.log)
            self.assertNotIn(b"code_challenge=", tty.log[tty.start:])
        self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"], "after login")

    def test_manual_redirect_completes_without_leaking_codes(self):
        browser, _ = mock_signin(self)
        exchanged = []

        def reply(method, headers, path, raw):
            exchanged.append((path, json.loads(raw)))
            return 200, {"access_token": "new-fixture", "refresh_token": "next-fixture", "expires_in": 3600}

        mock_tls(self, ["platform.claude.com"], reply)
        sessions = self.dir / "sessions"
        with self.terminal("--session-dir", str(sessions), rows=40) as tty:
            tty.send("/login anthropic\r")
            tty.wait("Sign in with an account")
            tty.send("\r")
            tty.wait("paste the final redirect URL")
            tty.until(browser.exists, "browser launch")
            request = urllib.parse.parse_qs(urllib.parse.urlsplit(browser.read_text()).query)
            state = request["state"][0]
            redirect = request["redirect_uri"][0]
            tty.send(f"\x1b[200~{redirect}?state={state}&code=masked%2Bfixture\x1b[201~\r")
            tty.wait("Logged in to Anthropic")
            self.assertNotIn(b"masked%2Bfixture", tty.log)
            self.assertNotIn(b"new-fixture", tty.log)
            tty.send("hello\r")
            tty.wait("Done ✓")
        self.assertEqual(len(exchanged), 1)
        target, form = exchanged[0]
        self.assertEqual(target, "/v1/oauth/token")
        self.assertEqual(form["code"], "masked+fixture")
        self.assertEqual(form["state"], state)
        self.assertEqual(form["redirect_uri"], redirect)
        self.assertEqual(json.loads(self.path.read_text())["anthropic"]["access"], "new-fixture")
        saved = next(sessions.glob("*.jsonl")).read_text()
        for private in ["code_challenge=", "masked+fixture", "masked%2Bfixture", "new-fixture", state]:
            self.assertNotIn(private, saved)
            self.assertNotIn(private, json.dumps(self.requests))

    def test_status_and_exit_codes(self):
        self.assertEqual(json.loads(self.auth("check", "--provider", "lab", "--json")),
                         {"status": "ready", "provider": "lab", "authType": "api_key"})
        self.assertEqual(self.auth("check", "--provider", "openai", status=1), "not_ready")
        self.assertEqual(json.loads(self.auth("check", "--provider", "absent", "--json", status=1))["reason"],
                         "provider_not_found")
        self.assertEqual(self.auth("check", "--model", "made-up/unknown", status=2), "invalid")
        self.assertEqual(self.auth("check", "--model", "lab/demo", "--credentials"), "test-fixture")
        self.assertEqual(self.auth("print-api-key", "--model", "lab/demo"), "test-fixture")
        self.assertFalse(self.path.exists())
        self.path.write_text("{bad")
        self.assertEqual(self.auth("check", "--model", "lab/demo", status=2), "invalid")
        self.assertEqual(self.path.read_text(), "{bad")

    def test_input_queued_during_private_login_never_becomes_another_prompt(self):
        with self.terminal("--no-session", rows=40) as tty:
            tty.send("/login deepseek\r")
            tty.wait("Enter DeepSeek API key")
            tty.send("saved-test-key\rtrailing-during-login\r\x1b[200~split-during-")
            tty.wait("Saved API key for DeepSeek")
            tty.send("login\x1b[201~")
            tty.send("regular prompt\r")
            tty.wait("Done ✓")
        self.assertEqual(json.loads(self.path.read_text())["deepseek"]["key"], "saved-test-key")
        for marker in ("trailing-during-login", "split-during-login", "saved-test-key"):
            self.assertNotIn(marker.encode(), tty.log)
            self.assertNotIn(marker, json.dumps(self.requests))
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.requests[0][-1]["messages"][-1]["content"][0]["text"], "regular prompt")

    def test_login_refreshes_only_the_selected_provider(self):
        requests = []
        self.env.pop("VAMPYRE_OFFLINE")
        self.env.update(ANTHROPIC_API_KEY="unrelated")

        def respond(method, headers, path, raw):
            requests.append((path, headers.get("authorization")))
            return 200, {"models": [dict(id="login-only", name="Login", api="openai-completions",
                                         baseUrl=self.url, contextWindow=4096)]}, {
                "Last-Modified": "Sat, 26 Dec 2026 12:00:00 GMT"}

        mock_tls(self, ["pi.dev"], respond)
        with self.login("openai", "--api-key") as tty:
            tty.wait("Enter OpenAI API key")
            tty.send("local-secret\r")
            tty.wait("Saved API key for OpenAI")
        self.assertEqual(requests, [("/api/models/providers/openai?types=chat%2Cimage%2Cclassifier", None)])
        self.assertIn("login-only", self.cli("--list-models").stdout)

    def test_login_refresh_can_be_cancelled_after_saving(self):
        self.env.pop("VAMPYRE_OFFLINE")
        started = threading.Event()

        def respond(method, headers, path, raw):
            started.set()
            self.release.wait(4)
            return 200, {"models": []}

        mock_tls(self, ["pi.dev"], respond)
        with self.login("openai", "--api-key") as tty:
            tty.wait("Enter OpenAI API key")
            tty.send("local-secret\r")
            tty.wait("Saved API key for OpenAI")
            self.assertTrue(started.wait(1))
            tty.send("\x03")
            tty.wait("Skipped the OpenAI model catalog refresh", timeout=1)
            self.assertNotIn(b"local-secret", tty.log)
        self.release.set()
        self.assertEqual(self.auth("print-api-key", "--provider", "openai"), "local-secret")
        self.assertFalse((self.agent / "models-store.json").exists())

    def test_eof_cancels_only_an_unanswered_terminal_login(self):
        original = b'{"lab":{"type":"api_key","key":"previous"}}'
        self.path.write_bytes(original)
        with self.login("openai", "--api-key", status=1) as tty:
            tty.wait("Enter OpenAI API key")
            tty.send("\x04")
        self.assertEqual(self.path.read_bytes(), original)
        with self.login("openai", "--api-key") as tty:
            tty.wait("Enter OpenAI API key")
            tty.send("received-first\r\x04")
            tty.wait("Saved API key for OpenAI")
            self.assertNotIn(b"received-first", tty.log)
        self.assertEqual(json.loads(self.path.read_text())["openai"]["key"], "received-first")

    def test_secret_terminal_and_logout(self):
        self.path.write_text('{"lab":{"type":"api_key","key":"kept","metadata":[42]}}')
        self.env["OPENAI_API_KEY"] = "environment"
        with self.login("openai", "--api-key") as tty:
            tty.wait("Enter OpenAI API key")
            tty.send("local-secret\r")
            tty.wait("Saved API key for OpenAI")
            self.assertNotIn(b"local-secret", tty.log)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(json.loads(self.path.read_text())["lab"]["metadata"], [42])
        self.assertEqual(self.auth("print-api-key", "--provider", "openai"), "local-secret")
        self.assertEqual(self.auth("print-bearer-token", "--provider", "openai", status=1), "")
        self.assertIn("Removed stored API key", self.auth("logout", "openai"))
        self.assertEqual(self.auth("print-api-key", "--provider", "openai"), "environment")
        self.assertIn("No stored credentials", self.auth("logout", "openai"))

    def test_legacy_refresh_publishes_other_credentials_without_editing_source(self):
        old = self.agent / "oauth.json"
        data = {"kimi-coding": {"access": "stale", "refresh": "refresh-me", "expires": 1}}
        old.write_text(json.dumps(data))
        self.settings({"apiKeys": {"lab": "retain"}})
        self.assertEqual(self.auth("check", "--provider", "kimi-coding", "--credentials"), "rotated-access")
        self.assertEqual(json.loads(old.read_text()), data)
        stored = json.loads(self.path.read_text())
        self.assertEqual(stored["lab"]["key"], "retain")
        self.assertEqual(stored["kimi-coding"]["refresh"], "rotated-refresh")
        self.assertEqual(len(self.calls), 1)

    def test_refresh_is_serialized_across_processes(self):
        self.path.write_text(json.dumps({"kimi-coding": {"type": "oauth", "access": "stale",
                                                        "refresh": "old&refresh +", "expires": 1}}))
        self.assertEqual(self.auth("check", "--provider", "kimi-coding", "--no-refresh", "--credentials"), "stale")
        self.assertFalse(self.calls)
        with contextlib.ExitStack() as stack:
            procs = [stack.enter_context(subprocess.Popen(
                [BIN, "auth", "print-bearer-token", "--provider", "kimi-coding", "--min-expiry", "5m"],
                cwd=self.cwd, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)) for _ in range(3)]
            for p in procs:
                out, err = p.communicate(timeout=5)
                self.assertEqual((p.returncode, out, err), (0, b"rotated-access\n", b""))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][1]["refresh_token"], "old&refresh +")
        self.assertEqual(json.loads(self.path.read_text())["kimi-coding"]["refresh"], "rotated-refresh")

    def test_copilot_enterprise_login_catalog_and_refresh(self):
        chat = "gpt-5.3-codex"
        new_model = "claude-haiku-4.5"
        domain = "corp.example"
        token_url = "api." + domain
        proxy = "api.business.githubcopilot.com"
        service = "tid=test;proxy-ep=proxy.business.githubcopilot.com;exp=1"
        calls, prompts = [], []

        def respond(method, headers, path, raw):
            host = headers["host"]
            calls.append((method, host, path, headers.get("authorization")))
            if host == domain and path == "/login/device/code":
                return 200, dict(device_code="device", user_code="SIGN-IN", interval=1,
                                 verification_uri="https://corp.example/login", expires_in=60)
            if host == domain and path == "/login/oauth/access_token":
                return 200, {"access_token": "oauth-test"}
            if host == token_url and path == "/copilot_internal/v2/token":
                return 200, {"token": service, "expires_at": int(time.time()) + 3600}
            if host == proxy and headers.get("authorization") == "Bearer " + service:
                if path == "/models":
                    return 200, {"data": [
                        dict(id=chat, model_picker_enabled=True),
                        dict(id="off", model_picker_enabled=True, policy={"state": "disabled"}),
                        dict(id="no-tools", model_picker_enabled=True, capabilities={"supports": {"tool_calls": False}}),
                        dict(id=new_model, policy={"state": "unconfigured"}, model_picker_enabled=True),
                        dict(id="decision", capabilities={"type": "decisions"})]}
                if path == "/models/" + new_model + "/policy" and json.loads(raw) == {"state": "enabled"}:
                    return 200, {}
                if path == "/responses":
                    prompts.append((headers["x-initiator"], headers["openai-intent"], json.loads(raw)))
                    events = providers.Providers.responses(self, len(prompts))
                    return 200, b"".join(("data: " + json.dumps(e) + "\n\n").encode() for e in events)
            return 404, {}

        mock_tls(self, [domain, token_url, proxy], respond)
        with self.login("github-copilot", "--no-browser") as tty:
            tty.wait("GitHub Enterprise")
            tty.send("https://corp.example/\r")
            tty.wait("SIGN-IN")
            tty.wait("Logged in to GitHub Copilot")
            self.assertNotIn(b"oauth-test", tty.log)
        self.assertEqual(calls[2][-1], "Bearer oauth-test")
        doc = json.loads(self.path.read_text())
        record = doc["github-copilot"]
        self.assertEqual(record["availableModelIds"], [chat, new_model])
        self.assertEqual(record["availableClassifierModelIds"], ["decision"])
        self.assertEqual(record["enterpriseUrl"], domain)
        self.assertEqual(calls[-1][2], "/models/" + new_model + "/policy")
        listing = subprocess.check_output([BIN, "--list-models"], cwd=self.cwd, env=self.env, text=True)
        self.assertEqual(sum("github-copilot" in s for s in listing.splitlines()), 2)
        record["expires"] = 1
        self.path.write_text(json.dumps(doc))
        p = subprocess.run([BIN, "-p", "--model", "github-copilot/" + chat, "--tools", "read",
                            "--no-session", "Read note.txt"], cwd=self.cwd, env=self.env,
                           capture_output=True, text=True, timeout=6)
        self.assertEqual(p.returncode, 0, (p.stderr, calls))
        self.assertEqual(p.stdout.strip(), "Done ✓")
        self.assertEqual([p[:2] for p in prompts], [("user", "conversation-edits"), ("agent", "conversation-edits")])
        self.assertEqual(sum("policy" in c[2] for c in calls), 1)
        self.assertEqual(sum(c[1] == token_url for c in calls), 2)

    def test_radius_login_links_only_global_mcp_and_preserves_choices(self):
        calls = []

        def respond(method, headers, path, data):
            calls.append(path)
            if path == "/v1/oauth/device":
                return 200, {"device_code": "private-code", "user_code": "TEST-341",
                             "verification_uri": "https://radius.pi.dev/authorize", "expires_in": 60, "interval": 1}
            if path == "/v1/oauth/token":
                return 200, {"access_token": "private-access", "refresh_token": "private-refresh",
                             "expires_in": 7200, "scope": "gateway offline_access"}
            return 404, {}

        mock_tls(self, ["radius.pi.dev"], respond)
        local = self.cwd / ".vampyre"
        local.mkdir(exist_ok=True)
        project = local / "mcp.json"
        project.write_text('{"mcpServers":{"radius":{"url":"https://radius.pi.dev/mcp"}}}')
        original = project.read_bytes()
        file = self.agent / "mcp.json"
        file.write_text(json.dumps({"x": 1, "mcpServers": {
            "radius": {"command": "other"}, "my-gateway": {
                "url": "https://radius.pi.dev/mcp/", "oauth": {}, "exposure": "hidden", "enabled": False
            }}}))
        with self.login("radius", "--no-browser") as tty:
            tty.wait("TEST-341")
            tty.wait('Updated MCP server "my-gateway"')
        saved = json.loads(file.read_text())
        self.assertEqual(saved, {"x": 1, "mcpServers": {
            "radius": {"command": "other"}, "my-gateway": {
                "url": "https://radius.pi.dev/mcp/", "exposure": "hidden", "enabled": False,
                "auth": {"provider": "radius"}}}})
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(project.read_bytes(), original)
        self.assertNotIn(b"private-access", tty.log)
        self.assertEqual(calls, ["/v1/oauth/device", "/v1/oauth/token"])

    def test_radius_gateway_discovery_refresh_and_reconfiguration(self):
        visits = []
        origin = "https://radius.fixture"

        def respond(method, headers, path, raw):
            visits.append((path, headers["Host"], headers["Authorization"]))
            if path == "/v1/oauth/device":
                return 200, {"device_code": "private-device-token", "user_code": "GATE-567",
                             "verification_uri": origin + "/authorize", "expires_in": 600, "interval": 1}
            if path == "/v1/oauth/token":
                return 200, {"access_token": "personal-access", "refresh_token": "rotated",
                             "expires_in": 3600, "scope": "gateway offline_access"}
            if path == "/v1/config":
                return 200, {"baseUrl": self.url, "models": [{
                    "id": "acme-chat", "name": "Acme chat", "reasoning": False,
                    "maxTokens": 100, "contextWindow": 4096, "input": ["text"], "cost": {}
                }]}
            return 404, {}

        mock_tls(self, ["radius.fixture", "other.fixture"], respond)
        config = self.agent / "models.json"
        config.write_text(json.dumps({"providers": {"acme": {"baseUrl": origin + "/v1/", "oauth": "radius"}}}))
        with self.login("acme", "--no-browser") as tty:
            tty.wait("GATE-567")
            tty.wait("Logged in to acme")
            self.assertNotIn(b"personal-access", tty.log)
        self.assertFalse((self.agent / "mcp.json").exists())
        saved = json.loads(self.path.read_text())
        self.assertEqual(saved["acme"]["gateway"], origin)
        saved["acme"]["expires"] = 1
        self.path.write_text(json.dumps(saved))
        self.assertEqual(self.auth("print-bearer-token", "--provider", "acme"), "personal-access")
        self.env.pop("VAMPYRE_OFFLINE")
        subprocess.run([BIN, "update", "--models"], cwd=self.cwd, env=self.env, check=True, capture_output=True, timeout=5)
        self.assertEqual([entry[0] for entry in visits], [
            "/v1/oauth/device", "/v1/oauth/token", "/v1/oauth/token", "/v1/config"])
        self.assertEqual(visits[-1], ("/v1/config", "radius.fixture", "Bearer personal-access"))
        self.env["VAMPYRE_OFFLINE"] = "1"
        with self.rpc("--no-session", "--model", "acme/acme-chat") as rpc:
            model = rpc.call("get_state")["model"]
            self.assertEqual((model["api"], model["baseUrl"]), ("pi-messages", self.url))
        config.write_text(config.read_text().replace("radius.fixture", "other.fixture"))
        self.auth("print-bearer-token", "--provider", "acme", status=1)
        self.assertNotIn("acme-chat", self.cli("--list-models").stdout)
        self.assertEqual(len(visits), 4)

    def test_device_login(self):
        with self.login("kimi-coding", "--no-browser") as tty:
            tty.wait("ABC-123")
            tty.wait("Logged in to Kimi")
            self.assertNotIn(b"private-device-id", tty.log)
            self.assertNotIn(b"from-device", tty.log)
        self.assertEqual([path for path, _ in self.calls], ["/api/oauth/device_authorization", "/api/oauth/token"])
        self.assertEqual(self.calls[1][1]["device_code"], "private-device-id")
        self.assertEqual(self.auth("print-bearer-token", "--provider", "kimi-coding"), "from-device")


if __name__ == "__main__":
    unittest.main(verbosity=2)
