"""Compare actual terminal rows on replay with Pi + the sibling Cosmic checkout.

Use version 3 JSONL so neither implementation executes any of the commands.
These tests check text, line ordering, tags and disclosure markers independently
of ANSI colors, layout padding, editor chrome and key labels.
"""
import json
import os
from pathlib import Path
import re
import sys
import time
import unittest

import cli
import cosmic_reference
import models
import previews
import terminal

sys.path.insert(0, str(cli.ROOT / "bench"))
import pty_session
sys.path.pop(0)


def sample_calls():
    yield "read", {"path": "src/demo.ts", "offset": 2, "limit": 5}, "const greeting = 3;\nconsole.log(greeting);"
    yield "bash", {"command": "pnpm --filter @cosmic/core run test"}, "Tests  24 passed (24)\nDuration  1.20s\n"
    yield "edit", {"path": "src/demo.ts", "edits": [{"oldText": "prefix=53", "newText": "prefix=55"}]}, (
        "Successfully replaced 1 occurrence in src/demo.ts."), {"diff": " 1 hello\n-2 prefix=53\n+2 prefix=55\n 3 done"}
    yield "grep", {"pattern": "TODO", "path": "src", "glob": "*.ts", "context": 2}, (
        "index.ts:5: TODO rework\nindex.ts-6- hello\n\nlib.ts:8: TODO now\n")
    yield "find", {"pattern": "*.ts", "path": "src"}, "index.ts\nlib.ts\ncomponents/Logo.ts"
    yield "ls", {"path": "src"}, "core/\nindex.ts\nlib.ts\ncomponents/"
    yield "bash", {"command": "echo failed; exit 1"}, "failed\n\nCommand exited with code 1", {}, True
    yield "bash", {"command": "sudo rm -rf missing"}, ""
    yield "read", {"path": "missing.ts"}, "ENOENT: no such file or directory, access 'missing.ts'", {}, True
    yield "edit", {}, 'Validation failed for tool "edit":\n  - path: must be a string\n\nReceived arguments:\n{}', {}, True
    yield "read", {"path": "log.txt"}, "some content\n\n[Showing lines 1-1 of 89. Use offset=2 to continue.]", {
        "truncation": {"truncated": True, "truncatedBy": "lines", "totalLines": 89, "totalBytes": 45000,
                       "outputLines": 1, "outputBytes": 12}}
    yield "grep", {"pattern": "hi", "limit": 1}, (
        "log:3: hi\n\n[1 matches limit reached. Use limit=2 for more.]"), {"matchLimitReached": 1}
    yield "write", {"path": "example.txt", "content": "OPENAI_API_KEY=sk-demonstration-token-only\n"}, "saved"
    yield "write", {"path": "overwrite.ts", "content": "const n = 42;\n"}, "Success", {
        "codePreviewBeforeWrite": {"kind": "content", "content": "const n = 40;\n"}}
    yield "write", {"path": "rewrite.md", "content": "abc\n"}, "Success", {
        "codePreviewBeforeWrite": {"kind": "content", "content": "abc\n"}}
    yield "write", {"path": "large", "content": "hello\n"}, "Success", {
        "codePreviewBeforeWrite": {"kind": "skipped", "reason": "previous file too large", "sizeExceeded": True,
                                   "byteLength": 410000, "maxBytes": 200000}}
    yield "edit", {"path": "strange", "oldText": "x", "newText": "y"}, "success"
    yield "read", {"path": "src/a"}, "\n".join(f"line {i}" for i in range(15))
    yield "read", {"path": "empty.txt"}, ""
    yield "openai_image", {"prompt": "two hills in rain", "save": "none"}, "Generated image via Codex.", {
        "id": "abc", "status": "completed", "prompt": "two hills in rain", "action": "auto",
        "outputFormat": "png", "mimeType": "image/png", "model": "demo", "imageModel": "fast",
        "note": "Received png instead of jpeg"}, False, models.PIXEL
    yield "openai_image", {"prompt": "a short story"}, (
        "Image generation failed: The prompt is too complex. Try a different image."), {}, True
    yield "openai_image", {"prompt": "a picture"}, "Missing openai-codex OAuth credentials. Run /login openai-codex.", {}, True


