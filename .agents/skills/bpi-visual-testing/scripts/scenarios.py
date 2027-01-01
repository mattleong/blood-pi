"""Interactions with the real TUI. Only model output and project data are fixtures."""
from contextlib import contextmanager
import json
import shutil
import struct
import time

from interaction import click, drop, hover
from picker import Selector
from questionnaires import question, request
from subagents import Tree, launch, start, tools

SCENARIOS = (
    "overview", "home", "empty", "chat", "long", "suggest", "attachments", "dialog", "recovery",
    "inspect", "settings", "profiles", "pickers", "drafts", "decisions", "style", "syntax", "agents", "activity",
    "navigation", "lanes", "bubbles", "compare", "pulse", "feedback", "keys", "handoff",
)
PROMPT = "Check the session refresh logic."
DRAFT = "Add a test for a timeout."
ANSWER = "Refresh retries **twice** on server errors. A 401 ends the session immediately."


def tap_hint(t, label):
    """Press the label as painted. Only use on single-cell shortcut rows."""
    for y, text in enumerate(t.wait(label).splitlines(), 1):
        if label in text:
            t.send(click(text.index(label) + 2, y))
            return
    raise AssertionError(f"missing visible shortcut {label}")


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
    if scenario in ("agents", "activity", "lanes"):
        if child:
            if scenario == "lanes":
                audit = "Review the token cache." in json.dumps(req)
                text = ("Checking the refresh path. The token cache is shared across requests."
                        if audit else "Reading concurrent requests. Two callers can enter the same refresh path.")
                for word in text.split():
                    peer.chunk({"content": word + " "})
                    if h.release.wait(0.15 if audit else 0.33):
                        break
            else:
                peer.chunk({"content": "Checking the refresh path.\n\nThe token cache is shared across requests."})
            h.release.wait(60)
        elif scenario == "activity" and step == 1:
            # Distinguish the two tabs with a real session-owned task.
            action = "background_task", dict(action="start", name="Retry tests",
                command="echo 'Running retry cases'; exec sleep 20")
        elif step == (2 if scenario == "activity" else 1):
            action = start(launch(name="Token audit", task="Review the token cache."),
                           launch(name="Race review", profile="reviewer", task="Check for races."))
        else:
            peer.chunk({"content": "Both reviews are underway."})
    elif scenario == "handoff":
        if child:
            h.child_turn += 1
            if h.child_turn == 1:
                action = "agent_contact_parent", {"kind": "progress", "message": "Two requests can refresh the same token."}
            else:
                peer.chunk({"content": "Concurrent refreshes can race."})
        elif step == 1:
            action = start(launch(name="Scout", task="Review the refresh path."))
        elif h.confirm_policy:
            h.confirm_policy = False
            policy = question(key="retry", title="Refresh", prompt="Should we share a single retry?", choices=[
                dict(value="share", label="Share one retry", description="Both callers wait.", preview="One shared request."),
                dict(value="separate", label="Retry separately", description="Let each caller retry.")])
            action = "ask_user", request(policy, askedBy="Scout")
        else:
            h.parent_turn += 1
            reports = ("Scout is checking the refresh path.", "Both calls read the same token.", "One retry can serve both calls.")
            peer.chunk({"content": reports[min(h.parent_turn - 1, 2)]})
    elif scenario == "pulse":
        peer.chunk({"content": "Refresh retries **twice**. A 401 ends the session immediately."})
    elif scenario == "recovery":
        peer.chunk({"content": "Review complete."})
    elif scenario == "navigation" and step > 2:
        peer.chunk({"content": "Refresh retries **twice**.\n\n- `401` ends the session.\n- `500` retries with backoff.\n\nSee `session.ts:1` and `retry.ts:1`."})
    elif step <= 2:
        action = "read", {"path": "session.ts" if step == 1 else "retry.ts"}
    elif scenario == "long":
        replies = {
            3: "The client retries **twice** on server errors.\n\n- `401` stops immediately.\n- `500` retries with backoff.",
            4: "The refresh promise is shared. In `session.ts` the token is cleared **before** refresh finishes.",
            5: ("I’d keep the existing token until the replacement arrives.\n\n"
                "```ts\nconst next = await refresh(token);\ncache.set(next);\n```\n\nThe retry policy stays unchanged."),
        }
        peer.chunk({"content": replies[step]})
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
    usage = (8271, 169, 8440) if scenario == "long" and step > 2 else (1054, 76, 1130)
    peer.event({"id": "chatcmpl-1", "created": 123, "object": "chat.completion.chunk", "model": "demo",
                "choices": [], "usage": {"prompt_tokens": usage[0], "completion_tokens": usage[1], "total_tokens": usage[2]}})
    peer.wfile.write(b"data: [DONE]\r\n\r\n")


