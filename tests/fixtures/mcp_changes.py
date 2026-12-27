"""Change the tool list when the test updates a control file."""

import json
from pathlib import Path
import sys
import threading
import time


def serve(base):
    control, history = base / "control", base / "changes.log"
    output = threading.Lock()
    subscription = None

    def send(**kwargs):
        with output:
            print(json.dumps({"jsonrpc": "2.0", **kwargs}), flush=True)

    def record(event):
        with history.open("a") as log:
            print(event, file=log)

    def watch():
        previous = "one"
        while True:
            time.sleep(0.01)
            key = control.read_text().strip()
            if key and key != previous:
                params = {} if subscription is None else {"_meta": subscription}
                send(method="notifications/tools/list_changed", params=params)
                previous = key

    for line in sys.stdin:
        request = json.loads(line)
        method = request.get("method", "")
        if "id" not in request:
            record(method)
            continue
        index = request["id"]
        capabilities = {"tools": {"listChanged": True}}
        info = {"name": "changing", "version": "1.0"}
        if method == "initialize":
            send(id=index, result=dict(serverInfo=info, capabilities=capabilities, protocolVersion="2025-11-25"))
            threading.Thread(target=watch, daemon=True).start()
        elif method == "server/discover":
            send(id=index, result=dict(serverInfo=info, capabilities=capabilities, supportedVersions=["2026-07-28"]))
        elif method == "subscriptions/listen":
            assert request["params"]["notifications"] == {"toolsListChanged": True}
            subscription = {"io.modelcontextprotocol/subscriptionId": index}
            send(method="notifications/subscriptions/acknowledged",
                 params={"_meta": subscription, "notifications": {"toolsListChanged": True}})
            record("watch")
            threading.Thread(target=watch, daemon=True).start()
        elif method == "tools/list":
            key = control.read_text().strip()
            if key == "fail":
                send(id=index, error={"code": -32001, "message": "temporary failure"})
            elif key != "stall":
                send(id=index, result={"tools": [{"name": key, "description": "Test", "inputSchema": {"type": "object"}}]})
            record("list " + key)
        elif method == "tools/call":
            name = request["params"]["name"]
            record("called " + name)
            send(id=index, result={"content": [{"type": "text", "text": "got " + name}]})


if __name__ == "__main__":
    serve(Path(sys.argv[1]))
