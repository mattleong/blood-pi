"""Local JSON-RPC peer to exercise the MCP transport without credentials."""

import json
import os
import sys
import time


def send(payload):
    print(json.dumps({"jsonrpc": "2.0", **payload}), flush=True)


def serve(log):
    noise = os.environ.get("MCP_TEST_NOISE")
    if noise:
        print("Starting default (STDIO) server...", file=sys.stderr, flush=True)
    if noise == "fail":
        sys.stderr.buffer.write(b"first-diagnostic\n" + b"x" * (256 * 1024) +
                                "\n\x1b[31mfailed to bind ✓\x1b[m\x1b]2;unwanted title\x07\n".encode())
        sys.stderr.flush()
        return
    held = []
    for line in sys.stdin:
        q = json.loads(line)
        with open(log, "a") as handle:
            print(line.strip(), file=handle)
        if "id" not in q or "method" not in q:
            continue
        method = q["method"]
        params = q.get("params", {})
        if method in ("initialize", "server/discover"):
            if os.environ.get("DELAY_INIT"):
                time.sleep(float(os.environ["DELAY_INIT"]))
            if os.environ.get("PAUSE_INIT"):
                time.sleep(15)
            result = {"protocolVersion": params.get("protocolVersion", "2026-07-28"),
                      "serverInfo": {"name": "Test", "version": "1"},
                      "instructions": "Look up a note.\nLine 2",
                      "capabilities": {"tools": {}, "resources": {}}}
        elif method == "tools/list":
            if noise:
                print("\x1b[34mINFO Processing request of type ListToolsRequest\x1b[m",
                      file=sys.stderr, flush=True)
                if noise == "flood":
                    sys.stderr.buffer.write(b"x" * (256 * 1024))
                    sys.stderr.flush()
            if params.get("cursor") == "next":
                result = {"tools": [{"name": "secret", "inputSchema": {"type": "object"}}]}
            else:
                result = {"tools": [{"name": "get-one", "description": "Fetch number",
                                     "inputSchema": {"type": "object", "properties": {"key": {"type": "string"}},
                                                     "required": ["key"]}}],
                          "nextCursor": "next"}
        elif method == "tools/call":
            token = params["_meta"]["progressToken"]
            send({"method": "notifications/progress", "params": {"progressToken": token, "progress": 1,
                                                                  "total": 2, "message": "Reading"}})
            send({"method": "roots/list", "id": "server-request"})
            key = params["arguments"]["key"]
            if key.startswith("reverse-"):
                held.append((q["id"], key))
                if len(held) == 4:
                    while held:
                        rid, name = held.pop()
                        send({"id": rid, "result": {"content": [{"type": "text", "text": "reply to " + name}]}})
                continue
            if key == "drop":
                return
            if key == "hang":
                continue
            content = os.environ.get("NOTE", "The content")
            if key == "long":
                content *= 4000
            result = {"content": [{"type": "text", "text": content}], "structuredContent": {"yes": True}}
            if key == "image":
                result = {"content": [{"type": "image", "data": content, "mimeType": "image/png"},
                                      {"type": "image", "data": "AGFiYw==", "mimeType": "image/png"}]}
        elif method in ("resources/list", "resources/templates/list") and os.environ.get("PAGES"):
            name = os.environ["PAGES"]
            second = params.get("cursor") == "page-2"
            if second and name == "broken":
                send({"id": q["id"], "error": {"code": -32800, "message": "Page unavailable"}})
                continue
            template = method == "resources/templates/list"
            key = "uriTemplate" if template else "uri"
            uri = f"docs://{name}/" + ("{id}" if template else "item")
            result = {"resourceTemplates" if template else "resources": [
                {key: uri, "name": f"{name}-{2 if second else 1}", "_meta": {"private": True}, "icons": []},
                {key: "ui://ignored", "name": "Application"},
            ]}
            if not second:
                result["nextCursor"] = "page-2"
        elif method == "resources/list":
            result = {"resources": [{"uri": "file:///demo", "name": "Demo"}, {"uri": "ui://panel", "name": "UI"}]}
        elif method == "resources/read" and os.environ.get("PAGES"):
            result = {"contents": [] if params["uri"].endswith("empty") else [
                {"uri": f"docs://item/{i}", "text": f"part {i}", "_meta": {"private": True}} for i in (1, 2)
            ]}
        elif method == "resources/read":
            result = {"contents": [{"uri": params["uri"], "text": "Local resource"}]}
        else:
            send({"error": {"code": -32601, "message": "Unknown method"}, "id": q["id"]})
            continue
        send({"id": q["id"], "result": result})
        if noise == "idle" and method == "tools/list" and params.get("cursor") == "next":
            for _ in range(32):
                sys.stderr.buffer.write(b"x" * 65536)
            sys.stderr.flush()
            with open(log + ".drained", "w"):
                pass


if __name__ == "__main__":
    serve(sys.argv[1])
