"""Comparable interactive restore and in-process history/search workloads."""
import json
import tempfile
from pathlib import Path

from native import driver, verify
from pty_session import ANSI, environment, terminal


def fixture(project, count):
    path = project / "session.jsonl"
    stamp = "2026-12-19T00:00:00.100Z"
    header = dict(type="session", version=3, id="00000000-1000-4000-8000-000000001234",
                  timestamp=stamp, cwd=str(project))
    with path.open("w") as file:
        def emit(row):
            file.write(json.dumps(row, separators=(",", ":")) + "\n")
        emit(header)
        for i in range(count):
            text = f"Transcript item {i}. " + ("Please inspect the files." if i % 2 == 0 else "The test suite passed.")
            msg = dict(role="user", content=[dict(type="text", text=text)], timestamp=1798300000099 + i)
            if i % 2:
                usage = dict(input=55, output=15, cacheRead=10, cacheWrite=0, totalTokens=80)
                rates = {k: 0 for k in ("input", "output", "cacheRead", "cacheWrite", "total")}
                msg.update(role="assistant", api="openai-completions", provider="lab", model="demo",
                           usage=dict(**usage, cost=rates), stopReason="stop")
            emit(dict(type="message", id=f"{i + 1:08x}", parentId=f"{i:08x}" if i else None,
                      timestamp=stamp, message=msg))
    return path


def interactive(binary, workspace, count=10000):
    with tempfile.TemporaryDirectory(prefix="vamp-resume-") as tmp:
        project, env = environment(Path(tmp).resolve(), workspace)
        path = fixture(project, count)
        # Pi draws its status bar before it draws a restored transcript.
        # Require the last real item inside a completed frame for all clients.
        marker = f"Transcript item {count - 1}.".encode()
        with terminal(binary, project, env, args=["--session", str(path)], startup_timeout=120,
                      ready_marker=marker) as app:
            text = ANSI.sub(b"", app.first_frame)
            verify(marker in text and b"demo" in text, "missing editor or last message")
            elapsed = app.startup_ms
        verify(app.status == 0, "session did not close normally")
        return {f"resume.{count}.first_frame.ms": elapsed}


def native(path, count=10000, lines=100000):
    with driver(path) as host:
        transcript = fixture(host.project, count)
        result = host.call("resume", path=str(transcript), count=count)
        verify(result["messages"] == count, "restored wrong number of messages")
        search = host.call("search", count=lines)
        verify(search["matches"] == (lines + 996) // 997, "search did not find every result")
        return {f"resume.{count}.ms": result["ns"] / 1e6, f"search.{lines}.ms": search["ns"] / 1e6,
                f"search.{lines}.cached.ms": search["repeatNs"] / 1e6}
