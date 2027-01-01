"""Exercise the public plugin through the real CLI, RPC and CodeMode worker."""
from pathlib import Path
import hashlib
import json
import os
import re
import threading
import time
import types
import unittest
from native import Native


def launch(profile="explorer", task="inspect the fixture", **kw):
    return {"task": task, "profile": profile, **kw}


def start(*items):
    return "agent_start", {"agents": items or [launch()]}


def tools(req):
    return {t["function"]["name"]: t["function"] for t in req.get("tools", [])}


def content(req):
    return json.dumps(req["messages"], ensure_ascii=False)


def batch(items, extra=""):
    return """
    const result = await tools.agent_start({agents:%s})
    const runIds = result.launches.filter(r=>r.runId).map(r=>r.runId)
    text(result)
    %s
    if(runIds.length) text(await tools.agent_await({runIds,timeoutSeconds:5}))
    """ % (json.dumps(items), extra)


class Tree(Native):
    """Separate scripts for the root and its concurrent child requests."""

    def setUp(self):
        super().setUp()
        self.lock = threading.Lock()
        self.roots, self.children = [], []
        self.child_steps = []
        self.arrived = threading.Event()
        self.wait_children = False

    def serve_model(self, peer, request):
        child = "agent_contact_parent" in tools(request)
        with self.lock:
            (self.children if child else self.roots).append(request)
            steps = self.child_steps if child else self.scripts
            choice = steps.pop(0) if steps else None
        if child:
            self.arrived.set()
            if self.wait_children:
                self.release.wait(5)
        if callable(choice):
            choice = choice(peer, request)
        peer.send_response(200)
        peer.send_header("Content-Type", "text/event-stream")
        peer.end_headers()
        peer.respond({"messages": [{"role": "user"}], "tools": request.get("tools")},
                     types.SimpleNamespace(tool=choice, finish="stop"))

    def call_tool(self, rpc, name, args, message="run an operation"):
        event = self.prompt(rpc, name, args, message)
        self.settled(rpc)
        return event["result"]

    def call_start(self, rpc, *items, message="root material"):
        result = self.call_tool(rpc, *start(*items), message=message)
        return result["structuredContent"]["launches"]

    def notice(self, rpc, kind, timeout=4):
        return rpc.until(lambda e: e["type"] == "message_end" and e["message"].get("customType") == kind, timeout)["message"]


class Observations(Tree):
    def test_partial_admission_and_live_wait_are_not_model_messages(self):
        self.wait_children = True
        jobs = [launch(name="Alpha"), launch(name="Beta")]
        self.scripts = [start(*jobs)]
        with self.rpc() as rpc:
            rpc.call("prompt", message="launch two")
            captured = []
            for n in range(1, 3):
                event = rpc.until(lambda e: e["type"] == "tool_execution_update" and e["toolName"] == "agent_start")
                captured.append(event["toolCallId"])
                details = event["partialResult"]["details"]
                self.assertEqual([row["name"] for row in details["startEntries"]], ["Alpha", "Beta"])
                self.assertEqual([row["status"] for row in details["startEntries"]],
                                 ["started"] * n + ["pending"] * (2 - n))
            receipt = rpc.until(lambda e: e["type"] == "tool_execution_end" and e["toolName"] == "agent_start")
            self.assertEqual(captured, [receipt["toolCallId"]] * 2)
            self.settled(rpc)
            ids = [row["runId"] for row in receipt["result"]["structuredContent"]["launches"]]
            self.assertNotIn("Processed 1 of 2 launches", content(self.roots[-1]))
            self.scripts = [("agent_await", {"runIds": ids, "timeoutSeconds": 4})]
            rpc.call("prompt", message="wait for both")
            update = rpc.until(lambda e: e["type"] == "tool_execution_update" and e["toolName"] == "agent_await")
            detail = update["partialResult"]["details"]
            self.assertEqual(detail["awaitedRunIds"], ids)
            self.assertEqual([c["id"] for c in detail["cards"]], ids)
            self.assertTrue(all("finalText" not in c for c in detail["cards"]))
            self.release.set()
            end = rpc.until(lambda e: e["type"] == "tool_execution_end" and e["toolName"] == "agent_await")
            self.assertEqual(end["toolCallId"], update["toolCallId"])
            self.assertEqual(end["result"]["structuredContent"]["outcome"], "finished")
            self.assertEqual([c["finalText"] for c in end["result"]["details"]["cards"]], ["Done ✓"] * 2)
            self.settled(rpc)
            self.assertNotIn("Waiting for subagents · 0/2", content(self.roots[-1]))
            self.assertEqual(sum(m["role"] == "tool" for m in self.roots[-1]["messages"]), 2)

    def test_wait_timeout_preserves_the_next_claim(self):
        self.wait_children = True
        with self.rpc() as rpc:
            child, = self.call_start(rpc, launch(name="Scout"))
            args = {"runIds": [child["runId"]], "timeoutSeconds": 1}
            held = self.call_tool(rpc, "agent_await", args)
            self.assertEqual(held["structuredContent"]["outcome"], "timed_out")
            self.assertTrue(held["details"]["cancelled"])
            self.assertEqual(held["details"]["timedOutSeconds"], 1)
            self.assertEqual(held["details"]["cards"][0]["state"], "running")
            self.scripts = [("agent_await", args)]
            rpc.call("prompt", message="wait again")
            rpc.until(lambda e: e["type"] == "tool_execution_update" and e["toolName"] == "agent_await")
            self.release.set()
            final = rpc.until(lambda e: e["type"] == "tool_execution_end" and e["toolName"] == "agent_await")
            self.assertEqual(final["result"]["details"]["cards"][0]["finalText"], "Done ✓")
            self.settled(rpc)