@contextmanager
def prepare(scenario, theme, layout):
    h = Tree()
    try:
        h.setUp()
        h.settings({"theme": theme, "terminal": {"trueColor": True}, "quietStartup": scenario != "home",
                    "tuiMode": "fullscreen", "reducedMotion": scenario not in ("pulse", "feedback"),
                    "retry": {"enabled": False}})
        h.configure("cosmic-ui", {"footer": {"layout": layout}})
        (h.cwd / "session.ts").write_text("export const retryLimit = 2;\n")
        (h.cwd / "retry.ts").write_text("export const shouldRetry = (status: number) => status >= 500;\n")
        if scenario == "navigation":
            (h.cwd / "session.ts").write_text("""export const retryLimit = 2;

export async function refresh() {
  let attempts = 0;
  while (true) {
    const res = await request();
    if (res.ok) return res;
    if (res.status === 401) {
      return endSession();
    }
    if (!shouldRetry(res.status)
      || attempts >= retryLimit)
      throw new Error("Refresh");
    await backoff(++attempts);
  }
}
""")
        if scenario == "bubbles":
            h.scripts = [start(launch(name="Scout", task="Review the refresh path."))]
            h.child_steps = [("agent_contact_parent", {"kind": "progress", "message": "Two requests can refresh the same token."})]
        elif scenario == "dialog":
            policy = question(title="Retry policy", prompt="Which failures should we retry?", choices=[
                dict(value="transient", label="Transient errors", description="Retry timeouts and 5xx responses."),
                dict(value="network", label="Network errors only", description="Stop on any HTTP response."),
                dict(value="none", label="Never retry", description="Return the first error to the caller.")])
            h.scripts = [("ask_user", request(policy))]
        else:
            h.child_turn = h.parent_turn = 0
            h.confirm_policy = False
            h.serve_model = lambda peer, req: serve(h, scenario, peer, req)
        if scenario == "attachments":
            h.provider(dict(baseUrl=h.url, apiKey="test-fixture", api="openai-completions",
                            models=[dict(id="demo", input=["text", "image"])]))
        if scenario in ("pickers", "decisions", "drafts", "feedback"):
            h.provider(dict(baseUrl=h.url, apiKey="test-fixture", api="openai-completions", models=[
                dict(id="demo", name="Demo", reasoning=True),
                dict(id="demo-coder", name="Code Review", label="preview"),
                dict(id="demo-reasoning", name="Reasoning", reasoning=True),
                dict(id="demo-small", name="Small"),
            ]))
            h.directory = h.agent / "sessions" / ("--" + str(h.cwd).strip("/").replace("/", "-") + "--")
            h.directory.mkdir(parents=True, exist_ok=True)
            names = ["Review retry logic", "Fix token refresh", "Update test fixtures", "Investigate a timeout"]
            for i, name in enumerate(names, 1):
                Selector.add(h, name, i * 3700)
        yield h
    finally:
        h.doCleanups()


