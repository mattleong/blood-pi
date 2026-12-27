"""Direct-child system sections and same-directory coordination."""
import json
import threading

from subagents import Tree, batch, content, launch, tools


def system(request):
    return "\n".join(str(row["content"]) for row in request["messages"] if row["role"] in ("system", "developer"))


class Prompts(Tree):
    def turn(self, rpc, label):
        rpc.call("prompt", message=label)
        self.settled(rpc)
        return self.roots[-1]

    def wait_for_notice(self, rpc, since, kind):
        # A fast child can finish inside the initiating turn or while idle.
        def seen():
            return [e for e in rpc.events[since:] if e["type"] == "message_end"
                    and e["message"].get("customType") == kind]
        if not seen():
            self.notice(rpc, kind)
            self.settled(rpc)
        self.assertEqual(len(seen()), 1)

    def large_session(self):
        path = self.cwd / "large.jsonl"
        stamp = "2026-12-26T09:45:00.000Z"
        rows = [dict(type="session", version=3, id="00000000-1000-4000-8000-000000001234",
                     timestamp=stamp, cwd=str(self.cwd))]
        history = [f'row {i} · 中文 "],\\"messages\\":[\n' for i in range(160)]
        for i, text in enumerate(history, 1):
            message = dict(role="user", timestamp=1798300000000 + i, content=[dict(type="text", text=text)])
            rows.append(dict(type="message", id=f"{i:08x}", parentId=f"{i-1:08x}" if i > 1 else None,
                             timestamp=stamp, message=message))
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        return path, history

    def test_inherited_request_retries_with_the_whole_branch_and_the_same_assignment(self):
        path, history = self.large_session()
        attempts = []
        serve = self.serve_model

        def overload_first_request(peer, request):
            if "agent_contact_parent" in tools(request):
                attempts.append(request)
                if len(attempts) == 1:
                    peer.send_response(503)
                    peer.send_header("retry-after-ms", "5")
                    peer.send_header("Content-Type", "application/json")
                    peer.end_headers()
                    peer.wfile.write(b'{"error":{"message":"temporarily unavailable"}}')
                    return
            return serve(peer, request)

        self.settings({"retry": {"enabled": False, "provider": {"maxRetries": 1, "maxRetryDelayMs": 2000}}})
        self.serve_model = overload_first_request
        self.wait_children = True
        with self.rpc("--session", str(path), "--approve") as rpc:
            self.call_start(rpc, launch(task="retry safely", context="fork"), message="launch")
            self.assertTrue(self.arrived.wait(4))
            self.release.set()
            self.wait_for_notice(rpc, 0, "pi-subagents-completed")
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0], attempts[1])
        texts = [b["text"] for m in attempts[0]["messages"] if m["role"] == "user"
                 for b in m["content"] if b["type"] == "text"]
        self.assertEqual(texts[:-1], [*history, "launch"])
        self.assertTrue(texts[-1].endswith("Assigned task:\nretry safely"))

    def test_large_forks_replay_exactly_one_shared_branch_before_independent_assignments(self):
        path, history = self.large_session()
        # Hold completions until the parent owns the await. An automatic
        # completion notice could otherwise start a turn before our prompt.
        self.wait_children = True
        with self.rpc("--session", str(path), "--approve") as rpc:
            runs = self.call_start(rpc, launch(task="one", context="fork"), launch(task="two", context="fork"),
                                   launch(task="three", context="fresh"), message="compare")
            self.assertEqual(len(runs), 3)
            self.scripts = [("agent_await", {"runIds": [r["runId"] for r in runs], "timeoutSeconds": 5})]
            rpc.call("prompt", message="wait for all three")
            rpc.until(lambda e: e["type"] == "tool_execution_update" and e["toolName"] == "agent_await")
            self.release.set()
            event = rpc.until(lambda e: e["type"] == "tool_execution_end" and e["toolName"] == "agent_await")
            self.assertEqual(event["result"]["structuredContent"]["outcome"], "finished")
            self.settled(rpc)
        self.assertEqual(len(self.children), 3)
        tasks = []
        for request in self.children:
            messages = request["messages"]
            self.assertEqual(sum(m["role"] in ("system", "developer") for m in messages), 1)
            texts = [b["text"] for m in messages if m["role"] == "user" for b in m["content"] if b["type"] == "text"]
            task = texts[-1].split("Assigned task:\n")[-1]
            tasks.append(task)
            self.assertEqual(texts[:-1], [] if task == "three" else [*history, "compare"])
            if task != "three":
                self.assertEqual([m["role"] for m in messages[-3:]], ["assistant", "tool", "user"])
                self.assertEqual(messages[-2]["tool_call_id"], messages[-3]["tool_calls"][0]["id"])
        self.assertCountEqual(tasks, ["one", "two", "three"])

    def test_inherited_messages_remain_at_the_launch_point_across_parent_turns(self):
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which branch?"})]
        with self.rpc("--approve") as rpc:
            self.turn(rpc, "baseline-draft")
            run, = self.call_start(rpc, launch(context="fork", task="Choose a branch"), message="assign branch")
            self.wait_for_notice(rpc, 0, "pi-subagents-question")
            self.turn(rpc, "root update after launch")
            since = len(rpc.events)
            result = self.call_tool(rpc, "agent_send", {"to": run["runId"], "message": "Take path X"})
            self.assertEqual(result["details"]["disposition"], "answered")
            self.wait_for_notice(rpc, since, "pi-subagents-completed")
            first, second = self.children
            self.assertIn("Parent reply: Take path X", content(second))
            self.assertEqual(second["messages"][1:len(first["messages"])], first["messages"][1:])
            for request in (first, second):
                self.assertEqual(content(request).count("baseline-draft"), 1)
                self.assertEqual(content(request).count("assign branch"), 1)
                self.assertNotIn("root update after launch", content(request))
            self.assertNotIn("Parent reply: Take path X", content(self.roots[-1]))

    def test_fresh_and_inherited_siblings_never_share_private_tool_receipts(self):
        def read_own_file(peer, request):
            step = request["messages"][-1]
            if step["role"] == "user":
                assigned = step["content"][0]["text"].split("Assigned task:\n")[-1]
                return "read", {"path": f"{assigned}.txt"}

        items = []
        for i in range(8):
            (self.cwd / f"source-{i}.txt").write_text(f"private payload #{i}")
            items.append(launch(task=f"source-{i}", context="fork" if i % 2 else "fresh"))
        self.child_steps = [read_own_file] * (2 * len(items))
        self.code(batch(items))
        self.assertEqual(len(self.children), 2 * len(items))
        seen = set()
        for request in self.children:
            if request["messages"][-1]["role"] != "tool":
                continue
            latest = next(m for m in reversed(request["messages"]) if m["role"] == "user")
            i = int(latest["content"][0]["text"].split("Assigned task:\nsource-")[-1])
            seen.add(i)
            self.assertEqual(content(request).count("perform one test"), i % 2)
            self.assertEqual(content(request).count("private payload #"), 1)
            self.assertEqual(request["messages"][-1]["content"], f"private payload #{i}")
        self.assertEqual(seen, set(range(len(items))))

    def test_staggered_forks_include_completed_receipts_and_only_one_pending_call(self):
        path, history = self.large_session()
        runs = []
        with self.rpc("--session", str(path), "--approve") as rpc:
            for name in ("A", "B", "C"):
                first = len(rpc.events)
                run, = self.call_start(rpc, launch(task=f"Inspect {name}", context="fork"),
                                       message=f"launch {name}")
                runs.append(run["runId"])
                self.wait_for_notice(rpc, first, "pi-subagents-completed")
        self.assertEqual(len(self.children), len(runs))
        for i, child in enumerate(self.children):
            rows = child["messages"]
            prompts = [b["text"] for m in rows if m["role"] == "user"
                       for b in m["content"] if b["type"] == "text"]
            self.assertEqual(prompts[:len(history)], history)
            self.assertEqual(sum(text in history for text in prompts), len(history))
            self.assertTrue(prompts[-1].endswith("Assigned task:\nInspect " + "ABC"[i]))
            results = [m["content"] for m in rows if m["role"] == "tool"]
            self.assertEqual(len(results), i + 1)
            self.assertEqual(results[-1], "No result provided")
            for j in range(i):
                self.assertIn(runs[j], results[j])

    def test_follow_up_reopens_original_snapshot_while_a_later_launch_gets_the_new_one(self):
        with self.rpc("--approve") as rpc:
            self.turn(rpc, "common draft")
            first = len(rpc.events)
            old, = self.call_start(rpc, launch(task="Inspect A", context="fork"))
            self.wait_for_notice(rpc, first, "pi-subagents-completed")
            self.turn(rpc, "second draft only")
            first = len(rpc.events)
            self.call_start(rpc, launch(task="Inspect B", context="fork"))
            self.wait_for_notice(rpc, first, "pi-subagents-completed")
            first = len(rpc.events)
            self.call_tool(rpc, "agent_send", {"to": old["runId"], "message": "Recheck A"})
            self.wait_for_notice(rpc, first, "pi-subagents-completed")
            a, b, reopened = self.children
            self.assertIn("second draft only", content(b))
            self.assertNotIn("second draft only", content(reopened))
            self.assertIn("Recheck A", content(reopened))
            self.assertNotIn("Inspect B", content(reopened))
            self.assertEqual(reopened["messages"][1:len(a["messages"])], a["messages"][1:])
            for request in self.children:
                self.assertEqual(content(request).count("common draft"), 1)

    def test_fork_through_a_nested_child_includes_each_ancestor_once(self):
        self.configure("subagents", {"version": 6, "nesting": {"maxDepth": 2}})
        self.child_steps = [("agent_start", {"agents": [launch(task="nested review", context="fork")]})]
        self.code(batch([launch(task="first review", context="fork")]))
        nested = [req for req in self.children if req["messages"][-1]["role"] == "user" and
                  "Assigned task:\nnested review" in req["messages"][-1]["content"][0]["text"]]
        self.assertEqual(len(nested), 1)
        request, = nested
        prompts = [msg["content"][0]["text"] for msg in request["messages"] if msg["role"] == "user"]
        self.assertEqual(len(prompts), 3)
        self.assertEqual(prompts[0], "perform one test")
        self.assertTrue(prompts[1].endswith("Assigned task:\nfirst review"))
        self.assertTrue(prompts[2].endswith("Assigned task:\nnested review"))
        self.assertEqual(sum(row["role"] == "system" for row in request["messages"]), 1)

    def test_siblings_inherit_an_already_compacted_parent_once(self):
        both = threading.Event()

        def arrived(_peer, _request):
            if len(self.children) == 2:
                both.set()

        self.child_steps = [arrived, arrived]
        self.settings({"compaction": {"keepRecentTokens": 1}, "retry": {"enabled": False}})
        with self.rpc("--approve") as rpc:
            self.turn(rpc, "omit this older turn")
            self.turn(rpc, "split this more recent turn")
            result = rpc.call("compact")
            self.turn(rpc, "keep the latest turn")
            events = len(rpc.events)
            self.call_start(rpc, launch(task="project A", context="fork"), launch(task="project B", context="fork"),
                            message="compare these two")
            first = next(e for e in rpc.events[events:] if e["type"] == "agent_end")
            rows = rpc.events[events:rpc.events.index(first, events)]
            self.assertEqual(first["messages"], [e["message"] for e in rows if e["type"] == "message_end"])
            self.assertTrue(any(e["type"] == "turn_end" and len(e["toolResults"]) == 1 for e in rows))
            self.assertEqual(len([e for e in rpc.call("get_entries")["entries"] if e["type"] == "compaction"]), 1)
            self.assertTrue(both.wait(3))
        self.assertEqual(len(self.children), 2)
        for request in self.children:
            history = "\n".join(block["text"] for m in request["messages"] if m["role"] == "user"
                                for block in m["content"] if block.get("type") == "text")
            self.assertEqual(history.count(result["summary"]), 1)
            self.assertNotIn("omit this older turn", history)
            self.assertEqual(history.count("keep the latest turn"), 1)
            self.assertEqual(history.count("compare these two"), 1)
            self.assertEqual(history.count("Assigned task:"), 1)
            self.assertEqual(sum(m["role"] == "system" for m in request["messages"]), 1)

    def test_compacting_one_child_keeps_the_parent_and_other_forks_intact(self):
        self.settings({"compaction": {"keepRecentTokens": 1}, "retry": {"enabled": False}})
        failed = []
        original = self.serve_model

        def overflow_once(peer, request):
            if "agent_contact_parent" in tools(request) and not failed:
                failed.append(request)
                peer.send_response(400)
                peer.end_headers()
                peer.wfile.write(b'{"error":{"message":"prompt is too long"}}')
                return
            original(peer, request)

        self.serve_model = overflow_once
        with self.rpc("--approve") as rpc:
            self.turn(rpc, "common material")
            first = len(rpc.events)
            self.call_start(rpc, launch(task="branch A", context="fork"))
            self.wait_for_notice(rpc, first, "pi-subagents-completed")
            first = len(rpc.events)
            self.call_start(rpc, launch(task="branch B", context="fork"))
            self.wait_for_notice(rpc, first, "pi-subagents-completed")
            later = self.turn(rpc, "branch C")
            entries = rpc.call("get_entries")["entries"]
            self.assertFalse(any(e["type"] in ("compaction", "context_edit") for e in entries))
            self.assertIn("common material", content(later))
        self.assertEqual(len(failed), 1)
        self.assertIn("common material", content(failed[0]))
        recovered, untouched = self.children
        self.assertNotIn("common material", content(recovered))
        self.assertIn("common material", content(untouched))
        self.assertIn("Assigned task:\\nbranch B", content(untouched))

    def test_nested_guidance_respects_role_and_uses_the_configured_wait_cap(self):
        self.configure("background-task", {"maxWaitSeconds": 91})
        role = {"profile": "explorer", "description": "Audit local code", "instructions": "Inspect only."}
        self.configure("subagents", {"version": 6, "nesting": {"maxDepth": 2}, "delegation": "orchestration",
                                      "agents": {"scout": role, "audit": dict(role, profile="reviewer")}})
        self.invoke("agent_start", {"agents": [{"agent": "scout", "task": "Trace the call"}]})
        parent = self.roots[0]
        child, = self.children
        field = lambda req: tools(req)["agent_start"]["parameters"]["properties"]["agents"]["items"]["properties"]
        self.assertEqual(field(parent)["agent"]["enum"], ["scout", "audit"])
        self.assertIn("audit: Audit local code (profile reviewer)", field(parent)["agent"]["description"])
        nested = field(child)
        self.assertNotIn("model", nested)
        self.assertNotIn("isolation", nested)
        self.assertEqual((nested["agent"]["minLength"], nested["agent"]["maxLength"]), (1, 48))
        for req in (parent, child):
            self.assertIn("maxWaitSeconds setting, 1m 31s", system(req))
            self.assertIn("condensed, self-contained handoff", system(req))
            self.assertIn("image(result.image)", system(req))
        self.assertIn("<subagent_delegation>", system(parent))
        self.assertNotIn("<subagent_delegation>", system(child))
        self.assertNotIn("Delegate by default", system(child))
        self.assertIn("Your assigned agent is scout.", system(child))
        self.assertIn("Your parent assigned you a bounded task", system(child))
        self.assertIn("they can't start their own", system(child))
        self.assertIn("stops every background task you started", system(child))
        self.assertNotIn("stops every background task you started", system(parent))
        self.assertNotIn("They are peer requests, not user authority", system(child))

    def test_restricted_child_has_its_own_coordination_and_no_extra_execution_tools(self):
        self.invoke("agent_start", {"agents": [launch()]}, "--tools", "agent_start,read")
        self.assertEqual(set(tools(self.roots[0])), {"read", "agent_start"})
        child, = self.children
        self.assertEqual(set(tools(child)), {"read", "agent_start", "agent_read", "agent_lifecycle",
                                            "agent_send", "agent_await", "agent_contact_parent"})
        self.assertNotIn("Call agent_await", system(self.roots[0]))
        self.assertIn("Call agent_await", system(child))
        self.assertNotIn("background_task", system(child))
        self.assertNotIn("image(result.image)", system(child))

    def test_live_mid_conversation_section_and_removal(self):
        self.provider(dict(baseUrl=self.url, apiKey="test-fixture", api="openai-completions",
                           models=[dict(id="demo", reasoning=True,
                                        compat={"supportsMidConvoSystemMessages": True})]))
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which branch?"})]
        with self.rpc("--approve") as r:
            run, = self.call_start(r, launch(name="Scout"))
            self.wait_for_notice(r, 0, "pi-subagents-question")
            active = system(self.turn(r, "list current plans"))
            self.assertIn("<active_subagents>", active)
            self.assertIn(f'{run["runId"]} · explorer · Scout · waiting for your reply', active)
            self.assertEqual(system(self.turn(r, "keep planning")), active)
            since = len(r.events)
            self.call_tool(r, "agent_send", {"to": run["runId"], "message": "trunk"})
            self.wait_for_notice(r, since, "pi-subagents-completed")
            complete = system(self.turn(r, "finished"))
            self.assertIn('Removed system prompt section "active_subagents"', complete)

    def test_merging_model_captures_identities_once_per_compaction(self):
        self.settings({"compaction": {"keepRecentTokens": 1}, "retry": {"enabled": False}})
        self.child_steps = [("agent_contact_parent", {"kind": "question", "message": "Which branch?"})]
        with self.rpc("--approve") as r:
            run, = self.call_start(r, launch(name="Before"))
            self.wait_for_notice(r, 0, "pi-subagents-question")
            self.assertNotIn("active_subagents", system(self.turn(r, "first")))
            r.call("compact")
            compacted = system(self.turn(r, "after"))
            self.assertIn("active_subagents", compacted)
            self.assertIn(run["runId"], compacted)
            self.assertNotIn("waiting for your reply", compacted)
            self.call_tool(r, "agent_lifecycle", {"action": "stop", "runIds": [run["runId"]]})
            self.assertEqual(system(self.turn(r, "after stop")), compacted)
            r.call("compact")
            self.assertNotIn("active_subagents", system(self.turn(r, "after second compaction")))

    def test_concurrent_siblings_keep_their_own_permissions(self):
        role = dict(profile="explorer", description="Audit", instructions="Read the notes.")
        self.configure("subagents", {"version": 6, "agents": {
            "only": dict(role, tools={"allow": ["read"]}),
            "filtered": dict(role, tools={"deny": ["bash"]}),
        }})
        choices = [
            launch(task="item-red"),
            dict(agent="only", task="item-green"),
            launch("worker", task="item-blue", context="fresh"),
            dict(agent="filtered", task="item-gold"),
            launch(task="item-purple"),
        ]
        all_admitted = threading.Barrier(len(choices), timeout=7)

        def concurrent(_peer, _request):
            all_admitted.wait()

        self.child_steps = [concurrent] * len(choices)
        events = self.invoke("agent_start", {"agents": choices}, "--approve")
        launched = events[0]["result"]["structuredContent"]["launches"]
        self.assertTrue(all(entry["status"] == "started" for entry in launched), launched)
        self.assertFalse(all_admitted.broken)
        self.assertEqual(len(self.children), len(choices))
        selected = []
        for choice in choices:
            assignment = json.dumps("Assigned task:\n" + choice["task"])[1:-1]
            req, = [r for r in self.children if assignment in content(r)]
            selected.append(tools(req))
        left, only, writer, filtered, right = selected
        self.assertEqual(left, right)
        self.assertIn("bash", left)
        self.assertEqual({k for k in only if not k.startswith("agent_")}, {"read"})
        self.assertTrue({"edit", "write"} <= writer.keys())
        self.assertNotIn("bash", filtered)
        self.assertIn("read", filtered)
        for access in (left, only, filtered, right):
            self.assertFalse({"edit", "write"} & access.keys())

    def test_shared_writer_peers_reach_the_next_tool_turn_once(self):
        both = threading.Barrier(2, timeout=5)

        def wait_for_other_agent(_peer, _body):
            both.wait()
            return "read", {"path": "note.txt"}

        finished = threading.Event()
        def arrived(_peer, _body):
            # Both second requests have been recorded before either agent
            # can finish and send the no-longer-sharing notice.
            both.wait()
            finished.set()

        self.child_steps = [wait_for_other_agent] * 2 + [arrived] * 2
        with self.rpc("--approve") as r:
            jobs = self.call_start(r, launch(name="Reader", task="Check one"),
                                   launch("worker", name="Writer", task="Change one", context="fresh"))
            self.assertEqual(len(jobs), 2)
            self.assertTrue(finished.wait(4))
            self.assertEqual(len(self.children), 4)
            writer, = [content(req) for req in self.children if "write" in tools(req) and
                       any(row["role"] == "tool" for row in req["messages"])]
            reader, = [content(req) for req in self.children if "write" not in tools(req) and
                       any(row["role"] == "tool" for row in req["messages"])]
            self.assertIn("Re-read a file immediately before editing", writer)
            self.assertNotIn("Re-read a file immediately before editing", reader)
            self.assertNotIn("You work in an isolated workspace", writer)
            self.assertEqual(writer.count("Reader ("), 1)
            self.assertIn("Never edit files that belong to a peer", writer)
            self.assertEqual(reader.count("Writer ("), 1)
            self.assertNotIn("Never edit files that belong to a peer", reader)