def nested_calls():
    def child(name, status="ok", error=None, **args):
        encoded = json.dumps(args, separators=(",", ":"))
        return dict(name=name, id=f"nested/{name}", args=encoded, status=status, durationMs=10,
                    **({"error": error} if error else {}))

    def program(code, calls, body="", failed=False, **details):
        header = f"Script {'failed' if failed else 'completed'}\nWall time 0.1 seconds\nOutput:\n"
        return "codemode", {"code": code}, [header] + ([body] if body else []), dict(calls=calls, **details), failed

    yield program("text(42)", [], "42")
    yield program("await Promise.all(paths.map(path=>tools.read({path})))",
                  [child("read", path=f"src/test{i}.ts", offset=2, limit=3) for i in range(4)])
    yield program("text(await tools.grep({pattern:'TODO'}))",
                  [child("grep", pattern="TODO", path="src"), child("find", pattern="*.md", path="src"),
                   child("ls", path="src")], "found files")
    yield program("text(await tools.mcp__demo__get({path:'x'}))", [child("mcp__demo__get", path="x")], "record")
    yield program("await tools.read_mcp_resource({server:'docs',uri:'docs://index'})",
                  [child("read_mcp_resource", server="docs", uri="docs://index")])
    failure = child("read", "error", "File not found", path="foo")
    yield program("await tools.read({path:'foo'})", [failure], "handled")
    yield program("await tools.read({path:'foo'})", [failure],
                  "Script error:\nError: File not found\n\nTool calls before the error:\nread", True)
    yield program("await jobs()", [child("read", "running", path="pending")])
    yield program("await tools.read({path:'arg'})", [child("read", path="first"), None, child("read", path="last")])
    yield program("text('large')", [], TRUNCATED + "\n\n[Could not save the full output: Disk full]")


TRUNCATED = ("Warning: truncated output (original token count: 9123)\nTotal output lines: 890\n\n"
             "start\n…10000 chars truncated…\nend")


def remote_calls():
    tool = "mcp__demo_server__get_one"
    peer = {"server": "demo-server", "tool": "get-one"}
    yield tool, {"key": "a"}, "The content", peer
    yield tool, {"key": "long.txt"}, "\n".join(f"output {i + 1}" for i in range(16)), peer
    yield tool, {"key": "bad"}, "Error: HTTP 429 Too Many Requests\n    at fetch (internal)", peer, True
    yield tool, {"key": "mismatch"}, "Result", dict(peer, server="other")
    yield "mcp__unregistered__call", {"key": "opaque"}, "Unregistered", {"server": "unregistered", "tool": "call"}
    yield "read_mcp_resource", {"server": "demo-server", "uri": "docs://welcome"}, "Welcome", dict(
        server="demo-server", tool="read_mcp_resource")
    page = {"resources": [{"server": "demo-server", "name": "Welcome", "uri": "docs://welcome"}],
            "errors": [{"server": f"offline{i}", "error": "Error: Access denied."} for i in range(5)]}
    yield "list_mcp_resources", {}, json.dumps(page, indent=2), dict(server="", tool="list_mcp_resources")
    yield "list_mcp_resources", {}, "{}", dict(server="", tool="list_mcp_resources")
    path = "/tmp/mcp-example-for-replay.txt"
    saved = TRUNCATED + f"\n\n[Full output: {path} (read with offset/limit)]"
    yield tool, {"key": "saved"}, saved, dict(peer, fullOutputPath=path)
    yield tool, {"key": "unsaved"}, TRUNCATED + "\n\n[Could not save the full output: Disk full]", peer


def search_calls():
    yield "tool_search", {"query": "demo server"}, "Loaded demo-server", {"loaded": ["mcp__demo_server__get_one"]}
    yield "tool_search", {"query": "imaginary"}, "No tools matched.", {"loaded": []}
    yield "tool_search", {"query": "missing"}, "Error: Search unavailable.\nRetry with another query.", {}, True
    yield "tool_search", {"query": "unknown"}, "Something", {}


