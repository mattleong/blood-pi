"""Opt-in canonical directory model preferences and guarded deletion."""
import hashlib
import json
import os
import unittest

from native import Native
from pathlib import Path
import subprocess
from cli import Rpc
import terminal


class Directory(Native):
    base_args = ("--approve", "--plugin", "directory-models")

    def setUp(self):
        super().setUp()
        self.settings({"defaultProvider": "lab", "defaultModel": "demo", "defaultThinkingLevel": "medium"})
        self.folder = self.agent / "directory-models"
        digest = hashlib.sha256(str(self.cwd).encode()).hexdigest()[:12]
        self.file = self.folder / f"project--{digest}.json"
        self.default = dict(version=1, cwd=str(self.cwd), provider="lab", model="demo", thinkingLevel="medium")

    def store(self, **options):
        self.folder.mkdir(mode=0o700, exist_ok=True)
        self.file.write_text(json.dumps(dict(self.default, **options)))

    @staticmethod
    def state(r):
        data = r.call("get_state")
        return data["model"]["id"], data["thinkingLevel"]

    def test_fresh_new_alias_model_and_thinking_events(self):
        with self.rpc() as r:
            self.assertEqual(self.state(r), ("demo", "medium"))
            self.assertEqual(json.loads(self.file.read_text()), self.default)
            self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
            r.call("set_thinking_level", level="high")
            self.assertEqual(json.loads(self.file.read_text())["thinkingLevel"], "high")
            r.call("set_model", provider="lab", modelId="demo-alpha")
            self.assertEqual(json.loads(self.file.read_text())["model"], "demo-alpha")
            self.store(thinkingLevel="low")
            r.call("new_session")
            self.assertEqual(self.state(r), ("demo", "low"))
            r.call("cycle_thinking_level")
            self.assertEqual(json.loads(self.file.read_text())["thinkingLevel"], self.state(r)[1])
        self.store(model="demo-alpha", thinkingLevel="off")
        link = self.dir / "alias"
        link.symlink_to(self.cwd)
        self.cwd = link
        with self.rpc() as r:
            self.assertEqual(self.state(r), ("demo-alpha", "off"))
            r.call("prompt", message="/directory-models status")
            self.assertIn("matches saved", self.feedback(r)[-1][1])
        self.assertEqual(list(self.folder.glob("*.json")), [self.file])

    @staticmethod
    def feedback(r):
        return [(e["notifyType"], e["message"]) for e in r.events if e.get("method") == "notify"]

    def empty_file(self):
        path = self.dir / "empty.jsonl"
        path.write_text(json.dumps(dict(type="session", version=3, id="018abbaf-4567-4fda-9f22-123456789012",
                                        cwd=str(self.cwd), timestamp="2026-12-12T08:01:00Z")) + "\n")
        return path

    def test_empty_path_and_new_sessions_publish_their_own_restore_notices(self):
        self.store(thinkingLevel="high")
        with self.rpc("--session", str(self.empty_file())) as r:
            self.assertEqual(self.state(r), ("demo", "high"))
            self.assertEqual(self.feedback(r), [("info", "Using lab/demo · thinking high, saved for this directory")])
            self.store(model="demo-alpha", thinkingLevel="high")
            stamp = self.file.stat().st_mtime_ns
            r.call("new_session")
            self.assertEqual(self.state(r), ("demo-alpha", "off"))
            self.assertEqual(self.file.stat().st_mtime_ns, stamp)
            notes = self.feedback(r)
            self.assertEqual(len(notes), 2)
            self.assertEqual(notes[1][0], "warning")
            self.assertIn("Couldn't restore high", notes[1][1])
            self.store(thinkingLevel="medium")
            r.call("new_session")
            self.assertEqual(self.feedback(r), notes)

    def test_branch_fork_and_switch_do_not_restore_or_seed_the_directory(self):
        with self.rpc() as r:
            r.call("prompt", message="first")
            self.settled(r)
            entry, = r.call("get_fork_messages")["messages"]
            # Another session changes the preference before our branch goes
            # empty. Neither an empty fork nor switching to an empty file is /new.
            self.store(model="demo-alpha", thinkingLevel="off")
            saved = self.file.read_bytes()
            r.call("fork", entryId=entry["entryId"])
            self.assertEqual(self.state(r), ("demo", "medium"))
            self.assertEqual(self.file.read_bytes(), saved)
            r.call("switch_session", sessionPath=str(self.empty_file()))
            self.assertEqual(self.state(r), ("demo", "medium"))
            self.assertEqual(self.file.read_bytes(), saved)
            # The listener is active, but a no-op must not replace a newer choice.
            r.call("set_thinking_level", level="medium")
            self.assertEqual(self.file.read_bytes(), saved)
            r.call("set_thinking_level", level="high")
            self.assertEqual(json.loads(self.file.read_text()), dict(self.default, thinkingLevel="high"))

    def test_model_only_change_and_combined_change_save_final_selection(self):
        with self.rpc() as r:
            r.call("set_thinking_level", level="off")
            r.call("set_model", provider="lab", modelId="demo-alpha")
            self.assertEqual(self.state(r), ("demo-alpha", "off"))
            self.assertEqual(json.loads(self.file.read_text()), dict(self.default, model="demo-alpha", thinkingLevel="off"))
            r.call("set_model", provider="lab", modelId="demo")
            self.assertEqual(self.state(r), ("demo", "medium"))
            self.assertEqual(json.loads(self.file.read_text()), self.default)

    def test_reload_attaches_without_restoring_and_detaches_without_saving(self):
        self.store(model="demo-alpha", thinkingLevel="off")
        defaults = {"defaultProvider": "lab", "defaultModel": "demo", "defaultThinkingLevel": "medium"}
        with terminal.TerminalTests.terminal(self, "--approve", "--no-session", model="") as tty:
            self.settings(dict(defaults, vampyre={"plugins": {"directory-models": True}}))
            tty.send("/reload\r")
            tty.wait("Reloaded")
            tty.send("/directory-models status\r")
            tty.wait("Saved: lab/demo-alpha")
            tty.wait("Current: lab/demo · thinking medium")
            tty.send("/thinking high\r")
            tty.wait("Thinking level: high")
            saved = dict(self.default, thinkingLevel="high")
            self.assertEqual(json.loads(self.file.read_text()), saved)
            self.settings(defaults)
            tty.send("/reload\r")
            tty.wait("Reloaded")
            tty.send("/thinking low\r")
            tty.wait("Thinking level: low")
            self.assertEqual(json.loads(self.file.read_text()), saved)

    def test_case_alias_uses_canonical_preference_where_supported(self):
        alias = self.cwd.with_name("PrOjEcT")
        if not alias.is_dir():
            self.skipTest("case-sensitive volume")
        self.store(thinkingLevel="low")
        self.cwd = alias
        with self.rpc() as r:
            self.assertEqual(self.state(r), ("demo", "low"))
            r.call("set_thinking_level", level="minimal")
        self.assertEqual(list(self.folder.glob("*.json")), [self.file])
        self.assertEqual(json.loads(self.file.read_text()), dict(self.default, thinkingLevel="minimal"))

    @unittest.skipUnless(os.environ.get("VAMPYRE_REFERENCE_BINARY") and os.environ.get("VAMPYRE_COSMIC_REFERENCE_DIR"),
                         "set VAMPYRE_REFERENCE_BINARY and VAMPYRE_COSMIC_REFERENCE_DIR for the directory oracle")
    def test_directory_restoration_matches_cosmic(self):
        extension = Path(os.environ["VAMPYRE_COSMIC_REFERENCE_DIR"]) / "packages/directory-models/index.ts"
        path = self.empty_file()

        def steps(r):
            observed = []
            r.send("get_state")
            first = r.until(lambda e: e.get("command") == "get_state", timeout=25)["data"]
            observed.append((first["model"]["id"], first["thinkingLevel"]))
            for model, level in (("demo-alpha", "high"), ("missing", "low"), ("demo", "invalid")):
                self.store(model=model, thinkingLevel=level)
                r.call("new_session")
                observed.append(self.state(r))
            for args in ("", " help", " status extra", " forget extra", " nonexistent", " status"):
                r.call("prompt", message="/directory-models" + args)
            self.store(thinkingLevel="bogus")
            r.call("prompt", message="/directory-models status")
            for answer in ("decline", "changed", "accept"):
                r.send("prompt", message="/directory-models forget")
                q = r.until(lambda e: e.get("method") == "confirm")
                observed.append((q["title"], q["message"]))
                if answer == "changed":
                    self.store(thinkingLevel="low")
                r.send("extension_ui_response", id=q["id"], confirmed=answer != "decline")
                r.response("prompt")
                observed.append(self.file.exists())
            for raw in ("{malformed", json.dumps(dict(self.default, cwd="another"))):
                self.file.write_text(raw)
                r.call("new_session")
                r.call("prompt", message="/directory-models status")
                r.call("prompt", message="/directory-models forget")
                self.assertEqual(self.file.read_text(), raw)
            notes = [(level, text.replace("so Vampyre kept", "so Pi kept")) for level, text in self.feedback(r)]
            return observed, notes

        self.store(thinkingLevel="high")
        command = [os.environ["VAMPYRE_REFERENCE_BINARY"], "--mode", "rpc", "-e", str(extension), "--session", str(path)]
        with subprocess.Popen(command, env=self.env, cwd=self.cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, bufsize=1) as proc:
            try:
                reference = steps(Rpc(proc))
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            self.assertEqual(proc.returncode, 0, proc.stderr.read())
        self.store(thinkingLevel="high")
        with self.rpc("--session", str(self.empty_file())) as r:
            self.assertEqual(steps(r), reference)
        self.assertFalse(self.requests)

    def test_disabled_and_one_off_overrides_do_not_save(self):
        with self.rpc("--no-plugin", "directory-models") as r:
            r.call("set_thinking_level", level="high")
        self.assertFalse(self.folder.exists())
        self.store(model="demo-alpha", thinkingLevel="off")
        prior = self.file.read_bytes()
        for flags, expected in [(("--thinking", "high"), ("demo", "high")),
                                (("--model", "lab/demo"), ("demo", "medium"))]:
            with self.rpc(*flags) as r:
                self.assertEqual(self.state(r), expected)
            self.assertEqual(prior, self.file.read_bytes())

    def test_resume_does_not_overwrite_clamped_or_missing_model(self):
        self.store(thinkingLevel="high")
        with self.rpc() as r:
            r.call("prompt", message="first")
            self.settled(r)
        path, = (self.agent / "sessions").rglob("*.jsonl")
        for model, expected in [("demo-alpha", ("demo-alpha", "off")), ("unavailable", ("demo", "medium"))]:
            self.store(model=model, thinkingLevel="xhigh")
            prior = self.file.read_bytes()
            with self.rpc("--session", str(path)) as r:
                self.assertEqual(self.state(r), ("demo", "high"))
            with self.rpc() as r:
                self.assertEqual(self.state(r), expected)
            self.assertEqual(self.file.read_bytes(), prior)
        self.store(thinkingLevel="bogus")
        with self.rpc() as r:
            self.assertEqual(self.state(r), ("demo", "medium"))
        self.assertEqual(json.loads(self.file.read_text())["thinkingLevel"], "medium")

    def test_forget_only_commits_the_confirmed_version(self):
        self.store(thinkingLevel="high")
        with self.rpc() as r:
            self.assertEqual(self.state(r), ("demo", "high"))
            for mode in ("decline", "changed", "accept"):
                r.send("prompt", message="/directory-models forget")
                q = r.until(lambda e: e.get("method") == "confirm")
                if mode == "changed":
                    self.store(thinkingLevel="low")
                r.send("extension_ui_response", id=q["id"], confirmed=mode != "decline")
                r.response("prompt")
                self.assertEqual(self.file.exists(), mode != "accept")
                self.assertEqual(self.state(r), ("demo", "high"))
            r.call("set_thinking_level", level="minimal")
            self.assertEqual(json.loads(self.file.read_text())["thinkingLevel"], "minimal")

    def test_dangling_link_is_never_replaced_by_a_seed_or_selection(self):
        self.folder.mkdir(mode=0o700)
        target = self.agent / "missing-target"
        self.file.symlink_to(target)
        with self.rpc() as r:
            self.assertEqual(self.state(r), ("demo", "medium"))
            self.assertIn("Couldn't read the saved model", self.feedback(r)[0][1])
            for level in ("high", "low"):
                r.call("set_thinking_level", level=level)
            warnings = [s for level, s in self.feedback(r) if level == "warning" and "Couldn't save" in s]
            self.assertEqual(len(warnings), 1)
        self.assertTrue(self.file.is_symlink())
        self.assertFalse(target.exists())

    def test_invalid_foreign_and_linked_files_are_not_forgotten(self):
        self.store()
        target = self.agent / "elsewhere"
        self.file.rename(target)
        initial = target.read_bytes()
        for kind in ["symlink", "hardlink", "foreign", "invalid"]:
            if kind == "symlink":
                self.file.symlink_to(target)
            if kind == "hardlink":
                os.link(target, self.file)
            if kind == "foreign":
                self.store(cwd="/another/project")
            if kind == "invalid":
                self.file.write_text("broken")
            with self.rpc() as r:
                self.assertEqual(self.state(r), ("demo", "medium"))
                r.call("prompt", message="/directory-models forget")
                self.assertEqual(self.feedback(r)[-1][0], "warning")
                self.assertFalse(any(e.get("method") == "confirm" for e in r.events))
            self.assertTrue(self.file.exists())
            self.file.unlink()
            self.assertEqual(initial, target.read_bytes())


if __name__ == "__main__":
    unittest.main()
