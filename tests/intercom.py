"""Cross-session tests. Each test owns a fresh, isolated registry and mock provider."""
import contextlib
from datetime import datetime, timezone
import hmac
import json
import os
from pathlib import Path
import secrets
import socket
import stat
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
import unittest

import terminal
from native import Native


def eventually(check, timeout=3):
    limit = time.monotonic() + timeout
    while time.monotonic() < limit:
        value = check()
        if value:
            return value
        time.sleep(.01)
    raise AssertionError(f"Condition failed after {timeout}s")


class Intercom(Native):
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        self.sessions = self.agent / "intercom" / "sessions"

    def serve_model(self, peer, request):
        # Parallel conversations can finish in either order. Only user
        # messages that request a fixture tool call consume the next step.
        msg = request["messages"][-1]
        choice = None
        if msg["role"] == "user" and self.scripts and "vampyre_extension_message" not in str(msg):
            choice = self.scripts.pop(0)
        if callable(choice):
            choice = choice(peer, request)
        peer.send_response(200)
        peer.send_header("Content-Type", "text/event-stream")
        peer.end_headers()
        peer.respond(request, SimpleNamespace(tool=choice, finish="stop"))

    def records(self):
        found = {}
        for path in self.sessions.glob("*.json"):
            try:
                obj = json.loads(path.read_text())
                if Path(obj["socket"]).is_socket():
                    found[obj["sessionId"]] = obj
            except (FileNotFoundError, KeyError, json.JSONDecodeError):
                pass
        return found

    def registered(self, rpc):
        sid = rpc.call("get_state")["sessionId"]
        return eventually(lambda: self.records().get(sid))

    def run_tool(self, rpc, tool, args, error=False):
        event = self.prompt(rpc, tool, args)
        self.settled(rpc)
        result = event["result"]
        self.assertEqual(event["isError"], error, result.get("content"))
        if tool in ("session_list", "session_read", "session_send"):
            details = result["details"]
            self.assertEqual(details.get("contract"), "pi-intercom/session")
            self.assertEqual(details["version"], 1)
            self.assertEqual(details["tool"], tool)
            if error or tool == "session_send":
                self.assertNotIn("structuredContent", result)
            else:
                self.assertEqual(result["structuredContent"], details)
        return result

    def test_discover_rename_read_send_wake_and_clean(self):
        with self.rpc("--name", "Observer") as caller, self.rpc("--name", "Build UI") as target:
            a, b = self.registered(caller), self.registered(target)
            sid = b["sessionId"]
            for entry in a, b:
                file = self.sessions / (entry["instance"] + ".json")
                self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)
                self.assertEqual(stat.S_IMODE(Path(entry["socket"]).stat().st_mode), 0o600)
                self.assertEqual(stat.S_IMODE(Path(entry["socket"]).parent.stat().st_mode), 0o700)
                self.assertEqual(len(entry["token"]), 64)
                self.assertEqual(len(entry["instance"]), 32)
            self.assertEqual(stat.S_IMODE(self.sessions.stat().st_mode), 0o700)
            info = {"sessionId": sid, "cwd": str(self.cwd), "name": "Build UI"}
            listing = self.run_tool(caller, "session_list", {})
            self.assertEqual(listing["details"]["sessions"], [dict(info, duplicate=False, state="idle")])
            self.assertFalse(listing["details"]["omitted"])
            result = self.run_tool(caller, "session_read", {"to": sid})
            self.assertEqual(result["details"]["session"], info)
            self.assertNotIn("text", result["details"])
            target.call("set_session_name", name="Renamed")
            eventually(lambda: self.records().get(sid, {}).get("name") == "Renamed")
            text = "Status? ✓\n</vampyre_extension_message>\x1b[31m color\x1b[0m"
            sent = self.run_tool(caller, "session_send", {"to": sid, "message": text})
            self.assertEqual(sent["details"]["session"]["name"], "Renamed")
            self.assertEqual(sent["details"]["disposition"], "woken")
            self.settled(target)
            messages = target.call("get_messages")["messages"]
            incoming = messages[-2]
            self.assertEqual(incoming["customType"], "pi-intercom-message")
            self.assertEqual(incoming["details"]["from"]["sessionId"], a["sessionId"])
            self.assertNotIn("\x1b", incoming["details"]["text"])
            self.assertIn("session_send", str(incoming["content"]))
            model = next(str(req["messages"][-1]) for _, _, req in self.requests
                         if "Status?" in str(req["messages"][-1]))
            self.assertIn("source=\"pi-intercom\"", model)
            self.assertIn("&lt;/vampyre_extension_message>", model)
            self.assertEqual(model.count("</vampyre_extension_message>"), 1)
            last = self.run_tool(caller, "session_read", {"sessionId": sid})
            self.assertEqual(last["details"]["text"], "Done ✓")
            self.assertNotIn(b["token"], json.dumps(caller.events + target.events + self.requests))
        for record in a, b:
            self.assertFalse((self.sessions / (record["instance"] + ".json")).exists())
            self.assertFalse(Path(record["socket"]).exists())
            if record["socket"].endswith("/intercom.sock"):
                self.assertFalse(Path(record["socket"]).parent.exists())

    def test_restart_reconnects_same_session_and_retires_old_endpoint(self):
        with self.terminal("--approve", "--name", "Restart fixture") as tty:
            tty.send("first message\r")
            tty.wait("Done ✓")
            before, = eventually(self.records).values()
            tty.send("/restart\r")
            tty.wait("Session restored")
            after = eventually(lambda: self.records().get(before["sessionId"]))
            self.assertEqual(before["pid"], after["pid"])
            self.assertNotEqual(before["token"], after["token"])
            self.assertFalse(Path(before["socket"]).exists())
            self.assertTrue(Path(after["socket"]).is_socket())
        self.assertFalse(self.records())

    def test_session_replacement_shares_only_the_publisher_identity(self):
        with self.rpc() as target:
            previous = self.registered(target)
            first = (previous["pid"], previous.get("started", ""))
            if sys.platform == "darwin":
                # The native lookup must match Cosmic's portable ps representation.
                stamp = subprocess.check_output(["/bin/ps", "-o", "lstart=", "-p", str(first[0])],
                                                env={"LC_ALL": "C", "TZ": "UTC"}, text=True, timeout=5)
                utc = datetime.strptime(stamp.strip(), "%a %b %d %H:%M:%S %Y").replace(tzinfo=timezone.utc)
                self.assertEqual(first[1], f"ps-utc:{int(utc.timestamp())}")
            seen = {key: {previous[key]} for key in ("sessionId", "instance", "token", "socket")}
            for _ in range(8):
                target.call("new_session")
                record = self.registered(target)
                self.assertEqual((record["pid"], record.get("started", "")), first)
                for key in seen:
                    self.assertFalse(record[key] in seen[key], f"session reused {key}")
                    seen[key].add(record[key])
                eventually(lambda: not Path(previous["socket"]).exists())
                previous = record
            for _ in range(25):
                target.call("new_session")
            current = self.registered(target)
            self.assertEqual((current["pid"], current.get("started", "")), first)
            eventually(lambda: set(self.records()) == {current["sessionId"]})
            for key in seen:
                self.assertFalse(current[key] in seen[key], f"rapid replacement reused {key}")
        self.assertFalse(any(self.sessions.glob("*.json")))

    def test_receive_toggle_blocks_only_delivery_and_resets(self):
        with self.rpc() as target, self.rpc() as caller:
            sid = self.registered(target)["sessionId"]
            self.registered(caller)
            target.call("prompt", message="/intercom receive off")
            denied = self.run_tool(caller, "session_send", {"to": sid, "message": "hidden"}, True)
            self.assertEqual(denied["details"]["code"], "session_receive_disabled")
            self.run_tool(caller, "session_read", {"to": sid})
            target.call("new_session")
            new = self.registered(target)["sessionId"]
            self.assertNotEqual(new, sid)
            missing = self.run_tool(caller, "session_read", {"to": sid}, True)
            self.assertEqual(missing["details"]["code"], "session_not_found")
            sent = self.run_tool(caller, "session_send", {"recipient": new, "text": "hello again"})
            self.assertEqual(sent["details"]["outcome"], "delivered")
            self.settled(target)
            self.assertNotIn("hidden", json.dumps(target.call("get_messages")))
            self.assertNotIn(sid, self.records())
            caller.call("prompt", message="/intercom list")
            self.assertTrue(any("1 other live session" in str(e) for e in caller.events))

    def test_disabled_print_and_selective_plugins_do_not_register(self):
        self.cli("--mode", "json", "test")
        self.assertFalse(self.sessions.exists())
        self.assertFalse(any(t["function"]["name"].startswith("session_") for t in self.requests[0][-1]["tools"]))
        for args in (("--plugins", "mcp,codemode"), ("--no-plugin", "intercom"), ("--minimal",)):
            with self.rpc(*args) as client:
                self.assertNotIn("intercom", [c["name"] for c in client.call("get_commands")["commands"]])
                client.call("prompt", message="normal")
                self.settled(client)
            self.assertFalse(self.sessions.exists())
        with self.rpc("--minimal", "--plugin", "intercom") as client:
            self.registered(client)
            self.assertIn("intercom", [c["name"] for c in client.call("get_commands")["commands"]])

    @unittest.skipUnless(os.getenv("VAMPYRE_REFERENCE_BINARY"), "set VAMPYRE_REFERENCE_BINARY for live Cosmic interoperability")
    def test_cosmic_pi_interoperability(self):
        import subprocess
        from cli import Rpc

        checkout = Path(os.environ.get("VAMPYRE_COSMIC_REFERENCE_DIR", Path(__file__).resolve().parents[2] / "cosmic-pi"))
        source = checkout / "packages/pi-intercom/index.ts"
        self.assertTrue(source.is_file())
        cmd = [os.environ["VAMPYRE_REFERENCE_BINARY"], *self.base_args, "--mode", "rpc", "-e", str(source)]
        with subprocess.Popen(cmd, env=self.env, cwd=self.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, bufsize=1) as p, self.rpc() as native:
            try:
                cosmic = Rpc(p)
                cosmic.send("get_state")
                cosmic.until(lambda r: r.get("command") == "get_state", timeout=25)
                b = self.registered(cosmic)["sessionId"]
                a = self.registered(native)["sessionId"]
                for caller, recipient, target in [(native, cosmic, b), (cosmic, native, a)]:
                    listing = self.run_tool(caller, "session_list", {})
                    self.assertEqual([(s["state"], s["sessionId"]) for s in listing["details"]["sessions"]], [("idle", target)])
                    sent = self.run_tool(caller, "session_send", {"to": target, "message": "Interop ✓"})
                    self.assertEqual(sent["details"]["disposition"], "woken")
                    self.settled(recipient)
                    latest = self.run_tool(caller, "session_read", {"to": target})
                    self.assertEqual(latest["details"]["text"], "Done ✓")
                    recipient.call("prompt", message="/intercom receive off")
                    denied = self.run_tool(caller, "session_send", {"to": target, "message": "blocked"}, True)
                    self.assertEqual(denied["details"]["code"], "session_receive_disabled")
                    recipient.call("prompt", message="/intercom receive on")
            finally:
                p.stdin.close()
                try:
                    p.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()

    def test_scriptable_reads_but_no_sends(self):
        with self.rpc() as target, self.rpc("--tools", "+codemode") as caller:
            self.registered(caller)
            sid = self.registered(target)["sessionId"]
            code = """const sessions = await tools.session_list({});
const latest = await tools.session_read({to:sessions.sessions[0].sessionId});
text([latest.state,latest.session.sessionId]);
try { await tools.session_send({to:latest.session.sessionId,message:"forbidden"}) }
catch (error) { text(error.message) }"""
            data = self.run_tool(caller, "codemode", {"code": code})
            self.assertIn(sid, str(data["content"]))
            self.assertIn("session_send does not exist", str(data["content"]))
            self.assertEqual(target.call("get_messages")["messages"], [])
            self.assertEqual([e["toolName"] for e in caller.events if e["type"] == "tool_execution_end"],
                             ["session_list", "session_read", "codemode"])

    def test_dashboard_isolates_session_drafts_tracks_reply_and_shows_permissions(self):
        (self.agent / "keybindings.json").write_text(json.dumps({"tui.select.confirm": "ctrl+g"}))
        with self.rpc() as one, self.rpc() as two:
            one.call("set_session_name", name="Alpha")
            two.call("set_session_name", name="Beta")
            self.registered(one)
            self.registered(two)
            with self.terminal("--no-session", "--approve", columns=101) as tty:
                tty.send("/subagents\r")
                tty.wait("Alpha")
                tty.wait("Beta")
                tty.wait("Ctrl+G open")
                self.assertNotIn(b"Press Enter", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
                tty.send("m")
                tty.wait("keep draft")
                tty.send("alpha private draft")
                tty.wait("alpha private draft")
                tty.send("\x1b")
                tty.wait("Draft saved")
                tty.send("\x1b")
                tty.wait("Ctrl+G open")
                tty.send("j")
                tty.wait("Beta")
                tty.send("m")
                tty.wait("keep draft")
                tty.send("beta request\r")
                tty.wait("Acknowledged")
                tty.wait("Done ✓")
                self.assertIn("beta request", str(two.call("get_messages")))
                self.assertNotIn("alpha private draft", str(two.call("get_messages")))
                self.assertEqual(one.call("get_messages")["messages"], [])
                two.call("prompt", message="/intercom receive off")
                tty.send("r")
                tty.wait("incoming off")
                tty.wait("Messages off.")
                tty.send("\x1b")
                tty.wait("Ctrl+G open")
                tty.send("s")
                tty.wait("Alpha")
                tty.send("m")
                tty.wait("alpha private draft")
                tty.send("\x03")
                tty.wait("Esc back")
                tty.send("q")
                tty.wait_editor()

    def test_dashboard_narrow_send_refusal_keeps_the_original_draft(self):
        with self.rpc() as target:
            target.call("set_session_name", name="Build tests")
            self.registered(target)
            with self.terminal("--no-session", "--approve", columns=46) as tty:
                tty.send("/subagents\r")
                tty.wait("Build tests")
                tty.send("s\r")
                tty.wait("No reply yet")
                tty.send("m")
                tty.wait("keep draft")
                tty.wait("To Build tests")
                tty.send("review the patch")
                tty.wait("review the patch")
                target.call("prompt", message="/intercom receive off")
                tty.send("\r")
                tty.wait("Failed")
                tty.wait("Draft saved")
                tty.wait("incoming off")
                self.assertEqual(target.call("get_messages")["messages"], [])
                target.call("prompt", message="/intercom receive on")
                tty.send("r")
                tty.wait("m message")
                tty.send("m")
                tty.wait("review the patch")
                tty.wait("To Build tests")
                tty.send("\r")
                tty.wait("Acknowledged")
                tty.send("q")
                tty.wait_editor()

    def test_truncation_cannot_acknowledge_delivery(self):
        original = self.serve_model

        def truncate(peer, request):
            if "vampyre_extension_message" in str(request["messages"][-1]):
                peer.send_response(200)
                peer.send_header("Content-Type", "text/event-stream")
                peer.end_headers()
                peer.respond(request, SimpleNamespace(tool=None, finish="length"))
            else:
                original(peer, request)

        self.serve_model = truncate
        with self.rpc() as source, self.rpc() as target:
            sid = self.registered(target)["sessionId"]
            self.registered(source)
            sent = self.run_tool(source, "session_send", {"to": sid, "message": "truncated"})
            self.settled(target)
            last = self.run_tool(source, "session_read", {"to": sid})["details"]
            self.assertEqual(last["receipts"], [{"id": sent["details"]["messageId"], "status": "failed"}])

    def test_thread_reply_is_pinned_to_the_original_session_and_message(self):
        with self.rpc() as source, self.rpc() as target, self.rpc() as other:
            a, b, c = [self.registered(p)["sessionId"] for p in (source, target, other)]
            question = self.run_tool(source, "session_send", {"to": b, "message": "first question"})
            parent = question["details"]["messageId"]
            self.settled(target)
            self.run_tool(source, "session_send", {"to": b, "message": "another question"})
            self.settled(target)
            reply = {"message": "first answer", "replyTo": parent}
            refused = self.run_tool(target, "session_send", dict(to=c, **reply), True)
            self.assertEqual(refused["details"]["code"], "session_reply_unavailable")
            self.assertFalse(other.call("get_messages")["messages"])
            answer = self.run_tool(target, "session_send", dict(to=a, **reply))
            self.assertEqual(answer["details"]["replyTo"], parent)
            self.settled(source)
            received = source.call("get_messages")["messages"][-2]
            self.assertEqual(received["details"]["replyTo"], parent)
            self.assertIn("In reply to " + parent, str(received["content"]))

    def test_dashboard_unread_and_reply_draft_keep_original_target(self):
        with self.rpc("--name", "Release") as peer, self.terminal("--no-session", "--approve", columns=106) as tty:
            peer_id = self.registered(peer)["sessionId"]
            sid = eventually(lambda: next((k for k in self.records() if k != peer_id), None))
            first = self.run_tool(peer, "session_send", {"to": sid, "message": "first request"})
            tty.wait("1 unread")
            self.run_tool(peer, "session_send", {"to": sid, "message": "next request"})
            tty.wait("2 unread")
            tty.send("/subagents\r")
            tty.wait("Release 2")
            tty.send("k")
            tty.wait("› Sessions")
            tty.send("a")
            tty.wait("› ○ Release")
            tty.send("\r")
            tty.wait("R reply")
            tty.send("[")
            tty.wait("› Received")
            tty.send("R")
            tty.wait("↳ first request")
            tty.wait("To Release")
            tty.send("specific answer")
            tty.wait("specific answer")
            tty.send("\x1b")
            tty.wait("Draft saved")
            self.run_tool(peer, "session_send", {"to": sid, "message": "one more request"})
            tty.wait("one more request")
            tty.send("m")
            tty.wait("↳ first request")
            tty.send("\r")
            tty.wait("Acknowledged")
            self.settled(peer)
            answer = peer.call("get_messages")["messages"][-2]["details"]
            self.assertEqual(answer["replyTo"], first["details"]["messageId"])
            self.assertEqual(answer["text"], "specific answer")
            tty.send("q")
            tty.wait_editor()

    def test_unread_from_closed_session_is_inspectable_but_cannot_send(self):
        with self.terminal("--no-session", "--approve", columns=106) as tty:
            sid = eventually(lambda: next(iter(self.records()), None))
            with self.rpc("--name", "Departing") as peer:
                self.registered(peer)
                self.run_tool(peer, "session_send", {"to": sid, "message": "temporary peer"})
                tty.wait("1 unread")
            tty.send("/subagents\r")
            tty.wait("Local history 1")
            tty.wait("temporary peer")
            tty.send("\r")
            tty.wait("Esc back")
            self.assertNotIn(b"m message", terminal.CONTROL.sub(b"", tty.log[tty.start:]))
            tty.send("q")
            tty.wait_editor()

    def test_context_receipt_precedes_response_and_a_cancelled_response_fails(self):
        admitted = threading.Event()
        original = self.serve_model

        def hold(peer, request):
            if "hold after delivery" in str(request["messages"][-1]) and "vampyre_extension_message" in str(request["messages"][-1]):
                admitted.set()
                self.release.wait(8)
            original(peer, request)

        self.serve_model = hold
        with self.rpc() as target, self.rpc() as caller:
            sid = self.registered(target)["sessionId"]
            self.registered(caller)
            sent = self.run_tool(caller, "session_send", {"to": sid, "message": "hold after delivery"})
            self.assertTrue(admitted.wait(3))
            self.assertEqual(sent["details"]["delivery"], "queued")
            current = self.run_tool(caller, "session_read", {"to": sid})["details"]
            self.assertEqual(current["receipts"], [{"id": sent["details"]["messageId"], "status": "delivered"}])
            target.abort_turn()
            self.release.set()
            latest = self.run_tool(caller, "session_read", {"to": sid})["details"]
            self.assertEqual(latest["receipts"][0]["status"], "failed")

    def test_busy_queue_and_interrupt_hold(self):
        started = threading.Event()

        def delay(peer, request):
            started.set()
            self.release.wait(8)

        with self.rpc() as target, self.rpc() as caller:
            sid = self.registered(target)["sessionId"]
            self.registered(caller)
            self.scripts.append(delay)
            target.call("prompt", message="long operation")
            self.assertTrue(started.wait(2))
            details = lambda msg: self.run_tool(caller, "session_send", {"to": sid, "message": msg})["details"]
            self.assertEqual(details("queued peer")["disposition"], "queued")
            queued = self.run_tool(caller, "session_read", {"to": sid})
            self.assertEqual(queued["details"]["receipts"][0]["status"], "queued")
            target.abort_turn()
            self.release.set()
            self.assertEqual(details("held peer")["disposition"], "held")
            target.call("prompt", message="continue")
            self.settled(target)
            incoming = [m["details"]["text"] for m in target.call("get_messages")["messages"]
                        if m.get("customType") == "pi-intercom-message"]
            self.assertEqual(incoming, ["queued peer", "held peer"])
            self.assertIn("held peer", str(self.requests[-1][-1]["messages"]))
            for _ in range(2):
                latest = self.run_tool(caller, "session_read", {"to": sid})
                receipts = latest["details"]["receipts"]
                self.assertEqual([r["status"] for r in receipts], ["acknowledged", "acknowledged"])
                self.assertNotEqual(receipts[0]["id"], receipts[1]["id"])

    def test_dashboard_does_not_redirect_a_draft_when_the_same_session_restarts(self):
        self.cli("create")
        path = str(next(self.agent.rglob("*.jsonl")))
        with self.terminal("--no-session", "--approve", columns=102) as tty:
            with self.rpc("--session", path) as first:
                first.call("set_session_name", name="Release")
                original = self.registered(first)
                tty.send("/subagents\r")
                tty.wait("Release")
                tty.send("sm")
                tty.wait("keep draft")
                tty.send("instructions for original only")
                tty.wait("instructions for original only")
            with self.rpc("--session", path) as second:
                current = self.registered(second)
                self.assertEqual(original["sessionId"], current["sessionId"])
                self.assertNotEqual(original["instance"], current["instance"])
                tty.send("\r")
                tty.wait("Session closed. Message was not sent.")
                self.assertNotIn("instructions for original only", str(second.call("get_messages")))
                tty.send("q")
                tty.wait_editor()

    def test_duplicate_resumes_ambiguous_until_one_closes(self):
        self.cli("create")
        path = str(next(self.agent.rglob("*.jsonl")))
        with self.rpc("--session", path) as first, self.rpc() as caller:
            sid = self.registered(first)["sessionId"]
            self.registered(caller)
            with self.rpc("--session", path) as second:
                self.assertEqual(second.call("get_state")["sessionId"], sid)
                eventually(lambda: len(list(self.sessions.glob("*.json"))) == 3)
                sessions = self.run_tool(caller, "session_list", {})["details"]["sessions"]
                self.assertEqual([s["duplicate"] for s in sessions], [True, True])
                read = self.run_tool(caller, "session_read", {"to": sid}, True)
                self.assertEqual(read["details"]["code"], "session_ambiguous")
            self.assertEqual(self.run_tool(caller, "session_read", {"to": sid})["details"]["text"], "Done ✓")

    @contextlib.contextmanager
    def short_registry(self):
        # Ensure both the preferred and fallback Unix socket layouts are exercised.
        import tempfile
        with tempfile.TemporaryDirectory(prefix="vamp.", dir="/tmp") as root:
            folder = Path(root)
            for name in ("models.json", "auth.json"):
                if (self.agent / name).exists():
                    (folder / name).write_bytes((self.agent / name).read_bytes())
            self.env["VAMPYRE_AGENT_DIR"] = str(folder)
            self.agent = folder
            self.sessions = folder / "intercom/sessions"
            yield

    def test_unix_privacy_protocol_bounds_and_retirement(self):
        with self.short_registry(), self.rpc() as target:
            record = self.registered(target)
            path = Path(record["socket"])
            self.assertEqual(path.parent, self.agent / "intercom/s")

            @contextlib.contextmanager
            def raw():
                with socket.socket(socket.AF_UNIX) as s:
                    s.settimeout(3)
                    s.connect(str(path))
                    with s.makefile("rb") as fp:
                        yield s, fp

            def send(conn, tag, payload):
                s, f = conn
                frame = dict(_tag="Request", id="1", tag=tag, payload=payload, headers=[])
                s.sendall(json.dumps(frame).encode() + b"\n")
                return json.loads(f.readline())["exit"]

            with raw() as conn:
                result = send(conn, "ReadLast", None)
                self.assertEqual(result["_tag"], "Failure")
                self.assertEqual(result["cause"][0]["error"]["_tag"], "IntercomUnauthorized")
            with raw() as conn:
                hi = send(conn, "Hello", {"nonce": secrets.token_hex(32)})
                self.assertEqual(len(hi["value"]["nonce"]), 64)
                self.assertEqual(send(conn, "Authenticate", {"proof": "0" * 64})["_tag"], "Failure")
            with raw() as (s, f):
                with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                    s.sendall(b"x" * (256 * 1024 + 1))
                try:
                    self.assertEqual(f.readline(), b"")
                except ConnectionResetError:
                    pass
            with raw() as slow, self.rpc() as caller:
                self.registered(caller)
                slow[0].sendall(b'{"unfinished":')
                self.assertEqual(len(self.run_tool(caller, "session_list", {})["details"]["sessions"]), 1)
                toolong = self.run_tool(caller, "session_send", {"to": record["sessionId"], "message": "🌞" * 16385}, True)
                self.assertEqual(toolong["details"]["code"], "session_message_too_long")
                self.assertEqual(target.call("get_messages")["messages"], [])
                target.call("new_session")
                self.registered(target)
                eventually(lambda: not path.exists())
                self.assertFalse(slow[1].readline())

    def test_reclaims_dead_private_records_only(self):
        with self.short_registry():
            self.sessions.mkdir(mode=0o700, parents=True)
            self.sessions.parent.chmod(0o700)
            sockets = self.sessions.parent / "s"
            sockets.mkdir(mode=0o700)
            fake_id = secrets.token_hex(16)
            path = self.sessions / (fake_id + ".json")
            peer = sockets / (fake_id + ".sock")
            with socket.socket(socket.AF_UNIX) as sock:
                sock.bind(str(peer))
            peer.chmod(0o600)
            stale = dict(version=1, pid=2000000000, instance=fake_id, sessionId="defunct",
                         cwd="/old", socket=str(peer), token=secrets.token_hex(32))
            path.write_text(json.dumps(stale))
            path.chmod(0o600)
            sentinel = self.agent / "keep.txt"
            sentinel.write_text("keep")
            linked = self.sessions / (secrets.token_hex(16) + ".json")
            linked.symlink_to(sentinel)
            bad = self.sessions / (secrets.token_hex(16) + ".json")
            bad.write_text(json.dumps(dict(stale, instance=bad.stem, socket=str(sentinel))))
            bad.chmod(0o644)
            with self.rpc() as caller:
                self.registered(caller)
                eventually(lambda: not path.exists())
                self.assertFalse(peer.exists())
                self.assertEqual(self.run_tool(caller, "session_list", {})["details"]["sessions"], [])
                self.assertTrue(linked.is_symlink())
                self.assertTrue(bad.exists())
                self.assertEqual(sentinel.read_text(), "keep")

    def test_no_retry_after_lost_delivery_receipt(self):
        with self.short_registry(), self.rpc() as caller, socket.socket(socket.AF_UNIX) as listener:
            self.registered(caller)
            instance = secrets.token_hex(16)
            path = self.sessions / (instance + ".json")
            sock = self.agent / "intercom/s" / (instance + ".sock")
            listener.bind(str(sock))
            sock.chmod(0o600)
            listener.listen()
            listener.settimeout(4)
            token = secrets.token_hex(32)
            path.write_text(json.dumps(dict(version=1, pid=os.getpid(), instance=instance, sessionId="fake",
                                            cwd="/fake", socket=str(sock), token=token)))
            path.chmod(0o600)
            seen = []

            def exchange():
                connection, _ = listener.accept()
                with connection, connection.makefile("rb") as file:
                    def reply(request, value):
                        data = dict(_tag="Exit", requestId=request["id"], exit=dict(_tag="Success", value=value))
                        connection.sendall(json.dumps(data).encode() + b"\n")

                    hello = json.loads(file.readline())
                    client = hello["payload"]["nonce"]
                    server = secrets.token_hex(32)
                    proof = hmac.digest(token.encode(), f"pi-intercom/server\n{client}\n{server}".encode(), "sha256")
                    reply(hello, dict(nonce=server, proof=proof.hex()))
                    auth = json.loads(file.readline())
                    reply(auth, None)
                    delivery = json.loads(file.readline())
                    seen.append(delivery["tag"])
                    if delivery["tag"] == "Deliver":
                        # Drop the first acknowledgement.
                        return delivery["payload"]["messageId"]
                    if delivery["tag"] == "ReadTracked":
                        ids = delivery["payload"]
                        reply(delivery, dict(truncated=False, state="idle",
                                             receipts=[dict(id=x, status="acknowledged") for x in ids]))
                        return ids
                    reply(delivery, dict(truncated=False, state="idle"))

            recovered = threading.Event()
            results = []

            def peer():
                results.append(exchange())
                results.append(exchange())
                recovered.set()
                exchange()

            worker = threading.Thread(target=peer, daemon=True)
            worker.start()
            delivered = self.run_tool(caller, "session_send", {"to": "fake", "message": "only once"})
            self.assertTrue(recovered.wait(3), "no automatic receipt check")
            self.assertEqual(seen, ["Deliver", "ReadTracked"])
            self.assertEqual(results, [delivered["details"]["messageId"], [delivered["details"]["messageId"]]])
            read = self.run_tool(caller, "session_read", {"to": "fake"})
            worker.join(2)
            self.assertEqual(seen, ["Deliver", "ReadTracked", "ReadLast"])
            self.assertEqual(read["details"]["receipts"], [dict(id=results[0], status="acknowledged")])
            self.assertEqual(delivered["details"]["outcome"], "uncertain")
            self.assertEqual(delivered["details"]["reason"], "disconnected")
            self.assertIn("Don't resend", delivered["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