def background_calls():
    task_id = "task-abcde12345"
    running = dict(id=task_id, name="Build", command="pnpm build", cwd="/tmp/app", state="running",
                   startedAt=1798300000100, pid=12000, logCursor=0, droppedLogBytes=0)
    done = dict(running, state="exited", endedAt=1798300012445, logCursor=3, exitCode=0)
    failed = dict(done, state="failed", exitCode=7, failureCause="Build failed")
    stopped = dict(done, state="stopped", exitCode=None, signal="SIGTERM")
    slow = dict(done, name="Slow", state="timed_out", signal="SIGTERM", exitCode=None, timeoutSeconds=12)

    def call(action, data, body="Recorded result", **args):
        if action in {"logs", "status", "stop", "wait"}:
            args["id"] = task_id
        return "background_task", dict(action=action, **args), body, dict(action=action, **data)

    def wait(snapshot, outcome, limit=300, match=None, **args):
        receipt = dict(id=task_id, outcome=outcome, snapshot=snapshot, nextCursor=snapshot["logCursor"],
                       earliestAvailableCursor=0, droppedBytes=0, tail="built files\nDone\n", **(match or {}))
        if limit != 300:
            args["waitSeconds"] = limit
        return call("wait", dict(wait=receipt, appliedWaitSeconds=limit), **args)

    yield call("start", {"snapshot": running}, name="Build", command="pnpm build")
    yield call("status", {"snapshot": running})
    yield call("status", {"snapshot": failed})
    yield call("stop", {"snapshot": stopped, "alreadyFinished": False})
    yield call("stop", {"snapshot": failed, "alreadyFinished": True}, force=True)
    yield call("list", {"tasks": []}, state="active")
    yield call("list", {"tasks": [running, dict(failed, id="task-failed1234", name="Check"),
                                 dict(slow, id="task-late012345")]})
    yield call("clear", {"removed": 3})
    for snapshot, tail in ((done, "Done"), (failed, ""), (stopped, "Cancelled")):
        yield "@pi-background-task-finished", {}, "Internal delivery text", {"task": snapshot, "tail": tail}
    yield wait(done, "completed", until="exit")
    yield wait(failed, "completed", until="exit")
    yield wait(slow, "completed", until="exit")
    yield wait(done, "matched", until="output", contains=["Done", "ready"],
               match={"matchedText": "Done", "matchedLine": "Done", "matchCursor": 3})
    yield wait(running, "timeout", until="output", contains="ready", limit=3)
    yield wait(done, "completed", until="output", contains="ready")
    logs = dict(id=task_id, nextCursor=3, earliestAvailableCursor=0, droppedBytes=0, state="exited")
    text = "\n".join([f"{task_id} state=exited cursor=3", *(f"Line {i}" for i in range(16))])
    yield call("logs", {"logs": logs, "task": {"command": "pnpm build", "name": "Build"}}, text,
               afterCursor=1, waitSeconds=3)
    yield "background_task", {"action": "status", "id": task_id}, "Background task not found", {
        "failure": {"code": "not_found", "taskId": task_id}}, True