def agents(t):
    t.wait("underway")
    t.snap("live", "▸ 2 agents running", pictures=0)
    tap_hint(t, "▸ 2 agents running")
    t.snap("expanded", "▾ 2 agents running", pictures=None)
    tap_hint(t, "▾ 2 agents running")
    t.wait("▸ 2 agents running")
    t.send("\x1bj")
    t.snap("switch", "Enter chat" if t.cols == 38 else "Enter open", pictures=None)
    t.key("escape")
    t.wait("1 dashboard", absent=True)
    t.send("/subagents")
    t.key("enter")
    t.snap("dashboard", "Esc chat", pictures=None)
    t.send("2")
    t.snap("work", "▾ Agents", pictures=None)
    t.send("1")
    t.wait("Esc chat")
    t.wait("▾ Agents", absent=True)
    t.key("enter")
    if t.cols in (38, 104):
        t.wait("Insert")
    t.snap("conversation", "Checking the refresh", pictures=None)
    t.send("Keep the retry guard.")
    t.wait("guard.")
    t.send("\x12")
    sidebar = None if t.cols >= 70 else 0
    t.snap("actions", "Actions · Token audit", pictures=sidebar)
    t.send("quote")
    t.wait("/ quote")
    t.snap("filter", "Copy or quote lines", pictures=sidebar)
    t.key("escape")
    t.snap("restore", "guard.", pictures=None)
    t.send("\x03")
    t.wait("guard.", absent=True)
    t.key("tab")
    t.wait("Enter open")
    if t.cols < 60:
        t.snap("sidebar", "← Back to chat", pictures=None)
    else:
        t.key("tab")
        t.wait("Race review", absent=True)
        t.snap("collapsed", "Checking the refresh", pictures=None)
        t.key("tab")
    if t.cols in (38, 104):
        t.snap("roster", "Enter open Token audit", pictures=None)
        t.send("j")
        t.wait("↵ switch to Race review" if t.cols == 38 else "Enter switch to Race review")
        t.snap("candidate", "To Token audit", pictures=None)
        t.key("enter")
        t.snap("recipient", "Check for races.", pictures=None)


def recovery(t):
    t.wait("Retry now")
    t.send(DRAFT)
    t.snap("available", "timeout.")
    t.send("\x1bn]e")
    vertical = t.cols < 48
    t.snap("error", "j/k" if vertical else "h/l")
    t.send("?")
    t.snap("more", "y copy")
    t.send("?")
    t.wait("y copy", absent=True)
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
    t.snap("preview", "▼", pictures=1)
    t.send(hover(1, 1))
    t.wait("▼", absent=True)
    t.snap("dismissed", "Review this screenshot.", pictures=1)
    t.send("\x1ba")
    t.snap("keyboard", "▼", pictures=1)
    t.wait("z zoom")
    t.update_picture("z")
    t.wait("2×")
    t.snap("zoom", "Preview  Review.png", pictures=1)
    t.update_picture("l")
    t.update_picture("j")
    with image.open("rb") as original:
        original.seek(16)
        width, height = struct.unpack(">II", original.read(8))
    t.snap("pan", f"x {(width + 1) // 10}  y {(height + 1) // 10}", pictures=1)
    if t.cols >= 38 and t.rows >= 20:
        # Grab the raster itself and pull it up and right to its lower-left corner.
        x0, y0, x1 = t.cols // 3, t.rows - 4, 2 * t.cols // 3
        t.update_picture(f"\x1b[<0;{x0};{y0}M\x1b[<32;{x1};3M\x1b[<0;{x1};3m")
        t.snap("drag", "Lower left", pictures=1)
        tap_hint(t, "0 fit")
        t.wait("Fit")
    t.key("escape")
    t.wait("z zoom")
    t.wait("▼")
    t.key("escape")
    t.wait("▼", absent=True)


def send_line(t, text):
    t.send(text)
    t.key("enter")


def settings(t):
    send_line(t, "/settings")
    t.snap("settings", "Auto-compact")
    t.send("?")
    t.snap("help", "gg/G")
    t.send("?")
    t.wait("gg/G", absent=True)
    t.send("l")
    t.snap("saved", "Auto-compact disabled")
    t.send("h")
    t.wait("Auto-compact enabled")
    t.wait("Auto-compact enabled", absent=True)
    t.send("/image")
    t.snap("matches", "Auto-resize")
    t.key("escape")
    t.wait("Auto-compact")
    t.key("escape")
    t.wait("Settings · All", absent=True)
    t.send("\x12")
    t.wait("Command palette")
    t.send("theme")
    t.snap("palette", "Theme")


