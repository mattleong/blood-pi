"""Private diagnostic evidence and the separate model and UI report budgets."""
import json
import os
import time
import uuid
from pathlib import Path
import threading
import unittest

from subagents import Tree, batch, launch, tools, content, start


class Evidence(Tree):
    def setUp(self):
        super().setUp()
        self.root = self.agent / "subagents"
        self.path = self.root / "child-warnings.json"

    def serve_model(self, peer, request):
        if getattr(self, "report", None) is None or "agent_contact_parent" not in tools(request):
            return super().serve_model(peer, request)
        self.children.append(request)
        peer.send_response(200)
        peer.send_header("Content-Type", "text/event-stream")
        peer.end_headers()
        peer.chunk({"role": "assistant", "content": ""})
        for i in range(0, len(self.report), 3000):
            peer.chunk({"content": self.report[i:i + 3000]})
        peer.chunk({}, "stop")
        peer.wfile.write(b"data: [DONE]\r\n\r\n")

    def warn(self, *messages):
        barrier = threading.Barrier(len(messages), timeout=5)

        def step(text):
            def warn(_peer, _request):
                barrier.wait()
                return "agent_contact_parent", {"kind": "warning", "message": text}
            return warn

        self.child_steps = [step(text) for text in messages]
        started, waited = self.code(batch([launch(name=f"inspector-{i}") for i in range(len(messages))]))
        self.assertEqual(len(started["launches"]), len(messages))
        self.assertEqual(waited["outcome"], "finished", waited)
        self.assertTrue(all(r["state"] == "completed" for r in waited["targets"]))
        return waited["targets"]

    def doctor(self):
        with self.rpc("--approve") as rpc:
            rpc.call("prompt", message="/subagents doctor")
            return next(e["message"] for e in rpc.events if e.get("method") == "notify")

    def test_parallel_private_history_and_doctor(self):
        self.assertIn("none recorded", self.doctor())
        self.assertFalse(self.path.exists())
        messages = ["early", "late", "middle",
                    "\x1b]0;retitled\x07api_key=hunter2-secret Authorization: Bearer abc.def.ghi\n\x1b[31mred\x1b[0m " + "x" * 8000]
        targets = self.warn(*messages)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        stored = self.path.read_text()
        for token in ("hunter2-secret", "abc.def.ghi", "retitled", "\\u001b", "\\u0007", "\\n"):
            self.assertNotIn(token, stored)
        self.assertIn("[REDACTED]", stored)
        entries = json.loads(stored)["warnings"]
        self.assertEqual(len(entries), 4)
        self.assertEqual({r["runId"] for r in targets}, {r["runId"] for r in entries})
        for row in entries:
            self.assertEqual((row["profile"], row["depth"], row["model"]), ("explorer", 1, "lab/demo"))
            self.assertEqual(Path(row["cwd"]).resolve(), self.cwd.resolve())
            self.assertLessEqual(len(row["warning"]), 2000)
        self.assertIn("4 in the last 7 days", self.doctor())
        previous = [{**entries[0], "warning": str(i), "at": "2001-01-01T00:00:00.000Z"} for i in range(208)]
        self.path.write_text(json.dumps({"warnings": previous + [{}, True, 6]}))
        self.assertIn("none in the last 7 days", self.doctor())
        self.warn("current")
        rows = json.loads(self.path.read_text())["warnings"]
        self.assertEqual(len(rows), 200)
        self.assertEqual([rows[0]["warning"], rows[-1]["warning"]], ["9", "current"])

    def test_retention_skips_notes_links_and_replacements(self):
        directory = self.root / "reports" / "prior"
        directory.mkdir(parents=True, mode=0o700)

        def make_file(age, size=1):
            path = directory / f"agent-0123456789-1-{uuid.uuid4()}.md"
            with path.open("wb") as stream:
                stream.truncate(size)
            path.chmod(0o600)
            at = time.time() - age
            os.utime(path, (at, at))
            return path

        old = make_file(8 * 86400)
        too_much = make_file(500, 64 * 1024 * 1024)
        recent = make_file(15)
        linked = make_file(9 * 86400)
        note = directory / "personal.md"
        os.link(linked, note)
        outside = self.cwd / "user.md"
        outside.write_text("safe")
        link = directory / f"agent-0123456789-1-{uuid.uuid4()}.md"
        link.symlink_to(outside)
        self.code(batch([launch()]))
        self.assertFalse(old.exists())
        self.assertFalse(too_much.exists())
        self.assertTrue(all(x.exists() for x in (recent, linked, note, link)))
        self.assertEqual(outside.read_text(), "safe")

    def test_long_report_is_saved_once_and_notification_does_not_duplicate_its_body(self):
        self.report = "\n".join(f"finding {i} 🌊" for i in range(2000))
        self.scripts = [start(launch())]
        self.cli("-p", "investigate", "--no-session")
        report, = (self.root / "reports").rglob("*.md")
        self.assertEqual(report.read_text(), self.report)
        self.assertEqual(report.parent.stat().st_mode & 0o777, 0o700)
        message = content(self.roots[-1])
        self.assertIn(report.name, message)
        self.assertNotIn("finding 0", message)
        self.assertNotIn("finding 1999", message)

    def test_symlinked_state_requires_inline_fallback(self):
        target = self.dir / "external-state"
        target.mkdir()
        self.root.symlink_to(target, target_is_directory=True)
        self.report = "One 🌊 " * 110
        self.scripts = [start(launch())]
        self.cli("-p", "investigate", "--no-session")
        self.assertEqual(list(target.iterdir()), [])
        message = content(self.roots[-1])
        self.assertIn("no file was saved", message)
        self.assertIn("agent_read", message)
        self.assertIn("One 🌊", message)
        self.assertNotIn(self.report.strip(), message)

    def test_warning_delivery_survives_an_unreadable_record(self):
        self.root.mkdir(mode=0o700)
        self.path.write_text("{")
        target, = self.warn("visible to parent")
        self.assertEqual(target["warnings"], [{"source": "child", "message": "visible to parent"}])
        self.assertEqual(self.path.read_text(), "{")
        self.assertIn("can't read", self.doctor())


if __name__ == "__main__":
    unittest.main()