def intercom_calls():
    web = {"sessionId": "019a2f6e-abca-4321-9012-000000000000", "name": "web work", "cwd": "/work/web"}
    spec = {"sessionId": "019a2f6e-abcb-4321-9012-111111111111", "name": "web work", "cwd": "/work/tests"}
    lib = {"sessionId": "2afce123-1234-4321-9012-222222222222", "cwd": "/work/lib"}

    def session(tool, args, failed=False, **details):
        return tool, args, "Instructions for the model only", dict(
            contract="pi-intercom/session", version=1, tool=tool, **details), failed

    yield session("session_list", {}, sessions=[], omitted=0)
    yield session("session_list", {}, sessions=[
        dict(web, state="idle", duplicate=False), dict(spec, state="busy", duplicate=False),
        dict(lib, state="unresponsive", duplicate=False)], omitted=0)
    for how in ("woken", "queued", "held"):
        args = dict(to=web["sessionId"], message="Hello\nCheck **this**")
        yield session("session_send", args, session=web, outcome="delivered", disposition=how)
    yield session("session_send", args, session=web, outcome="uncertain", reason="timeout")
    yield session("session_send", args, True, to=web["sessionId"], session=web,
                  outcome="refused", code="session_receive_disabled")
    yield session("session_read", dict(to=lib["sessionId"]), session=lib, state="busy", truncated=False)
    yield session("session_read", dict(to=web["sessionId"]), session=web, state="busy",
                  text="Still **working**\non the task.", truncated=False)
    yield session("session_read", dict(to=web["sessionId"]), session=web, state="idle",
                  text="\n".join(f"line {i}" for i in range(15)), truncated=True)
    yield "@pi-intercom-message", {}, "Internal routing instructions", {
        "messageId": "a1b2c3", "from": lib, "text": "Hello\n- review\n- test"}


def question_calls():
    from questionnaires import asynchronous, question, request

    branch = question()
    branch["choices"][1].pop("preview")
    teams = {**branch, "mode": "multiple", "title": "Teams", "key": "teams", "prompt": "Who should review?"}
    why = question("text", "why", title="Reason", prompt="Why?")
    titles = [dict(key="branch", title="Branch")]
    one = dict(key="branch", kind="choices", values=["main"], labels=["Main"])
    submitted = dict(outcome="submitted", answers=[one])
    block = request(branch)
    several = request(branch, teams, why, askedBy="Reviewer")
    replies = dict(outcome="submitted", answers=[
        dict(one, note="Read the diff"),
        dict(key="teams", kind="choices", values=["dev", "main"], labels=["Dev", "Main"]),
        dict(key="why", kind="text", text="Test compatibility.\nInclude my branch.", note="Check the tests"),
    ])

    def receipt(number, status="pending", presentation="open", delivery="pending", **more):
        return dict(requestId=f"request-{number}", deliveryId=f"request-{number}-answer", titles=titles,
                    status=status, presentation=presentation, delivery=delivery, **more)

    queue = [receipt(1), receipt(2, presentation="queued"), receipt(3, presentation="hidden"),
             receipt(4, "failed", "settled", "none"), receipt(5, "submitted", "settled", "sent"),
             receipt(6, "cancelled", "settled", "waiter")]
    body = "Instructions for the model only"
    return [
        ("ask_user", block, body, submitted),
        ("ask_user", several, body, replies),
        ("ask_user", block, body, dict(outcome="cancelled", answers=[])),
        ("ask_user", block, "Questionnaire could not be shown.", {}, True),
        ("ask_user", {"unexpected": "broken"}, "No original receipt", {}),
        ("ask_user_async", asynchronous(branch), body, queue[0]),
        ("ask_user_async", asynchronous(branch), body, queue[1]),
        ("ask_user_async_control", dict(action="status"), body, dict(requests=queue)),
        ("ask_user_async_control", dict(action="await", requestId="request-5"), body,
         dict(requests=[receipt(5, "submitted", "settled", "failed", outcome=submitted)])),
        ("ask_user_async_control", dict(action="status"), body, dict(requests=[])),
        ("@pi-ask-user-async-answer", {}, body,
         dict(requestId="sample-1", deliveryId="sample-1-answer", generation="sample", titles=titles, outcome=submitted)),
    ]



