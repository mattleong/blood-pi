"""Compare transitions of Pi's prompt editor against the release terminal decoder."""

import json
import os
from pathlib import Path
import random
import subprocess
import sys
import unittest


VERIFY = os.getenv("VAMPYRE_CONTRACT_CHECK")
UP, DOWN, RIGHT, LEFT = [f"\x1b[{c}" for c in "ABCD"]
HOME, END, BS, DEL, UNDO = "\x01", "\x05", "\x7f", "\x1b[3~", "\x1f"
BACK, NEXT, CUT, KILL, YANK, POP = ("\x1bb", "\x1bf", "\x17", "\x1bd", "\x19", "\x1by")
CLEAR, REST, FWD, REV = "\x15", "\x0b", "\x1d", "\x1b\x1d"
PGUP, PGDN = "\x1b[5~", "\x1b[6~"


def upstream():
    cli = Path(os.environ.get("VAMPYRE_REFERENCE_BINARY", "")).resolve()
    for root in cli.parents:
        editor = root / "@earendil-works/pi-tui/dist/components/editor.js"
        if root.name == "node_modules" and editor.is_file():
            return editor


def paste(value):
    return "\x1b[200~" + value + "\x1b[201~"


def samples():
    history = [" old ", "hello", " \t ", "old", "two\nmore", "hello"]
    long = paste("line\n" * 11)
    yield dict(history=history, keys=[UP] * 5 + [DOWN] * 7)
    yield dict(history=history, initial="draft", keys=[LEFT, UP, UP, DOWN, END, UP, UP, UP, DOWN, DOWN, DOWN])
    yield dict(history=history, keys=[UP, UP, DOWN, UP, UP, DOWN, UNDO, UP, "a", DOWN, UNDO, UNDO])
    yield dict(history=[str(i) for i in range(110)], keys=[UP] * 105 + [DOWN] * 101)
    yield dict(history=["prev"], keys=[long, LEFT, UP, DOWN, END, UP, UP, DOWN, DEL, UNDO, RIGHT])
    yield dict(keys=[*list("one   word"), *([UNDO] * 6)])
    yield dict(keys=["e", "́", "好", "👩‍💻", LEFT, BS, LEFT, DEL, RIGHT, BS, UNDO, UNDO, UNDO, UNDO])
    yield dict(initial="red green blue", keys=[CUT, LEFT, CUT, YANK, POP, POP, POP, YANK, UNDO, UNDO])
    yield dict(initial="left\nmid\nright", keys=[HOME, CUT, CUT, KILL, YANK, UP, REST, CLEAR, YANK, UNDO, UNDO])
    yield dict(initial="a\n  bc\nx", keys=[BACK, BACK, BACK, BACK, BACK, NEXT, NEXT, NEXT, NEXT, NEXT])
    yield dict(initial="foo.bar/a_3!  abc", keys=[BACK] * 9 + [NEXT] * 9)
    yield dict(initial="abc\n12345\nxyz", keys=[HOME, FWD, "z", REV, "b", FWD, "4", REV, "1", RIGHT])
    yield dict(keys=[paste("A\r\nB\rC\tD"), paste("\x1b[106;5unext\x1b[105;5urow"), "z", paste("./a"), UNDO, UNDO])
    yield dict(keys=[paste("⭐" * 1000), long, BS, UNDO, LEFT, RIGHT, DEL, BS, UNDO, UNDO, long])
    yield dict(keys=[paste("😀" * 501), LEFT, RIGHT, BS, UNDO, CUT, YANK, UNDO, UNDO, UNDO])
    yield dict(initial="one\nfoo\nx\nthirteen", keys=[UP] * 4 + [DOWN] * 5 + [UP, UP, END, UP, DOWN])
    for width in (5, 7, 9, 13):
        yield dict(initial="a b  c ddde  fffff gggggggggggg\none\ntwo", width=width,
                   keys=[UP] * 11 + [DOWN] * 11 + [HOME, UP, UP, LEFT, UP, DOWN])


