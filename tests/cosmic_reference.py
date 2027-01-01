"""Compare real nested tool receipts from vamp and the pinned Pi + Cosmic.

Opt in with VAMPYRE_REFERENCE_BINARY and VAMPYRE_COSMIC_REFERENCE_DIR. Both clients
get fresh profiles and use the test server on loopback. Nothing is installed
into the sibling checkout, and neither client's real settings are loaded.
"""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import unittest

import cli
from subagents import Tree, launch, start, tools


PROGRAM = r"""// @options: {"timeout_ms":120000}
await tools.agent_profiles({profile:"explorer"})
await tools.agent_read({})
await tools.agent_read({agentIds:["main"]})
const started=await tools.agent_start({agents:[
    {profile:"explorer",task:"check the test harness",name:"Verifier"}]})
const runIds=started.launches.map(r=>r.runId)
await tools.agent_await({runIds,timeoutSeconds:90})
await tools.agent_read({})
await tools.agent_read({agentIds:[...runIds,"absent"]})
const run=tools.background_task
const start=await run({action:"start",name:"probe",command:"printf 'READY\\n'; sleep 0.4; echo final",notify:"failure"})
const id=start.task.id
await run({action:"wait",until:"output",contains:["READY"],id})
await run({action:"wait",until:"exit",id})
await run({action:"logs",id})
await run({action:"list"})
await run({action:"clear"})
return "complete"
"""
EXPECTED = ["agent_profiles", "agent_read", "agent_read", "agent_start", "agent_await", "agent_read", "agent_read",
            *(["background_task"] * 6), "codemode"]


def product_wording(text):
    """Account for the two user-facing changes in the port, retaining every option and field."""
    return text.replace(".vampyre/generated-images", ".pi/generated-images").replace("Vampyre", "Pi")


def product_schema(node):
    """Tool options such as save.path carry their own user-facing descriptions."""
    if isinstance(node, list):
        return [product_schema(item) for item in node]
    if isinstance(node, dict):
        return {key: product_wording(value) if key == "description" and isinstance(value, str)
                else product_schema(value) for key, value in node.items()}
    return node


def model_contract(request):
    """Include the ordered declarations and the model-facing plugin instructions."""
    declarations = []
    for row in request["tools"]:
        tool = dict(row["function"])
        if tool["name"] == "codemode":
            description, marker, path = tool["description"].rpartition("When a script does not work as described: ")
            if not marker or not path.endswith("/docs/codemode.md."):
                raise AssertionError("CodeMode declaration has no documentation path")
            tool["description"] = description + marker + "<installation>/docs/codemode.md."
        declarations.append(product_schema(tool))
    system = "\n".join(row["content"] for row in request["messages"] if row["role"] in ("system", "developer"))
    return {
        "declarations": declarations,
        "instructions": re.findall(r"<(tools|rules|subagent_delegation|codemode)>\n(.*?)\n</\1>", product_wording(system), re.S),
    }


def extension_paths(checkout):
    paths = []
    for package in sorted((checkout / "packages").glob("*/package.json")):
        if package.parent.name == "pi-rex-btw":
            continue
        for entry in json.loads(package.read_text()).get("pi", {}).get("extensions", []):
            paths.append(str((package.parent / entry).resolve(strict=True)))
    if not paths:
        raise ValueError(f"No Cosmic extension entry points found in {checkout}")
    return paths


def stable(obj, root, ids, key=None):
    """Keep all keys and references. Replace only run-specific values."""
    if isinstance(obj, list):
        return [stable(v, root, ids) for v in obj]
    if isinstance(obj, dict):
        return {k: stable(v, root, ids, k) for k, v in obj.items()}
    if isinstance(obj, str):
        if key in ("message", "reason", "detail", "warning", "description"):
            obj = product_wording(obj)
        def identity(match):
            old = match[0]
            return ids.setdefault(old, old.split("-")[0] + "-" + str(len(ids)))

        text = re.sub(r"\b(?:agent|task)-[0-9a-z]{10}\b", identity, obj.replace(str(root), "<profile>"))
        text = re.sub(r"\b[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}\b", "<uuid>", text)
        return re.sub(r" · (?:\d+)(?:\.\d+)?(?:ms|s)$", " · <elapsed>", text)
    if key in ("pid", "startedAt", "lastActivityAt", "endedAt"):
        if not isinstance(obj, (int, float)) or obj <= 0:
            raise ValueError(f"Invalid {key} {obj!r}")
        return f"<{key}>"
    return obj


