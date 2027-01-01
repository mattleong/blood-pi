"""Exercise real process replacement with isolated profiles, PTYs and loopback models."""
import base64
import json
import os
import re
import shutil
import sys
import time
import unittest
from unittest.mock import patch

import attachments
import terminal
from cli import BIN, ROOT, Harness
from interaction import click, drop, row_of
from subagents import Tree, start


REVIEW = "\x1br"
SECOND = os.environ.get("VAMPYRE_RESTART_BINARY")


def deploy(source, target):
    tmp = target.with_suffix(".incoming")
    shutil.copy2(source, tmp)
    os.replace(tmp, target)


def settle(tty, seconds=1.25):
    end = time.monotonic() + seconds
    tty.until(lambda: time.monotonic() >= end, "settling interval", timeout=seconds + 1)


class Restart(Harness):
    terminal = terminal.TerminalTests.terminal

    def assert_consumed(self):
        self.assertFalse(list((self.agent / "restarts").glob("*.json")))

    def test_version_and_fresh_session(self):
        self.assertEqual(self.cli("--version").stdout, "0.0.1\n")
        self.assertIn("interactive", self.cli("--dev", ok=False).stderr)
        with self.terminal("--approve", "--no-tools", "--session-id", "chosen-id") as tty:
            tty.send("/version\r")
            tty.wait("Vampyre 0.0.1 · build ")
            build = re.search(rb"build ([a-f0-9]{12})", terminal.CONTROL.sub(b"", tty.log))[1].decode()
            for _ in range(2):
                tty.send("/restart\r")
                tty.wait("Session restored")
                self.assertNotIn(b"build ", tty.log[tty.start:])
                tty.send("/version\r")
                tty.wait("Vampyre 0.0.1 · build " + build)
                self.assert_consumed()
                self.assertFalse(list(self.agent.rglob("*.jsonl")))
            tty.send("first prompt\r")
            tty.wait("Done ✓")
        self.assertNotIn("tools", self.requests[-1][2])
        session, = self.agent.rglob("*.jsonl")
        self.assertEqual(json.loads(session.read_text().splitlines()[0])["id"], "chosen-id")

    def test_success_expires_and_failure_survives_redraw(self):
        with self.terminal("--no-session") as tty:
            tty.send("/restart\r")
            tty.wait("Session restored")
            settle(tty, 3.25)
            tty.resize(78, 26)
            tty.wait_editor()
            self.assertNotIn(b"Session restored", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
        target = self.dir / "temporary-vamp"
        deploy(BIN, target)
        with patch.object(terminal, "BIN", target), self.terminal("--no-session") as tty:
            target.unlink()
            tty.send("/restart\r")
            tty.wait("Restart cancelled")
            settle(tty, 3.25)
            tty.resize(78, 26)
            tty.wait("Restart cancelled")

    def test_new_session_retains_running_build_and_restart_target(self):
        with self.terminal("--dev", "--no-session") as tty:
            tty.send("previous session\r")
            tty.wait("Done ✓")
            tty.send("/new\r")
            tty.wait_editor()
            tty.send("/version\r")
            tty.wait(" · dev")
            self.assertNotIn(b"build unknown", tty.log[tty.start:])
            tty.send("/restart\r")
            tty.wait("Session restored")
            tty.send("fresh message\r")
            tty.wait("Done ✓")
        self.assertNotIn("previous session", json.dumps(self.requests[-1][2]["messages"]))

    def test_original_prompt_is_never_replayed_and_mcp_reconnects(self):
        log = self.dir / "mcp.log"
        server = {"command": sys.executable, "args": [str(ROOT / "tests/fixtures/mcp_stdio.py"), str(log)]}
        (self.agent / "mcp.json").write_text(json.dumps({"mcpServers": {"fixture": server}}))
        with self.terminal("--approve", "--thinking", "high", "--name", "Example", "initial prompt",
                           ready="Done ✓", mode="regular") as tty:
            tty.until(lambda: log.exists() and "initialize" in log.read_text(), "MCP initialized")
            session, = self.agent.rglob("*.jsonl")
            tty.until(lambda: any(json.loads(line).get("message", {}).get("role") == "assistant"
                                  for line in session.read_text().splitlines()), "assistant persisted")
            before = session.read_bytes()
            previous = log.read_text().count("initialize")
            tty.send("/restart\r")
            tty.wait("Session restored")
            tty.wait("initial prompt")
            tty.until(lambda: log.read_text().count("initialize") > previous, "MCP reconnected")
            self.assertEqual(session.read_bytes(), before)
            tty.send("second prompt\r")
            tty.wait("Done ✓")
        self.assertEqual(len(self.requests), 2)
        self.assertEqual(json.dumps(self.requests[-1][2]["messages"]).count("initial prompt"), 1)
        self.assert_consumed()

    def test_palette_keeps_unicode_cursor_attachment_and_ephemeral_history(self):
        image = self.cwd / "example.png"
        image.write_bytes(attachments.tile())
        with self.terminal("--no-session", model="lab/demo-alpha") as tty:
            tty.send("remember me\r")
            tty.wait("Done ✓")
            tty.send("A界C\x1b[D" + drop(str(image)))
            tty.wait("PNG 64×32")
            image.unlink()
            tty.send("\x12")
            tty.wait("Command palette")
            tty.send("restart\r")
            tty.wait("Session restored")
            tty.wait("PNG 64×32")
            tty.wait("A界C")
            self.assert_consumed()
            tty.send("B\r")
            tty.wait("Done ✓")
        messages = self.requests[-1][2]["messages"]
        self.assertIn("remember me", json.dumps(messages))
        text, sent = messages[-1]["content"]
        self.assertEqual(text["text"], "A界BC")
        self.assertEqual(base64.b64decode(sent["image_url"]["url"].split(",")[1]), attachments.tile())
        self.assertFalse(list(self.agent.rglob("*.jsonl")))

    def test_failed_start_preserves_private_state_for_recovery(self):
        model = self.agent / "models.json"
        original = model.read_bytes()
        paste = "é猫" * 1024
        with self.terminal("--approve", "--no-session", expected_status=1) as tty:
            tty.send("earlier prompt\r")
            tty.wait("Done ✓")
            tty.send("draft " + drop(paste))
            tty.wait("[paste #1")
            tty.send("\x12")
            tty.wait("Command palette")
            model.unlink()
            tty.send("restart\r")
            tty.wait("Recovery state retained at")
        model.write_bytes(original)
        state, = (self.agent / "restarts").glob("*.json")
        self.assertEqual(state.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("test-fixture", state.read_text())
        with self.terminal("--no-session", "--approve", "--restart-state", state.stem, ready="Session restored") as tty:
            tty.wait("earlier prompt")
            tty.wait("[paste #1")
            self.assert_consumed()
            tty.send("\r")
            tty.wait("Done ✓")
        self.assertEqual(len(self.requests), 2)
        messages = self.requests[-1][2]["messages"]
        self.assertIn("earlier prompt", json.dumps(messages))
        self.assertEqual(messages[-1]["content"][0]["text"], "draft " + paste)

    def test_changed_session_refuses_restart_and_keeps_editor(self):
        with self.terminal("--approve") as tty:
            tty.send("previous prompt\r")
            tty.wait("Done ✓")
            session, = self.agent.rglob("*.jsonl")
            tty.until(lambda: b'"role":"assistant"' in session.read_bytes(), "assistant persisted")
            before = session.read_bytes()
            with session.open("ab") as f:
                f.write(b"\n")
            tty.send("/restart\r")
            tty.wait("session changed on disk")
            self.assertEqual(session.read_bytes(), before + b"\n")
            self.assert_consumed()
            tty.send("/version\r")
            tty.wait("Vampyre 0.0.1 · build ")

    def test_wait_for_active_turn(self):
        self.pause = True
        with self.terminal("--approve") as tty:
            tty.send("please wait\r")
            tty.until(self.request_started.is_set, "generation started")
            tty.send("/restart\r")
            tty.wait("Restart queued")
            self.assertNotIn(b"Session restored", tty.log)
            self.release.set()
            tty.wait("Session restored")
            tty.wait("Done ✓")
        self.assertEqual(len(self.requests), 1)

    def test_invalid_replacement_is_never_run(self):
        target = self.dir / "vamp"
        deploy(BIN, target)
        with patch.object(terminal, "BIN", target), self.terminal("--dev", "--no-session") as tty:
            bad = self.dir / "partial"
            bad.write_text("#!/bin/sh\ntouch ran-partial\n#" + "x" * 5000)
            bad.chmod(0o755)
            os.replace(bad, target)
            settle(tty)
            self.assertNotIn(b"Update ready", tty.log)
            tty.send("/restart\r")
            tty.wait("Restart cancelled")
            self.assertFalse((self.cwd / "ran-partial").exists())
            target.unlink()
            target.symlink_to(BIN)
            tty.send("/restart\r")
            tty.wait("Restart cancelled")
            deploy(BIN, target)
            tty.send("/restart\r")
            tty.wait("Session restored")
            self.assert_consumed()

    @unittest.skipUnless(SECOND, "set VAMPYRE_RESTART_BINARY to a second compatible build")
    def test_narrow_build_offer_keeps_the_draft_and_exposes_actions_on_focus(self):
        target = self.dir / "vamp"
        deploy(BIN, target)
        with patch.object(terminal, "BIN", target), self.terminal("--dev", "--no-session", columns=38) as tty:
            tty.send("keep draft")
            tty.wait("keep draft")
            deploy(SECOND, target)
            tty.wait("Update ready")
            tty.wait("Option+R review" if sys.platform == "darwin" else "Alt+R review")
            tty.send(REVIEW)
            tty.wait("› Restart")
            tty.send("h")
            tty.wait("› Dismiss")
            tty.send("\r")
            tty.send(" intact")
            tty.wait("keep draft intact")
            tty.send("\x15")
            tty.wait_editor()
        self.assertFalse(self.requests)

    @unittest.skipUnless(SECOND, "set VAMPYRE_RESTART_BINARY to a second compatible build")
    def test_dev_swap_and_controls(self):
        target = self.dir / "vamp"
        deploy(BIN, target)
        with patch.object(terminal, "BIN", target), self.terminal("--dev", "--no-session") as tty:
            tty.send("still editing")
            tty.wait("still editing")
            deploy(SECOND, target)
            tty.wait("Update ready")
            tty.send(REVIEW + "\x1b[O\x1b[Il\r")
            tty.wait("Option+R review" if sys.platform == "darwin" else "Alt+R review")
            tty.send(REVIEW)
            tty.wait("Restart now")
            tty.send(click(41, row_of(tty, "Restart now", history=True)))
            tty.wait("Session restored")
            tty.wait("still editing")
            tty.send("\x15")
            deploy(BIN, target)
            tty.wait("Update ready")
            tty.send(REVIEW + "h\r")
            settle(tty)
            self.assertNotIn(b"Session restored", tty.log[tty.start:])
            tty.send("/version\r")
            tty.wait("build ")
        self.assert_consumed()

    @unittest.skipUnless(SECOND, "set VAMPYRE_RESTART_BINARY to a second compatible build")
    def test_auto_waits_for_editor_and_consumes_replacement_once(self):
        target = self.dir / "vamp"
        deploy(BIN, target)
        with patch.object(terminal, "BIN", target), self.terminal("--dev=auto", "--no-session") as tty:
            tty.send("draft\x12")
            tty.wait("Command palette")
            deploy(SECOND, target)
            settle(tty, 2)
            self.assertNotIn(b"Session restored", tty.log)
            tty.send("\x1b")
            tty.wait("Session restored")
            tty.wait("draft")
            tty.send("\x15")
            deploy(SECOND, target)
            settle(tty)
            self.assertNotIn(b"Session restored", tty.log[tty.start:])
        self.assert_consumed()


class BusyRestart(Tree):
    terminal = terminal.TerminalTests.terminal

    def test_subagent_deferred_until_result_delivered(self):
        self.wait_children = True
        self.scripts = [start()]
        with self.terminal("--approve") as tty:
            tty.send("launch\r")
            tty.until(self.arrived.is_set, "child started")
            tty.wait("Done ✓")
            tty.send("/restart\r")
            tty.wait("Waiting for 1 agent")
            self.assertNotIn(b"Session restored", tty.log)
            self.release.set()
            tty.wait("Session restored")
            self.assertTrue(any("Background subagent completed" in json.dumps(r) for r in self.roots))

    def test_background_job_deferred_and_cancellable(self):
        self.scripts = [("background_task", {"action": "start", "notify": "failure",
                        "command": "while [ ! -f finish ]; do sleep .1; done; echo done > finished"})]
        with self.terminal("--approve") as tty:
            tty.send("background\r")
            tty.wait("Done ✓")
            tty.send("/restart\r")
            tty.wait("Waiting for 1 task")
            tty.send(REVIEW)
            tty.wait_editor()
            tty.send("/restart\r")
            tty.wait("Waiting for 1 task")
            self.assertNotIn(b"Session restored", tty.log)
            (self.cwd / "finish").touch()
            tty.wait("Session restored")
            self.assertEqual((self.cwd / "finished").read_text().strip(), "done")
