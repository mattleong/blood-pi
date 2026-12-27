"""Exercise prompt assembly and image admission with a local vision model."""

import base64
import json
import struct
import zlib

from cli import Harness


def tile():
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 32, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(32 * (64 * 3 + 1)))) + chunk(b"IEND", b""))


def bitmap():
    # A single blue pixel stored in one padded BGR row.
    return struct.pack("<2sI4xIIiiHHII16x4s", b"BM", 58, 54, 40, 1, 1, 1, 24, 0, 4, b"\xff\0\0\0")


NOTE = "[Image: original 64x32, displayed at 32x16. Multiply coordinates by 2.00 to map to original image.]"


class Attachments(Harness):
    def setUp(self):
        super().setUp()
        self.provider(dict(baseUrl=self.url, apiKey="test-fixture", api="openai-completions", models=[dict(
            id="demo", input=["text", "image"], inputLimits=dict(images=dict(resize=dict(maxWidth=32, maxHeight=24)))
        )]))

    def initial(self, *args, data=""):
        run = self.cli("--no-session", "--mode", "json", *args, data=data)
        return next(e["message"]["content"] for e in map(json.loads, run.stdout.splitlines())
                    if e["type"] == "message_end" and e["message"]["role"] == "user")

    def test_file_spelling_bom_empty_and_order(self):
        (self.cwd / "empty").touch()
        path = self.cwd / "Screen 4\u202fPM.txt"
        path.write_text("\ufeffα\r\nβ")
        text, = self.initial("@empty", "@Screen 4 PM.txt", "after", "@note.txt", data=" before \n")
        self.assertEqual(text["text"], f'before<file name="{path}">\nα\r\nβ\n</file>\n'
                         f'<file name="{self.cwd}/note.txt">\na note\n\n</file>\nafter')
        self.assertEqual(self.requests[0][-1]["messages"][-1]["content"][0]["text"], text["text"])

    def test_missing_file(self):
        result = self.cli("--no-session", "-p", "@absent", ok=False)
        self.assertIn(f"File not found: {self.cwd}/absent", result.stderr)
        self.assertFalse(self.requests)

    def test_user_model_limits_and_opt_out(self):
        path = self.cwd / "tile.data"
        path.write_bytes(tile())
        text, image = self.initial("@tile.data", "look")
        self.assertEqual(text["text"], f'<file name="{path}"></file>\nlook\n\n{NOTE}')
        self.assertEqual(image["type"], "image")
        self.assertNotEqual(base64.b64decode(image["data"]), tile())
        self.assertIn(image["data"], str(self.requests[0][-1]))
        self.settings({"images": {"autoResize": False}})
        text, image = self.initial("@tile.data", "look")
        self.assertEqual(text["text"], f'<file name="{path}"></file>\nlook')
        self.assertEqual(base64.b64decode(image["data"]), tile())

    def test_bitmap_conversion_even_without_resize(self):
        self.settings({"images": {"autoResize": False}})
        path = self.cwd / "pixel.bmp"
        path.write_bytes(bitmap())
        text, image = self.initial("@pixel.bmp", "look")
        self.assertEqual(text["text"], f'<file name="{path}">[Image converted from image/bmp to image/png.]</file>\nlook')
        self.assertEqual(image["mimeType"], "image/png")
        self.assertTrue(base64.b64decode(image["data"]).startswith(b"\x89PNG"))

    def test_rpc_image_at_prompt_boundary(self):
        for msg in ["take a look", ""]:
            image = dict(type="image", mimeType="image/png", data=base64.b64encode(tile()).decode())
            with self.rpc("--no-session") as rpc:
                rpc.send("prompt", message=msg, images=[image])
                rpc.response("prompt")
                event = rpc.until(lambda e: e["type"] == "message_end" and e["message"]["role"] == "user")
                text, resized = event["message"]["content"]
                self.assertEqual(text["text"], f"{msg}\n\n{NOTE}")
                self.assertNotEqual(image["data"], resized["data"])
                rpc.until(lambda e: e["type"] == "agent_end")
                self.assertEqual(rpc.call("get_messages")["messages"][-2]["content"], [text, resized])

    def test_queued_images_reach_history_at_selected_limits(self):
        self.pause = True
        image = dict(type="image", mimeType="image/png", data=base64.b64encode(tile()).decode())
        with self.rpc("--no-session") as rpc:
            rpc.call("prompt", message="first")
            self.assertTrue(self.request_started.wait(2))
            rpc.call("follow_up", message="second", images=[image])
            rpc.call("steer", message="steer", images=[image])
            self.release.set()
            rpc.until(lambda e: e["type"] == "agent_settled")
            history = [row["content"] for row in rpc.call("get_messages")["messages"] if row["role"] == "user"]
        self.assertEqual(len(self.requests), 3)
        self.assertEqual(len(history), 3)
        for (text, resized), task in zip(history[1:], ["steer", "second"]):
            self.assertEqual(text["text"], f"{task}\n\n{NOTE}")
            self.assertNotEqual(image["data"], resized["data"])

    def test_mcp_tool_images_and_undecodable_fallback(self):
        import sys
        from mcp import FIXTURE, SERVER, TOOL

        self.tool = (TOOL, {"key": "image"})
        raw = base64.b64encode(tile()).decode()
        (self.agent / "mcp.json").write_text(json.dumps({"mcpServers": {SERVER: {
            "command": sys.executable, "args": [str(FIXTURE.resolve()), str(self.dir / "log")],
            "env": {"NOTE": raw}, "exposure": "direct",
        }}}))

        def serve(server, request):
            if len(self.requests) > 1:
                self.tool = None
            server.send_response(200)
            server.send_header("Content-Type", "text/event-stream")
            server.end_headers()
            server.respond(request, self)
        self.serve_model = serve
        result = self.cli("--no-session", "--mode", "json", "go")
        events = list(map(json.loads, result.stdout.splitlines()))
        tool = next(e["result"]["content"] for e in events if e["type"] == "tool_execution_end")
        history = next(e["message"]["content"] for e in events if e["type"] == "message_end"
                       and e["message"]["role"] == "toolResult")
        self.assertEqual(history, tool)
        resized, note, original = history
        self.assertNotEqual(resized["data"], raw)
        self.assertEqual(note["text"], NOTE)
        self.assertEqual(original["data"], "AGFiYw==")
        self.assertIn(resized["data"], str(self.requests[-1][-1]))
