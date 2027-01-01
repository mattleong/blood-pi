"""Pi-managed clients use global proxy defaults, with local CONNECT tunnels only."""

import http.server
import json
import subprocess
import threading
import unittest

from cli import BIN, Harness, Model
from fixtures.oauth import mock_tls


class Tunnel(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_CONNECT(self):
        self.server.owner.tunnels.append((self.path, self.headers.get("authorization")))
        if self.path != "router.vamp.invalid:80":
            self.send_error(403)
            return
        self.send_response(200, "Connection established")
        self.end_headers()
        self.wfile.flush()
        Model(self.connection, self.client_address, self.server)
        self.close_connection = True


class Proxies(Harness):
    def setUp(self):
        super().setUp()
        self.tunnels = []
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Tunnel)
        server.owner = self
        threading.Thread(target=server.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.proxy = "http://127.0.0.1:%d" % server.server_port
        self.unavailable = "http://127.0.0.1:1"
        self.configure("http://router.vamp.invalid/v1")

    def configure(self, url):
        self.provider(dict(baseUrl=url, apiKey="test-fixture", api="openai-completions",
                           models=[dict(id="demo", name="Demo")]))

    def ask(self):
        result = self.cli("-p", "--approve", "--no-session", "hello")
        self.assertEqual(result.stdout.strip(), "Done ✓")

    def test_managed_http_tunnels_and_project_cannot_replace(self):
        self.settings(dict(httpProxy=" " + self.proxy + " "))
        project = self.cwd / ".vampyre"
        project.mkdir()
        (project / "settings.json").write_text(json.dumps(dict(httpProxy=self.unavailable)))
        self.ask()
        self.assertEqual(self.tunnels, [("router.vamp.invalid:80", None)])
        self.assertEqual(self.requests[0][0], "/v1/chat/completions")

    def test_environment_wins(self):
        self.env["HTTP_PROXY"] = self.proxy
        self.settings(dict(httpProxy=self.unavailable))
        self.ask()
        self.assertEqual(self.tunnels, [("router.vamp.invalid:80", None)])

    def test_no_proxy(self):
        self.configure(self.url)
        self.settings(dict(httpProxy=self.proxy))
        self.env["NO_PROXY"] = "example.org,127.0.0.1"
        self.ask()
        self.assertEqual(self.tunnels, [])

    def test_no_project_proxy(self):
        self.configure(self.url)
        project = self.cwd / ".vampyre"
        project.mkdir()
        (project / "settings.json").write_text(json.dumps(dict(httpProxy=self.proxy)))
        self.ask()
        self.assertEqual(self.tunnels, [])

    def test_management_command_uses_global_proxy_for_https(self):
        requests = []

        def handle(method, headers, path, data):
            requests.append((method, headers["host"], path))
            return 404, {}

        mock_tls(self, ["pi.dev"], handle)
        self.settings(dict(httpProxy=self.env.pop("https_proxy")))
        self.env.pop("VAMPYRE_OFFLINE")
        self.env.update(OPENAI_API_KEY="test")
        result = subprocess.run([BIN, "update", "--models"], env=self.env, cwd=self.cwd,
                                timeout=8, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(requests, [("GET", "pi.dev", "/api/models/providers/openai?types=chat%2Cimage%2Cclassifier")])


if __name__ == "__main__":
    unittest.main()
