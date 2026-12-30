"""Interactions with the real TUI. Only model output and project data are fixtures."""
from contextlib import contextmanager
import json
import shutil

from interaction import drop, hover
from questionnaires import question, request
from subagents import Tree, launch, start, tools

SCENARIOS = ("overview", "chat", "agents", "dialog", "recovery", "attachments")
PROMPT = "Check the session refresh logic."
DRAFT = "Add a test for a timeout."
ANSWER = "Refresh retries **twice** on server errors. A 401 ends the session immediately."


def serve(h, scenario, peer, req):
    child = "agent_contact_parent" in tools(req)
    step = len(h.requests)
    if scenario == "recovery" and step == 1:
        error = json.dumps({"error": {"message": "Rate limit reached. Try again in 30 seconds."}}).encode()
        peer.send_response(429)
        peer.send_header("Content-Type", "application/json")
        peer.send_header("Content-Length", str(len(error)))
        peer.end_headers()
        peer.wfile.write(error)
        return

    peer.send_response(200)
    peer.send_header("Content-Type", "text/event-stream")
    peer.end_headers()
    peer.chunk({"role": "assistant", "content": ""})
    action = None
    if scenario == "agents":
        if child:
            peer.chunk({"content": "Checking the refresh path.\n\nThe token cache is shared across requests."})
            h.release.wait(60)
        elif step == 1:
            action = start(launch(name="Token audit", task="Review the token cache."),
                           launch(name="Race review", task="Check for races."))
        else:
            peer.chunk({"content": "Both reviews are underway."})
    elif scenario == "recovery":
        peer.chunk({"content": "Review complete."})
    elif step <= 2:
        action = "read", {"path": "session.ts" if step == 1 else "retry.ts"}
    else:
        first, rest = ANSWER.split(". ", 1)
        peer.chunk({"content": first + "."})
        if scenario == "chat":
            h.release.wait(60)
        peer.chunk({"content": " " + rest})

    if action:
        name, args = action
        peer.chunk({"tool_calls": [{"index": 0, "id": f"call{step}", "type": "function",
                                    "function": {"name": name, "arguments": json.dumps(args)}}]})
    peer.chunk({}, "tool_calls" if action else "stop")
    peer.event({"id": "chatcmpl-1", "created": 123, "object": "chat.completion.chunk", "model": "demo",
                "choices": [], "usage": {"prompt_tokens": 1054, "completion_tokens": 76, "total_tokens": 1130}})
    peer.wfile.write(b"data: [DONE]\r\n\r\n")


@contextmanager
def prepare(scenario, theme, layout):
    h = Tree()
    try:
        h.setUp()
        h.settings({"theme": theme, "terminal": {"trueColor": True}, "quietStartup": True,
                    "tuiMode": "fullscreen", "reducedMotion": True, "retry": {"enabled": False}})
        h.configure("cosmic-ui", {"footer": {"layout": layout}})
        (h.cwd / "session.ts").write_text("export const retryLimit = 2;\n")
        (h.cwd / "retry.ts").write_text("export const shouldRetry = (status: number) => status >= 500;\n")
        if scenario == "dialog":
            policy = question(title="Retry policy", prompt="Which failures should we retry?", choices=[
                dict(value="transient", label="Transient errors", description="Retry timeouts and 5xx responses."),
                dict(value="network", label="Network errors only", description="Stop on any HTTP response."),
                dict(value="none", label="Never retry", description="Return the first error to the caller.")])
            h.scripts = [("ask_user", request(policy))]
        else:
            h.serve_model = lambda peer, req: serve(h, scenario, peer, req)
        if scenario == "attachments":
            h.provider(dict(baseUrl=h.url, apiKey="test-fixture", api="openai-completions",
                            models=[dict(id="demo", input=["text", "image"])]))
        yield h
    finally:
        h.doCleanups()


def agents(t):
    t.wait("underway")
    t.send("/subagents")
    t.key("enter")
    t.snap("dashboard", "◆ Main")
    t.key("enter")
    t.snap("conversation", "Checking the refresh")
    t.key("tab")
    if t.cols < 60:
        t.snap("sidebar", "◆ Main")
    else:
        t.wait("Race review", absent=True)
        t.snap("collapsed", "Checking the refresh")


def recovery(t):
    t.wait("Retry now")
    t.send(DRAFT)
    t.wait("timeout.")
    t.send("\x1bn]e")
    vertical = t.cols < 48
    t.snap("error", "j/k" if vertical else "h/l")
    t.send("j" if vertical else "l")
    t.snap("alternative", "› Switch model")
    t.send("k\r" if vertical else "h\r")
    t.wait("Review complete")
    t.snap("recovered", "timeout.")


def attachments(t, h):
    # Exercise the same bracketed path paste a terminal can send on drop.
    sample = t.snap("source", "immediately")
    image = h.cwd / "Review.png"
    shutil.copyfile(sample, image)
    t.send("Review this screenshot.")
    t.send(drop(str(image)))
    row = t.row("Image 1")
    t.snap("thumbnail", "Image 1", pictures=1)
    t.send(hover(6, row + 1))
    t.snap("preview", "▼", pictures=2)
    t.send(hover(1, 1))
    t.wait("▼", absent=True)
    t.snap("dismissed", "Review this screenshot.", pictures=1)


def run_scenario(t, h):
    t.send(PROMPT)
    t.key("enter")
    if t.scenario == "dialog":
        t.wait("Which failures")
        t.key("down")
        t.snap("question", "› ( ) 2.")
        t.send("1")
        t.wait("Done")
        return
    if t.scenario == "agents":
        return agents(t)
    if t.scenario == "recovery":
        return recovery(t)
    if t.scenario == "attachments":
        return attachments(t, h)
    if t.scenario == "chat":
        t.snap("streaming", "errors.")
        h.release.set()
    t.wait("immediately")
    t.send(DRAFT)
    t.snap("tools", "timeout.")
    if t.scenario == "overview":
        return
    # Once the reply arrives a successful pair folds. Target the real
    # read heading after expansion, even on a phone-width terminal.
    t.send("\x0f")
    t.snap("expanded", "read session.ts")
    t.send(hover(4, t.row("read session.ts")))
    t.snap("hover", "Toggle output")
    t.send(hover(1, 1))
    t.wait("Toggle output", absent=True)
    t.send("\x12")
    t.snap("palette", "Command palette")
    t.send("restart")
    t.key("enter")
    t.wait("Session restored")
    t.palette()
    t.wait("timeout.")
    t.snap("notification", "Session restored")
