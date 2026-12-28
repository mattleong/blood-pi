"""Loopback MCP HTTP, OAuth, refresh, SSE notifications, and request errors."""

import base64
import hashlib
import http.server
import json
import os
import subprocess
import sys
import threading
import time
import unittest
import urllib.parse
import urllib.request

from cli import BIN, Harness
import subagents


class Server(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    @property
    def case(self):
        return self.server.case

    def reply(self, body=None, status=200, **headers):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        if body is not None:
            self.wfile.write(json.dumps(body).encode())

    def do_DELETE(self):
        self.case.closed.append(self.headers.get("mcp-session-id"))
        self.reply(status=204)

    def do_GET(self):
        base = self.case.base
        if self.path == "/.well-known/oauth-protected-resource/mcp":
            self.reply({"resource": f"{base}/mcp", "authorization_servers": [base]})
        elif self.path == "/.well-known/oauth-authorization-server":
            self.reply({"issuer": base if self.case.valid else "https://another.invalid",
                        "registration_endpoint": f"{base}/register", "authorization_endpoint": f"{base}/authorize",
                        "token_endpoint": f"{base}/token", "token_endpoint_auth_methods_supported": ["none"],
                        "authorization_response_iss_parameter_supported": True})
        elif self.path.startswith("/authorize?"):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            self.case.authorizations.append(query)
            callback = query["redirect_uri"][0]
            params = urllib.parse.urlencode({"state": query["state"][0], "code": "test+code", "iss": base})
            self.reply(status=302, Location=f"{callback}?{params}")
        else:
            self.send_error(404)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/token":
            form = urllib.parse.parse_qs(body.decode())
            self.case.tokens.append(form)
            index = len(self.case.tokens)
            self.reply({"token_type": "bearer", "access_token": f"token{index}",
                        "expires_in": 3600, "refresh_token": f"refresh{index}"})
            return
        doc = json.loads(body)
        if self.path == "/register":
            self.case.registrations.append(doc)
            self.reply({"client_id": "new-client", **doc}, 201)
            return
        if self.path != "/mcp":
            self.send_error(404)
            return
        auth = self.headers.get("Authorization")
        self.case.log.append((doc, self.headers))
        if auth != self.case.authorization:
            challenge = f'Bearer resource_metadata="{self.case.base}/.well-known/oauth-protected-resource/mcp", scope="project.read"'
            self.reply(status=401, WWW_Authenticate=challenge)
            return
        method = doc.get("method")
        if method == "notifications/initialized":
            self.reply(status=202)
            return
        fields = {"jsonrpc": "2.0", "id": doc.get("id")}
        if method == "initialize":
            with self.case.session_lock:
                self.case.sessions += 1
                session = self.case.sessions
            self.reply({**fields, "result": {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
                                             "serverInfo": {"name": "Loopback", "version": "1"}}}, Mcp_Session_Id=f"s{session}")
            return
        if self.case.dynamic and method == "subscriptions/listen":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()

            def notify(name, **fields):
                values = {"_meta": {"io.modelcontextprotocol/subscriptionId": doc["id"]}, **fields}
                event = {"jsonrpc": "2.0", "method": "notifications/" + name, "params": values}
                self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
                self.wfile.flush()

            notify("subscriptions/acknowledged", notifications={"toolsListChanged": True})
            self.case.listening.set()
            if self.case.trigger.wait(5):
                notify("tools/list_changed")
                self.case.release.wait(5)
            return
        if method == "server/discover":
            self.reply({**fields, "result": {"supportedVersions": ["2026-07-28"],
                                             "capabilities": {"tools": {"listChanged": self.case.dynamic}}}})
            return
        if method == "tools/list":
            if self.case.transient:
                self.case.transient -= 1
                self.reply(status=503)
                return
            name = "revised" if self.case.dynamic and self.case.trigger.is_set() else "one"
            self.reply({**fields, "result": {"tools": [{"name": name, "description": "Search",
                                                        "inputSchema": {"type": "object"}}]}})
            return
        if method == "tools/call":
            if self.case.expiry and self.headers.get("mcp-session-id") == "s1":
                self.case.expiry.wait(4)
                self.reply(status=404)
                return
            if self.case.fail_call:
                self.reply(status=self.case.fail_call.pop(0))
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.end_headers()
            for event in [
                {"jsonrpc": "2.0", "method": "notifications/progress",
                 "params": {"progress": 1, "message": "Arriving", "progressToken": doc["id"]}},
                {**fields, "result": {"content": [{"type": "text", "text": "Network result"}]}}
            ]:
                self.wfile.write(f"event: message\ndata: {json.dumps(event)}\n\n".encode())
                self.wfile.flush()
            return
        self.send_error(400)


class Loopback:
    def setUp(self):
        super().setUp()
        service = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
        service.case = self
        threading.Thread(target=service.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(service.server_close)
        self.addCleanup(service.shutdown)
        self.base = f"http://127.0.0.1:{service.server_port}"
        self.log, self.closed, self.authorizations, self.registrations, self.tokens = [], [], [], [], []
        self.authorization = "Bearer static"
        self.valid = True
        self.transient = 0
        self.session_lock = threading.Lock()
        self.expiry = None
        self.sessions = 0
        self.fail_call = []
        self.dynamic = False
        self.tool = ("mcp__net__one", {})
        self.url_path = f"{self.base}/mcp"
        self.creds = self.agent / "mcp-auth.json"
        self.setup_server()
        # Never launch a system browser. Follow our own local redirects only.
        browser = self.dir / "open"
        browser.write_text(f"#!{sys.executable}\nimport sys, urllib.request\n"
                           f"assert sys.argv[1].startswith('{self.base}/authorize?')\n"
                           "urllib.request.urlopen(sys.argv[1], timeout=3).read()\n")
        browser.chmod(0o755)
        self.env["PATH"] = f"{self.dir}:{os.environ['PATH']}"

    def setup_server(self, **options):
        server = {"url": self.url_path, "exposure": "direct", **options}
        (self.agent / "mcp.json").write_text(json.dumps({"mcpServers": {"net": server}}))


class ChildSessions(Loopback, subagents.Tree):
    def test_close_every_replacement_when_children_encounter_an_expired_session(self):
        self.setup_server(headers={"Authorization": "Bearer static"})
        self.expiry = threading.Barrier(4)
        self.child_steps = [("mcp__net__one", {})] * 4
        _, waited = self.code(subagents.batch([subagents.launch(task=f"test {i}") for i in range(4)]))
        self.assertEqual(waited["outcome"], "finished")
        calls = [h.get("mcp-session-id") for doc, h in self.log if doc["method"] == "tools/call"]
        self.assertEqual(calls.count("s1"), 4)
        self.assertEqual(len(calls), 8)
        self.assertCountEqual(self.closed, [f"s{i}" for i in range(2, self.sessions + 1)])
        results = [req["messages"][-1]["content"] for req in self.children if req["messages"][-1]["role"] == "tool"]
        self.assertEqual(results, ["Network result"] * 4)


class HttpTests(Loopback, Harness):
    pi_compat = True

    def test_remote_header(self):
        """Use the remote example as-is except for the local URL and activation."""
        from documentation import blocks
        config, = map(json.loads, blocks("mcp", "json"))
        endpoint = config["mcpServers"]["remote"]
        endpoint.update(url=self.url_path, enabled=True)
        config["mcpServers"] = {"remote": endpoint}
        (self.agent / "mcp.json").write_text(json.dumps(config))
        self.env["MCP_TOKEN"] = "from-mcp-example"
        self.authorization = "Bearer from-mcp-example"
        self.tool = None
        self.cli("--no-session", "-p", "List my tools")
        self.assertIn("tools/list", [body["method"] for body, _ in self.log])
        for _, headers in self.log:
            self.assertEqual(headers["Authorization"], self.authorization)

    def manage(self, *args, status=0):
        run = subprocess.run([BIN, "mcp", *args], input="", env=self.env, cwd=self.cwd,
                             text=True, capture_output=True, timeout=10)
        self.assertEqual(run.returncode, status, run.stdout + run.stderr)
        return run.stdout + run.stderr

    def test_subscription_uses_server_method_and_refreshes_idle_catalog(self):
        self.dynamic = True
        self.tool = None
        self.trigger, self.listening = threading.Event(), threading.Event()
        self.setup_server(protocol="2026-07-28", headers={"Authorization": "Bearer static"})
        with self.rpc("--no-session") as rpc:
            self.assertTrue(self.listening.wait(5))
            self.trigger.set()
            stop = time.monotonic() + 3
            while sum(doc["method"] == "tools/list" for doc, _ in self.log) < 2 and time.monotonic() < stop:
                time.sleep(.02)
            time.sleep(.06)
            rpc.call("prompt", message="new tools")
            rpc.until(lambda e: e["type"] == "agent_settled")
            names = [item["function"]["name"] for item in self.requests[-1][2]["tools"]]
            self.assertIn("mcp__net__revised", names)
            self.assertNotIn("mcp__net__one", names)
            doc, headers = next((d, h) for d, h in self.log if d["method"] == "subscriptions/listen")
            self.assertEqual(headers["mcp-method"], "subscriptions/listen")
            self.assertEqual(doc["params"]["notifications"], {"toolsListChanged": True})
        self.assertEqual(self.closed, [])

    def test_never_repeat_tool_after_ambiguous_http_failure(self):
        self.setup_server(headers={"Authorization": "Bearer static"})
        for status in (408, 429, 500, 501, 503):
            with self.subTest(status=status):
                self.fail_call = [status]
                self.log.clear()
                self.cli("--no-session", "-p", "search")
                self.assertEqual(sum(doc["method"] == "tools/call" for doc, _ in self.log), 1)
                self.assertIn(str(status), str(self.requests[-1][2]["messages"][-1]))

    def test_reconnect_once_only_after_explicit_session_expiry(self):
        self.setup_server(headers={"Authorization": "Bearer static"})
        self.fail_call = [404]
        self.cli("--no-session", "-p", "search")
        calls = [h["mcp-session-id"] for doc, h in self.log if doc["method"] == "tools/call"]
        self.assertEqual(calls, ["s1", "s2"])
        self.assertEqual(self.closed, ["s2"])
        self.assertEqual(self.requests[-1][2]["messages"][-1]["content"], "Network result")

    def test_session_headers_stream_progress_and_transient_errors(self):
        self.setup_server(headers={"Authorization": "Bearer ${LOCAL_TEST_TOKEN}"})
        self.env["LOCAL_TEST_TOKEN"] = "static"
        self.transient = 2
        with self.rpc("--no-session") as rpc:
            commands = [c["name"] for c in rpc.call("get_commands")["commands"]]
            self.assertEqual(commands, ["llama", "mcp"])
            self.assertEqual(rpc.call("prompt", message="/mcp")["disposition"], "handled")
            self.assertTrue(any("net: connected" in e.get("message", "") for e in rpc.events))
            rpc.call("prompt", message="search")
            progress = rpc.until(lambda e: e["type"] == "tool_execution_update")
            self.assertEqual(progress["partialResult"]["content"][0]["text"], "Arriving")
            rpc.until(lambda e: e["type"] == "agent_settled")
        self.assertEqual(self.requests[-1][2]["messages"][-1]["content"], "Network result")
        self.assertEqual([doc["method"] for doc, _ in self.log],
                         ["initialize", "notifications/initialized", "tools/list"] * 3 + ["tools/call"])
        self.assertEqual(self.log[-1][1].get("mcp-session-id"), "s3")
        self.assertEqual(self.log[-1][1].get("mcp-protocol-version"), "2025-11-25")
        self.assertEqual(self.closed, ["s1", "s2", "s3"])

    def test_open_session_reconnects_after_an_external_login(self):
        self.authorization = "Bearer token1"
        self.tool = None
        with self.rpc("--no-session") as rpc:
            for i in range(2):
                rpc.call("prompt", message=f"before {i}")
                rpc.until(lambda e: e["type"] == "agent_settled")
                self.assertNotIn("mcp__net__one", str(self.requests[-1][2]["tools"]))
            self.assertEqual(sum("needs sign-in" in e.get("message", "") for e in rpc.events), 1)
            self.assertEqual(sum(doc["method"] == "initialize" for doc, _ in self.log), 1)
            self.assertIn("Signed in", self.manage("login", "net", "--timeout", "3"))
            self.tool = ("mcp__net__one", {})
            rpc.call("prompt", message="after")
            rpc.until(lambda e: e["type"] == "agent_settled")
            self.assertIn("Network result", str(self.requests[-1][2]["messages"][-1]))
            self.assertNotIn("token1", str(rpc.events))

    def test_mcp_authorization_url_copy_is_separate_from_chat(self):
        import terminal
        from auth import mock_signin
        browser, copied = mock_signin(self)
        self.authorization = "Bearer token1"
        (self.agent / "keybindings.json").write_text('{"app.message.copy":"alt+u"}')
        sessions = self.dir / "sessions"
        with terminal.TerminalTests.terminal(self, "--session-dir", str(sessions), rows=33, columns=52) as tty:
            tty.send("/mcp login net\r")
            tty.wait("alt+u to copy URL")
            tty.send("\x1bu")
            tty.wait("Copied URL to clipboard")
            page = copied.read_text()
            self.assertEqual(browser.read_text(), page)
            self.assertTrue(page.startswith(self.base + "/authorize?"))
            self.assertIn("code_challenge=", page)
            with urllib.request.urlopen(page, timeout=3) as response:
                self.assertEqual(response.status, 200)
            tty.wait('Signed in to MCP server "net"')
            tty.send("regular question\r")
            tty.wait("Done ✓")
        self.assertEqual(len(self.tokens), 1)
        saved = next(sessions.glob("*.jsonl")).read_text()
        self.assertNotIn("code_challenge", saved)
        self.assertNotIn("test+code", saved)
        self.assertNotIn("code_challenge", json.dumps(self.requests))

    def test_oauth_registration_callback_refresh_logout(self):
        self.authorization = "Bearer token1"
        self.assertIn("Signed in", self.manage("login", "net", "--timeout", "3"))
        self.assertEqual(len(self.registrations), 1)
        form, request = self.tokens[0], self.authorizations[0]
        self.assertEqual(form["client_id"], ["new-client"])
        self.assertEqual(form["code"], ["test+code"])
        self.assertEqual(form["redirect_uri"], request["redirect_uri"])
        self.assertEqual(request["scope"], ["project.read"])
        self.assertEqual(request["resource"], [self.url_path])
        digest = hashlib.sha256(form["code_verifier"][0].encode()).digest()
        self.assertEqual(request["code_challenge"][0], base64.urlsafe_b64encode(digest).decode().rstrip("="))
        self.assertEqual(self.creds.stat().st_mode & 0o777, 0o600)
        key = f"mcp__net|{self.url_path}"
        self.assertEqual(json.loads(self.creds.read_text())[key]["tokens"]["access_token"], "token1")
        self.authorization = "Bearer token2"
        self.assertIn("connected", self.manage("list"))
        self.assertEqual(self.tokens[1]["refresh_token"], ["refresh1"])
        doc = json.loads(self.creds.read_text())
        doc[key]["tokensExpireAt"] = 1
        self.creds.write_text(json.dumps(doc))
        self.authorization = "Bearer token3"
        self.assertIn("connected", self.manage("list"))
        self.assertEqual(self.tokens[2]["refresh_token"], ["refresh2"])
        self.assertIn("Signed out", self.manage("logout", "net"))
        self.assertEqual(json.loads(self.creds.read_text()), {})

    def test_issuer_mismatch_is_rejected_before_registration(self):
        self.valid = False
        self.assertIn("issuer", self.manage("login", "net", "--timeout", "2", status=1))
        self.assertFalse(self.registrations or self.authorizations or self.tokens or self.creds.exists())

    def test_stateless_mcp_and_provider_credentials(self):
        (self.agent / "auth.json").write_text(json.dumps({"demo": {"type": "api_key", "key": "static"}}))
        self.setup_server(protocol="2026-07-28", auth={"provider": "demo"})
        self.assertIn("connected", self.manage("list"))
        self.assertEqual([x[0]["method"] for x in self.log], ["server/discover", "tools/list"])
        self.assertEqual(self.log[0][1].get("mcp-method"), "server/discover")
        self.assertEqual(self.log[1][1].get("mcp-protocol-version"), "2026-07-28")
        self.assertEqual(self.log[1][0]["params"]["_meta"]["io.modelcontextprotocol/clientInfo"],
                         {"name": "blood pi", "version": "0.0.1"})
        self.assertEqual(self.closed, [])


if __name__ == "__main__":
    unittest.main()
