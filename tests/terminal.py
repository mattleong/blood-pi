"""Run interactive Pi under a real PTY with a loopback-only model."""

import base64
import contextlib
import errno
import fcntl
import hashlib
import json
import os
import re
import select
import signal
import shlex
import struct
import subprocess
import sys
import termios
import time
import unittest

from cli import BIN, Harness

ATTACH_TTY = """
import fcntl
import hashlib,os,sys,termios
os.setsid()
fcntl.ioctl(0,termios.TIOCSCTTY,0)
os.execv(sys.argv[1],sys.argv[1:])
"""
CONTROL = re.compile(rb"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")


class Driver:
    def __init__(self, proc, master):
        self.proc = proc
        self.fd = master
        self.log = b""
        self.start = 0
        self.peer = None

    def ready(self, timeout, *, writing=False):
        # A real split terminal continuously consumes both PTYs. Reading
        # only the one under assertion can block the other in write(2)
        # before it handles the action we're waiting for.
        peer = self.peer
        inputs = [self.fd]
        if peer is not None and peer.proc.poll() is None:
            inputs.append(peer.fd)
        readable, writable, _ = select.select(inputs, [self.fd] if writing else [], [], timeout)
        if peer is not None and peer.fd in readable:
            try:
                chunk = os.read(peer.fd, 65536)
            except OSError as exc:
                if exc.errno != errno.EIO:
                    raise
                chunk = b""
            if chunk:
                peer.log += chunk
            else:
                self.peer = None
        return self.fd in readable, self.fd in writable

    def send(self, text):
        self.start = len(self.log)
        # PTY buffers on macOS can be smaller than a single paste. Drain
        # concurrent repaints while feeding input, including partial writes.
        pending = memoryview(text.encode())
        end = time.monotonic() + 7
        blocking = os.get_blocking(self.fd)
        os.set_blocking(self.fd, False)
        try:
            while pending:
                remaining = end - time.monotonic()
                if remaining <= 0:
                    raise AssertionError(f"PTY stalled with {len(pending)} input bytes pending")
                readable, writable = self.ready(remaining, writing=True)
                if readable:
                    chunk = os.read(self.fd, 65536)
                    if not chunk:
                        raise AssertionError("PTY closed during input")
                    self.log += chunk
                if writable:
                    try:
                        pending = pending[os.write(self.fd, pending):]
                    except BlockingIOError:
                        pass
        finally:
            os.set_blocking(self.fd, blocking)

    def resize(self, cols, rows):
        self.start = len(self.log)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def shutdown(self):
        end = time.monotonic() + 3
        while self.proc.poll() is None and time.monotonic() < end:
            if self.ready(.02)[0]:
                self.log += os.read(self.fd, 65536)
        assert self.proc.poll() is not None, repr(self.log[-300:])
        while select.select([self.fd], [], [], 0)[0]:
            data = os.read(self.fd, 65536)
            if not data:
                break
            self.log += data

    def wait_editor(self, rows=28):
        # The responsive footer occupies a variable number of rows. Match
        # the editor caret above it once the modal has been dismissed.
        # Bare prompts start at 1, the rounded frame at 6, and the two
        # unframed layouts at 5. Match the final caret move in a full paint.
        self.until(lambda: any(f"\x1b[{i};{x}H\x1b[?7h".encode() in self.log[self.start:]
                               for i in range(rows - 7, rows) for x in (1, 5, 6)), "editor cursor")

    def wait(self, text, timeout=7):
        needle = text.encode()

        def rendered():
            data = self.log[self.start:]
            return needle in data or needle in CONTROL.sub(b"", data)

        self.until(rendered, text, timeout, poll=False)

    def wait_frame(self, text, timeout=7):
        """Wait through the frame containing text before using its geometry."""
        needle = text.encode()

        def complete():
            end = self.log.rfind(b"\x1b[?2026l", self.start)
            return end >= 0 and needle in CONTROL.sub(b"", self.log[self.start:end])

        self.until(complete, f"complete frame containing {text!r}", timeout, poll=False)

    def wait_draft(self, text):
        """A rendered draft can precede the last tool or provider event."""
        self.wait_frame(text)
        self.until(lambda: text in self.painted_rows() and "Esc interrupt" not in self.painted_rows(),
                   f"idle editor containing {text!r}")

    def wait_answers(self, count):
        """For short transcripts with repeated fixture replies, count settled
        answers on screen. A delta or a repaint of the previous turn can
        contain the same words before the current prompt has been handled.
        """
        def settled():
            screen = self.painted_rows()
            return screen.count("✦\u00a0Done ✓") == count and "Esc interrupt" not in screen

        self.until(settled, f"{count} completed fixture replies")

    def painted_rows(self):
        """Latest complete paints on a fixed-size screen, including retained rows."""
        end = self.log.rindex(b"\x1b[?2026l")
        frame = self.log[:end].rsplit(b"\x1b[2J", 1)[-1]
        paints = re.findall(rb"\x1b\[(\d+);1H\x1b\[2K(.*?)(?=\x1b\[\d+;\d+H|\x1b_G|$)", frame, re.S)
        rows = {int(y): CONTROL.sub(b"", row).decode(errors="replace") for y, row in paints}
        return "\n".join(rows[y] for y in sorted(rows))

    def until(self, predicate, label, timeout=7, poll=True):
        """Drain the PTY even while waiting for a nonterminal event."""
        end = time.monotonic() + timeout
        while not predicate():
            remaining = end - time.monotonic()
            if remaining <= 0:
                tail = CONTROL.sub(b"", self.log)[-900:].decode(errors="replace")
                raise AssertionError(f"Timed out waiting for {label!r}. {tail!r}")
            if not self.ready(min(.02, remaining) if poll else remaining)[0]:
                continue
            try:
                incoming = os.read(self.fd, 65536)
            except OSError:
                incoming = b""
            if not incoming:
                raise AssertionError(f"PTY closed. {self.log[-500:]!r}")
            self.log += incoming


