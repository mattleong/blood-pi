"""Start a clean interactive app on a sized real terminal.

Use a pre-fork barrier so a Python launcher, terminal setup and chdir do not
contribute to first-frame time. Keep exec, the dynamic loader, config, catalog,
UI preparation and kernel PTY I/O inside the timed interval.
"""
import contextlib
import errno
import fcntl
import json
import os
import re
import select
import signal
import struct
import termios
import time
from pathlib import Path

CLOCK = time.perf_counter_ns
END = b"\x1b[?2026l"
ANSI = re.compile(rb"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*?\x07)")


def entries(cosmic):
    paths = []
    for file in sorted((cosmic / "packages").glob("*/package.json")):
        for entry in json.loads(file.read_text()).get("pi", {}).get("extensions", []):
            paths.append(str((file.parent / entry).resolve(strict=True)))
    if not paths:
        raise FileNotFoundError(f"No workspace extensions in {cosmic}")
    return paths


def environment(root, workspace=(), url="http://127.0.0.1:1/v1"):
    home, agent, project = (root / part for part in ("home", "agent", "project"))
    for directory in home, agent, project:
        directory.mkdir(exist_ok=True)
    env = dict(HOME=str(home), TMPDIR=str(root), VAMPYRE_AGENT_DIR=str(agent),
               PATH=os.environ["PATH"], TERM="xterm-256color", VAMPYRE_OFFLINE="1", LANG="en_US.UTF-8")
    # The comparison suite also starts upstream Pi in this isolated profile.
    env.update(PI_CODING_AGENT_DIR=str(agent), PI_OFFLINE="1")
    if os.environ.get("VAMPYRE_LOCAL_HTTP") == "curl":
        env["VAMPYRE_LOCAL_HTTP"] = "curl"
    provider = dict(apiKey="local-benchmark", baseUrl=url, api="openai-completions",
                    models=[dict(id="demo", name="Demo", reasoning=True)])
    (agent / "models.json").write_text(json.dumps({"providers": {"lab": provider}}))
    settings = {"retry": {"enabled": False}, "extensions": list(workspace)}
    (agent / "settings.json").write_text(json.dumps(settings))
    return project, env


class Session:
    def __init__(self, pid, fd):
        self.pid, self.fd = pid, fd
        self.pending = b""
        self.done = False
        self.status = None

    def read(self, timeout):
        if not select.select([self.fd], [], [], max(timeout, 0))[0]:
            return b""
        try:
            data = os.read(self.fd, 65536)
        except OSError as exc:
            if exc.errno != errno.EIO:
                raise
            data = b""
        if not data:
            self.done = True
        return data

    def frames(self, marker, timeout=15):
        until = time.monotonic() + timeout
        data, self.pending = self.pending, b""
        while True:
            start = data.find(marker)
            if start != -1:
                end = data.find(END, start)
                if end >= 0:
                    now = CLOCK()
                    self.pending = data[end + len(END):]
                    return now, data[:end + len(END)]
            if self.done or time.monotonic() > until:
                raise RuntimeError(f"No frame for {marker!r} in {ANSI.sub(b'', data)[-600:]!r}")
            data += self.read(until - time.monotonic())

    def drain(self, seconds):
        deadline = time.monotonic() + seconds
        self.pending = b""
        while not self.done and time.monotonic() < deadline:
            self.read(deadline - time.monotonic())
        if self.done:
            raise RuntimeError("Terminal exited during the benchmark")

    def send(self, text):
        os.write(self.fd, text)

    def close(self):
        if not self.done:
            self.send(b"\x04")
        for sig, timeout in ((None, 5), (signal.SIGTERM, 1), (signal.SIGKILL, 2)):
            if sig:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(self.pid, sig)
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                if not self.done:
                    self.read(.02)
                pid, status = os.waitpid(self.pid, os.WNOHANG)
                if pid:
                    self.status = os.waitstatus_to_exitcode(status)
                    return
                if self.done:
                    time.sleep(.002)
        raise TimeoutError(f"Failed to reap benchmark child {self.pid}")


@contextlib.contextmanager
def terminal(binary, project, env, args=(), size=(120, 40), *, startup_timeout=30, ready_marker=b"demo"):
    argv = [str(binary), "--model", "lab/demo", "--approve", "--tui-mode", "fullscreen", *args]
    ready, notify = os.pipe()
    start, launch = os.pipe()
    pid, fd = os.forkpty()
    if not pid:
        try:
            os.close(ready)
            os.close(launch)
            os.chdir(project)
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", size[1], size[0], 0, 0))
            os.write(notify, b".")
            os.read(start, 1)
            os.execve(binary, argv, env)
        finally:
            os._exit(126)
    proc = Session(pid, fd)
    os.close(start)
    os.close(notify)
    try:
        if not os.read(ready, 1):
            raise RuntimeError("Could not set up benchmark PTY")
        before = CLOCK()
        os.write(launch, b".")
        after, frame = proc.frames(ready_marker, startup_timeout)
        proc.startup_ms = (after - before) / 1e6
        proc.first_frame = frame
        if b"\x1b[?2004h" not in frame:
            raise RuntimeError("App did not enter editor mode")
        yield proc
    finally:
        os.close(ready)
        os.close(launch)
        try:
            proc.close()
        finally:
            os.close(fd)
    if proc.status != 0:
        raise RuntimeError(f"Terminal returned {proc.status}")
