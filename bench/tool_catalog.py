"""Exercise MCP discovery through the first complete provider request."""
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SIZES = (1, 32, 128, 512)
PREFIX = "mcp__benchmark__"
# Python 3.9 on macOS reports perf_counter_ns relative to the calling process.
# Both sides must use the same kernel clock origin.


def declaration(i):
    properties = {
        "path": {"type": "string", "description": "Relative path within the workspace."},
        "format": {"type": "string", "enum": ["text", "json", "summary"]},
        "options": {"type": "object", "properties": {
            "hidden": {"type": "boolean"},
            "tags": {"type": "array", "items": {"type": "string"}},
        }},
    }
    return {"name": f"lookup_{i:04}", "description": f"Inspect path for collection {i}.",
            "inputSchema": {"type": "object", "properties": properties, "required": ["path"]}}


def serve(count, stamp):
    """Standalone stdio peer. No reads outside the disposable fixture."""
    for line in sys.stdin:
        request = json.loads(line)
        if "id" not in request:
            continue
        method = request["method"]
        if method in ("initialize", "server/discover"):
            result = {"protocolVersion": request["params"]["protocolVersion"],
                      "serverInfo": {"name": "catalog", "version": "1"},
                      "capabilities": {"tools": {}}}
        elif method == "tools/list":
            result = {"tools": [declaration(i) for i in range(count)]}
        else:
            raise ValueError(f"unexpected MCP method {method}")
        packet = json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result})
        if method == "tools/list":
            with stamp.open("xb", buffering=0) as out:
                out.write(str(time.clock_gettime_ns(time.CLOCK_MONOTONIC)).encode())
        print(packet, flush=True)


def verify(tools, count):
    functions = [t["function"] for t in tools if t["function"]["name"].startswith(PREFIX)]
    if len(functions) != count:
        raise AssertionError(f"expected {count} catalog tools, received {len(functions)}")
    for i, tool in enumerate(functions):
        expected = declaration(i)
        if tool["name"] != PREFIX + expected["name"]:
            raise AssertionError(f"tool {i} out of order: {tool['name']}")
        if tool["parameters"] != expected["inputSchema"] or tool["description"] != expected["description"]:
            raise AssertionError(f"changed schema or description at {tool['name']}: {tool}")


def configure(root, count, exposure="direct"):
    stamp = root / "ready"
    peer = dict(command=sys.executable, args=[str(Path(__file__).resolve()), str(count), str(stamp)],
                exposure=exposure)
    (root / "agent/mcp.json").write_text(json.dumps({"mcpServers": {"benchmark": peer}}))
    return stamp


def sample(binary, count):
    from mock import provider
    from pty_session import environment

    received = []

    def respond(model, body):
        received.append((model.received_ns, body.get("tools", [])))
        model.reply("verified")

    with tempfile.TemporaryDirectory(prefix="vamp-tools-") as temp, provider() as server:
        server.parent = respond
        root = Path(temp).resolve()
        project, env = environment(root, url=server.url)
        stamp = configure(root, count)
        start = time.clock_gettime_ns(time.CLOCK_MONOTONIC)
        done = subprocess.run([binary, "--approve", "--model", "lab/demo", "--no-session", "-p", "review"],
                              input="", text=True, cwd=project, env=env, capture_output=True, timeout=60)
        if done.returncode or done.stdout.strip() != "verified" or len(received) != 1:
            raise AssertionError((done.returncode, done.stdout[:200], done.stderr[:200], len(received)))
        end, tools = received[0]
        verify(tools, count)
        ready = int(stamp.read_text())
        if not start <= ready <= end:
            raise AssertionError("inconsistent cross-process monotonic timestamps")
        return {f"catalog.{count}.launch.ms": (end - start) / 1e6,
                f"catalog.{count}.forward.ms": (end - ready) / 1e6}


def replay(binary, count):
    """Restore an agent twice after the peer removes its entire catalog."""
    from mock import provider
    from pty_session import environment

    results = {}
    received = []

    def respond(model, body):
        received.append((model.received_ns, body.get("tools", [])))
        model.reply("verified")

    with tempfile.TemporaryDirectory(prefix="vamp-replay-") as temp, provider() as server:
        server.parent = respond
        root = Path(temp).resolve()
        project, env = environment(root, url=server.url)
        path = None
        for step, size in (("record", count), ("remove", 0), ("replay", 0)):
            stamp = configure(root, size)
            session = ["--session-id", "catalog-cycle"] if path is None else ["--session", str(path)]
            done = subprocess.run([binary, "--approve", "--model", "lab/demo", *session, "-p", "review"],
                                  input="", cwd=project, env=env, capture_output=True, text=True, timeout=60)
            if done.returncode or done.stdout.strip() != "verified" or len(received) != 1:
                raise AssertionError((step, done.returncode, done.stdout[:120], done.stderr[:120], len(received)))
            end, tools = received.pop()
            verify(tools, size)
            path, = (root / "agent").rglob("*_catalog-cycle.jsonl")
            updates = [row["message"] for row in map(json.loads, path.read_text().splitlines())
                       if row.get("message", {}).get("role") == "system"]
            additions = [t["name"] for u in updates for t in u.get("toolsAdded", []) if t["name"].startswith(PREFIX)]
            removals = [t["name"] for u in updates for t in u.get("toolsRemoved", []) if t["name"].startswith(PREFIX)]
            if additions != [PREFIX + declaration(i)["name"] for i in range(count)] or removals != (
                    [] if step == "record" else additions):
                raise AssertionError(f"unexpected MCP session deltas during {step}")
            ready = int(stamp.read_text())
            if ready > end:
                raise AssertionError("MCP response arrived after model request")
            if step != "record":
                results[f"catalog.{count}.{step}.ms"] = (end - ready) / 1e6
            stamp.unlink()
    return results


def suite(binary):
    measurements = {k: v for count in SIZES for k, v in sample(binary, count).items()}
    for count in (32, 128, 512):
        measurements.update(replay(binary, count))
    return measurements


def agents(binary, heap=False, count=8, tools=256):
    from interactive_memory import probe
    result = {}
    for exposure in ("direct", "deferred"):
        values = probe(binary, [], count, .25, catalog=(tools, exposure), heap=heap)
        prefix = f"catalog_agents.{exposure}.{tools}.{count}"
        result.update({f"{prefix}.{key}": value for key, value in values.items()})
    return result


if __name__ == "__main__":
    serve(int(sys.argv[1]), Path(sys.argv[2]))