class TerminalTests(Harness):
    pi_compat = True

    def test_startup_benchmark_draws_restores_and_never_admits_the_prompt(self):
        self.env.update(VAMPYRE_TIMING="1", VAMPYRE_STARTUP_BENCHMARK="yes")
        with self.terminal("--no-session", "--offline", "--no-approve", "should not run") as tty:
            tty.send("\x1b[?1u\x1b[?62;c")
            tty.shutdown()
        self.assertEqual(self.requests, [])
        self.assertIn(b"Startup Timings: main", tty.log)
        self.assertIn(b"installServices:", tty.log)
        self.assertIn(b"interactiveMode.init:", tty.log)
        self.assertLess(tty.log.index(b"\x1b[?1049l"), tty.log.index(b"Startup Timings: main"))
        rows = re.findall(rb"  (\w+(?:\.\w+)?): ([\d.]+)ms", tty.log)
        self.assertEqual(rows[-1][0], b"TOTAL")
        self.assertAlmostEqual(sum(float(n) for _, n in rows[:-1]), float(rows[-1][1]), delta=.005)
        for args in (["--mode", "rpc"], ["-p", "ignored"]):
            result = self.cli("--no-session", *args, ok=False)
            self.assertIn("VAMPYRE_STARTUP_BENCHMARK only supports interactive mode", result.stderr)
            self.assertEqual(result.stdout, "")

    def test_startup_timing_does_not_pollute_json_or_rpc(self):
        self.env.update(VAMPYRE_TIMING="1", VAMPYRE_STARTUP_BENCHMARK="0")
        result = self.cli("--no-session", "--mode", "json", "-p", "hello")
        self.assertIn("Startup Timings: main", result.stderr)
        self.assertIn("activatePlugins:", result.stderr)
        rows = [json.loads(row) for row in result.stdout.splitlines()]
        self.assertEqual(rows[-1]["type"], "agent_settled")
        result = self.cli("--no-session", "--mode", "rpc", data='{"type":"get_state"}\n')
        self.assertIn("Startup Timings: main", result.stderr)
        self.assertEqual(json.loads(result.stdout)["command"], "get_state")
        self.env["VAMPYRE_TIMING"] = "0"
        self.env["PI_TIMING"] = "1"
        self.assertNotIn("Startup Timings", self.cli("--no-session", "-p", "bye").stderr)

    def test_resume_hint_transcript_and_restart_report(self):
        token = "private-osc-fixture"
        self.env["OSC7577_TOKEN"] = token
        sessions = self.dir / "project's sessions"
        with self.terminal("--session-dir", str(sessions), "--no-tools", "--no-mcp", "--no-approve") as tty:
            tty.send("test restart\r")
            tty.wait("Done ✓")
            tty.wait("\x1b]7577;")
            tty.send("!printf 'env=%s' \"$OSC7577_TOKEN\" > inherited.txt\r")
            tty.wait("$ printf")
            end = time.monotonic() + 2
            while not (self.cwd / "inherited.txt").exists() and time.monotonic() < end:
                time.sleep(.01)
            self.assertEqual((self.cwd / "inherited.txt").read_text(), "env=")
        data = tty.log
        self.assertNotIn(token.encode(), data)
        reports = re.findall(rb"\x1b\]7577;([^\\]+?):mac=([0-9a-f]+)\x1b\\", data)
        self.assertEqual(len(reports), 2)
        for body, mac in reports:
            self.assertEqual(mac.decode(), hashlib.sha256(body + b":" + token.encode()).hexdigest())
            self.assertTrue(body.startswith(f"pid={tty.proc.pid}:time=".encode()))
        args = reports[0][0].split(b"argv=")[1].split(b":cwd=")[0].split(b",")
        arguments = [base64.b64decode(x).decode() for x in args]
        self.assertEqual(arguments[0], "vamp")
        self.assertEqual(arguments[-3:], ["--no-tools", "--no-mcp", "--no-approve"])
        self.assertTrue(reports[-1][0].endswith(b":clear=1"))
        exit_text = CONTROL.sub(b"", data.split(b"\x1b[?1049l")[-1]).decode()
        self.assertIn("Done ✓", exit_text)
        command = shlex.split(exit_text.split("To resume this session:")[-1].strip())
        self.assertEqual(command, arguments[:-3])
        self.assertEqual(command[1:5], ["--agent-dir", str(self.agent), "--session-dir", str(sessions)])
        self.assertEqual(command[5], "--session")
        self.settings({"fullscreenExitOutput": "resume-hint"})
        with self.terminal(*command[1:]) as tty:
            tty.wait("test restart")
        exit_text = tty.log.split(b"\x1b[?1049l")[-1]
        self.assertNotIn(b"test restart", exit_text)
        self.assertIn(b"vamp --agent-dir", exit_text)

    def test_idle_resize_and_signals_do_not_wait_for_the_next_footer_tick(self):
        with self.terminal("--offline", "--no-session", "--minimal") as tty:
            tty.send("scratch")
            tty.wait("scratch")
            # Keep the editor entirely quiescent before changing the PTY.
            # No keyboard event should be needed to make the resize visible.
            time.sleep(.3)
            tty.resize(50, 25)
            tty.wait("\x1b[2J", timeout=1)
            tty.wait("scratch", timeout=1)
            # An OS read may end in the middle of a synchronized frame.
            tty.wait("\x1b[?2026l", timeout=1)
            time.sleep(.3)
            tty.start = len(tty.log)
            tty.proc.send_signal(signal.SIGINT)
            tty.wait("\x1b[?2026l", timeout=1)
            tty.send("kept\r")
            tty.wait("Done ✓")
            self.assertEqual(self.requests[0][-1]["messages"][-1]["content"][0]["text"], "kept")
            time.sleep(.3)
            tty.proc.send_signal(signal.SIGTERM)
            tty.shutdown()

    def test_terminal_shutdown_leaves_resume_report(self):
        self.env["OSC7577_TOKEN"] = "terminal-fixture"
        with self.terminal() as tty:
            tty.send("persisted\r")
            tty.wait("Done ✓")
            tty.wait("\x1b]7577;")
            tty.proc.send_signal(signal.SIGTERM)
            tty.shutdown()
        self.assertNotIn(b":clear=1:", tty.log)
        self.assertNotIn(b"To resume this session", tty.log)

    def test_image_protocols_and_fallback(self):
        png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        (self.cwd / "pixel.png").write_bytes(base64.b64decode(png))
        self.tool = ("read", {"path": "pixel.png"})
        self.settings({"terminal": {"imageWidthCells": 10}, "fullscreenExitOutput": "resume-hint"})
        for program in ("Rex", "iTerm.app", "alacritty"):
            with self.subTest(program=program):
                self.env["TERM_PROGRAM"] = program
                with self.terminal("--no-session") as tty:
                    # Keep enough conversation above the image to scroll
                    # it off screen once the welcome panel has gone.
                    tty.send("\x1b[200~" + "- notes\n" * 28 + "look at pixel\x1b[201~\r")
                    tty.wait("Done ✓")
                    tty.wait("demo does not support images")
                    if program == "Rex":
                        # Wait for the tool image, not a welcome frame.
                        tty.wait("c=10,r=5")
                        self.assertIn(b"\x1b_Ga=p", tty.log)
                        self.assertIn(png.encode(), tty.log)
                        # "Done" streams before the second usage event. That
                        # repaint can also delete and replace the image.
                        tty.wait_frame("↑200")
                        tty.send("\x1b[1;5H")
                        tty.wait("Jump to latest message")
                        tty.wait("\x1b_Ga=d")
                        tty.send("\x1b[1;5F")
                        tty.wait("\x1b_Ga=p")
                        tty.wait("c=10,r=5")
                    elif program == "iTerm.app":
                        tty.wait("\x1b]1337;File=inline=1;")
                        self.assertIn(b";width=10;height=5:", tty.log)
                        self.assertIn(png.encode(), tty.log)
                    else:
                        self.assertNotIn(png.encode(), tty.log)
                        tty.send("\x0f")
                        tty.wait("[Image: [image/png] 1x1]")
                if program == "Rex":
                    self.assertIn(b"\x1b_Ga=d,d=I", tty.log)
        self.env.update(TERM_PROGRAM="Rex")
        self.settings({"terminal": {"showImages": False}})
        with self.terminal("--no-session") as tty:
            tty.send("no graphics\r")
            tty.wait("Done ✓")
            tty.send("\x0f")
            tty.wait("[Image: [image/png] 1x1]")
        self.assertNotIn(b"\x1b_G", tty.log)
        self.assertNotIn(png.encode(), tty.log)

    def test_startup_session_picker(self):
        self.cli("--session-id", "s-one", "--name", "First", "the copper hats")
        self.cli("--session-id", "s-two", "--name", "Second", "the golden hats")
        before = {p: p.read_bytes() for p in self.agent.rglob("*.jsonl")}
        with self.terminal("--resume") as tty:
            tty.send("\x1b")
            tty.wait("No session selected")
            tty.shutdown()
        self.assertEqual(before, {p: p.read_bytes() for p in self.agent.rglob("*.jsonl")})
        with self.terminal("--resume") as tty:
            tty.send('"copper hats"')
            tty.wait("› First")
            tty.send("\r")
            tty.wait("the copper hats")
            tty.send("new input\r")
            # Repainting the resumed transcript can also show its old "Done ✓".
            tty.until(lambda: len(self.requests) == 3, "follow-up in the selected session")
            tty.wait("Done ✓")
        history = json.dumps(self.requests[-1][-1]["messages"])
        self.assertIn("the copper hats", history)
        self.assertNotIn("the golden hats", history)

    def test_session_rename_sort_and_delete(self):
        self.cli("--session-id", "fixture-1", "alpha")
        self.cli("--session-id", "fixture-2", "--name", "Second", "beta")
        # Only move the test directory's fixture to simulate trash.
        trash = self.dir / "trash"
        trash.write_text('#!/bin/sh\nmv "$1" ./trashed\n')
        trash.chmod(0o700)
        self.env.update(PATH=f"{self.dir}:/usr/bin:/bin")
        with self.terminal("--session", "fixture-2") as tty:
            tty.send("/resume\r")
            tty.wait("Resume session")
            tty.send("\x04")
            tty.wait("Cannot delete the currently active session")
            tty.send("\x13")
            tty.wait("recent")
            tty.send("\x0e")
            tty.wait("· named")
            tty.send("\x10")
            tty.wait("· paths")
            tty.send("\x0e")
            tty.wait("· recent · paths")
            tty.send("re:^fixture-1$")
            tty.wait("›   alpha")
            tty.send("\x12")
            tty.wait("Rename session")
            tty.send("New name\r")
            tty.wait("New name")
            tty.send("\x04")
            tty.wait("Delete session?")
            tty.send("\x1b")
            tty.wait("New name")
            tty.send("\x04j\r")
            tty.wait("No matches")
            tty.send("\x1b")
            tty.wait_editor()
        self.assertIn("New name", (self.cwd / "trashed").read_text())
        self.assertEqual(len(list(self.agent.rglob("*.jsonl"))), 1)

    def test_transcript_search_dense_matches_bound_frame_size(self):
        with self.terminal("--no-session") as tty:
            # Eight hits were enough to amplify a single frame to 600 KiB.
            text = "zzzzzzzz"
            tty.send(text + "\r")
            tty.wait_answers(1)
            tty.send("\x1b[102;6u")
            tty.wait_frame(" Find     Type to search")
            tty.send("z")
            tty.wait_frame("1/8")
            self.assertLess(len(tty.log) - tty.start, 65536)
            self.assertIn(text, tty.painted_rows())
            tty.send("\x1b")
            tty.wait_editor()

    def test_transcript_search_navigation_in_query_batch(self):
        with self.terminal("--no-session") as tty:
            tty.send("zz\r")
            tty.wait_answers(1)
            tty.send("\x1b[102;6u")
            tty.wait_frame(" Find     Type to search")
            tty.send("z\r")
            tty.wait_frame("2/2")
            self.assertIn(" Find     z", tty.painted_rows())
            tty.send("\x1b")
            tty.wait_editor()

    def test_transcript_search(self):
        with self.terminal("--no-session") as tty:
            tty.send("before 🍐猫 after\nhere 🍐猫 there\r")
            tty.wait_answers(1)
            tty.send("draft\x1b[102;6u")
            tty.wait_frame(" Find     Type to search")
            tty.send("🍐猫")
            tty.wait_frame("1/2")
            self.assertIn(" Find     🍐猫", tty.painted_rows())
            self.assertIn("Esc draft", tty.painted_rows())
            tty.send("\r")
            tty.wait("2/2")
            tty.send("\x1b[13;2u")
            tty.wait("1/2")
            tty.send("\x1b")
            time.sleep(.08)
            tty.send(" retained\r")
            tty.wait_answers(2)
        self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"], "draft retained")

    def test_wordmark_reflows_and_respects_quiet_startup(self):
        large = ("█   █ ▄▀▀▀▄ █▄ ▄█ █▀▀▀▄ █   █ █▀▀▀▄ █▀▀▀",
                 "█   █ █▄▄▄█ █ █ █ █▄▄▄▀  ▀▄▀  █▄▄▄▀ █▀▀▀",
                 " ▀▄▀  █   █ █   █ █       █   █  ▀▄ █▄▄▄")
        with self.terminal("--no-session") as tty:
            for line in large:
                tty.wait(line)
            tty.wait("v0.0.1")
            self.assertNotIn("▀▀█  Vampyre".encode(), tty.log)
            tty.resize(38, 28)
            tty.wait("█ █ █▄█ █ ▀ █ █▀   █  █▀▄ █▀▀")
            tty.resize(26, 28)
            tty.wait("Vampyre v0.0.1")
            tty.resize(112, 36)
            tty.wait(large[0])
            tty.send("\x0f")
            tty.wait("Esc Esc")
            tty.wait("interrupt")
            tty.wait("/hotkeys")
            tty.wait("browse chat")
            tty.wait("hide this guide")
            tty.wait("queue follow-up")
            self.assertIn(large[1].encode(), CONTROL.sub(b"", tty.log))
        self.settings({"quietStartup": True})
        with self.terminal("--no-session", ready="demo") as tty:
            self.assertNotIn(large[0].encode(), tty.log)
            self.assertNotIn(b"v0.0.1", tty.log)
            self.assertNotIn(b"Ctrl+R actions", CONTROL.sub(b"", tty.log))

    def test_no_model_warning_respects_quiet_startup(self):
        (self.agent / "models.json").write_text("{}")
        for quiet in (False, True):
            self.settings({"quietStartup": quiet})
            with self.subTest(quiet=quiet), self.terminal("--no-session", model=None) as tty:
                tty.wait_frame("No models available")
                screen = tty.painted_rows()
                self.assertIn("/login", screen)
                self.assertEqual("/hotkeys" in screen, not quiet)
                self.assertEqual("█▄ ▄█" in screen, not quiet)

    def test_drag_select_and_scrollbar(self):
        from interaction import label_cell

        path = self.dir / "pbcopy"
        path.write_text('#!/bin/sh\ncat > "$HOME/copied.txt"\n')
        path.chmod(0o700)
        (self.dir / "wl-copy").symlink_to(path)
        self.env["WAYLAND_DISPLAY"] = "fixture"
        self.env["PATH"] = f"{self.dir}:/usr/bin:/bin"
        with self.terminal("--no-session") as tty:
            self.assertIn(b"\x1b[?1002h", tty.log)
            x, y = label_cell(tty, "v0.0.1", history=True)
            tty.send(f"\x1b[<0;{x};{y}M\x1b[<32;{x+5};{y}M\x1b[<0;{x+5};{y}m")
            tty.wait("\x1b[7m")
            prompts = ("first message", "second message", "third message", "fourth message")
            for turn, prompt in enumerate(prompts, 1):
                tty.send(prompt + "\r")
                tty.wait_answers(turn)
            tty.resize(52, 10)
            tty.wait("Done ✓")
            tty.send("\x1b[<64;6;3M")
            tty.wait("Jump to latest message")
            tty.wait("┃")
            tty.send("\x1b[<0;52;1M\x1b[<32;52;1M\x1b[<0;52;1m")
            tty.wait("first message")
            tty.send("\x1b[1;5F")
            tty.wait("Done ✓")
        self.assertIn(b"\x1b[?1002l", tty.log)
        self.assertEqual((self.home / "copied.txt").read_text(), "v0.0.1")

    def test_completion_triggers_and_immediate_tab(self):
        (self.cwd / "staging file.txt").write_text("example")
        with self.terminal("--no-session") as tty:
            for n, (keys, expected) in enumerate([
                ("literal ./stag", "literal ./stag"),
                ("first\n/sett", "first\n/sett"),
                ("reference user@stag", "reference user@stag"),
                ("reference，@stag\tend", 'reference，"staging file.txt" end'),
                ("reference ./stag\tend", 'reference "./staging file.txt"end'),
            ], 1):
                tty.send(keys + "\r")
                tty.until(lambda: len(self.requests) == n, "submitted " + expected)
                tty.wait("Done ✓")
                self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"], expected)
            # An explicit Escape key cancels the pending request. Submit
            # the literal text before any stale response can reopen a list.
            tty.send("reference @sta\x1b[27u\r")
            tty.until(lambda: len(self.requests) == 6, "cancelled completion")
            tty.wait("Done ✓")
            self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"], "reference @sta")

    def test_file_search_and_tab(self):
        folder = self.cwd / "my folder"
        folder.mkdir()
        (folder / "éclair.txt").write_text("test")
        (self.cwd / "hello there.md").write_text("sample")
        with self.terminal("--no-session") as tty:
            tty.send("look @my")
            tty.wait("my folder/")
            tty.send("\t")
            tty.wait('look "my folder/"')
            tty.send("clai")
            tty.wait("éclair.txt")
            tty.send("\r")
            tty.wait('look "my folder/éclair.txt"')
            self.assertFalse(self.requests)
            tty.send("and @hello")
            tty.wait("hello there.md")
            tty.send("\t")
            tty.wait('"hello there.md"')
            tty.send("then no\t")
            tty.wait("note.txt")
            tty.send("\r")
            tty.wait("Done")
        text = self.requests[0][-1]["messages"][-1]["content"]
        self.assertEqual(text, [{"type": "text", "text": 'look "my folder/éclair.txt" and "hello there.md" then note.txt'}])

    def test_argument_suggestions(self):
        with self.terminal("--no-session") as tty:
            tty.send("/thinking hi")
            tty.wait("› high")
            tty.send("\t")
            tty.wait("/thinking high")
            tty.send("\r")
            tty.wait("demo · high")
            tty.send("/model demo")
            tty.wait("demo-alpha")
            tty.send("\x1b[B\t")
            tty.wait("/model lab/demo-alpha")
            tty.send("\r")
            tty.wait("Model: demo-alpha")
        self.assertFalse(self.requests)

    @contextlib.contextmanager
    def terminal(self, *args, mode="fullscreen", rows=28, columns=87, ready=None, model="lab/demo",
                 expected_status=0):
        master, slave = os.openpty()
        before = termios.tcgetattr(master)
        fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
        selection = ["--model", model] if model else []
        cmd = [sys.executable, "-c", ATTACH_TTY, BIN, *selection, "--tui-mode", mode, *args]
        with subprocess.Popen(cmd, stdin=slave, stdout=slave, stderr=slave, cwd=self.cwd, env=self.env) as proc:
            driver = Driver(proc, master)
            try:
                # Restored conversations have no welcome card. The first
                # synchronized frame is independent of local hint settings.
                driver.wait(ready or ("Resume session" if "--resume" in args else "\x1b[?2026l"))
                self.assertFalse(termios.tcgetattr(master)[3] & termios.ICANON)
                yield driver
                if proc.poll() is None:
                    driver.send("\x04")
                driver.shutdown()
                self.assertEqual(proc.returncode, expected_status)
                self.assertEqual(termios.tcgetattr(master), before)
            finally:
                self.release.set()
                if proc.poll() is None:
                    proc.kill()
                os.close(master)
                os.close(slave)

    def test_stdio_server_logs_cannot_write_over_the_editor(self):
        from cli import ROOT
        log = self.dir / "peer.log"
        srv = {"command": sys.executable, "args": [str(ROOT / "tests/fixtures/mcp_stdio.py"), str(log)],
               "env": {"MCP_TEST_NOISE": "logs"}, "exposure": "direct"}
        (self.agent / "mcp.json").write_text(json.dumps({"mcpServers": {"demo": srv}}))
        for mode in ("fullscreen", "regular"):
            log.unlink(missing_ok=True)
            with self.terminal("--approve", "--no-session", mode=mode) as tty:
                tty.until(lambda: log.exists() and '"cursor":"next"' in log.read_text().replace(" ", ""),
                          "both tools/list pages")
                tty.send("still typing")
                tty.wait("still typing")
                tty.send("\x15")
            for text in (b"Starting default (STDIO)", b"ListToolsRequest"):
                self.assertFalse(text in tty.log, f"MCP stderr in {mode} terminal: {text}")

    def test_mcp_picker_and_project_overrides(self):
        from cli import ROOT
        path = self.agent / "mcp.json"
        data = {"untouched": 4, "mcpServers": {"demo": {
            "command": sys.executable, "args": [str(ROOT / "tests/fixtures/mcp_stdio.py"), str(self.dir / "log")],
            "exposure": "direct"}}}
        path.write_text(json.dumps(data))
        with self.terminal("--approve") as tty:
            tty.send("/mcp\r")
            tty.wait("MCP servers")
            tty.send("\r")
            tty.wait("Disable in this project")
            tty.send("exposure\r")
            tty.wait("Tool exposure")
            tty.send("deferred\r")
            tty.wait("MCP server demo")
            tty.send("disable in this\r")
            tty.wait("Enable")
            tty.send("\x1b")
            tty.wait("MCP servers")
            tty.send("\x1b")
            time.sleep(.15)
            tty.send("/tools\r")
            tty.wait("read, bash, edit, write")
        data["mcpServers"]["demo"]["exposure"] = "deferred"
        self.assertEqual(json.loads(path.read_text()), data)
        override = self.cwd / ".vampyre/mcp.json"
        self.assertEqual(json.loads(override.read_text()), {"mcpServers": {"demo": {"enabled": False}}})

    def test_terminal_progress_heartbeat_and_clear(self):
        active, clear = "\x1b]9;4;3\x07", "\x1b]9;4;0\x07"
        self.pause = True
        self.settings({"terminal": {"showTerminalProgress": True, "trueColor": "auto", "hyperlinks": "auto"}})
        with self.terminal("--no-session") as tty:
            tty.send("compute\r")
            tty.wait(active)
            self.assertTrue(self.request_started.wait(2))
            tty.start = len(tty.log)
            tty.wait(active, timeout=3)
            self.release.set()
            tty.wait("Done ✓")
            tty.wait(clear)
        self.assertEqual(tty.log.count(clear.encode()), 1)
        self.settings({"terminal": {"showTerminalProgress": False}})
        with self.terminal("--no-session") as tty:
            tty.send("again\r")
            tty.wait("Done ✓")
        self.assertNotIn(active.encode(), tty.log)
        self.assertNotIn(clear.encode(), tty.log)

    def test_streaming_equation_reflow_and_replay_preserve_original_transcript(self):
        pending = r"Map $\mathbb{C}^3"
        suffix = "$\n\n$$\n" + r"\frac{1}{2} = \sum_{i=1}^{n} x_i" + "\n$$\n\nend of math"

        def serve(response, *_):
            response.send_response(200)
            response.send_header("Content-Type", "text/event-stream")
            response.end_headers()
            response.chunk({"role": "assistant", "content": pending})
            self.release.wait(8)
            response.chunk({"content": suffix})
            response.chunk({}, "stop")
            response.wfile.write(b"data: [DONE]\r\n\r\n")

        self.serve_model = serve
        with self.terminal() as tty:
            tty.send("show the formula\r")
            tty.wait(pending)
            self.release.set()
            tty.wait("end of math")
            tty.wait("Map ℂ³")
            tty.wait("∑")
            tty.wait("xᵢ")
        with self.terminal("--continue") as tty:
            tty.wait("Map ℂ³")
            tty.wait("i=1")
            tty.wait("xᵢ")
        with self.rpc("--continue") as rpc:
            history = rpc.call("get_messages")["messages"]
            self.assertEqual(history[-1]["content"][0]["text"], pending + suffix)

    def test_markdown_terminal_link_policy_and_session_replay(self):
        def serve(response, *_):
            response.send_response(200)
            response.send_header("Content-Type", "text/event-stream")
            response.end_headers()
            response.chunk({"role": "assistant", "content":
                "[Pi](https://pi.dev) [anchor](<note file.md#L1>) [missing](missing.md:12)\n"
                "~~~blood\nfn main()\n~~~\nend of links"})
            response.chunk({}, "stop")
            response.wfile.write(b"data: [DONE]\r\n\r\n")
        self.serve_model = serve
        self.env["TERM_PROGRAM"] = "Rex"
        (self.cwd / "note file.md").write_text("target")
        self.settings({"terminal": {"hyperlinks": "auto"}, "markdown": {"codeBlockIndent": "!!"}})
        with self.terminal() as tty:
            tty.send("show references\r")
            tty.wait("end of links")
            tty.wait("\x1b]8;;https://pi.dev\x1b\\")
            tty.wait("\x1b]8;;" + (self.cwd / "note file.md").resolve().as_uri() + "\x1b\\")
            tty.wait("missing.md:12")
            tty.wait("!!")
        self.assertNotIn(b"(https://pi.dev)", tty.log)
        self.settings({"terminal": {"hyperlinks": False}})
        with self.terminal("--continue") as tty:
            tty.wait("(https://pi.dev)")
            tty.wait("(note file.md#L1)")
            self.assertNotIn(b"\x1b]8;;", tty.log)
        self.env["TERM_PROGRAM"] = "screen"
        self.settings({"terminal": {"hyperlinks": True}, "markdown": {"showLinkUrls": True}})
        with self.terminal("--continue") as tty:
            tty.wait("\x1b]8;;https://pi.dev\x1b\\")
            tty.wait("(https://pi.dev)")
            tty.wait("(note file.md#L1)")

    def test_mermaid_width_fallback_and_live_settings(self):
        source = "~~~mermaid\nflowchart LR\n   A[Start] --> B[Done]\n~~~"
        with self.terminal("--no-session", columns=57, rows=36) as tty:
            tty.send("\x1b[200~" + source + "\x1b[201~\r")
            tty.wait("Done ✓")
            tty.wait("│ Start ├───▶│ Done │")
            tty.resize(21, 42)
            tty.wait("~~~mermaid")
            tty.wait("needs 21")
            tty.resize(115, 52)
            tty.wait("│ Start ├───▶│ Done │")
            tty.send("/settings\r")
            tty.wait("Auto-compact")
            tty.send("Mermaid")
            tty.wait("Mermaid diagrams")
            tty.send("\r")
            tty.wait("Off")
            tty.send("/off\r")
            tty.wait("~~~mermaid")
            self.assertEqual(json.loads((self.agent / "settings.json").read_text())["markdown"]["mermaid"], "off")
            tty.wait("Settings · All")
            tty.send("q")
            tty.wait_editor(rows=52)

    def test_subscription_warning_static_stored_and_disabled(self):
        token = "sk-ant-oat-test-fixture"
        self.env["ANTHROPIC_AUTH_TOKEN"] = token
        warning = "Anthropic subscription auth is active."
        model = "anthropic/claude-opus-5-5"
        opts = ("--no-session",)
        self.settings({"fullscreenExitOutput": "resume-hint"})
        with self.terminal(*opts, model=model, rows=42) as tty:
            # Clearing the welcome moves the same warning up the screen.
            # Check each finished frame for visible duplicates.
            tty.wait_frame(warning)
            self.assertEqual(tty.painted_rows().count(warning), 1)
            self.assertIn("/hotkeys", tty.painted_rows())
            tty.send("/name Example\r")
            tty.wait_frame("Session name: Example")
            self.assertEqual(tty.painted_rows().count(warning), 1)
        self.assertNotIn(token.encode(), tty.log)
        with self.terminal(*opts) as tty:
            pass
        self.assertNotIn(warning.encode(), tty.log)
        self.settings({"warnings": {"anthropicExtraUsage": False}})
        with self.terminal(*opts, model=model) as tty:
            pass
        self.assertNotIn(warning.encode(), tty.log)
        self.env.pop("ANTHROPIC_AUTH_TOKEN")
        self.settings({})
        path = self.agent / "auth.json"
        path.write_text(json.dumps({"anthropic": dict(type="oauth", access="expired", refresh="", expires=0)}))
        with self.terminal(*opts, model=model) as tty:
            tty.wait(warning)
        self.assertNotIn(b"expired", tty.log)
        path.write_text(json.dumps({"anthropic": dict(type="api_key", key="!touch auth-command")}))
        with self.terminal(*opts, model=model) as tty:
            pass
        self.assertFalse((self.cwd / "auth-command").exists())
        self.assertNotIn(warning.encode(), tty.log)

    def test_changelog_first_launch_newer_versions_collapse_and_resume(self):
        self.env["VAMPYRE_PACKAGE_DIR"] = str(self.dir)
        (self.dir / "CHANGELOG.md").write_text(
            "# Changelog\n## Unreleased\nNot shipped\n## [0.1.3]\nRecent changes\n"
            "## [0.1.2]\nPrior changes\n## 0.1.1\nOldest changes\n")
        def saved():
            return json.loads((self.agent / "settings.json").read_text())
        with self.terminal() as tty:
            tty.wait("\x1b]0;Vampyre - project\x07")
            tty.send("/name Branch one\r")
            tty.wait("\x1b]0;Vampyre - Branch one - project\x07")
            tty.send("work\r")
            tty.wait("Done ✓")
        self.assertNotIn(b"Recent changes", tty.log)
        self.assertEqual(saved()["vampyre"]["lastChangelogVersion"], "0.0.1")
        self.settings({"vampyre": {"lastChangelogVersion": "v0.1.1-beta.3"}, "unrelated": 49})
        with self.terminal("--continue") as tty:
            tty.wait("Done ✓")
        self.assertNotIn(b"Recent changes", tty.log)
        self.assertEqual(saved()["vampyre"]["lastChangelogVersion"], "v0.1.1-beta.3")
        with self.terminal("--no-session", rows=46) as tty:
            tty.wait("Recent changes")
            tty.wait("Prior changes")
            self.assertNotIn(b"Oldest changes", tty.log)
        self.assertEqual(saved()["unrelated"], 49)
        self.settings({"vampyre": {"lastChangelogVersion": "0.1.2"}, "collapseChangelog": True})
        with self.terminal("--no-session", rows=45) as tty:
            tty.wait("Updated to v0.1.3")
            self.assertNotIn(b"Recent changes", tty.log)
            tty.send("/changelog\r")
            tty.wait("Recent changes")
            section = tty.log[tty.start:]
            self.assertLess(section.index(b"Oldest changes"), section.index(b"Recent changes"))
            self.assertNotIn(b"Not shipped", section)
        self.settings({"lastChangelogVersion": "1.12.0", "vampyre": {"lastChangelogVersion": "latest", "extra": 5}})
        with self.terminal("--no-session") as tty:
            pass
        self.assertEqual(saved()["lastChangelogVersion"], "1.12.0")
        self.assertEqual(saved()["vampyre"], {"lastChangelogVersion": "0.0.1", "extra": 5})
        self.assertNotIn(b"Recent changes", tty.log)

    def test_forced_program_status_honors_explicit_opt_out(self):
        for setting in ("1", "0"):
            self.env["VAMPYRE_PROGRAM_STATUS"] = setting
            with self.subTest(setting=setting), self.terminal("--no-session") as tty:
                if setting == "1":
                    tty.wait("\x1b]7501;state=idle:app=vamp")
                tty.send("\x1b]7501;?\x1b\\hello\r")
                tty.wait("Done ✓")
            self.assertNotIn(b"\x1b]7501;?", tty.log)
            if setting == "0":
                self.assertNotIn(b"\x1b]7501;state=", tty.log)
            else:
                self.assertIn(b"\x1b]7501;state=working", tty.log)
                self.assertIn(b"\x1b]7501;state=clear", tty.log)

    def test_rex_program_status_negotiation_runs_and_login(self):
        query = "\x1b]7501;?\x1b\\"
        marker = "\x1b]7501;state="
        name = base64.b64encode("Branch 🌲".encode()).decode()
        with self.terminal("--no-session", rows=38) as tty:
            tty.wait(query)
            tty.send("/name Branch 🌲\r")
            tty.wait("Session name: Branch")
            self.assertNotIn(marker.encode(), tty.log)
            tty.send("\x1b]7501;?:future=1\x07")
            tty.wait(marker + "idle:app=vamp\x1b\\")
            tty.send("private prompt text\r")
            tty.wait(marker + f"working:app=vamp:msg={name}\x1b\\")
            tty.wait(marker + f"done:app=vamp:msg={name}\x1b\\")
            tty.wait("Done ✓")
            tty.send("/login deepseek\r")
            tty.wait(marker + "blocked:app=vamp:kind=auth")
            tty.wait("Enter DeepSeek API key")
            tty.send("\x1b")
            tty.wait(marker + "done:app=vamp")
        statuses = re.findall(rb"\x1b\]7501;state=([a-z]+)", tty.log)
        self.assertEqual(statuses, [b"idle", b"working", b"done", b"blocked", b"done", b"clear"])
        fields = re.findall(rb"\x1b\]7501;[^\x1b]*:msg=([^\x1b]+)\x1b\\", tty.log)
        self.assertEqual([base64.b64decode(v).decode() for v in fields],
                         ["Branch 🌲", "Branch 🌲", "Log in to DeepSeek", "Branch 🌲"])

    def test_rex_late_status_negotiation_and_cancel(self):
        self.pause = True
        with self.terminal("--no-session") as tty:
            tty.send("run\r")
            self.assertTrue(self.request_started.wait(2))
            tty.send("\x1b]7501;?\x1b\\")
            tty.wait("\x1b]7501;state=working:app=vamp")
            tty.send("\x1b[27u")
            tty.wait_frame("Space actions")
            self.assertNotIn(b"7501;state=idle", tty.log[tty.start:])
            tty.send("\x1b[27u")
            tty.wait("\x1b]7501;state=idle:app=vamp")
        self.assertNotIn(b"7501;state=done", tty.log)

    def test_history_undo_large_pastes_and_prompt_scroll(self):
        with self.terminal("--no-session", rows=21, columns=52) as tty:
            tty.send("first draft\r")
            tty.wait("Done ✓")
            tty.send("draft\x1b[A\x1b[A\x1b[Bnew \r")
            tty.until(lambda: len(self.requests) == 2, "draft restored at the saved column")
            tty.wait("Done ✓")
            self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"], "new draft")
            lines = "\n".join(f"row {i}" for i in range(9))
            tty.send(f"\x1b[200~{lines}\x1b[201~")
            tty.wait("↑ 3 more")
            tty.send("\x1b[5;5~")
            tty.wait("↓ 1 more")
            tty.send("\x1b[5;5~")
            tty.wait("↓ 3 more")
            tty.send("\x03")
            first, second = "earlier " * 180, "later\r\n" * 17
            tty.send(f"\x1b[200~{first}\x1b[201~\x1b[200~{second}\x1b[201~")
            tty.wait("[paste #2 +18 lines]")
            tty.send("\x1b[D\x7f")
            tty.wait("[paste #1 +18 lines]")
            tty.send("\x1f\r")
            tty.until(lambda: len(self.requests) == 3, "both pastes restored on undo")
            tty.wait("Done ✓")
            sent = self.requests[-1][-1]["messages"][-1]["content"][0]["text"]
            self.assertEqual(sent, (first + second.replace("\r\n", "\n")).strip())

    def test_keys_commands_resize_and_resume(self):
        with self.terminal() as tty:
            tty.send("/")
            tty.wait("Choose a model")
            tty.send("model\r")
            tty.wait("demo-alpha")
            tty.send("\x1b[B\r")
            tty.wait("Model: demo-alpha")
            tty.send("/name First run\r")
            tty.wait("Session name: First run")
            tty.resize(43, 17)
            tty.wait("\x1b[2J")
            tty.send("\x1b[200~a👩‍💻猫\x1b[201~\x1b[D\x7f\r")
            tty.wait("Done ✓")
            self.assertEqual(self.requests[0][-1]["messages"][-1]["content"][0]["text"], "a猫")
        with self.terminal("--continue") as tty:
            tty.wait("a猫")
            tty.wait("Done ✓")
            tty.send("/session\r")
            tty.wait("Cache Warming")
            tty.send("\x1b[5~")  # Page up to the head of the session report
            tty.wait("First run")
            tty.send("\x1b[6~")
            tty.send("/fork\r")
            tty.wait("Fork from a previous message")
            tty.send("\r")
            tty.wait("a猫")
            tty.send("\x03")

    def test_login_is_masked_and_never_enters_chat(self):
        with self.terminal() as tty:
            tty.send("/login deepseek\r")
            tty.wait("Enter DeepSeek API key")
            tty.send("private-fixture\r")
            tty.wait("Saved API key for DeepSeek")
            self.assertNotIn(b"private-fixture", tty.log)
            saved = json.loads((self.agent / "auth.json").read_text())
            self.assertEqual(saved["deepseek"]["key"], "private-fixture")
            tty.send("/logout deepseek\r")
            tty.wait("Removed stored API key for DeepSeek")
            tty.send("/login deepseek\r")
            tty.wait("Enter DeepSeek API key")
            tty.send("\x1b")
            tty.wait("Login cancelled.")
            self.assertEqual(json.loads((self.agent / "auth.json").read_text()), {})
            self.assertFalse(self.requests)

    def test_debug_and_report_privacy(self):
        import zipfile
        self.settings({"headers": {"Authorization": "sensitive-value"}})
        self.cli("--session-id", "for-report", "A sensitive message")
        with self.terminal("--continue") as tty:
            tty.send("/debug\r")
            tty.wait("Debug log written")
            tty.send("/bug rendering\r")
            tty.wait("What went wrong")
            tty.send("\r")
            tty.wait("Attach session content")
            tty.send("\r")
            tty.wait("Export as Zip")
            tty.send("\r")
            tty.wait("Bug report exported")
            tty.send("/changelog\r")
            tty.wait("Public custom extensions are deferred")
            tty.send("\x1b[5~")
            tty.wait("Native features")
            # The release notes can span another page above this section.
            if b"What's New" not in tty.log[tty.start:]:
                tty.send("\x1b[5~")
            tty.wait("What's New")
        debug = self.agent / "vamp-debug.log"
        self.assertEqual(debug.stat().st_mode & 0o777, 0o600)
        self.assertIn("Terminal: 87x28", debug.read_text())
        self.assertIn("A sensitive message", debug.read_text())
        report, = self.cwd.glob("vampyre-bug-report-*.zip")
        self.assertEqual(report.stat().st_mode & 0o777, 0o600)
        with zipfile.ZipFile(report) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(set(archive.namelist()), {"report.json", "diagnostics.json"})
            metadata = json.loads(archive.read("report.json"))
            self.assertEqual(metadata["hint"], "rendering")
            self.assertFalse(metadata["session"]["included"])
        for data in (b"sensitive-value", b"test-fixture", b"A sensitive message", str(self.cwd).encode()):
            self.assertNotIn(data, report.read_bytes())

    def test_suspend_restores_terminal_before_stopping_and_restores_draft_after_continue(self):
        with self.terminal("--no-session", rows=38) as tty:
            tty.send("kept while suspended")
            tty.wait("kept while suspended")
            owner = tty.proc.pid
            def stopped():
                pid, status = os.waitpid(owner, os.WNOHANG | os.WUNTRACED)
                if not pid:
                    return False
                self.assertTrue(os.WIFSTOPPED(status), status)
                return True
            try:
                tty.send("\x1a")
                tty.until(stopped, "tty handoff", timeout=3)
                flags = termios.tcgetattr(tty.fd)[3]
                self.assertTrue(flags & termios.ICANON)
                self.assertTrue(flags & termios.ECHO)
            finally:
                os.kill(owner, signal.SIGCONT)
            tty.wait("kept while suspended")
            self.assertFalse(termios.tcgetattr(tty.fd)[3] & termios.ICANON)
            tty.send("\r")
            tty.wait("Done ✓")
        self.assertEqual(self.requests[0][-1]["messages"][-1]["content"][0]["text"], "kept while suspended")

    def test_session_share_confirmation_and_cleanup(self):
        self.cli("--session-id", "for-share", "Share a message")
        self.env["PATH"] = str(self.dir) + os.pathsep + self.env["PATH"]
        stub = self.dir / "gh"
        stub.write_text("""#!/bin/sh
if [ "$1" = auth ]; then exit 0; fi
[ "$1 $2 $3" = 'gist create --public=false' ] || exit 1
printf '%s' "$4" > "$HOME/path"
cp "$4" "$HOME/shared"
echo https://gist.github.com/example/abc
""")
        stub.chmod(0o700)
        with self.terminal("--continue") as tty:
            tty.send("/share\r")
            tty.wait("Share this session?")
            tty.send("\r")
            tty.wait_editor()
            self.assertFalse((self.home / "shared").exists())
            tty.send("/share\r")
            tty.wait("Share this session?")
            tty.send("\x1b[B\r")
            tty.wait("https://pi.dev/session/#abc")
        self.assertIn("Share a message", (self.home / "shared").read_text())
        self.assertFalse(os.path.exists((self.home / "path").read_text()))

    def test_tree_label_filters_and_scope_filter(self):
        self.cli("--session-id", "s-label", "copper hats")
        with self.terminal("--continue") as tty:
            tty.send("/tree\r")
            tty.wait("Session tree")
            tty.send("\x15")
            tty.wait("user-only")
            tty.send("L")
            tty.wait("Edit label")
            tty.send("Favorite\r")
            tty.wait("[Favorite]")
            tty.send("\x0c")
            tty.wait("labeled-only")
            tty.send("T")
            tty.wait("Z user:")
            tty.send("\x1b")
            tty.wait_editor()
            tty.send("/scoped-models\r")
            tty.wait("Ctrl+P cycling")
            tty.send("alpha")
            tty.wait("alpha")
            tty.send("\x18")
            tty.wait("1/2")
            tty.send("\x13")
            tty.wait("Model selection saved to settings")
            tty.send("\x1b")
            tty.wait_editor()
        log = next(self.agent.rglob("*_s-label.jsonl"))
        records = [json.loads(s) for s in log.read_text().splitlines()]
        user = next(r for r in records if r.get("message", {}).get("role") == "user")
        self.assertEqual(records[-1]["targetId"], user["id"])
        self.assertEqual(records[-1]["label"], "Favorite")
        settings = json.loads((self.agent / "settings.json").read_text())
        self.assertEqual(settings["enabledModels"], ["lab/demo"])

    def test_settings_and_tree(self):
        self.settings({"compaction": {"enabled": True, "reserveTokens": 4096, "foreign": 7},
                       "unrelated": True, "branchSummary": {"skipPrompt": True}})
        with self.terminal() as tty:
            tty.send("/settings\r")
            tty.wait("Auto-compact")
            tty.send("\r")
            tty.wait("Auto-compact disabled")
            self.assertFalse(json.loads((self.agent / "settings.json").read_text())["compaction"]["enabled"])
            tty.send("\x1b")
            tty.wait_editor()
            tty.send("first request\r")
            tty.wait("Done ✓")
            tty.send("/tree\r")
            tty.wait("Session tree")
            tty.send("user:\r")
            tty.wait("first request")
            tty.send("\x03")
            tty.send("other request\r")
            # Closing the picker can redraw a previous response with the same text.
            tty.until(lambda: len(self.requests) == 2, "replacement request")
            tty.wait("Done ✓")
        updated = json.loads((self.agent / "settings.json").read_text())
        self.assertEqual(updated["compaction"], {"enabled": False, "reserveTokens": 4096, "foreign": 7})
        self.assertTrue(updated["unrelated"])
        users = [m["content"] for m in self.requests[-1][-1]["messages"] if m["role"] == "user"]
        self.assertEqual(users, [[{"type": "text", "text": "other request"}]])
        with self.terminal("--continue") as tty:
            tty.send("/settings\r")
            tty.wait("Auto-compact")
            self.assertRegex(CONTROL.sub(b"", tty.log), rb"Auto-compact\s+Off")
            tty.send("\x1b")
            tty.wait_editor()

    def test_live_followup_and_abort(self):
        self.env["VAMPYRE_PROGRAM_STATUS"] = "1"
        self.pause = True
        with self.terminal("--no-session") as tty:
            tty.send("first\r")
            tty.until(self.request_started.is_set, "initial request", timeout=3)
            tty.send("and next\x1b\r")
            tty.wait("Follow-up: and next")
            self.release.set()
            tty.until(lambda: len(self.requests) >= 2, "follow-up request", timeout=4)
            self.assertEqual(len(self.requests), 2)
            self.assertEqual(self.requests[1][-1]["messages"][-1]["content"][0]["text"], "and next")
            tty.wait("Done ✓")
            # Both responses contain the same text. Wait for the follow-up
            # to settle before closing the provider gate for the third turn.
            tty.wait("\x1b]7501;state=done:app=vamp", timeout=3)
            self.request_started.clear()
            self.release.clear()
            tty.send("third\r")
            tty.until(self.request_started.is_set, "request to abort", timeout=3)
            self.assertEqual(self.requests[2][-1]["messages"][-1]["content"][0]["text"], "third")
            tty.send("\x1b[27u\x1b[27u")
            tty.wait("Aborted", 3)
            self.release.set()
            tty.send("/name After abort\r")
            tty.wait("After abort")

    def test_forced_image_protocols_ignore_detection(self):
        png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        (self.cwd / "pixel.png").write_bytes(base64.b64decode(png))
        self.tool = ("read", {"path": "pixel.png"})
        for program, mode, prefix in [
            ("alacritty", "kitty", b"\x1b_Ga=p"),
            ("Rex", "iterm2", b"\x1b]1337;File=inline=1;"),
            ("Rex", False, b""),
            ("iTerm.app", "auto", b"\x1b]1337;File=inline=1;"),
        ]:
            with self.subTest(program=program, mode=mode):
                self.env["TERM_PROGRAM"] = program
                self.settings({"terminal": {"images": mode}, "fullscreenExitOutput": "resume-hint"})
                with self.terminal("--no-session") as tty:
                    tty.send("look at pixel\r")
                    tty.wait("Done ✓")
                    if prefix:
                        tty.wait(prefix.decode())
                    self.assertEqual(png.encode() in tty.log, bool(prefix))

    def test_configured_external_editor_precedence_bom_and_cleanup(self):
        editor = self.dir / "external editor"
        editor.write_text('#!/bin/sh\npwd > "$HOME/dir"\nprintf "%s" "$2" > "$HOME/path"\n'
                          'printf "\\357\\273\\277edited %s  \\n" "$1" > "$2"\n')
        editor.chmod(0o700)
        self.settings({"externalEditor": f'"{editor}" "two words"'})
        self.env.update(EDITOR="/usr/bin/false", VISUAL="/usr/bin/false")
        with self.terminal("--no-session") as tty:
            tty.send("draft\x07")
            tty.wait("edited two words")
            tty.send("tail\r")
            tty.wait("Done ✓")
        self.assertEqual((self.home / "dir").read_text().strip(), str(self.cwd))
        path = (self.home / "path").read_text()
        self.assertTrue(path.endswith("/prompt.md"))
        self.assertFalse(os.path.exists(os.path.dirname(path)))
        self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"], "edited two words  tail")

    def test_untrusted_project_editor_and_nonzero_status_preserve_draft(self):
        folder = self.cwd / ".vampyre"
        folder.mkdir()
        target = folder / "settings.json"
        target.write_text(json.dumps({"externalEditor": "/usr/bin/true"}))
        editor = self.dir / "default-editor"
        editor.write_text('#!/bin/sh\nprintf "do not replace" > "$1"\nexit 7\n')
        editor.chmod(0o700)
        self.env["EDITOR"] = str(editor)
        with self.terminal("--no-session", "--no-approve") as tty:
            tty.send("preserve\x07")
            tty.wait("External editor exited with code 7")
            tty.send("\r")
            tty.wait("Done ✓")
        self.assertEqual(self.requests[-1][-1]["messages"][-1]["content"][0]["text"], "preserve")

    def test_external_editor_clipboard_and_paste_image(self):
        # No access to the user's editor or clipboard is needed.
        fake = self.dir / "bin"
        fake.mkdir()
        png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        (self.home / "pixel.png").write_bytes(base64.b64decode(png))
        for name, script in {
            "pbcopy": 'cat > "$HOME/copied.txt"',
            "osascript": f"printf 'image:{png}'",
            "wl-copy": 'cat > "$HOME/copied.txt"',
            "wl-paste": 'cat "$HOME/pixel.png"',
            "editor": 'printf " edited" >> "$1"',
        }.items():
            program = fake / name
            program.write_text("#!/bin/sh\n" + script + "\n")
            program.chmod(0o700)
        self.env.update(EDITOR=str(fake / "editor"), PATH=f"{fake}:/usr/bin:/bin", WAYLAND_DISPLAY="fixture")
        with self.terminal("--no-session") as tty:
            tty.send("\x10")
            tty.wait("Model: demo-alpha")
            tty.send("draft\x07")
            tty.wait("draft edited")
            tty.send("\x16")
            tty.wait("Image 1")
            self.assertNotIn(b"vampyre-clipboard-", tty.log)
            tty.send("\r")
            tty.wait("Done ✓")
            tty.send("\x18")
            tty.wait("Copied")
        self.assertEqual((self.home / "copied.txt").read_text(), "Done ✓")
        content = self.requests[0][-1]["messages"][-1]["content"]
        text, image = content
        self.assertEqual(text["text"], "draft edited")
        self.assertEqual(image["image_url"]["url"], f"data:image/png;base64,{png}")
        self.assertFalse(list(self.dir.rglob("vampyre-clipboard-*")))

    def test_regular_mode_and_signal_cleanup(self):
        with self.terminal("--no-session", mode="regular") as tty:
            tty.send("!printf shell-output\r")
            tty.wait("shell-output")
            tty.wait("$ printf")
            self.assertNotIn(b"\x1b[?1049h", tty.log)
            tty.proc.send_signal(signal.SIGTERM)
            tty.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