def agent_calls():
    key = "agent-0123456789"
    body = "Instructions for the model only"
    route = dict(candidateIndex=0, context="fresh", effort="low", index=0, model="lab/demo", name="Child",
                 openaiFastMode=False, profile="explorer", routeStatus="selected", runId=key, status="started")
    launch = dict(profile="explorer", task="Inspect the tests", name="Child")
    yield "agent_start", dict(agents=[launch]), body, dict(version=2, action="start", startEntries=[route])
    blocked = dict(index=1, name="Blocked", profile="planner", routeStatus="unavailable", status="failed")
    reason = dict(index=1, name="Blocked", code="profile_no_eligible_model",
                  message="Profile planner is disabled and has no eligible candidate.")
    batch = [dict(launch, isolation="worktree"), dict(profile="planner", name="Blocked", task="Plan the release")]
    warning = "Ignored isolation: Profile explorer resolved read-only and shares the checkout."
    yield "agent_start", dict(agents=batch), body, dict(
        action="start", version=2, startEntries=[dict(route, warning=warning), blocked], startFailures=[reason]), True
    facts = [f"{key} · explorer → lab/demo:low · context fresh · 218 tokens · $0 · 700ms"]
    waiting = dict(id=key, name="Child", state="waiting_for_parent", source="question", facts=facts,
                   text="Which branch?", textStatus="text", truncated=False)
    yield "agent_read", dict(agentIds=[key], verbose=True), body, dict(
        version=1, action="agent_read", view="read", agents=[waiting], missingIds=[])
    yield "agent_send", dict(to=key, message="Main only."), body, dict(
        version=1, action="agent_send", disposition="answered", name="Child", to=key)
    report = "Checked **main**.\nAll tests passed."
    card = dict(id=key, name="Child", parentRunId="root", depth=1, directChildCount=0, descendantCount=0,
                effort="low", profile="explorer", context="fresh", model="lab/demo", openaiFastMode=False,
                selection=dict(candidateIndex=0, reason="Profile explorer selected built-in route candidate 1.",
                               skippedCandidates=[], source="profile-parent-candidate"),
                state="completed", writeIntent="read-only", startedAt=1798300000000, endedAt=1798300000700,
                lastActivityAt=1798300000700, reportStatus="available", reportGeneration=1, finalText=report,
                cleanup=dict(disposition="pending"), usage=dict(
                    cacheRead=0, cacheWrite=0, cost=0, input=200, output=18, totalTokens=218))
    yield "agent_await", dict(runIds=[key], timeoutSeconds=60), body, dict(
        version=2, action="await", awaitUntil="all_finished", awaitedRunIds=[key], cards=[card])
    yield "agent_lifecycle", dict(action="stop", runId="missing"), body, dict(
        version=2, action="stop", cards=[], runCount=0, actionFailures=[
            dict(id="missing", code="SubagentNotFoundError", message="Subagent run not found: missing")]), True
    yield "agent_send", dict(to="missing", message="Hello"), body, dict(
        version=2, action="failure", code="agent_not_found", message="Agent missing is not in this session."), True


def agent_notices():
    key = "agent-0123456789"
    second = "agent-0000111122"
    body = "Model instructions and private context"
    question = dict(version=1, kind="question", name="Inspector", id=key, questionId="q1", question="Which branch?")
    yield "@pi-subagents-question", {}, body, question
    yield "@pi-subagents-proxy-notification", {}, body, dict(question, questionId="q2", question="Run tests?\nAny other tasks?")
    message = {"from": key, "fromName": "Alder", "to": "main", "messageId": "message-1", "text": "Test **this**.\nCheck output."}
    yield "@pi-subagents-agent-message", {}, body, message
    yield "@pi-subagents-agent-message", {}, body, dict(message, fromName="Inspector", messageId="message-2", textCut=True)
    yield "@pi-subagents-peer-notice", {}, body, dict(
        version=1, kind="peers", total=1, ownership="read-only", peers=[
            dict(id=key, name="Alder", state="running", ownership="shared checkout writer", task="Check the docs")])
    yield "@pi-subagents-peer-notice", {}, body, dict(version=1, kind="peers", total=0, peers=[])
    yield "@pi-subagents-stopped", {}, body, dict(
        version=1, kind="stopped", total=2, cause="session", runs=[
            dict(id=key, name="Alder", state="running"), dict(id=second, name="Casey", state="waiting for reply")])
    first = dict(id=key, name="Alder", outcome="completed", text="All tests passed.\nLook at **docs**.", facts=["lab/demo", "3 seconds"])
    other = dict(id=second, name="Casey", outcome="failed", text="Permission denied", notes=["Report saved"])
    complete = dict(version=1, kind="completed", ids=[key], total=1, failed=0, warnings=0, name="Alder", runs=[first])
    yield "@pi-subagents-completed", {}, body, complete
    yield "@pi-subagents-completed", {}, body, dict(
        complete, warnings=1, runs=[dict(first, textCut=True, notes=["Report at /file"], warnings=["One test skipped"])])
    yield "@pi-subagents-completed", {}, body, dict(
        complete, failed=1, ids=[key, second], total=2, runs=[first, other])
    yield "@pi-subagents-completed", {}, body, dict(
        complete, failed=1, ids=[second], name="Casey", runs=[other])