class WorkerLimit(Tree):
    def test_parent_wait_uses_child_deadline(self):
        self.env["VAMPYRE_CODEMODE_MAX_WORKERS"] = "1"
        self.child_steps = [("codemode", {"code": '// @options: {"timeout_ms":100}\nreturn "unreachable"'})]
        _, result = self.code(batch([launch()]))
        self.assertEqual(result["outcome"], "finished")
        message = self.children[-1]["messages"][-1]["content"]
        self.assertIn("Execution timed out after 100 ms while waiting for a free codemode worker", message)
        self.assertIn("The script did not start.", message)

    def test_waiting_children_share_slot_without_starvation(self):
        # The parent holds one worker. Its children must run their guest
        # scripts one at a time. A directory is an atomic overlap detector.
        self.env["VAMPYRE_CODEMODE_MAX_WORKERS"] = "1.5"  # invalid, fall back to 2
        action = "if mkdir owner; then sleep .1; rmdir owner; echo ok; else echo overlap; fi"
        code = "return await tools.bash({command:" + json.dumps(action) + "})"
        self.child_steps = [("codemode", {"code": code})] * 4
        _, result = self.code(batch([launch(task=f"inspect {i}") for i in range(4)]))
        self.assertEqual(result["outcome"], "finished")
        results = [r["messages"][-1]["content"] for r in self.children if r["messages"][-1]["role"] == "tool"]
        self.assertEqual(len(results), 4)
        for message in results:
            self.assertIn("ok", message)
            self.assertNotIn("overlap", message)


