"""Loopback HTTPS proxy for offline tests of fixed OAuth endpoints."""

import http.server
import json
import shutil
import ssl
import subprocess
import threading
import unittest


class Tunnel(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_CONNECT(self):
        name, _, port = self.path.partition(":")
        if port != "443" or name not in self.server.names:
            self.send_error(403)
            return
        self.send_response(200, "Connection established")
        self.end_headers()
        self.wfile.flush()
        with self.server.context.wrap_socket(self.connection, server_side=True) as secure:
            Endpoint(secure, self.client_address, self.server)
        self.close_connection = True


class Endpoint(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self):
        raw = self.rfile.read(int(self.headers.get("content-length", 0)))
        status, body, *extra = self.server.handler(self.command, self.headers, self.path, raw)
        stream = isinstance(body, bytes)
        payload = body if stream else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/event-stream" if stream else "application/json")
        self.send_header("Content-Length", str(len(payload)))
        gate = None
        for headers in extra:
            if isinstance(headers, threading.Event):
                gate = headers
                continue
            for name, value in headers.items():
                self.send_header(name, value)
        try:
            self.end_headers()
            if gate is not None:
                self.wfile.flush()
                gate.wait(6)
            self.wfile.write(payload)
        except (ssl.SSLEOFError, ConnectionError):
            # A cancelled request closes the test tunnel before the reply.
            self.close_connection = True

    do_GET = respond
    do_POST = respond


def mock_tls(test, names, handler):
    """Terminate only the caller's listed test destinations. Never forward."""
    openssl = shutil.which("openssl")
    if not openssl or b"OpenSSL 3" not in subprocess.check_output([openssl, "version"]):
        raise unittest.SkipTest("OpenSSL 3 is required to create the local OAuth test certificate")
    cert, key = test.dir / "local-ca.pem", test.dir / "local-ca.key"
    sans = ",".join("DNS:" + name for name in names)
    subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-subj", "/CN=" + names[0],
                    "-addext", "subjectAltName=" + sans, "-days", "1", "-nodes", "-keyout", key,
                    "-out", cert], check=True, capture_output=True)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Tunnel)
    server.names = set(names)
    server.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.context.load_cert_chain(cert, key)
    server.handler = handler
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    test.addCleanup(server.server_close)
    test.addCleanup(server.shutdown)
    test.env.update(https_proxy=f"http://127.0.0.1:{server.server_port}", CURL_CA_BUNDLE=str(cert),
                    SSL_CERT_FILE=str(cert), no_proxy="127.0.0.1,localhost")