@unittest.skipUnless(os.environ.get("VAMPYRE_REFERENCE_BINARY") and os.environ.get("VAMPYRE_COSMIC_REFERENCE_DIR"),
                     "set VAMPYRE_REFERENCE_BINARY and VAMPYRE_COSMIC_REFERENCE_DIR for live Cosmic comparisons")
class CosmicReference(unittest.TestCase):
    maxDiff = 5000

    def invoke(self, harness, exe, *flags):
        cmd = [exe, *harness.base_args, "--mode", "json", "--approve", *flags, "Hi"]
        proc = subprocess.Popen(cmd, cwd=harness.cwd, env=harness.env, start_new_session=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            output, err = proc.communicate(timeout=180)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate()
            raise
        self.assertEqual(proc.returncode, 0, err[-1000:])
        rows = [json.loads(line) for line in output.splitlines() if line.startswith("{")]
        return [row for row in rows if row["type"] == "tool_execution_end"]

    def exercise(self, exe, extensions):
        harness = Tree()
        harness.setUp()
        try:
            harness.settings({"extensions": extensions, "retry": {"enabled": False}})
            harness.scripts = [("codemode", {"code": PROGRAM})]
            ends = self.invoke(harness, exe, "--tools", "+codemode")
            self.assertEqual([row["toolName"] for row in ends], EXPECTED, str(ends[-1:])[:1000])
            self.assertEqual(len(harness.children), 1)
            receipts = [("prompt", "root", model_contract(harness.roots[0])),
                        ("prompt", "child", model_contract(harness.children[0]))]
            ids = {}
            for event in ends:
                cli.check_contract(event)
                result = event["result"]
                self.assertFalse(event["isError"], str(result)[:400])
                if event["toolName"] == "codemode":
                    self.assertIn("complete", result["content"][0]["text"])
                    continue
                if event["toolName"] == "agent_await":
                    target, = result["structuredContent"]["targets"]
                    self.assertEqual(target["state"], "completed")
                    path = Path(target["report"]["path"])
                    self.assertTrue(path.is_relative_to(harness.agent))
                    self.assertEqual(path.read_text(), "Done ✓")
                for key in ("structuredContent", "details"):
                    receipts.append((event["toolName"], key, stable(result[key], harness.dir, ids)))
            return receipts
        finally:
            harness.doCleanups()


    def worktree(self, exe, extensions):
        from workspaces import Workspaces
        harness = Workspaces()
        harness.setUp()

        def next_action(peer, request):
            outputs = [m["content"] for m in request["messages"] if m["role"] == "tool"]
            count = len(outputs)
            body = "\n".join(x if isinstance(x, str) else json.dumps(x) for x in outputs)
            if count == 1:
                match = re.search(r"agent-[0-9a-z]{10}", body)
                return ("agent_await", {"runIds": [match[0]], "timeoutSeconds": 90}) if match else None
            if count == 2:
                return "agent_worktree", {"action": "list"}
            worktree = re.search(r'(?i)(?:workspaceId|worktree|workspace)[=\s":]+([a-f0-9-]{36})', body)
            if not worktree:
                return None
            if count == 3:
                return "agent_worktree", {"action": "review", "workspaceId": worktree[1]}
            rev = re.search(r"immutable revision ([a-f0-9]{40,64})", body)
            if count in (4, 5) and rev:
                return "agent_worktree", {"action": "prepare" if count == 4 else "apply",
                                         "workspaceId": worktree[1], "revisionId": rev[1]}

        try:
            harness.settings({"extensions": extensions, "retry": {"enabled": False}})
            harness.child_steps = [("write", {"path": "note.txt", "content": "worker text\n"}), None]
            harness.scripts = [start(launch("worker", name="Reviewer", task="write a note",
                                            context="fresh", isolation="worktree")), *([next_action] * 5)]
            index = harness.git("write-tree")
            ends = self.invoke(harness, exe)
            self.assertEqual([e["toolName"] for e in ends], ["agent_start", "agent_await"] + ["agent_worktree"] * 4)
            self.assertEqual(harness.note.read_text(), "worker text\n")
            self.assertEqual(harness.git("write-tree"), index)
            self.assertEqual(harness.git("show", ":note.txt"), "a note\n")
            results = [event["result"] for event in ends]
            wid = results[0]["details"]["startEntries"][0]["workspaceId"]
            self.assertEqual(results[2]["details"]["entries"][0]["workspaceId"], wid)
            revision = results[3]["details"]["revisionId"]
            self.assertEqual(results[4]["details"]["preparationId"], results[5]["details"]["preparationId"])
            self.assertEqual(results[5]["details"]["testing"], "parent-tested")
            views, ids = [], {}
            for i, (event, result) in enumerate(zip(ends, results)):
                cli.check_contract(event)
                self.assertFalse(event["isError"], str(result)[:400])
                details = result["details"]
                if i == 1:
                    # Cosmic can return completion before inspecting the worker.
                    # vamp always includes the inspected proposal on this path.
                    outcome = details["cards"][0].pop("workspaceOutcome", None)
                    if not extensions or outcome is not None:
                        self.assertEqual(outcome, {
                            "status": "proposal", "changedFileCount": 1,
                            "diffStat": {"addedLines": 1, "deletedLines": 1,
                                         "files": [{"path": "note.txt", "addedLines": 1, "deletedLines": 1}]}})
                if i >= 3:
                    self.assertEqual(details["workspaceId"], wid)
                    self.assertEqual(details["revisionId"], revision)
                    details["revisionId"] = "<commit>"
                    text = result["content"][0]["text"].encode("utf-16-le")
                    position = details["displayContent"]
                    start_byte = 2 * position["offset"]
                    fragment = text[start_byte:start_byte + 2 * position["length"]].decode("utf-16-le")
                    if i == 3:
                        self.assertIn("+worker text", fragment)
                    views.append(fragment)
                views.append(stable(details, harness.dir, ids))
                if "structuredContent" in result:
                    views.append(stable(result["structuredContent"], harness.dir, ids))
            return views
        finally:
            harness.doCleanups()

    def selection_notes(self, exe, extensions):
        """Keep route constraints out of the child's warning slot."""
        h = Tree()
        h.setUp()
        try:
            h.settings({"extensions": extensions, "retry": {"enabled": False}})
            agent = {"profile": "explorer", "description": "Review", "instructions": "Inspect only.",
                     "tools": {"allow": ["edit", "read", "write"]}, "isolation": "shared-checkout"}
            h.configure("subagents", {"version": 6, "agents": {"scan": agent, "blocked": dict(agent, isolation="worktree")}})
            h.child_steps = [("agent_contact_parent", {"kind": "warning", "message": "Unstaged changes. Check the files."})]

            def step(peer, req):
                replies = [x["content"] for x in req["messages"] if x["role"] == "tool"]
                key = re.search(r"agent-[0-9a-z]{10}", json.dumps(replies))[0]
                if len(replies) == 1:
                    return "agent_await", {"runIds": [key], "timeoutSeconds": 60}
                return "agent_read", {"agentIds": [key], "verbose": True}

            h.scripts = [start({"agent": "scan", "task": "Inspect", "name": "Inspector"},
                               {"agent": "blocked", "task": "Cannot start"}), step, step]
            events = self.invoke(h, exe)
            self.assertEqual([e["isError"] for e in events], [True, False, False])
            self.assertEqual(len(h.children), 2)
            self.assertFalse({"edit", "write"}.intersection(tools(h.children[0])))
            note = events[0]["result"]["details"]["startEntries"][0]["warning"]
            self.assertIn("Withheld the agent's edit, write", note)
            self.assertIn("Ignored the agent's isolation", note)
            card = events[1]["result"]["details"]["cards"][0]
            self.assertEqual(card["selection"]["warning"], note)
            self.assertEqual(card["warningSource"], "child")
            issues = events[2]["result"]["details"]["agents"][0]["issues"]
            self.assertEqual(issues[0]["message"], "Inspector: Unstaged changes")
            self.assertEqual(issues[1]["detail"], note)
            return model_contract(h.roots[0]), model_contract(h.children[0]), self.receipts(h, events)
        finally:
            h.doCleanups()

    def test_live_custom_agent_selection_and_child_diagnostics(self):
        extensions = extension_paths(Path(os.environ["VAMPYRE_COSMIC_REFERENCE_DIR"]))
        expected = self.selection_notes(os.environ["VAMPYRE_REFERENCE_BINARY"], extensions)
        self.assertEqual(expected, self.selection_notes(cli.BIN, []))

    def interrupted_assignment(self, exe, extensions, reason):
        """An incomplete response is evidence, never a report or a second launch."""
        h = Tree()
        h.setUp()
        try:
            h.settings({"extensions": extensions, "retry": {"enabled": False}})
            model = {"model": "lab/demo", "effort": "default", "context": "fresh", "writeIntent": "read-only"}
            routes = {"explorer": [dict(model, model="lab/missing"), model, dict(model, effort="high")]}
            h.configure("subagents", {"version": 6, "profileSets": {"Studio": {"profiles": routes}},
                                       "defaultProfileSet": "Studio"})
            serve = h.serve_model
            attempts = []

            def interrupt_first(peer, req):
                if "agent_contact_parent" in tools(req):
                    attempts.append(req)
                    if len(attempts) == 1:
                        if reason == "length":
                            peer.send_response(200)
                            peer.send_header("Content-Type", "text/event-stream")
                            peer.end_headers()
                            peer.chunk({"content": "a partial answer"})
                            peer.chunk({}, "length")
                            peer.wfile.write(b"data: [DONE]\r\n\r\n")
                        else:
                            data = b'{"error":{"message":"Fixture refused this assignment","code":"invalid_request_error"}}'
                            peer.send_response(400)
                            peer.send_header("Content-Type", "application/json")
                            peer.send_header("Content-Length", str(len(data)))
                            peer.end_headers()
                            peer.wfile.write(data)
                        return
                serve(peer, req)

            def next_step(peer, req):
                replies = [x["content"] for x in req["messages"] if x["role"] == "tool"]
                key = re.search(r"agent-[0-9a-z]{10}", json.dumps(replies))[0]
                wait = ("agent_await", {"runIds": [key], "timeoutSeconds": 60})
                return {1: wait, 2: ("agent_read", {"agentIds": [key], "verbose": True}),
                        3: ("agent_send", {"to": key, "message": "Recover."}),
                        4: wait, 5: ("agent_read", {"agentIds": [key]})}.get(len(replies))

            h.serve_model = interrupt_first
            h.scripts = [start(launch("explorer", task="reply to first", name="Child"))] + [next_step] * 5
            events = self.invoke(h, exe)
            self.assertEqual([e["isError"] for e in events], [False] * 6)
            self.assertEqual(len(attempts), 2)
            self.assertIn("Recover.", json.dumps(attempts[1]))
            failed, final = (events[i]["result"]["details"]["cards"][0] for i in (1, 4))
            self.assertEqual((failed["state"], failed["reportStatus"], failed["reportGeneration"]), ("failed", "missing", 0))
            self.assertEqual((final["state"], final["reportGeneration"]), ("completed", 2))
            self.assertEqual(failed["id"], final["id"])
            first = events[2]["result"]["details"]["agents"][0]
            self.assertEqual(first["source"], "assistant" if reason == "length" else "error")
            self.assertIn("a partial answer" if reason == "length" else "Fixture refused", first["text"])
            return self.receipts(h, events)
        finally:
            h.doCleanups()

    def check_completed_await(self, reference, native, generation):
        # Cosmic can publish the report while its RPC child is still closing.
        # Only this snapshot can differ. The native worker has already settled.
        for receipt in (reference, native):
            self.assertEqual(receipt[0], "agent_await")
            self.assertEqual(receipt[2]["outcome"], "finished")
            card, = receipt[1]["cards"]
            self.assertEqual((card["state"], card["reportGeneration"]), ("completed", generation))
        self.assertNotIn("cleanup", native[1]["cards"][0])
        upstream = reference[1]["cards"][0]
        if "cleanup" in upstream:
            self.assertEqual(upstream.pop("cleanup"), {"disposition": "pending"})

    def check_resume_delivery(self, results, send_index):
        # Vampyre additionally tracks each resumed message through delivery.
        # Verify that contract before comparing every shared field with Cosmic.
        tool, details, _ = results[send_index]
        self.assertEqual(tool, "agent_send")
        self.assertEqual(details["disposition"], "resumed")
        self.assertEqual(details.pop("delivery"), "queued")
        message = details.pop("messageId")
        self.assertRegex(message, r"^message-[1-9][0-9]*$")
        tool, details_read, content = results[send_index + 2]
        self.assertEqual(tool, "agent_read")
        expected = [{"id": message, "status": "acknowledged", "to": details["to"]}]
        for payload in (details_read, content):
            self.assertEqual(payload.pop("receipts"), expected)

    def test_live_provider_failure_and_partial_output_before_retry(self):
        extensions = extension_paths(Path(os.environ["VAMPYRE_COSMIC_REFERENCE_DIR"]))
        for reason in ("length", "error"):
            with self.subTest(reason=reason):
                reference = self.interrupted_assignment(os.environ["VAMPYRE_REFERENCE_BINARY"], extensions, reason)
                native = self.interrupted_assignment(cli.BIN, [], reason)
                # A failed Pi process can publish its terminal card before
                # the cleanup owner schedules its close. The subsequent
                # read must expose that cleanup in both implementations.
                pending = {"disposition": "pending"}
                upstream_card = reference[1][1]["cards"][0]
                self.assertIn(upstream_card.get("cleanup"), (None, pending))
                self.assertEqual(native[1][1]["cards"][0]["cleanup"], pending)
                for receipts in (reference, native):
                    self.assertEqual(receipts[2][2]["agents"][0]["status"]["cleanup"], pending)
                upstream_card.setdefault("cleanup", pending)
                self.check_completed_await(reference[4], native[4], 2)
                self.check_resume_delivery(native, 3)
                self.assertEqual(reference, native)

    @staticmethod
    def receipts(h, events):
        receipts = []
        ids = {}
        for event in events:
            cli.check_contract(event)
            result = event["result"]
            receipts.append((event["toolName"], stable(result["details"], h.dir, ids),
                             stable(result.get("structuredContent"), h.dir, ids)))
        return receipts

    def assignments(self, exe, extensions):
        """Compare partial and failed calls, static skips, messages and resumed report generations."""
        h = Tree()
        h.setUp()
        try:
            h.settings({"extensions": extensions, "retry": {"enabled": False}})
            model = {"model": "lab/demo", "effort": "default", "context": "fresh", "writeIntent": "read-only"}
            routes = {"explorer": [dict(model, model="lab/missing"), model], "planner": "disabled"}
            h.configure("subagents", {"version": 6, "profileSets": {"Studio": {"profiles": routes}},
                                       "defaultProfileSet": "Studio"})
            h.scripts = [start(launch("planner", name="Blocked")),
                         start(launch(model={"model": "lab/missing", "effort": "high"})),
                         start(launch(), launch("planner"))]

            def step(peer, request):
                replies = [x["content"] for x in request["messages"] if x["role"] == "tool"]
                run = re.search(r"agent-[0-9a-z]{10}", json.dumps(replies))
                if not run:
                    return None
                key = run[0]
                return {3: ("agent_await", {"runIds": [key], "timeoutSeconds": 60}),
                        4: ("agent_send", {"to": key, "message": "Please verify this again."}),
                        5: ("agent_await", {"runIds": [key], "timeoutSeconds": 60}),
                        6: ("agent_read", {"agentIds": [key, "missing"]}),
                        7: ("agent_lifecycle", {"action": "stop", "runIds": ["missing"]}),
                        8: ("agent_send", {"to": "missing", "message": "one more"}),
                        9: ("agent_await", {"runIds": ["missing"]})}.get(len(replies))

            h.scripts.extend([step] * 7)
            events = self.invoke(h, exe)
            self.assertEqual([e["isError"] for e in events],
                             [True, True, True, False, False, False, False, True, True, True])
            self.assertEqual(len(h.children), 2)
            self.assertIn("Please verify this again.", json.dumps(h.children[1]))
            self.assertEqual(events[2]["result"]["structuredContent"]["outcome"], "partial")
            self.assertEqual(events[5]["result"]["details"]["cards"][0]["reportGeneration"], 2)
            return self.receipts(h, events)
        finally:
            h.doCleanups()

    def test_live_failure_recovery_and_resumed_assignment(self):
        extensions = extension_paths(Path(os.environ["VAMPYRE_COSMIC_REFERENCE_DIR"]))
        reference = self.assignments(os.environ["VAMPYRE_REFERENCE_BINARY"], extensions)
        actual = self.assignments(cli.BIN, [])
        self.assertEqual(len(reference), len(actual))
        self.check_resume_delivery(actual, 4)
        for index, (expected, found) in enumerate(zip(reference, actual)):
            with self.subTest(index=index, tool=expected[0]):
                if index in (3, 5):
                    self.check_completed_await(expected, found, 1 if index == 3 else 2)
                self.assertEqual(expected, found)

    def test_live_worktree_writer_review_preparation_and_publication(self):
        extensions = extension_paths(Path(os.environ["VAMPYRE_COSMIC_REFERENCE_DIR"]))
        reference = self.worktree(os.environ["VAMPYRE_REFERENCE_BINARY"], extensions)
        self.assertEqual(reference, self.worktree(cli.BIN, []))

    def task_receipts(self, exe, extensions):
        harness = Tree()
        harness.setUp()
        try:
            harness.settings({"extensions": extensions, "retry": {"enabled": False}})
            harness.scripts = [("codemode", {"code": r"""
const run=tools.background_task
const {task:{id}}=await run({action:"start",name:"  probe ",notify:"failure",
   command:"sleep 0.25; printf 'point  one\\nsrc/build.ts(19,5): error TS1001: Missing input.\\n'; exit 3"})
const done=await run({action:"wait",until:"exit",waitSeconds:800,id})
await run({action:"wait",until:"output",contains:"  ",id})
await run({action:"wait",until:"output",contains:["unseen"],id})
await run({action:"logs",id,tailLines:1})
await run({action:"logs",id,afterCursor:done.nextCursor})
await run({action:"list",state:"active"})
await run({action:"stop",id})
for (const request of [
  {action:"logs",id,afterCursor:done.nextCursor+1},
  {action:"logs",id,afterCursor:0,tailLines:1},
  {action:"wait",id,until:"exit",contains:"word"},
  {action:"wait",id,until:"output",contains:["","word"]},
  {action:"wait",id,until:"output"},
  {action:"wait"},
  {action:"clear",name:"name",command:"bad",force:true},
  {action:"status",id:"missing"},
  {action:"start",command:"true",cwd:"missing"}
]) { try { await run(request) } catch {} }
await run({action:"clear"})
return "verified"
"""})]
            events = self.invoke(harness, exe, "--tools", "+codemode")
            self.assertEqual([e["toolName"] for e in events], ["background_task"] * 18 + ["codemode"])
            self.assertFalse(events[-1]["isError"])
            self.assertEqual([e["isError"] for e in events[:-1]], [False] * 8 + [True] * 9 + [False])
            self.assertEqual(events[1]["result"]["structuredContent"]["task"]["cause"], "build.ts:19 Missing input")
            receipts, ids = [], {}
            for event in events[:-1]:
                cli.check_contract(event)
                result = stable(event["result"], harness.dir, ids)
                for part in result["content"]:
                    part["text"] = re.sub(r" · ran [0-9.]+(?:ms|s)\b", " · ran <duration>", part["text"])
                receipts.append(result)
            return receipts
        finally:
            harness.doCleanups()

    def test_live_background_waits_logs_and_rejections(self):
        cosmic = extension_paths(Path(os.environ["VAMPYRE_COSMIC_REFERENCE_DIR"]))
        expected = self.task_receipts(os.environ["VAMPYRE_REFERENCE_BINARY"], cosmic)
        actual = self.task_receipts(cli.BIN, [])
        for i, pair in enumerate(zip(expected, actual)):
            with self.subTest(index=i):
                self.assertEqual(*pair)

    def test_live_nested_results_and_saved_presentations(self):
        cosmic = extension_paths(Path(os.environ["VAMPYRE_COSMIC_REFERENCE_DIR"]))
        reference = self.exercise(os.environ["VAMPYRE_REFERENCE_BINARY"], cosmic)
        actual = self.exercise(cli.BIN, [])
        self.assertEqual(len(reference), len(actual))
        for i, (expected, got) in enumerate(zip(reference, actual)):
            with self.subTest(index=i, tool=expected[0], view=expected[1]):
                self.assertEqual(expected, got)