def worktree_cases():
    wid = "work-1"
    source = "/work/project"
    writer = dict(workspaceId=wid, writerName="Alder")
    rev = dict(**writer, revisionId="revision-3")
    prepared = dict(**rev, preparationId="prep-9", preparedCwd="/work/test")
    warning = dict(code="credential-files-left-out", message="A credential was left out", detail="Set up the key separately.")

    def call(action, view="", **fields):
        args = dict(action=action)
        if action != "list":
            args["workspaceId"] = wid
        if action in ("prepare", "apply"):
            args["revisionId"] = rev["revisionId"]
        if action == "revise":
            args.update(message="Test first.\nThen update the docs.", rebase=True)
        prefix = "Model-only header\n"
        span = dict(offset=len(prefix) if view else 0, length=len(view.encode("utf-16le")) // 2)
        return "agent_worktree", args, prefix + view + "\nModel-only footer", dict(
            version=1, action="workspace", operation=action, displayContent=span, **fields)
    yield call("list", workspaceCount=0, listedCount=0, entries=[])
    yield call("list", workspaceCount=4, listedCount=2, unavailableCount=1, adoptableCount=1, entries=[
        dict(workspaceId=wid, sourceCwd=source, status="active", orphan="adoptable"),
        dict(workspaceId="work-2", sourceCwd="/work/web", status="proposal", revisionId="older")])
    patch = "diff --git a/a.txt b/a.txt\n--- a/a.txt\n+++ b/a.txt\n@@ -1 +1 @@\n-old\n+new 🩸"
    yield call("review", patch, **rev, offset=0, nextOffset=80, totalChars=160)
    yield call("review", patch, **rev, offset=80, totalChars=160)
    yield call("prepare", **prepared, warnings=[warning])
    yield call("apply", 'Changed files (1): "a.txt"', **prepared, changedPathCount=1, testing="parent-tested")
    yield call("apply", 'Changed files (2): "a.txt", "b.txt"', **prepared,
               changedPathCount=2, testing="untested", warnings=[warning])
    yield call("revise", **writer, successorRunId="agent-0123456789", rebased=True, conflictCount=2)
    yield call("discard", **writer)


def fixture(harness, calls):
    path = harness.dir / "preview.jsonl"
    stamp = "2026-12-19T00:00:00.100Z"
    records = [dict(type="session", version=3, id="00000000-1000-4000-8000-000000001234",
                    timestamp=stamp, cwd=str(harness.cwd))]

    def entry(role, content, **extra):
        i = len(records)
        message = dict(role=role, content=content, timestamp=1798300000099 + i, **extra)
        records.append(dict(type="message", id=f"{i:08x}", parentId=f"{i - 1:08x}" if i > 1 else None,
                            timestamp=stamp, message=message))

    def reply(block, stop="toolUse"):
        usage = dict(input=0, output=0, cacheRead=0, cacheWrite=0, totalTokens=0)
        entry("assistant", [block], api="openai-completions", provider="lab", model="demo",
              usage=dict(**usage, cost={**usage, "total": 0}), stopReason=stop)

    entry("user", [{"type": "text", "text": "Preview probes"}])
    for idx, (name, args, body, *extra) in enumerate(calls):
        details, error, more = (extra + [False, False, None])[:3]
        if name.startswith("@"):
            i = len(records)
            records.append(dict(type="custom_message", id=f"{i:08x}", parentId=f"{i - 1:08x}",
                                timestamp=stamp, customType=name[1:], content=body, details=details, display=True))
            continue
        key = f"call_{idx}"
        reply(dict(type="toolCall", name=name, id=key, arguments=args))
        fields = {"details": details} if details else {}
        parts = body if isinstance(body, list) else [body]
        blocks = [{"type": "text", "text": part} for part in parts] + ([more] if more else [])
        entry("toolResult", blocks, toolCallId=key, toolName=name, isError=bool(error), **fields)
    reply({"type": "text", "text": "End of items"}, "stop")
    path.write_text("".join(json.dumps(row) + "\n" for row in records))
    return path


# Both fullscreen backends redraw changed lines by absolute row, clearing
# them first. Account for asynchronous syntax highlighting and status updates.
ROW = re.compile(rb"\x1b\[(\d+);1H\x1b\[2K")


def redraw(proc, screen, data, previous=None):
    # The startup frame can contain only the footer. Consume whole synchronized
    # frames until *both* session sentinels appear. For Ctrl+O a footer repaint
    # alone is insufficient. Require a change inside the recorded conversation.
    end = time.monotonic() + 8
    visible = None
    rows = []
    while not proc.done and time.monotonic() < end:
        while pty_session.END in data:
            frame, _, data = data.partition(pty_session.END)
            parts = ROW.split(frame)
            for number, value in zip(parts[1::2], parts[2::2]):
                screen[int(number)] = " ".join(terminal.CONTROL.sub(b"", value).decode().split())
            rows = [row for _, row in sorted(screen.items()) if row]
            # The prompt and Spark markers are outside the tool rows.
            start = "▎ Preview probes" if "▎ Preview probes" in rows else "Preview probes"
            finish = "✦ End of items" if "✦ End of items" in rows else "End of items"
            if start in rows and finish in rows:
                begin = rows.index(start) + 1
                visible = rows[begin:rows.index(finish, begin)]
        chunk = proc.read(.15)
        if not chunk and visible and visible != previous:
            return visible
        data += chunk
    raise AssertionError(f"No completed replay frame after {'startup' if previous is None else 'Ctrl+O'} "
                         f"({len(rows)} terminal rows, first rows {rows[:3]!r}, last rows {rows[-3:]!r})")


@unittest.skipUnless(os.environ.get("VAMPYRE_REFERENCE_BINARY") and os.environ.get("VAMPYRE_COSMIC_REFERENCE_DIR"),
                     "set VAMPYRE_REFERENCE_BINARY and VAMPYRE_COSMIC_REFERENCE_DIR to compare replay")
class PreviewReference(unittest.TestCase):
    maxDiff = 3000

    def run_client(self, binary, extensions, style, calls, exposure):
        h = previews.Previews()
        h.setUp()
        try:
            h.env.update(TERM="xterm-256color", LANG="en_US.UTF-8")
            # Compare individual calls with upstream. Folded runs have a separate replay test.
            # Give both renderers the same 110 content cells. Vampyre's
            # default message padding also applies to native tool previews.
            h.settings({"extensions": extensions, "retry": {"enabled": False},
                        "groupToolCalls": False, "outputPad": 0})
            h.config(toolCallCollapsedStyle=style, toolCallTiming=False, pathIcons="off")
            if exposure:
                h.server(exposure)
            cases = list(calls)
            if any(row[0] == "agent_worktree" for row in cases):
                (h.agent / "subagent-worktrees").mkdir(exist_ok=True)
            args = ["--session", str(fixture(h, cases))]
            # The external runtime compiles the entire suite of extensions
            # into a fresh profile here. This is a content test, not a timer.
            startup = 90 if extensions else 30
            with pty_session.terminal(binary, h.cwd, h.env, args=args, size=(110, 198), startup_timeout=startup) as tty:
                screen = {}
                first = redraw(tty, screen, tty.first_frame + tty.pending)
                tty.send(b"\x0f")
                opened = redraw(tty, screen, b"", first)
            self.assertEqual(tty.status, 0)
            self.assertFalse(h.requests)
            return first, opened
        finally:
            h.doCleanups()

    def compare(self, samples, exposure=None, *, retired_admissions=False):
        extensions = cosmic_reference.extension_paths(Path(os.environ["VAMPYRE_COSMIC_REFERENCE_DIR"]))
        for style in ("preview", "compact"):
            reference = self.run_client(os.environ["VAMPYRE_REFERENCE_BINARY"], extensions, style, samples(), exposure)
            native = self.run_client(cli.BIN, [], style, samples(), exposure)
            for phase, expected, actual in zip(("collapsed", "expanded"), reference, native):
                with self.subTest(style=style, phase=phase):
                    self.assertTrue(expected)
                    if samples is agent_calls and style == "preview":
                        expected = self.launch_receipts(expected, phase)
                    if retired_admissions:
                        expected = self.historical_questions(expected, style, phase)
                    self.assertEqual(actual, expected)

    def launch_receipts(self, reference, phase):
        """Only the launch summary differs. Compare all issues and expanded tasks verbatim."""
        if phase == "expanded":
            self.assertEqual(reference.count("start 2 subagents"), 1)
            return ["start 2 subagents · 1 started" if row == "start 2 subagents" else row
                    for row in reference]
        self.assertEqual(reference[:3], [
            "start 1 subagent ▸", "Child · Inspect the tests", "start 2 subagents ▸",
        ])
        self.assertEqual(reference[5:8], [
            "Child · Inspect the tests", "Blocked · Plan the release", "✓ Started Child",
        ])
        return [reference[0], "start 2 subagents · 1 started ▸", *reference[3:5], *reference[8:]]

    def historical_questions(self, reference, style, phase):
        """Only the two saved admissions lack a live questionnaire in this replay.

        Preserve the exact comparison of every other line, including answers,
        status records, IDs and warnings. Require the upstream cues to exist
        exactly once so a change in the reference cannot pass silently.
        """
        expanded = phase == "expanded"
        replacements = {}
        if style == "compact":
            end = "" if expanded else " ▸"
            summary = "• ask asynchronously Branch" + end
            replacements["? ask asynchronously Branch · needs your input" + end] = summary
            replacements["○ ask asynchronously Branch" + end] = summary
        else:
            replacements["? Needs your input"] = None
            if not expanded:
                replacements["○ Queued"] = None
        if expanded:
            replacements["ℹ Queued until earlier questionnaires close"] = None
            replacements["Queued questionnaires open automatically in order."] = None
            for i in (1, 2):
                key = f"request-{i} · delivery ID request-{i}-answer · "
                replacements[key + "not delivered yet"] = key + "pending at admission"
        # Subsequent status queries legitimately repeat the queue text.
        # Stop at the second admission and compare that entire tail verbatim.
        last = list(replacements)[-1]
        stop = reference.index(last) + 1
        admissions = reference[:stop]
        for original in replacements:
            self.assertEqual(admissions.count(original), 1, original)
        updated = [replacements.get(row, row) for row in admissions]
        return [row for row in updated if row is not None] + reference[stop:]

    def test_agent_receipts(self):
        self.compare(agent_calls)

    def test_agent_notices(self):
        self.compare(agent_notices)

    def test_worktree_receipts(self):
        self.compare(worktree_cases)

    def test_questionnaire_replay_and_answer_notices(self):
        self.compare(question_calls, retired_admissions=True)

    def test_builtin_and_image_rows(self):
        self.compare(sample_calls)

    def test_code_mode_call_ledger(self):
        self.compare(nested_calls)

    def test_mcp_receipts(self):
        self.compare(remote_calls, "direct")

    def test_intercom_messages(self):
        self.compare(intercom_calls)

    def test_background_task_outcomes(self):
        self.compare(background_calls)

    def test_search_receipts(self):
        self.compare(search_calls, "deferred")