class Messaging(Tree):
    def test_parent_snapshot_and_a_child_wake_share_the_right_branch(self):
        busy_read = threading.Event()
        go_idle = threading.Event()

        def read_again(peer, req):
            busy_read.set()
            go_idle.wait(6)
            return "agent_read", {"agentIds": [" main ", "main", None, ""]}

        def wait_for_read(peer, req):
            busy_read.wait(5)

        self.scripts = [start(launch(name="Inspector")), wait_for_read]
        self.child_steps = [("agent_read", {"agentIds": ["main"]}), read_again,
                            ("agent_send", {"to": " main ", "message": "  Ship staging first.  "})]
        with self.rpc("--no-plugin", "intercom") as r:
            try:
                r.call("prompt", message="Plan delivery")
                self.settled(r)
                self.assertTrue(busy_read.is_set())
                first = self.children[1]["messages"][-1]["content"]
                self.assertIn("main (busy)", first)
                self.assertIn("Looking now.", first)
            finally:
                go_idle.set()
            note = self.notice(r, "pi-subagents-agent-message")
            self.settled(r)
            self.assertGreaterEqual(len(self.children), 3)
            next_read = self.children[2]["messages"][-1]["content"]
            self.assertEqual(next_read.count("main (idle)"), 1)
            self.assertIn("Done ✓", next_read)
            details = note["details"]
            self.assertEqual(details["to"], "main")
            self.assertEqual(details["fromName"], "Inspector")
            self.assertEqual(details["text"], "Ship staging first.")
            self.assertTrue(details["messageId"])
            self.assertIn("Message from " + details["from"], str(note["content"]))
            self.assertIn("peer agent", content(self.roots[-1]))
            self.assertEqual(content(self.roots[-1]).count("Ship staging first."), 1)
            self.assertIn("The main agent was idle", content(self.children[-1]))

    def test_control_batch_signals_every_target_and_preserves_partial_results(self):
        self.wait_children = True
        with self.rpc() as r:
            jobs = self.call_start(r, launch(name="First"), launch(name="Second"))
            ids = [row["runId"] for row in jobs]
            self.assertTrue(self.arrived.wait(2))
            paused = self.call_tool(r, "agent_lifecycle", {"action": "interrupt", "runIds": [*ids, "absent"]})
            data = paused["structuredContent"]
            self.assertEqual(data["outcome"], "partial")
            self.assertEqual([outcome["requestedRunId"] for outcome in data["results"]], [*ids, "absent"])
            self.assertEqual([row["target"]["state"] for row in data["results"][:-1]], ["paused"] * 2)
            self.assertEqual(data["results"][-1]["failure"]["code"], "SubagentNotFoundError")
            self.assertEqual(paused["details"]["runCount"], 2)
            self.assertEqual([row["id"] for row in paused["details"]["cards"]], ids)
            self.assertEqual(paused["details"]["actionFailures"][0]["id"], "absent")
            stopped = self.call_tool(r, "agent_lifecycle", {"action": "stop", "runIds": ids})
            self.assertEqual([row["target"]["state"] for row in stopped["structuredContent"]["results"]], ["stopped"] * 2)
            self.release.set()

    def test_wait_preview_preserves_the_single_full_question_notice(self):
        full = "Details " * 50 + "\nError: last line belongs to the question"
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": full})]
        self.wait_children = True
        with self.rpc() as r:
            child, = self.call_start(r)
            run = child["runId"]
            self.scripts.append(("agent_await", {"runIds": [run]}))
            r.call("prompt", message="wait for inspector")
            r.until(lambda e: e["type"] == "tool_execution_start" and e["toolName"] == "agent_await")
            self.release.set()
            result = r.until(lambda e: e["type"] == "tool_execution_end" and e["toolName"] == "agent_await")["result"]
            self.assertEqual(result["structuredContent"]["outcome"], "attention")
            self.assertNotIn("last line", result["content"][0]["text"])
            notice = self.notice(r, "pi-subagents-question")
            self.settled(r)
            self.assertEqual(notice["details"]["question"], full)
            self.assertEqual(content(self.roots[-1]).count("last line belongs"), 1)
            self.assertIn("\\n  Error: last line", content(self.roots[-1]))
            self.call_tool(r, "agent_send", {"to": run, "message": "yes"})
            self.assertEqual(len([e for e in r.events if e["type"] == "message_end" and
                                  e["message"].get("customType") == "pi-subagents-question"]), 1)

    def test_blank_targets_list_and_verbose_requires_names(self):
        with self.rpc() as r:
            reply = self.call_tool(r, "agent_read", {"agentIds": ["", "  ", None]})
            self.assertEqual(reply["structuredContent"]["agents"],
                             [dict(id="main", kind="main", name="main", state="busy", self=True)])
            result = self.prompt(r, "agent_read", {"verbose": True, "agentIds": []})
            self.settled(r)
            self.assertTrue(result["isError"])
            self.assertIn("verbose_without_agents", result["result"]["content"][0]["text"])

    def test_trimmed_guidance_and_sender_identity(self):
        self.wait_children = True
        with self.rpc() as r:
            run, = self.call_start(r, launch(name="Verifier"))
            agent = run["runId"]
            result = self.call_tool(r, "agent_send", {"to": " " + agent + " ", "message": "  Additional context.  "})
            self.assertEqual(result["details"]["disposition"], "guided")
            self.assertEqual(result["details"]["name"], "Verifier")
            self.assertEqual(result["details"]["delivery"], "queued")
            self.assertEqual(result["details"]["to"], agent)
            self.release.set()
            self.notice(r, "pi-subagents-completed")
            self.settled(r)
            self.assertIn("Message from main (the session's main agent)", content(self.children[-1]))
            self.assertIn("Additional context.", content(self.children[-1]))
            self.assertIn("peer agent", content(self.children[-1]))
            read = self.call_tool(r, "agent_read", {"agentIds": [agent]})
            receipt = {"to": agent, "id": result["details"]["messageId"], "status": "acknowledged"}
            self.assertEqual(read["structuredContent"]["receipts"], [receipt])


