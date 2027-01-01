"""Interactive probes use loopback servers and isolated command fixtures."""
import json
import os
import subprocess
import sys
import time
import unittest

import terminal
from cli import BIN, Harness
from fixtures.oauth import mock_tls


class Startup(Harness):
    terminal = terminal.TerminalTests.terminal

    def setUp(self):
        super().setUp()
        self.log = self.dir / "commands"
        self.env.update(PATH=str(self.dir) + os.pathsep + self.env["PATH"], TEST_LOG=str(self.log))
        self.env["VAMPYRE_SKIP_VERSION_CHECK"] = "1"
        self.env.pop("VAMPYRE_OFFLINE")

    def test_deleted_current_directory_has_a_recovery_message(self):
        script = ("import os,sys; os.chdir(sys.argv[1]); os.rmdir(sys.argv[1]); "
                  "os.execv(sys.argv[2],sys.argv[2:])")
        for args in (["--version"], ["--offline", "--list-plugins"], ["--offline", "-p", "question"]):
            with self.subTest(args=args):
                gone = self.dir / "gone"
                gone.mkdir()
                result = subprocess.run([sys.executable, "-c", script, gone, BIN, *args],
                                        cwd=self.cwd, env=self.env, capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 1)
                self.assertIn("The current working directory no longer exists", result.stderr)
                self.assertIn("existing directory", result.stderr)
                self.assertFalse(result.stdout)
        self.assertFalse(self.requests)

    def fixture(self, name, program):
        script = self.dir / name
        script.write_text(f"#!{sys.executable}\n" + """
import json, sys, os, time
with open(os.environ['TEST_LOG'], 'a') as f:
    f.write(json.dumps(sys.argv[1:]) + '\\n')
""" + program)
        script.chmod(0o755)
        return script

    def packages(self, names):
        locations = {"one": "1.0.0", "two": "2.0.0-beta.3", "three": "3.1.1", "pin": "1.0.1"}
        for name, version in locations.items():
            path = self.agent / "npm/node_modules" / name
            path.mkdir(parents=True, exist_ok=True)
            (path / "package.json").write_text(json.dumps({"version": version}))
        self.settings({"packages": names, "npmCommand": [sys.executable, str(self.dir / "npm"), "--test"]})

    def test_tmux_offline_and_silent_failure(self):
        self.env.update(VAMPYRE_OFFLINE="1", TMUX="dummy")
        self.fixture("tmux", "print('off')\n")
        with self.terminal("--no-session") as tty:
            tty.wait("tmux extended-keys is off")
            tty.wait("extended-keys on")
        self.fixture("tmux", "print('always' if sys.argv[-1]=='extended-keys' else 'xterm')\n")
        with self.terminal("--no-session") as tty:
            tty.wait("tmux extended-keys-format is xterm")
        self.fixture("tmux", "sys.exit(1)\n")
        with self.terminal("--no-session") as tty:
            tty.send("test\r")
            tty.wait("Done ✓")
            self.assertNotIn(b"tmux extended", tty.log)

    def test_tmux_hyperlinks_detected_once_and_opt_out_skips_probe(self):
        def serve(peer, *_):
            peer.send_response(200)
            peer.send_header("Content-Type", "text/event-stream")
            peer.end_headers()
            peer.chunk({"role": "assistant", "content": "[Pi](https://pi.dev)"})
            peer.chunk({}, "stop")
            peer.wfile.write(b"data: [DONE]\r\n\r\n")
        self.serve_model = serve
        self.env.update(VAMPYRE_OFFLINE="1", TERM="tmux-256color", TERM_PROGRAM="Rex")
        self.fixture("tmux", """
assert sys.argv[1:] == ["display-message", "-p", "#{client_termfeatures}"]
time.sleep(.32)
while not os.path.exists(os.environ["TEST_LOG"] + ".ready"):
    time.sleep(.01)
print("RGB, clipboard, hyperlinks, rectfill")
""")
        link = "\x1b]8;;https://pi.dev\x1b\\"
        with self.terminal() as tty:
            tty.send("test\r")
            # The initial answer must appear without waiting for tmux. The
            # asynchronous capability reply must repaint that same answer.
            tty.wait("Pi (https://pi.dev)")
            tty.send("saved draft")
            tty.wait("saved draft")
            self.log.with_suffix(".ready").touch()
            tty.wait(link)
            tty.send("\x15")
            tty.send("/reload\r")
            tty.wait("Reloaded")
        self.assertEqual(len(self.log.read_text().splitlines()), 1)
        self.env["VAMPYRE_HYPERLINKS"] = "0"
        with self.terminal("--continue") as tty:
            tty.wait("https://pi.dev")
            self.assertNotIn(link.encode(), tty.log)
        self.assertEqual(len(self.log.read_text().splitlines()), 1)

    def test_closing_editor_cancels_tmux_probe(self):
        self.env.update(TERM="tmux-256color", VAMPYRE_OFFLINE="1")
        self.fixture("tmux", """
with open(os.environ["TEST_LOG"] + ".pid", "w") as f:
    print(os.getpid(), file=f)
time.sleep(1)
open(os.environ["TEST_LOG"] + ".completed", "w").close()
""")
        pid_file = self.log.with_suffix(".pid")
        with self.terminal("--no-session") as tty:
            tty.until(lambda: pid_file.exists() and pid_file.stat().st_size > 0, "tmux started")
            pid = int(pid_file.read_text())
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        self.assertFalse(self.log.with_suffix(".completed").exists())

    def test_versions_select_pins_prereleases_and_deduplicate(self):
        self.fixture("npm", """
assert sys.argv[1:3] == ['--test', 'view'] and sys.argv[4:] == ['version','--json']
spec = sys.argv[3]
if spec == 'one':
    time.sleep(.3)
print(json.dumps({'one':'1.1.0', 'two@next':['2.0.0-beta.2', '2.0.0-beta.11'], 'three@^3':'3.1.0'}[spec]))
""")
        self.packages(["npm:one", "npm:two@next", "npm:three@^3", "npm:pin@1.0.1", "npm:one"])
        with self.terminal("--no-session") as tty:
            tty.wait("Package Updates Available")
            tty.wait("two")
            logs = list(map(json.loads, self.log.read_text().splitlines()))
            self.assertCountEqual([row[2] for row in logs], ["one", "two@next", "three@^3"])
            raw = terminal.CONTROL.sub(b"", tty.log).split(b"Package Updates Available")[-1]
            self.assertLess(raw.index(b"one"), raw.index(b"two"))
            self.assertNotIn(b"three", raw)

    def test_git_tracks_configured_upstream(self):
        self.fixture("git", """
args = sys.argv[1:]
assert os.environ["GIT_TERMINAL_PROMPT"] == "0"
if 'config' in args: print('https://git.test/demo/markers')
elif 'rev-parse' in args: print('origin/release' if '--abbrev-ref' in args else 'a'*40)
elif args[-1]=='refs/heads/release': print('b'*40 + '\\trefs/heads/release')
else: sys.exit(1)
""")
        for name in ["pin", "markers"]:
            path = self.agent / "git/git.test/demo" / name
            path.mkdir(parents=True)
            (path / "prompts").mkdir()
        self.settings({"packages": ["git:git.test/demo/markers", "git:git.test/demo/pin@v1.0"]})
        with self.terminal("--no-session") as tty:
            tty.wait("git.test/demo/markers")
            data = list(map(json.loads, self.log.read_text().splitlines()))
            self.assertEqual(len(data), 4)
            self.assertEqual(data[-1][-3:], ["ls-remote", "origin", "refs/heads/release"])

    def test_lookup_cannot_stall_render_or_exit(self):
        self.fixture("npm", """
with open(os.environ['TEST_LOG']+'.pid','w') as f: f.write(str(os.getpid()))
time.sleep(40)
""")
        self.packages(["npm:one"])
        pid = self.dir / "commands.pid"
        with self.terminal("--no-session") as tty:
            end = time.monotonic() + 2
            while not pid.exists() and time.monotonic() < end:
                time.sleep(.01)
            self.assertTrue(pid.exists())
            tty.send("message during check\r")
            tty.wait("Done ✓")
            start = time.monotonic()
            tty.send("\x04")
            tty.shutdown()
            self.assertLess(time.monotonic() - start, 1.5)
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pid.read_text()), 0)

    def test_release_notice_and_opt_out(self):
        requests = []

        def handle(method, headers, path, raw):
            requests.append((path, headers["user-agent"]))
            return 200, {"version": "88.0.1", "note": "Upstream release note"}

        mock_tls(self, ["releases.test"], handle)
        self.env["VAMPYRE_RELEASE_URL"] = "https://releases.test/api/latest-version"
        with self.terminal("--no-session") as tty:
            tty.send("hello\r")
            tty.wait("Done ✓")
        self.assertFalse(requests)
        self.env.pop("VAMPYRE_SKIP_VERSION_CHECK")
        with self.terminal("--no-session") as tty:
            tty.wait("Vampyre 88.0.1")
            tty.wait("Upstream release note")
            self.assertNotIn(b"vamp update --self", tty.log)
            self.assertEqual(requests, [("/api/latest-version", "vampyre/0.0.1")])

    def test_offline_suppresses_package_checks(self):
        self.env["VAMPYRE_OFFLINE"] = "true"
        self.fixture("npm", "raise AssertionError('offline')\n")
        self.packages(["npm:one"])
        with self.terminal("--no-session") as tty:
            tty.send("hello\r")
            tty.wait("Done ✓")
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