def profiles(t):
    send_line(t, "/subagents profiles")
    t.snap("roles", "explorer")
    t.key("escape")
    t.wait("explorer", absent=True)
    send_line(t, "/subagents profiles explorer")
    t.snap("primary", "OpenAI tier")
    if t.cols in (38, 104):
        t.send("l")
        t.snap("fixed", "Fixed even if the parent changes.")
        t.send("h")
        t.wait("Follows demo via lab at launch.")
    send_line(t, "/Model")
    t.snap("choices", "Parent model")


def style(t):
    send_line(t, "/cosmic-ui settings")
    t.snap("main", "Footer layout")
    send_line(t, "jj")
    t.snap("layouts", "Three columns")
    t.send("j")
    t.snap("preview", "Footer preview")
    t.key("escape")
    t.wait("Footer density")
    t.send("/visible:git")
    t.snap("filter", "Git changes")


def decisions(t):
    send_line(t, "/trust")
    t.wait("Trust parent folder")
    t.snap("trust", "› Cancel")
    t.send("j")
    t.snap("project", "› Trust project folder")
    t.send("j")
    t.snap("parent", "› Trust parent folder")
    t.key("enter")
    t.wait("Trust parent?")
    t.snap("scope", "› Cancel")
    t.key("escape")
    t.wait("Trust parent folder")
    t.wait("› Cancel")
    t.key("escape")
    t.wait("Trust parent folder", absent=True)
    send_line(t, "/resume")
    t.wait("Review retry logic")
    t.send("\x12")
    t.snap("rename", "Rename session")
    t.key("escape")
    t.wait("Rename session", absent=True)
    t.send("\x04")
    t.snap("delete", "Delete session?")
    t.send("j")
    t.snap("confirm", "› Move to Trash" if shutil.which("trash") else "› Delete permanently")
    t.key("escape")
    t.wait("Delete session?", absent=True)


def suggestions(t, h):
    t.send("/")
    t.snap("commands", "/palette")
    t.send("se")
    t.snap("results", "/settings")
    t.send("\x03")
    t.wait("/settings", absent=True)
    t.send("/model dem")
    t.snap("models", "demo-alpha")
    t.send("\x03")
    t.wait("demo-alpha", absent=True)
    (h.cwd / "src").mkdir(exist_ok=True)
    (h.cwd / "src" / "session.ts").write_text("export {}")
    t.send("Check 界 @se")
    t.snap("paths", "src/session.ts")