class AgentTests(Tree):
    def test_generated_names_count_named_runs_and_restart_with_each_session(self):
        with self.rpc() as r:
            # Claim all three reports in the launching turn. Unclaimed
            # completions would wake a new turn during new_session.
            def wait_all(peer, req):
                ids = list(dict.fromkeys(re.findall(r"agent-[0-9a-z]{10}", content(req))))
                return "agent_await", {"runIds": ids, "timeoutSeconds": 10}

            self.scripts.extend([start(launch(), launch(name="  Code \t reader  "), launch()), wait_all])
            r.call("prompt", message="root material")
            started = r.until(lambda e: e["type"] == "tool_execution_end" and e["toolName"] == "agent_start")
            rows = started["result"]["structuredContent"]["launches"]
            reports = r.until(lambda e: e["type"] == "tool_execution_end" and e["toolName"] == "agent_await")
            self.assertEqual(reports["result"]["structuredContent"]["outcome"], "finished")
            self.settled(r)
            self.assertEqual([item["name"] for item in rows], ["subagent-1", "Code reader", "subagent-3"])
            self.assertEqual(len({item["runId"] for item in rows}), 3)
            r.call("new_session")
            row, = self.call_start(r, launch())
            self.assertEqual(row["name"], "subagent-1")


    def test_child_inherits_pending_mcp_without_opening_another_server(self):
        import mcp
        import sys

        log = self.dir / "pending-mcp.log"
        server = {"command": sys.executable, "args": [str(mcp.FIXTURE.resolve()), str(log)],
                  "env": {"DELAY_INIT": "0.45"}, "exposure": "codemode"}
        (self.agent / "mcp.json").write_text(json.dumps({"mcpServers": {mcp.SERVER: server}}))
        code = 'return (await tools.mcp.demo_server.get_one({key:"child"})).structuredContent.yes'
        self.child_steps = [("codemode", {"code": code})]
        _, waited = self.code(batch([launch()]))
        self.assertEqual(waited["outcome"], "finished")
        self.assertIn("true", self.children[-1]["messages"][-1]["content"])
        records = list(map(json.loads, log.read_text().splitlines()))
        self.assertEqual(sum(r.get("method") == "initialize" for r in records), 1)
        self.assertEqual([r["params"]["arguments"] for r in records if r.get("method") == "tools/call"],
                         [{"key": "child"}])

    def test_loaded_mcp_tools_do_not_escape_the_requesting_child(self):
        import mcp
        import sys

        log = self.dir / "search-sharing.log"
        server = {"command": sys.executable, "args": [str(mcp.FIXTURE.resolve()), str(log)],
                  "exposure": "direct", "toolExposure": {"get-one": "deferred", "secret": "hidden"}}
        (self.agent / "mcp.json").write_text(json.dumps({"mcpServers": {mcp.SERVER: server}}))
        self.child_steps = [("tool_search", {"query": "get-one", "limit": 1}),
                            (mcp.TOOL, {"key": "child-only"})]
        script = "\n".join("{\n" + batch([launch(task=task)]) + "\n}" for task in ("lookup", "separate"))
        _, first, _, second = self.code(script)
        self.assertEqual([first["outcome"], second["outcome"]], ["finished", "finished"])
        self.assertNotIn(mcp.TOOL, tools(self.children[0]))
        self.assertIn(mcp.TOOL, tools(self.children[1]))
        self.assertIn("The content", self.children[2]["messages"][-1]["content"])
        self.assertNotIn(mcp.TOOL, tools(self.children[-1]))
        self.assertTrue(all(mcp.TOOL not in tools(req) for req in self.roots))
        calls = [item.get("method") for item in map(json.loads, log.read_text().splitlines())]
        self.assertEqual(calls.count("initialize"), 1)
        self.assertEqual(calls.count("tools/call"), 1)

    def test_concurrent_children_reconnect_one_dead_mcp_pipe(self):
        import mcp
        import sys

        log = self.dir / "restarted.log"
        server = {"command": sys.executable, "args": [str(mcp.FIXTURE.resolve()), str(log)],
                  "env": {"DELAY_INIT": "0.1"}, "exposure": "direct"}
        (self.agent / "mcp.json").write_text(json.dumps({"mcpServers": {mcp.SERVER: server}}))
        self.scripts.append((mcp.TOOL, {"key": "drop"}))
        self.child_steps = [(mcp.TOOL, {"key": f"reverse-{i}"}) for i in range(4)]
        actions = self.invoke("codemode", {"code": batch([launch(task=f"test {i}") for i in range(4)])},
                              "--tools", "+codemode")
        self.assertTrue(actions[0]["isError"])
        self.assertFalse(actions[-1]["isError"], actions[-1])
        records = list(map(json.loads, log.read_text().splitlines()))
        self.assertEqual(sum(r.get("method") == "initialize" for r in records), 2)
        calls = [r for r in records if r.get("method") == "tools/call"]
        self.assertEqual(len(calls), 5)
        completed = [req["messages"] for req in self.children if req["messages"][-1]["role"] == "tool"]
        self.assertEqual(len(completed), 4)
        for history in completed:
            self.assertIn("reply to reverse-", history[-1]["content"])

    def test_shared_mcp_replies_are_routed_to_their_callers(self):
        import mcp
        import sys

        log = self.dir / "shared-mcp.log"
        server = {"command": sys.executable, "args": [str(mcp.FIXTURE.resolve()), str(log)],
                  "exposure": "direct", "timeout": 2}
        (self.agent / "mcp.json").write_text(json.dumps({"mcpServers": {mcp.SERVER: server}}))
        self.child_steps = [(mcp.TOOL, {"key": f"reverse-{i}"}) for i in range(4)]
        _, waited = self.code(batch([launch(task=f"test {i}") for i in range(4)]))
        self.assertEqual(waited["outcome"], "finished")
        records = list(map(json.loads, log.read_text().splitlines()))
        self.assertEqual(sum(r.get("method") == "initialize" for r in records), 1)
        calls = [r for r in records if r.get("method") == "tools/call"]
        self.assertEqual(len(calls), 4)
        self.assertEqual(len({r["id"] for r in calls}), 4)
        completed = [req["messages"] for req in self.children if req["messages"][-1]["role"] == "tool"]
        self.assertEqual(len(completed), 4)
        for history in completed:
            name = json.loads(history[-2]["tool_calls"][0]["function"]["arguments"])["key"]
            self.assertEqual(history[-1]["content"], "reply to " + name)

    def test_fresh_read_only_report_delivery_usage_and_resume(self):
        self.wait_children = True
        with self.rpc() as r:
            run = self.call_start(r)[0]
            self.assertTrue(self.arrived.wait(2))
            self.assertEqual(run["state"], "running")
            self.assertEqual(run["context"], "fresh")
            self.assertEqual(run["writeIntent"], "read-only")
            req = self.children[0]
            self.assertIn("read", tools(req))
            self.assertIn("bash", tools(req))
            self.assertFalse({"write", "edit", "session_send", "ask_user"} & tools(req).keys())
            self.assertNotIn("root material", content(req))
            self.assertIn("Assigned task:", content(req))
            self.assertIn("assigned profile is explorer", content(req))
            props = tools(req)["agent_start"]["parameters"]["properties"]["agents"]["items"]["properties"]
            self.assertFalse({"model", "isolation"} & props.keys())
            self.release.set()
            notice = self.notice(r, "pi-subagents-completed")
            self.settled(r)
            self.assertIn(run["runId"], json.dumps(notice))
            self.assertIn("automated extension message", content(self.roots[-1]))
            stats = r.call("get_session_stats")
            self.assertEqual(stats["tokens"]["total"], 109 * (len(self.roots) + len(self.children)))
            report, = list((self.agent / "subagents/reports").rglob("*.md"))
            self.assertEqual(report.read_text(), "Done ✓")
            self.assertEqual(report.stat().st_mode & 0o777, 0o600)
            self.call_tool(r, "agent_send", {"to": run["runId"], "message": "and now follow up"})
            if content(self.roots[-1]).count("Report from agent-") < 2:
                self.notice(r, "pi-subagents-completed")
                self.settled(r)
            self.assertIn("and now follow up", content(self.children[-1]))
            self.assertIn("Assigned task:", content(self.children[-1]))
            self.assertEqual(len(list(report.parent.glob("*.md"))), 2)

    def test_mixed_batch_and_one_shot_await(self):
        items = [launch(name="one"), launch("worker"), launch(task="another", name="two")]
        code = batch(items) + """
        text(await tools.agent_await({runIds}))
        text(await tools.agent_read({agentIds:runIds}))
        """
        started, waited, again, read = self.code(code)
        self.assertEqual(started["outcome"], "partial")
        self.assertEqual([row["index"] for row in started["launches"]], [0, 1, 2])
        self.assertEqual(started["launches"][1]["failure"]["code"], "scripted_writer_not_supported")
        self.assertEqual(len(self.children), 2)
        self.assertEqual(waited["outcome"], "finished")
        for target in waited["targets"]:
            self.assertTrue(target["finished"])
            self.assertEqual(target["report"]["status"], "delivered")
            self.assertEqual(Path(target["report"]["path"]).read_text(), "Done ✓")
        self.assertEqual([t["report"]["status"] for t in again["targets"]], ["already_delivered"] * 2)
        self.assertEqual([t["text"] for t in read["agents"]], ["Done ✓"] * 2)
        for item in read["agents"]:
            self.assertEqual(item["source"], "report")
            self.assertEqual(item["reportGeneration"], 1)
            self.assertFalse(item["truncated"])
        self.assertNotIn("pi-subagents-completed", content(self.roots[-1]))

    def test_reject_malformed_batch_before_admitting_any_launch(self):
        event, = self.invoke(*start(launch(), launch(garbage="unexpected")))
        self.assertTrue(event["isError"])
        self.assertIn("invalid_arguments", event["result"]["content"][0]["text"])
        self.assertFalse(self.children)

    def test_profile_preflight_and_branch_copy(self):
        items = [
            launch("oracle"), launch("planner"), launch(context="fresh"),
            launch(model={"model": "lab/demo-alpha", "effort": "high"}),
            launch(model={"model": "lab/demo-alpha"}),
            launch(isolation="worktree"),
        ]
        started, waited = self.code(batch(items))
        rows = started["launches"]
        self.assertEqual([row.get("context") for row in rows], ["fork", "fork", "fresh", None, "fresh", None])
        self.assertEqual([row["failure"]["code"] for row in rows if "failure" in row],
                         ["model_override_unavailable", "isolation_requires_writer"])
        self.assertEqual(sum("perform one test" in content(r) for r in self.children), 2)
        self.assertEqual(len(self.children), 4)
        self.assertEqual(len(waited["targets"]), 4)
        self.assertTrue(all(r["state"] == "completed" for r in waited["targets"]))
        failed, = self.code(batch([launch("oracle")]), "--no-session")
        self.assertEqual(failed["launches"][0]["failure"]["code"], "fork_context_unavailable")

    def test_print_drains_pending_children(self):
        self.scripts.append(start(launch(), launch(), launch()))
        result = self.cli("-p", "run these")
        self.assertEqual(result.stdout.strip(), "Done ✓")
        self.assertEqual(len(self.children), 3)
        self.assertEqual(len(list((self.agent / "subagents/reports").rglob("*.md"))), 3)
        self.assertIn("Background subagent", content(self.roots[-1]))
        self.assertEqual(content(self.roots[-1]).count("Report from agent-"), 3)

    def test_question_wakes_parent_and_warning_does_not(self):
        self.child_steps = [("agent_contact_parent", {"kind": kind, "message": msg}) for kind, msg in [
            ("warning", "slow tests"), ("question", "Which directory?\nNeed an answer")]]
        with self.rpc() as r:
            run = self.call_start(r)[0]
            question = self.notice(r, "pi-subagents-question")
            self.assertIn("Which directory?", json.dumps(question))
            self.assertEqual(question["details"]["kind"], "question")
            self.assertEqual(question["details"]["id"], run["runId"])
            self.settled(r)
            read = self.call_tool(r, "agent_read", {"agentIds": [run["runId"]]})
            status = read["structuredContent"]["agents"][0]["status"]
            self.assertEqual(status["state"], "waiting_for_parent")
            self.assertEqual(status["warnings"], [{"source": "child", "message": "slow tests"}])
            self.assertEqual(status["report"], {"status": "not_finished"})
            snapshot = read["structuredContent"]["agents"][0]
            display, = read["details"]["agents"]
            self.assertEqual(display["source"], "question")
            pending, warning = display["issues"]
            self.assertEqual(pending["code"], run["runId"] + ":parent-question")
            self.assertEqual(pending["message"], run["name"] + " asks: Which directory?…")
            self.assertEqual(pending["severity"], "attention")
            self.assertEqual(warning["message"], run["name"] + ": slow tests")
            self.assertEqual(warning["severity"], "info")
            self.assertEqual(display["text"], "Which directory?\nNeed an answer")
            self.assertEqual(snapshot["text"], "Looking now.")
            self.assertEqual(snapshot["source"], "assistant")
            self.assertEqual(snapshot["reportGeneration"], 0)
            self.assertEqual(len(self.children), 2)
            answer = self.call_tool(r, "agent_send", {"to": run["runId"], "message": "read docs"})
            self.assertEqual(answer["details"]["disposition"], "answered")
            if not any("Report from " in content(q) for q in self.roots):
                self.notice(r, "pi-subagents-completed")
                self.settled(r)
            self.assertIn("Parent reply: read docs", content(self.children[-1]))
            path = Path(r.call("get_state")["sessionFile"])
            key = question["details"]["questionId"]
            log = [json.loads(line) for line in path.read_text().splitlines()]
            receipts = [entry["data"] for entry in log if entry.get("type") == "custom"
                        and entry["customType"] == "pi-subagents-question-answer"]
            self.assertEqual(receipts, [dict(questionId=key)])
            self.assertNotIn(key, content(self.roots[-1]))

    def test_custom_agent_filters_and_configuration(self):
        route = {"model": "lab/demo", "writeIntent": "read-only", "context": "fresh", "effort": "medium"}
        self.configure("subagents", {
            "version": 6, "profileSets": {"scan": {"profiles": {
                "explorer": [{"model": "lab/missing", "writeIntent": "read-only", "effort": "default", "context": "fresh"}, route],
                "planner": "disabled",
            }}},
            "nesting": {"maxDepth": 1, "maxActiveRuns": 1},
            "agents": {"audit": {"profile": "explorer", "description": "Review", "instructions": "Check the receipts",
                                 "tools": {"allow": ["read"]}}},
        })
        code = 'text(await tools.agent_profiles({profile:"explorer"}));' + batch([
            {"agent": "audit", "task": "notes"}, launch("planner"), launch("explorer"),
        ])
        profiles, starts, waited = self.code(code, "--subagents-profile-set", "global:scan")
        self.assertEqual(profiles["profiles"][0]["source"], "global")
        self.assertEqual([c["status"] for c in profiles["profiles"][0]["candidates"]], ["skipped", "eligible"])
        audit, = profiles["agents"]
        self.assertEqual((audit["name"], audit["source"], audit["profile"]), ("audit", "global", "explorer"))
        self.assertEqual(audit["tools"]["allow"], ["read"])
        self.assertEqual([c["status"] for c in audit["candidates"]], ["skipped", "eligible"])
        self.assertNotIn("Check the receipts", json.dumps(profiles))
        self.assertEqual(starts["launches"][0]["agent"], "audit")
        self.assertEqual(starts["launches"][1]["failure"]["code"], "profile_no_eligible_model")
        self.assertEqual(starts["launches"][2]["failure"]["code"], "tree_capacity")
        self.assertEqual(waited["outcome"], "finished")
        child, = self.children
        self.assertFalse({"bash", "background_task", "agent_start", "codemode"} & tools(child).keys())
        self.assertIn("Check the receipts", content(child))
        self.assertIn("agent", tools(self.roots[0])["agent_start"]["parameters"]["properties"]["agents"]["items"]["properties"])

    def test_project_roles_fail_closed_without_exposing_shadowed_definitions(self):
        role = {"profile": "explorer", "description": "Audit", "instructions": "Private notes"}
        self.configure("subagents", {"version": 6, "agents": {"audit": role, "same": role}})
        self.configure("subagents", {"version": 6, "agents": {
            "audit": {**role, "tools": {"allow": ["read,write"]}},
            "same": {**role, "description": "Project", "tools": {"deny": ["bash"]}},
            "bad": {**role, "writeIntent": "read-only", "isolation": "worktree"},
        }}, project=True)
        profiles, = self.code('text(await tools.agent_profiles({}))', "--approve")
        agent, = profiles["agents"]
        self.assertEqual((agent["name"], agent["source"], agent["description"]), ("same", "project", "Project"))
        self.assertEqual(agent["tools"]["deny"], ["bash"])
        self.assertEqual(profiles["invalidAgents"], [{"scope": "project", "name": k} for k in ("audit", "bad")])
        self.assertNotIn("Private notes", json.dumps(profiles))

    def test_shared_pool_has_one_lease_and_excludes_other_processes(self):
        self.wait_children = True
        writer = launch("worker", context="fresh")
        st = self.cwd.stat()
        fileid = f"dev:{st.st_dev:x};ino:{st.st_ino:x}"
        digest = hashlib.sha256(fileid.encode()).hexdigest()
        slot = self.agent / "subagents/writer-leases-v3" / hashlib.sha256(digest.encode()).hexdigest()
        with self.rpc() as first, self.rpc() as second:
            started = self.call_start(first, writer, writer)
            self.assertEqual([s["status"] for s in started], ["started"] * 2, started)
            self.assertTrue(self.arrived.wait(2))
            self.assertEqual(json.loads((slot / "owner.json").read_text())["pid"], first.proc.pid)
            self.assertIn("write", tools(self.children[0]))
            conflict, = self.call_start(second, writer)
            self.assertEqual(conflict["failure"]["code"], "writer_lease_conflict")
            self.release.set()
            end = time.monotonic() + 4
            while slot.exists() and time.monotonic() < end:
                time.sleep(.01)
            self.assertFalse(slot.exists())
            # Completion delivery can issue more provider requests from the
            # first process after lease release. Drain those responses before
            # queuing the second process's next step on the shared fixture.
            pending = {item["runId"] for item in started}
            while pending:
                report = self.notice(first, "pi-subagents-completed")
                pending = {run_id for run_id in pending if run_id not in json.dumps(report)}
            self.settled(first)
            run, = self.call_start(second, writer)
            self.assertEqual(run["status"], "started", run)
        self.assertFalse(slot.exists())

    def test_settling_writer_receives_one_task_reminder_and_reaps_ignored_work(self):
        self.child_steps = [("background_task", {"action": "start", "name": "Watcher",
            "command": "echo $$ > watcher.pid; exec sleep 20"})]
        with self.rpc() as rpc:
            started, = self.call_start(rpc, launch("worker", context="fresh"))
            self.assertEqual(started["status"], "started")
            notice = self.notice(rpc, "pi-subagents-completed")
            self.assertIn("Done ✓", str(notice["content"]))
            self.assertEqual(len(self.children), 3)
            self.assertIn("background_task", tools(self.children[0]))
            message = self.children[-1]["messages"][-1]["content"][0]["text"]
            self.assertIn('type="pi-background-task-run-end-reminder"', message)
            self.assertIn('1 background task still running: "Watcher" (task-', message)
            self.assertNotIn("run-end-reminder", content(self.roots[-1]))
            pid = int((self.cwd / "watcher.pid").read_text())
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)

    def test_stopping_a_finished_parent_waits_for_its_grandchild_process(self):
        pid_file = self.cwd / "nested.pid"

        def child(peer, request):
            if any(m["role"] == "tool" for m in request["messages"]):
                return None
            if "hold the checkout" in content(request):
                return "bash", {"command": "echo $$ > nested.pid; exec sleep 10"}
            return start(launch(task="hold the checkout", name="Nested"))

        self.child_steps = [child] * 4
        with self.rpc("--approve") as r:
            job, = self.call_start(r, launch(name="Parent"))
            run = job["runId"]
            result = self.call_tool(r, "agent_await", {"runIds": [run], "timeoutSeconds": 4})
            self.assertEqual(result["structuredContent"]["targets"][0]["state"], "completed")
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and (not pid_file.exists() or not pid_file.stat().st_size):
                time.sleep(.01)
            self.assertTrue(pid_file.is_file(), self.children)
            pid = int(pid_file.read_text())
            os.kill(pid, 0)
            stopped = self.call_tool(r, "agent_lifecycle", {"action": "stop", "runIds": [run]})
            self.assertEqual(stopped["structuredContent"]["outcome"], "succeeded")
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
            agents = self.call_tool(r, "agent_read", {})["structuredContent"]["agents"]
            nested, = [row for row in agents if row["name"] == "Nested"]
            self.assertEqual((nested["parentId"], nested["state"]), (run, "stopped"))

    def test_pause_resume_and_explicit_stop(self):
        self.wait_children = True
        with self.rpc() as r:
            child, = self.call_start(r)
            run = child["runId"]
            self.assertTrue(self.arrived.wait(2))
            paused = self.call_tool(r, "agent_lifecycle", {"action": "interrupt", "runIds": [run]})
            self.assertEqual(paused["structuredContent"]["outcome"], "succeeded")
            self.assertEqual(paused["structuredContent"]["results"][0]["target"]["state"], "paused")
            for _ in range(8):
                status = self.call_tool(r, "agent_read", {"agentIds": [run]})["structuredContent"]["agents"][0]
                if status["state"] == "paused":
                    break
            self.assertEqual(status["state"], "paused")
            resumed = self.call_tool(r, "agent_send", {"to": run, "message": "resume the fixture"})
            self.assertEqual(resumed["details"]["disposition"], "resumed")
            stopped = self.call_tool(r, "agent_lifecycle", {"action": "stop", "runIds": [run]})
            self.assertEqual(stopped["structuredContent"]["outcome"], "succeeded")
            self.release.set()
            if "stopped after" not in content(self.roots[-1]):
                self.notice(r, "pi-subagents-completed")
                self.settled(r)
            self.assertIn("stopped after", content(self.roots[-1]))

    def test_stopped_work_is_attached_only_to_the_session_we_left(self):
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Approval?"})]
        # A fast child can ask during the launch turn. Release it after
        # call_start has consumed that turn's events so we observe the notice.
        self.wait_children = True
        with self.rpc() as r:
            entry, = self.call_start(r, launch(name="Review"))
            self.release.set()
            self.notice(r, "pi-subagents-question")
            self.settled(r)
            source = Path(r.call("get_state")["sessionFile"])
            before = len(self.roots)
            r.call("new_session")
            self.assertEqual(before, len(self.roots))
            r.call("prompt", message="different session")
            self.settled(r)
            self.assertNotIn("pi-subagents-stopped", content(self.roots[-1]))
            self.assertNotIn(entry["runId"], content(self.roots[-1]))
            r.call("switch_session", sessionPath=str(source))
            r.call("prompt", message="what happened?")
            self.settled(r)
            self.assertIn("Leaving this session stopped 1 subagent", content(self.roots[-1]))
            self.assertIn('type=\\"pi-subagents-stopped\\"', content(self.roots[-1]))
        records = [json.loads(line) for line in source.read_text().splitlines()]
        row, = [rec for rec in records if rec.get("customType") == "pi-subagents-stopped"]
        self.assertEqual(row["details"], dict(version=1, kind="stopped", cause="session", total=1,
                                               name="Review", runs=[dict(name="Review", id=entry["runId"],
                                                                         state="waiting for reply")]))
        self.assertFalse(any(rec.get("customType") == "pi-subagents-completed" for rec in records))

    def test_shutdown_cancels_unanswered_question(self):
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Hold?"})]
        with self.rpc() as r:
            self.call_start(r)
            self.notice(r, "pi-subagents-question")
            self.settled(r)
            path = Path(r.call("get_state")["sessionFile"])
            begin = time.monotonic()
        self.assertLess(time.monotonic() - begin, 2)
        stopped, = [json.loads(line) for line in path.read_text().splitlines() if '"pi-subagents-stopped"' in line]
        self.assertEqual(stopped["details"]["cause"], "session")


if __name__ == "__main__":
    unittest.main()
