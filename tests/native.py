"""Local scripted Chat Completions driver for native plugin integration tests."""
import json
from cli import Harness, check_contract


class Native(Harness):
    def setUp(self):
        super().setUp()
        self.env.pop("BPI_PRESET", None)
        self.scripts = []

    def configure(self, plugin, data, project=False):
        root = self.cwd / ".blood-pi" if project else self.agent
        folder = root if plugin == "subagents" else root / "extensions"
        file = folder / ("pi-" + plugin + ".json")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(data))
        return file

    def serve_model(self, peer, request):
        choice = self.scripts.pop(0) if self.scripts else None
        if callable(choice):
            choice = choice(peer, request)
        self.tool = choice
        peer.send_response(200)
        peer.send_header("Content-Type", "text/event-stream")
        peer.end_headers()
        peer.respond(request, self)

    def invoke(self, name, args, *options):
        self.scripts.append((name, args))
        result = self.cli("--mode", "json", *options, "perform one test")
        rows = list(map(json.loads, result.stdout.splitlines()))
        for event in rows:
            check_contract(event)
        return [e for e in rows if e["type"] == "tool_execution_end"]

    def code(self, code, *options):
        events = self.invoke("codemode", {"code": code}, "--tools", "+codemode", *options)
        self.assertTrue(events, "No tool ran")
        self.assertFalse(events[-1]["isError"], events[-1])
        return [e["result"]["structuredContent"] for e in events[:-1]]

    def prompt(self, rpc, name, args, message="perform one test"):
        self.scripts.append((name, args))
        rpc.call("prompt", message=message)
        return rpc.until(lambda e: e["type"] == "tool_execution_end" and e["toolName"] == name)

    @staticmethod
    def settled(rpc):
        return rpc.until(lambda e: e["type"] == "agent_settled")
