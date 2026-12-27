"""Small branched Pi session for HTML export and offline browser checks."""
import json
from pathlib import Path
import sys

WHEN = "2026-11-18T09:41:00.000Z"
T = 1794994860000
TITLE = "Viewer & branches </title><script>window.__untrusted = 1</script>"
RED = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aGYQAAAAASUVORK5CYII="


def transcript(path, cwd="/project"):
    rows = [dict(type="session", version=3, id="2648f63f-5550-4f94-8194-ab329b483073", cwd=str(cwd), timestamp=WHEN)]

    def entry(kind="message", **body):
        n = len(rows)
        parent = body.pop("parentId", rows[-1]["id"] if n > 1 else None)
        rows.append(dict(type=kind, id=f"{n:08x}", parentId=parent, timestamp=WHEN, **body))
        return rows[-1]["id"]

    def user(text, **extra):
        return entry(message=dict(role="user", content=[dict(type="text", text=text)], timestamp=T), **extra)

    def assistant(text, call=False):
        content = [dict(type="thinking", thinking="Review the two alternatives."), dict(type="text", text=text)]
        if call:
            content.append(dict(type="toolCall", name="read", id="read-1", arguments={"path": "notes.md"}))
        entry(message=dict(role="assistant", api="openai-completions", provider="lab", model="demo",
                           timestamp=T, stopReason="toolUse" if call else "stop", content=content,
                           usage=dict(input=120, output=16, cacheRead=0, cacheWrite=0, totalTokens=136,
                                      cost=dict(input=.0005, output=.0002, cacheRead=0, cacheWrite=0, total=.0007))))

    entry("model_change", provider="lab", modelId="demo")
    entry("thinking_level_change", thinkingLevel="medium")
    entry(message=dict(role="system", content="Read only. Keep work local.", timestamp=T,
                       toolsAdded=[dict(name="read", description="Read a file", parameters={"type": "object"})]))
    branch = user("Compare both approaches to file reads.")
    user("Rejected branch — preserve all text.")
    assistant("Historical choice: use a fixed 512 byte buffer.")
    active = user("Show the **selected approach**. こんにちは", parentId=branch)
    entry("label", targetId=active, label="Accepted design")
    entry("session_info", name=TITLE)
    assistant("I'll check the notes first.", True)
    entry(message=dict(role="toolResult", toolName="read", toolCallId="read-1", timestamp=T,
                       content=[dict(type="text", text="\n".join(f"Line {i}: use a bounded buffer" for i in range(1, 19)))],
                       isError=False))
    assistant("### Result\n\nUse a bounded read.\n\n```diff\n- fixed\n+ bounded\n```\n\nLiteral </script><script>window.__untrusted = 1</script>")
    entry("custom_message", customType="fixture", content="An optional note.", display=False)
    entry(message=dict(role="user", content=[dict(type="text", text="Reference image"),
                                              dict(type="image", mimeType="image/png", data=RED)], timestamp=T))
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
    return rows


if __name__ == "__main__":
    transcript(Path(sys.argv[1]))
