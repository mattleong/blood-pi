"""Compare per-character source colors with Pi and exercise a streaming Markdown fence."""

import json
import os
from pathlib import Path
import re
import subprocess
import unittest

from cli import Harness
import terminal


def reference():
    binary = Path(os.environ.get("VAMPYRE_REFERENCE_BINARY", "")).resolve()
    for parent in binary.parents:
        root = parent / "@earendil-works"
        if parent.name == "node_modules" and (root / "pi-coding-agent/dist/modes/interactive/theme/theme.js").is_file():
            return root


def colors(line):
    color = ""
    result = []
    for index, token in enumerate(re.split(r"\x1b\[([\d;]+)m", line)):
        if index % 2:
            color = token if token != "39" else ""
        else:
            result.extend((c, color) for c in token)
    return result


EXAMPLES = [
    ("python", '"""\nline one\n\nline two\n"""\nafter'),
    ("python", '@decorator\nprint("Hello ✓")\n# prose with \\"quotes\\"'),
    ("python", 's = "👋" # hello\nif True:\n    value = 1.5'),
    ("typescript", "plainIdentifier\nconst answer = 42;"),
    ("typescript", "let x: string = 'abc';\nconsole.log(Math.cos(1));"),
    ("javascript", r"const re = /foo+/gi;"),
    ("javascript", "const x = 1 / 2 / 3;\n/* multi\n   line */"),
    ("json", '{"ok": true, "a": 1, "b": "hello"}'),
    ("html", '<div id="abc">Hello</div>'),
    ("html", '<!-- comment\ncontinued -->\n<div></div>'),
    ("bash", '#!/bin/bash\necho "Hello" # test'),
    ("sql", "SELECT a FROM db WHERE id = 3;"),
    ("diff", "-old\n+new\n"),
    ("diff", "@@ -1 +1 @@\n same\n-line\n+other"),
    ("ruby", "# note\nmsg = 'abc'"),
    ("rust", 'let s = "ok";\n// comment'),
    ("go", 'package main\nvar value = "π"'),
    ("", "class foo\nif then\n123"),
    ("not-a-grammar", '{"field": true}'),
]


@unittest.skipUnless(reference() and os.getenv("VAMPYRE_CONTRACT_CHECK"), "requires Pi and rendering contract checker")
class Reference(unittest.TestCase):
    def test_dark_and_light_token_colors(self):
        cases = [dict(language=lang, source=text, theme=theme) for lang, text in EXAMPLES for theme in ("dark", "light")]
        script = """
import {readFileSync} from 'node:fs';
const root = process.argv[1]
const {setCapabilities} = await import(root + '/pi-tui/dist/index.js')
const {initTheme,highlightCode} = await import(root + '/pi-coding-agent/dist/modes/interactive/theme/theme.js')
const {loadAllHighlightLanguages} = await import(root + '/pi-coding-agent/dist/utils/syntax-highlight.js')
await loadAllHighlightLanguages()
setCapabilities({images:null,trueColor:true,hyperlinks:false})
for (const item of JSON.parse(readFileSync(0, 'utf8'))) {
  initTheme(item.theme)
  console.log(JSON.stringify(highlightCode(item.source, item.language)))
}
"""
        def read(cmd):
            run = subprocess.run(cmd, input=json.dumps(cases), text=True, timeout=15, capture_output=True, check=True)
            rows = list(map(json.loads, run.stdout.splitlines()))
            self.assertEqual(len(rows), len(cases))
            return rows
        wanted = read(["node", "--input-type=module", "-e", script, reference()])
        actual = read([os.environ["VAMPYRE_CONTRACT_CHECK"], "--highlight"])
        for case, left, right in zip(cases, wanted, actual):
            with self.subTest(**case):
                self.assertEqual(list(map(colors, left)), list(map(colors, right)))


class Streaming(Harness):
    terminal = terminal.TerminalTests.terminal

    def serve_model(self, peer, request):
        peer.send_response(200)
        peer.send_header("Content-Type", "text/event-stream")
        peer.end_headers()
        peer.chunk({"role": "assistant", "content": ""})
        for text in ('```python\n"""\nfirst line\n', 'middle 💕\n', 'last line\n"""\nafter\n```'):
            peer.chunk({"content": text})
        peer.chunk({}, "stop")
        peer.wfile.write(b"data: [DONE]\r\n\r\n")

    def test_streamed_docstring_uses_custom_palette(self):
        self.settings({"terminal": {"trueColor": True}, "theme": "custom"})
        themes = self.agent / "themes"
        themes.mkdir()
        (themes / "custom.json").write_text(json.dumps({
            "name": "custom", "colors": {"syntaxString": "#634721", "text": "#123456"}
        }))
        with self.terminal("--no-session", "--approve", rows=48, columns=118) as tty:
            tty.send("show python\r")
            tty.wait("38;2;99;71;33mmiddle 💕")
            tty.wait("38;2;18;52;86mafter")
        self.assertEqual(len(self.requests), 1)


if __name__ == "__main__":
    unittest.main()