def multiline():
    a, b, c = [paste(name * 251) for name in ("alpha", "beta", "gamma")]
    yield dict(keys=[a, HOME, b, HOME, c, END, BS, UNDO, BS, BS, BS, UNDO])
    yield dict(keys=[a, b, CLEAR, *list("[paste #1][paste #2]"), LEFT, BS, UNDO])
    yield dict(initial="12345678901234567890\n\nhello ", keys=[a, UP, UP, HOME, *([RIGHT] * 10), DOWN, DOWN, UP, UP])
    yield dict(width=19, initial="abcdefgh", rows=24,
               keys=[paste(("line\n" * 100).strip()), *"ijklmnopqr\n123456789012345678",
                     UP, HOME, *([RIGHT] * 6), DOWN, DOWN, UP, UP])
    for size in (5, 7, 10, 16, 18, 23, 29, 33):
        yield dict(width=size,initial="one\n\nlast",rows=19,
                   keys=[UP, "x", a, END, DOWN, UP, UP, DOWN, DOWN, UP, UP, PGUP, PGDN])
    for size in (4, 5, 8, 9, 20):
        yield dict(width=size, initial="Hello你好，world世界\nmultiline 👩‍💻😎 end\n" * 12,
                   rows=19, keys=[PGUP, PGUP, UP, HOME, DOWN, UP, PGUP, PGUP, PGDN, PGDN, PGDN])


def mixed(size=1200, multilingual=False):
    rng = random.Random(6741)
    keys = [UP, DOWN, RIGHT, LEFT, HOME, END, BS, DEL, UNDO, BACK, NEXT, CUT, KILL, YANK, POP,
            CLEAR, REST, "x", "y", "2", " ", "\n", paste(" abc\nxyz"), UNDO]
    if multilingual:
        keys.extend([PGUP, PGDN, "猫", "ī", "👨‍💻"])
    for _ in range(size):
        rows = rng.choice([18, 25, 36]) if multilingual else 32
        yield dict(screen=multilingual, rows=rows,
                   initial=rng.choice(["", "你好" if multilingual else "foo", "a_33.b", "a...b c",
                                       "x\nabcdef\nxyz", "123 4567 89"]),
                   history=["from history", "second\n  row", "recent"], width=rng.choice([5, 8, 12, 22, 79]),
                   keys=rng.choices(keys, k=45))


def run(items, reference=False):
    if reference:
        command = ["node", "--input-type=module", "-e", r"""
import fs from "node:fs";
const {Editor} = await import(process.argv[1]);
for (const s of JSON.parse(fs.readFileSync(0, "utf8"))) {
  const e = new Editor({terminal:{rows:s.rows??32},requestRender(){}}, {borderColor:x=>x});
  e.setText(s.initial ?? "");
  for (const h of s.history ?? []) e.addToHistory(h);
  e.render((s.width ?? 79)+1);
  const states = s.keys.map(k=>{
    e.handleInput(k);
    const {line, col} = e.getCursor(), lines = e.getLines();
    const before = [...lines.slice(0,line), lines[line].slice(0,col)].join("\n");
    const screen = s.screen ? e.render((s.width ?? 79)+1).map(row=>
      row.replaceAll("\x1b_pi:fc\x07","\x1b[7m").replaceAll("\x1b_pi:/fc\x07","\x1b[27m").trimEnd()) : [];
    return {text:e.getText(), expanded:e.getExpandedText(), at:Buffer.byteLength(before), screen};
  });
  console.log(JSON.stringify(states));
}
""", str(upstream())]
    else:
        command = [VERIFY, "--editor"]
    output = subprocess.run(command, input=json.dumps(items), text=True, timeout=30, capture_output=True)
    if output.returncode:
        raise RuntimeError((output.returncode, output.stderr[:1000]))
    return list(map(json.loads, output.stdout.splitlines()))


def differences(items):
    reference, native = run(items, True), run(items)
    assert len(items) == len(native) == len(reference)
    for index, (item, ref, got) in enumerate(zip(items, reference, native)):
        assert len(item["keys"]) == len(got) == len(ref)
        for n, (expected, actual) in enumerate(zip(ref, got)):
            if actual != expected:
                field = next(k for k in expected if expected[k] != actual[k])
                key = repr(item["keys"][n])[:40]
                yield f"case {index}, input {n} ({key}), {field}: {repr(actual[field])[:58]} vs Pi {repr(expected[field])[:58]}"
                break


@unittest.skipUnless(VERIFY and upstream(), "Set VAMPYRE_CONTRACT_CHECK and VAMPYRE_REFERENCE_BINARY")
class EditorReference(unittest.TestCase):
    def test_key_sequences_match_pi(self):
        self.assertEqual([], list(differences([dict(s, screen=True) for s in samples()])))

    def test_editor_wrap_scroll_indicators_and_paste_registry(self):
        self.assertEqual([], list(differences([dict(s, screen=True) for s in multiline()])))

    def test_cursor_and_history_after_each_keystroke(self):
        self.assertEqual([], list(differences(list(mixed()))))

    @unittest.skipUnless(sys.platform == "darwin", "Uses the macOS dictionary to segment unspaced text")
    def test_wide_characters_and_page_movement_after_each_keystroke(self):
        self.assertEqual([], list(differences(list(mixed(multilingual=True)))))
