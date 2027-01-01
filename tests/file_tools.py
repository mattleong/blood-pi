"""Tool results from the compiled agent, plus an optional comparison with Pi."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest

from cli import BIN, Harness
import parallel


class FileTools(Harness):
    def serve_model(self, server, request):
        # Chat-completions carries a tool image on a synthetic user message.
        last = request["messages"][-1]
        if last["role"] == "user" and "Attached image(s) from tool result:" in str(last["content"]):
            server.send_response(200)
            server.send_header("Content-Type", "text/event-stream")
            server.end_headers()
            server.respond(request, self)
            return
        parallel.Parallel.serve_model(self, server, request)

    def setUp(self):
        super().setUp()
        self.files = self.cwd / "files"
        self.files.mkdir()
        for name in ["child", ".git", "empty"]:
            (self.files / name).mkdir()
        for name in ["a.txt", "écrit", "Æ.txt", "child/c.txt", "ignored.txt", "_test", ".dot", "$file", "-abc"]:
            (self.files / name).write_text("hello\nworld\n\nhéllo µ界\nHello\nhello x\nworld\n")
        (self.files / ".gitignore").write_text("ignored.txt\n")
        (self.files / "link").symlink_to(self.files / "child")
        (self.files / "lost").symlink_to(self.files / "absent")
        (self.files / "crlf").write_bytes(b"\xef\xbb\xbfhello\r\nworld\r\nhello\r\nhello\r\nabc\r\n")
        (self.files / "binary").write_bytes(b"hello\0world\nAB\n")

    def run_calls(self, *calls, command=BIN):
        self.calls = calls
        names = ",".join(dict.fromkeys(name for name, _ in calls))
        result = subprocess.run([command, *self.base_args, "--no-session", "--mode", "json", "--tools", names,
                                 "--no-approve", "batch"], cwd=self.cwd, env=self.env, input="",
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        outputs = [event["message"] for event in map(json.loads, result.stdout.splitlines())
                   if event["type"] == "message_end" and event["message"]["role"] == "toolResult"]
        self.assertEqual([o["toolCallId"] for o in outputs], [f"call_{i}" for i in range(len(calls))], result.stderr)
        return [(o["content"][0]["text"], o["isError"], o.get("details")) for o in outputs]

    def test_links_and_order(self):
        listing, broken, linked, missing, match = self.run_calls(
            ("ls", {"path": "files"}), ("read", {"path": "files/lost"}),
            ("ls", {"path": "files/link"}), ("grep", {"path": "absent", "pattern": "hi"}),
            ("grep", {"path": "files/link", "pattern": "^world"}))
        self.assertTrue(listing[0].startswith("_test\n-abc\n.dot\n.git/\n.gitignore\n$file\na.txt\nÆ.txt\n"))
        self.assertIn("link/", listing[0])
        self.assertNotIn("lost", listing[0])
        self.assertEqual(broken, (f"ENOENT: no such file or directory, access '{self.files}/lost'", True, {}))
        self.assertEqual(linked, ("c.txt", False, None))
        self.assertEqual(missing, (f"Path not found: {self.cwd}/absent", True, {}))
        self.assertEqual(match, ("c.txt:2: world\nc.txt:7: world", False, None))

    def test_fifo_without_writer_and_regular_file_symlink(self):
        os.mkfifo(self.files / "pipe")
        (self.files / "pipe-link").symlink_to("pipe")
        (self.files / "text-link").symlink_to("a.txt")
        direct, indirect, edit, regular = self.run_calls(
            ("read", {"path": "files/pipe"}),
            ("read", {"path": "files/pipe-link"}),
            ("edit", {"path": "files/pipe", "edits": [{"oldText": "a", "newText": "b"}]}),
            ("read", {"path": "files/text-link"}))
        for message, error, _ in (direct, indirect, edit):
            self.assertTrue(error, message)
            self.assertIn("Not a regular file", message)
        self.assertEqual(regular, ((self.files / "a.txt").read_text(), False, None))

    def test_ignore_context_and_binary(self):
        normal, explicit, limited, binary, exact, overlap = self.run_calls(
            ("grep", {"path": "files", "pattern": "^hello"}),
            ("grep", {"path": "files", "glob": "*.txt", "pattern": "^hello"}),
            ("grep", {"path": "files/crlf", "pattern": "hello", "limit": -1, "context": 2.9}),
            ("grep", {"path": "files/binary", "pattern": "world"}),
            ("grep", {"path": "files/a.txt", "pattern": "^hello", "limit": 2}),
            ("grep", {"path": "files/crlf", "pattern": "hello", "limit": 1, "context": 4}))
        for name in ["ignored.txt", "binary"]:
            self.assertNotIn(name, normal[0])
        self.assertIn("child/c.txt:1: hello", normal[0])
        self.assertIn("ignored.txt:1: hello", explicit[0])
        self.assertEqual(limited, ("crlf:1: hello\ncrlf-2- world\ncrlf-3- hello\n\n"
                                   "[1 matches limit reached. Use limit=2 for more, or refine pattern]",
                                   False, {"matchLimitReached": 1}))
        self.assertEqual(binary, ("binary:2: world", False, None))
        self.assertEqual(exact, ("a.txt:1: hello\na.txt:6: hello x", False, None))
        self.assertIn("crlf-3- hello\ncrlf-4- hello\ncrlf-5- abc", overlap[0])

    def test_grep_clip_keeps_whole_scalars_within_utf16_limit(self):
        fits = "x" * 498 + "🌊"
        clipped = "x" * 499
        (self.files / "wide").write_text(f"{fits}\n{clipped}🌊\n")
        (text, error, details), = self.run_calls(("grep", {"path": "files/wide", "pattern": "x"}))
        self.assertFalse(error, text)
        self.assertTrue(details["linesTruncated"])
        self.assertTrue(text.startswith(f"wide:1: {fits}\nwide:2: {clipped}... [truncated]\n"))

    def test_split_code_points(self):
        for name, encoding in [("le", "utf-16le"), ("be", "utf-16be")]:
            (self.files / name).write_bytes(("\ufeff" + "a" * 32765 + "\n🦦word\n").encode(encoding))
        (self.files / "utf8").write_text("a" * 65534 + "\n🦦word\n")
        outputs = self.run_calls(*[("grep", {"path": f"files/{p}", "pattern": "word"})
                                   for p in ("le", "be", "utf8")], ("read", {"path": "files/utf8", "offset": 2}))
        for key, output in zip(("le", "be", "utf8"), outputs):
            self.assertEqual(output, (f"{key}:2: 🦦word", False, None))
        self.assertEqual(outputs[-1], ("🦦word\n", False, None))

    @unittest.skipUnless(os.getenv("VAMPYRE_REFERENCE_BINARY"), "set VAMPYRE_REFERENCE_BINARY for live parity checks")
    def test_reference(self):
        reference = os.environ["VAMPYRE_REFERENCE_BINARY"]
        self.env["PATH"] += os.pathsep + str(Path.home() / ".pi/agent/bin")
        cases = [("read", dict(path="files/a.txt", **opts)) for opts in (
            {}, dict(offset=3, limit=1), dict(limit=0), dict(limit=-2), dict(offset=0),
            dict(offset=2.5, limit=1.5), dict(offset=20))]
        cases += [("read", dict(path="files/" + path)) for path in ("child", "binary", "lost", "missing", "crlf")]
        cases += [("ls", dict(path="files", limit=n)) for n in (1, 1.2, -4, 0, 50)]
        cases += [("ls", dict(path="files/" + path)) for path in ("empty", "missing", "a.txt", "link")]
        if shutil.which("rg", path=self.env["PATH"]):
            cases += [("grep", dict(path="files/crlf", pattern="hello", **opts)) for opts in (
                {}, dict(limit=1), dict(context=2, limit=1), dict(context=5, limit=1))]
            cases += [("grep", dict(path="files/a.txt", pattern=p)) for p in (
                "h.llo", "(?i)hello", "^hello", "hello$", r"\bhello\b", r"\p{L}+", "[", "(?=hello)", "a\nb")]
        if shutil.which("fd", path=self.env["PATH"]):
            cases += [("find", {"path": "files", "pattern": p})
                      for p in ("*.txt", "child/*.txt", "**/*.txt", "never*")]
        for i in range(0, len(cases), 12):
            batch = cases[i:i + 12]
            expected = self.run_calls(*batch, command=reference)
            actual = self.run_calls(*batch)
            for call, a, b in zip(batch, expected, actual):
                with self.subTest(call=call):
                    if call[0] == "find":
                        self.assertCountEqual(a[0].splitlines(), b[0].splitlines())
                        self.assertEqual(a[1:], b[1:])
                    else:
                        self.assertEqual(a, b)

    def test_edit_rejects_overlapping_occurrences(self):
        cases = [("ababa", "aba"), ("🌊🌊🌊", "🌊🌊"), ("a—a—a", "a-a")]
        calls = []
        for index, (original, old) in enumerate(cases):
            path = self.files / f"overlap-{index}"
            path.write_text(original)
            calls.append(("edit", {"path": str(path), "edits": [{"oldText": old, "newText": "X"}]}))
        for (_, args), (original, _), (message, error, _) in zip(calls, cases, self.run_calls(*calls)):
            with self.subTest(original=original):
                self.assertEqual(Path(args["path"]).read_text(), original)
                self.assertTrue(error, message)
                self.assertIn("Found 2 occurrences", message)

    def edit_cases(self, command):
        cases = {
            "mixed": (b"\xef\xbb\xbfa\r\nb\nc\r\n", "b", "one\ntwo"),
            "lone": (b"a\rb\rc\r", "a\nb", "one\ntwo"),
            "joined": (b"a\nb\nc\n", "a\nb", "a b\nc"),
            "bytes": (b"a\x80\nb\n", "b", "c"),
            "unicode": ("x…\nﬁle — “café”\nÅ\n".encode(), 'file - "café"', "B"),
            "ambiguous": ("Å\nÅ\n".encode(), "Å", "B"),
            "fuzzy": ("unrelated…  \ncoﬀee   \nÅ\n".encode(), "coffee", "drink"),
            "single": (b"a\nb", "b", ""),
            "crlf": (b"first\r\nsecond\r\nthird", "second", "one\ntwo"),
            "gap": ("\n".join(str(i) for i in range(54)).encode(), "10\n11\n12\n", "more\n"),
            "duplicate": (b"bbaabbaa", "bb", "cc"),
            "unchanged": (b"never touch", "touch", "touch"),
        }
        for path, (data, _, _) in cases.items():
            (self.cwd / path).write_bytes(data)
        results = self.run_calls(*[("edit", dict(path=p, oldText=a, newText=b))
                                   for p, (_, a, b) in cases.items()], command=command)
        return {p: (r, (self.cwd / p).read_bytes()) for p, r in zip(cases, results)}

    def test_edit_preserves_bytes_and_patch(self):
        outputs = self.edit_cases(BIN)
        self.assertEqual(outputs["mixed"][1], b"\xef\xbb\xbfa\r\none\ntwo\nc\r\n")
        self.assertEqual(outputs["lone"][1], b"one\rtwo\rc\r")
        self.assertEqual(outputs["crlf"][1], b"first\r\none\r\ntwo\r\nthird")
        self.assertEqual(outputs["joined"][0][2]["patch"],
                         "--- joined\n+++ joined\n@@ -1,3 +1,3 @@\n-a\n-b\n+a b\n c\n+c\n")
        self.assertEqual(outputs["single"][0][2]["patch"],
                         "--- single\n+++ single\n@@ -1,2 +1,1 @@\n a\n-b\n\\ No newline at end of file\n")
        self.assertEqual(outputs["fuzzy"][1], "unrelated…  \ndrink\nÅ\n".encode())
        self.assertEqual(outputs["unicode"][1], "x…\nB\nÅ\n".encode())
        self.assertEqual(outputs["bytes"][1], "a�\nc\n".encode())
        self.assertIn("Found 2 occurrences", outputs["ambiguous"][0][0])
        self.assertEqual(outputs["ambiguous"][1], "Å\nÅ\n".encode())
        self.assertTrue(outputs["duplicate"][0][1])
        self.assertTrue(outputs["unchanged"][0][1])
        if os.getenv("VAMPYRE_REFERENCE_BINARY"):
            expected = self.edit_cases(os.environ["VAMPYRE_REFERENCE_BINARY"])
            for key in outputs:
                with self.subTest(key=key):
                    self.assertEqual(outputs[key], expected[key])

    def test_session_images_and_blocking(self):
        from models import PIXEL
        import base64
        pixel = PIXEL["data"]
        (self.cwd / "pixel.png").write_bytes(base64.b64decode(pixel))
        (self.cwd / "bad.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00xx")
        self.base_args = ("--model", "lab/demo-alpha")
        self.calls = [("read", {"path": "pixel.png"})]
        self.cli("--session-id", "images", "--tools", "read", "-p", "@pixel.png", "look")
        session = next(self.agent.rglob("*_images.jsonl"))
        self.assertIn(pixel, session.read_text())
        self.assertIn("Read image file pixel.png [image/png]", session.read_text())
        self.assertIn(pixel, json.dumps(self.requests[-1][2]))
        self.settings({"images": {"blockImages": True}})
        self.requests.clear()
        self.cli("--session", str(session), "-p", "@pixel.png", "@pixel.png", "continue")
        for _, _, body in self.requests:
            self.assertNotIn(pixel, json.dumps(body))
            self.assertIn("Image reading is disabled.", json.dumps(body))
        self.assertIn(pixel, session.read_text())
        self.settings({"images": {"blockImages": False}})
        self.requests.clear()
        self.cli("--session", str(session), "-p", "and again")
        self.assertIn(pixel, json.dumps(self.requests[0][2]))
        bad, = self.run_calls(("read", {"path": "bad.png"}))
        self.assertEqual(bad, ("�PNG\r\n\x1a\n\x00xx", False, None))

    def test_read_model_resize(self):
        import struct
        import zlib

        def chunk(tag, data):
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

        (self.cwd / "tile.png").write_bytes(
            b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 32, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(32 * (64 * 3 + 1)))) + chunk(b"IEND", b""))
        self.provider(dict(baseUrl=self.url, apiKey="test-fixture", api="openai-completions", models=[dict(
            id="demo", input=["text", "image"], inputLimits=dict(images=dict(resize=dict(maxWidth=32, maxHeight=24)))
        )]))
        resized, = self.run_calls(("read", {"path": "tile.png"}))
        self.assertIn("original 64x32, displayed at 32x16. Multiply coordinates by 2.00", resized[0])
        self.settings({"images": {"autoResize": False}})
        original, = self.run_calls(("read", {"path": "tile.png"}))
        self.assertEqual(original[0], "Read image file tile.png [image/png]")

    def test_file_alias_mutations_are_serial(self):
        literal = self.cwd / "it’s.txt"
        literal.write_text("v0")
        (self.cwd / "symbolic").symlink_to(literal)
        os.link(literal, self.cwd / "hard")
        calls = [("edit", dict(path=path, oldText=f"v{n}", newText=f"v{n+1}"))
                 for n, path in enumerate(["symbolic", "it’s.txt", "hard", "it's.txt"] * 5)]
        outputs = self.run_calls(*calls)
        self.assertTrue(all(not r[1] for r in outputs), outputs)
        self.assertEqual(literal.read_text(), "v20")
        self.assertEqual((self.cwd / "hard").read_text(), "v20")
        self.assertTrue((self.cwd / "symbolic").is_symlink())
        self.assertFalse((self.cwd / "it's.txt").exists())
        outputs = self.run_calls(("write", dict(path="copied’s", content="first")),
                                 ("edit", dict(path="copied's", oldText="first", newText="second")))
        self.assertFalse(outputs[-1][1], outputs)
        self.assertEqual((self.cwd / "copied’s").read_text(), "second")

    def test_rpc_split_shell_output(self):
        with self.rpc("--no-session") as rpc:
            result = rpc.call("bash", command=r"printf '\360\237'; sleep 0.1; printf '\215\222'")
            self.assertEqual(result["output"], "🍒")
            self.assertEqual("".join(event["delta"] for event in rpc.events
                                     if event["type"] == "bash_execution_update"), "🍒")
