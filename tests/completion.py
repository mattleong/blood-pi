"""Run both file completion providers on a small, private checkout."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from editor import VERIFY, upstream


FD = os.getenv("VAMPYRE_REFERENCE_FD") or shutil.which("fd") or str(Path.home() / ".pi/agent/bin/fd")
COMMANDS = ["settings", "search", "session", "tree", "model", "scoped-models", "skill:fix-pets",
            "skill:set", "skill:settings-review", "skill:tree", "tools", "copy", "reload", "quit"]


def populate(root):
    for f in ["note.txt", ".editor", "notes for later.md", "README.md", "-road.md",
              "dir/sub/final.abc", "dir/other.txt", "dir/child/notes.md", "doc/foo.md", "doc/my-file.md",
              "docs folder/hello world", "docs folder/one.md", "src/week1/final.abc",
              "你好/纸条.md", "你好/提醒.txt", "文件，说明.md", "!run.sh", "draft.md", ".hidden/path.txt",
              "build/ignored.txt", ".git/config", "nested/.git/blocked.md"]:
        item = root / f
        item.parent.mkdir(exist_ok=True, parents=True)
        item.write_text("example")
    (root / ".gitignore").write_text("build/\n")


def queries():
    for q in ("", "mo", "sr", "tr", "set", "tree", "se", "s", "sk", "fix", "skill:", "skill:t", "sfr", "s/e"):
        yield dict(text="/" + q)
    for q in ("   /se", "   /tree", "   /fix", "user@host", "a@doc", "x@y.org"):
        yield dict(text=q)
    for q in ("", "final", "d", "do", "dir/", "./dir/", "DIR", "note", "not", "readm", "my-", "-ro", "ignore",
              '"docs f', '"docs folder/', "!", "你好", "你好/提", "文件", "ignored", "blocked", ".git/", "path",
              "week1/fin", "src/week1/f", "one.md", "docs folder/one", "no-such-name"):
        yield dict(text="look @" + q)
    for f in ("参考，@note", "使用「@note", "read (@note", "cat=@note", "`@note", "a\n@final", '/model @"docs ', 'read @"dir/sub/'):
        yield dict(text=f)
    for path in ("", "./", "dir/", "./dir/child", "n", "src/we", ".hi", "DO", "你好/", "文件", "~/do",
                 '"docs folder/', "你好/纸", "dir/sub", "fold", "dir/oth"):
        yield dict(text="read " + path, tab=True)


def compare(root, prefixes):
    args = dict(root=str(root), commands=COMMANDS, prefixes=prefixes)
    data = json.dumps(args)
    script = r"""
import fs from "node:fs";
const {CombinedAutocompleteProvider} = await import(process.argv[1]);
const args = JSON.parse(fs.readFileSync(0, "utf8"));
const p = new CombinedAutocompleteProvider(args.commands.map(name=>({name})), args.root, process.argv[2]);
for (const {text,tab} of args.prefixes) {
  const lines = text.split("\n"), i = lines.length-1, col = lines[i].length;
  const r = await p.getSuggestions(lines, i, col, {signal: new AbortController().signal, force:tab});
  const items = (r?.items ?? []).map(({value,label,description,trigger})=>({
    value:trigger ? value.slice(trigger.length) : value, title:label, detail:description ?? ""
  }));
  let result = text, at = Buffer.byteLength(text);
  if (r) {
    const pick = r.items.find(t=>t.value===r.prefix) ?? r.items.find(t=>t.value.startsWith(r.prefix)) ?? r.items[0];
    const change = p.applyCompletion(lines, i, col, pick, r.prefix);
    const out = change.lines;
    let cursor = change.cursorCol;
    if (pick.trigger && out[i].startsWith(pick.trigger, col-r.prefix.length)) {
      out[i] = out[i].slice(0,col-r.prefix.length) + out[i].slice(col-r.prefix.length+1);
      cursor--;
    }
    result = out.join("\n");
    at = Buffer.byteLength([...out.slice(0,i),out[i].slice(0,cursor)].join("\n"));
  }
  console.log(JSON.stringify({items, text:result, at}));
}
"""
    def run(command):
        resp = subprocess.run(command, input=data, text=True, capture_output=True, timeout=30, check=True,
                              env={**os.environ, "HOME":str(root)})
        rows = list(map(json.loads, resp.stdout.splitlines()))
        assert len(rows) == len(prefixes)
        return rows

    ref = run(["node", "--input-type=module", "-e", script, str(upstream().parents[1] / "autocomplete.js"), FD])
    own = run([VERIFY, "--completion"])
    for query, want, got in zip(prefixes, ref, own):
        if got != want:
            yield query, want, got


@unittest.skipUnless(VERIFY and upstream() and Path(FD).is_file(), "Set VAMPYRE_CONTRACT_CHECK, VAMPYRE_REFERENCE_BINARY and VAMPYRE_REFERENCE_FD")
class CompletionReference(unittest.TestCase):
    def test_file_and_command_providers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            populate(root)
            for query, want, got in compare(root, list(queries())):
                with self.subTest(query=query):
                    self.assertEqual(want, got)