def run_scenario(t, h):
    quote = "↵ quote" if t.cols == 38 else "Enter quote"
    if t.scenario == "home":
        t.snap("welcome", "0.0.1")
        t.send("\x0f")
        t.snap("shortcuts", "hide this guide")
        return
    if t.scenario == "empty":
        t.snap("idle", "demo")
        t.send("/")
        t.snap("slash", "/model")
        return
    if t.scenario == "settings":
        return settings(t)
    if t.scenario == "profiles":
        return profiles(t)
    if t.scenario == "style":
        return style(t)
    if t.scenario == "decisions":
        return decisions(t)
    if t.scenario == "syntax":
        send_line(t, "/settings")
        t.wait("Auto-compact")
        send_line(t, "/syntax theme")
        t.snap("choose", "src/main.blood")
        t.send("/dracula")
        t.snap("sample", "/ dracula")
        return
    if t.scenario == "drafts":
        t.wait("question Review retry logic")
        t.send(DRAFT)
        t.wait(DRAFT)
        t.send("\x12resume")
        t.wait("› /resume")
        t.key("enter")
        t.wait("Resume session")
        send_line(t, "Fix token")
        t.wait("question Fix token refresh")
        send_line(t, "/resume")
        t.snap("parked", "✎ Review retry logic")
        send_line(t, "Review retry")
        t.snap("restored", DRAFT)
        return
    if t.scenario == "pickers":
        send_line(t, "/model")
        t.wait("demo-small")
        t.key("down")
        t.snap("model", "›   demo-coder via lab")
        t.key("escape")
        t.wait("demo-small", absent=True)
        send_line(t, "/resume")
        t.snap("resume", "Review retry logic")
        return
    if t.scenario == "long":
        send_line(t, "How does session refresh handle HTTP errors?")
        t.wait("backoff")
        send_line(t, "Could concurrent requests lose their token?")
        t.wait("finishes")
        send_line(t, "Show me the smallest safe change.")
        t.wait("unchanged")
        t.send("Add tests for both cases.")
        t.snap("turns", "both cases.")
        return
    send_line(t, PROMPT)
    if t.scenario == "pulse":
        t.motion("immediately")
        return
    if t.scenario == "feedback":
        t.wait("immediately")
        time.sleep(1)
        t.send("\x18")
        t.snap("copy", "Copied")
        if "immediately" not in (h.home / "copied").read_text():
            raise RuntimeError("The copy did not reach the local clipboard stub")
        t.wait("Copied", absent=True)
        t.send("\x10")
        t.snap("model", "demo-coder")
        send_line(t, "/settings")
        t.wait("Auto-compact")
        t.send("l")
        t.snap("saved", "Auto-compact disabled")
        return
    if t.scenario == "keys":
        t.wait("immediately")
        t.send(DRAFT)
        t.wait("timeout.")
        t.send("\x12")
        t.wait("Command palette")
        send_line(t, "hotkeys")
        t.snap("guide", "Shortcut reference")
        t.send("quote")
        t.snap("results", "Copy or quote lines")
        t.key("escape")
        t.snap("back", "Command palette")
        t.key("escape")
        t.snap("restored", "timeout.")
        # Take the same action directly from the draft and then from
        # the reader. Esc should step back to the caller in each case.
        t.send("\x12")
        t.wait("Command palette")
        send_line(t, "quote lines")
        t.snap("select", quote)
        t.key("escape")
        t.wait(quote, absent=True)
        t.wait(" Normal   ", absent=True)
        t.send("\x1bn")
        t.wait(" Normal   ")
        t.send("\x12")
        t.wait("In this chat")
        t.snap("reading", "Copy or quote lines")
        send_line(t, "quote lines")
        t.snap("reader", quote)
        t.key("escape")
        t.wait(" Normal   ")
        t.send("i")
        t.wait(" Normal   ", absent=True)
        t.wait("timeout.")
        t.send("\x1bn/")
        t.wait(" Find     Type to search")
        t.send("refresh")
        t.snap("find", "1/2")
        t.key("escape")
        t.wait(" Find     ", absent=True)
        t.send("i")
        t.wait("timeout.")
        return
    if t.scenario == "lanes":
        t.wait("underway")
        t.send(DRAFT)
        t.wait("timeout.")
        t.send("\x1bna")
        opened = "Enter chat" if t.cols == 38 else "Enter open"
        t.wait(opened)
        time.sleep(1.6)
        t.snap("live", opened, pictures=None)
        t.send("t")
        t.snap("events", "t summary", pictures=None)
        t.send("t")
        t.wait("t summary", absent=True)
        t.send("j")
        # The narrow switcher keeps room for the open and back keys.
        # Verify the actual cursor beside the second agent in that layout.
        t.snap("move", "›    Race review" if t.cols < 52 else "2/2", pictures=None)
        t.key("enter")
        if t.cols == 38:
            t.wait("Esc Normal")
            t.wait("Responding")
        t.snap("enter", "Reading concurrent", pictures=None)
        return
    if t.scenario == "handoff":
        t.snap("finding", "Scout · Finding", pictures=None)
        t.send("\x1bx")
        t.wait("Scout · Finding", absent=True)
        t.wait("to review", absent=True)
        h.confirm_policy = True
        send_line(t, "Confirm the retry policy.")
        t.wait("+O Answer")
        t.send("\x1b[200~Cover the race.\nKeep both calls.\nAdd a timeout.\x1b[201~")
        # The phone-sized prompt keeps the sender beside both actions.
        t.snap("question", "timeout.", pictures=None)
        t.send("\x1bx")
        t.wait("+O Answer", absent=True)
        # The question closes before the activity tree receives its status.
        # Capture a settled, actionable reminder on either target grid.
        t.wait("+O Resume")
        t.snap("later", "timeout.", pictures=None)
        t.send("\x12")
        t.snap("resume", "Resume question")
        t.key("escape")
        t.wait("+O Resume")
        t.send("\x1bo")
        t.wait("Draft held")
        t.snap("return", "One shared request.")
        return
    if t.scenario == "bubbles":
        t.snap("finding", "Scout · Finding", pictures=None)
        t.send("\x1bx")
        t.wait("Scout · Finding", absent=True)
        h.scripts = [("ask_user", request(question(title="Refresh", prompt="Should we share a single retry?"), askedBy="Scout"))]
        send_line(t, "Confirm the retry policy.")
        t.wait("+O Answer")
        t.send(DRAFT)
        t.snap("question", "timeout.", pictures=None)
        return
    if t.scenario == "compare":
        before = t.snap("original", "immediately")
        t.send("\x0f")
        after = t.snap("expanded", "read session.ts")
        shutil.copyfile(before, h.cwd / "before.png")
        shutil.copyfile(after, h.cwd / "after.png")
        send_line(t, "/compare before.png after.png")
        t.snap("after", "Compare  after.png", pictures=1)
        t.send("\x1b[32;1:1u")
        if t.cols >= 38:
            t.wait("Space held")
        t.snap("before", "Compare  before.png", pictures=1)
        t.update_picture("\x1b[32;1:3u")
        t.wait("Compare  after.png")
        if t.cols >= 38:
            t.wait("Hold Space")
        t.update_picture("d")
        if t.cols >= 38:
            t.wait("d Diff ✓" if t.cols < 42 else "d Diff [✓]")
        t.snap("changes", "pixels changed", pictures=1)
        t.send("q")
        t.wait("read session.ts")
        return
    if t.scenario == "activity":
        t.wait("underway")
        t.snap("busy", "▸ 2 agents running", pictures=0)
        t.send("\x1b[27u w")
        t.snap("attention", "Background tasks")
        t.send("\x1b[27ui")
        t.wait("Background tasks", absent=True)
        send_line(t, "/activity")
        t.wait("Retry tests")
        t.snap("inspect", "Checking the refresh", pictures=None)
        t.send("1")
        t.wait("Retry tests", absent=True)
        t.snap("agents", "Esc chat", pictures=None)
        t.send("2")
        t.wait("Retry tests")
        return
    if t.scenario == "navigation":
        t.wait("backoff.")
        t.send(DRAFT)
        t.wait("timeout.")
        if t.cols >= 38 and t.rows >= 20:
            t.wait("Esc interrupt", absent=True)
            if t.cols in (38, 104):
                t.send(hover(7, t.row("401 ends")))
                tap_hint(t, "Select lines")
                t.wait(quote)
                tap_hint(t, "401 ends")
                t.snap("range", "4 lines")
                t.key("escape")
                t.wait(quote, absent=True)
                t.wait("timeout.")
            t.send("\x12")
            t.wait("Command palette")
            t.send("file session.ts")
            t.snap("files", "View session.ts:1")
            t.key("enter")
            t.snap("direct", "y copy path")
            t.key("escape")
            t.wait("y copy path", absent=True)
            t.wait("timeout.")
        t.send("\x1bns")
        t.snap("jump", " Jump   ")
        t.send("s")
        t.snap("reader", "y copy path")
        t.send("?")
        t.snap("file-help", "? less")
        t.key("escape")
        t.wait("? less", absent=True)
        if t.cols >= 38 and t.rows >= 20:
            t.send("/return")
            t.snap("file-find", "1/2")
            t.key("enter")
            t.wait("y copy path")
            t.send("nNvjjj")
            t.snap("file-range", "4 lines")
            t.key("escape")
            t.wait("y copy path")
        t.send("s")
        t.wait(" Jump   ")
        t.send("qvkkk")
        t.snap("visual", quote)
        t.key("enter")
        t.snap("quote", "> - 500")
        return
    if t.scenario == "dialog":
        t.wait("Which failures")
        t.key("down")
        t.snap("question", "› 2. Network errors only")
        if t.cols >= 38 and t.rows >= 20:
            tap_hint(t, "? more")
            t.snap("descriptions", "? less")
            tap_hint(t, "? less")
            t.wait("? more")
        t.send("1")
        t.wait("› 1. Transient errors")
        t.key("enter")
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
    if t.scenario == "chat":
        # The final stream delta may still belong to a busy turn. Capture
        # the idle reply and the first typed draft as separate states.
        t.wait("Esc interrupt", absent=True)
        t.snap("answered", "immediately.")
    if t.scenario == "suggest":
        return suggestions(t, h)
    if t.scenario == "inspect":
        send_line(t, "/context")
        t.snap("usage", "Context inspector")
        return
    t.send(DRAFT)
    t.snap("tools", "timeout.")
    if t.scenario == "overview":
        return
    # Complete text has arrived but the provider may still be active.
    # Verify that the turn settled on both layouts. An unmatched Tab must
    # preserve the caret, regardless of which tool heading is visible.
    t.wait("Esc interrupt", absent=True)
    t.send("\t")
    t.send("!")
    t.wait("timeout.!")
    t.send("\x7f")
    t.wait("timeout.!", absent=True)
    t.key("escape")
    t.snap("tool-focus", "Enter expand")
    if t.cols >= 38 and t.rows >= 20:
        t.send(" ")
        t.snap("leader", "Esc close")
        t.send("a")
        t.snap("agents-menu", "Esc back")
        t.key("escape")
        t.wait("Esc close")
        t.key("escape")
        t.wait("Esc close", absent=True)
    t.send("i")
    t.wait(" Normal   ", absent=True)
    # Once the reply arrives a successful pair folds. Target the real
    # read heading after expansion, even on a phone-width terminal.
    t.send("\x0f")
    t.snap("expanded", "read session.ts")
    t.key("escape")
    t.snap("browse", " Normal   ")
    if "v select" in t.screen():
        tap_hint(t, "v select")
    else:
        t.send("v")
    t.snap("selection", quote)
    if t.cols >= 38 and t.rows >= 20:
        tap_hint(t, "i edit" if "i edit" in t.screen() else "Draft")
    else:
        t.send("i")
    t.wait(quote, absent=True)
    t.wait("timeout.")
    t.send(hover(4, t.row("read session.ts")))
    t.snap("hover", "View saved tool result")
    t.send(hover(1, 1))
    t.wait("View saved tool result", absent=True)
    if t.cols >= 38 and t.rows >= 20:
        tap_hint(t, "Snapshot")
        t.snap("captured", "Snapshot · session.ts")
        t.key("escape")
        t.wait("Snapshot · session.ts", absent=True)
        t.wait("timeout.")
    t.send("\x12")
    t.snap("palette", "Command palette")
    t.send("quote lines")
    t.snap("action", "Copy or quote lines")
    t.key("escape")
    t.wait("Command palette", absent=True)
    t.send("\x12")
    t.wait("Command palette")
    t.send("restart")
    t.key("enter")
    t.wait("Session restored")
    t.palette()
    t.wait("timeout.")
    t.snap("notification", "Session restored")
    t.send("\x1bn")
    t.snap("navigation", " Normal   ")
    t.send("?")
    t.snap("more", "Esc back" if 37 <= t.cols < 80 else "Esc close help")
    t.send("i")
    t.wait(" Normal   ", absent=True)
    t.wait("timeout.")
    t.send("\x12")
    t.wait("Command palette")
    t.send("quote last")
    t.snap("whole", "Quote last reply")
    t.key("enter")
    t.snap("quoted", "> Refresh")
