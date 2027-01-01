#!/usr/bin/env python3
"""Drive disposable Rex terminals against the checkout's local VAMP fixtures."""
import argparse
import base64
from contextlib import contextmanager
import hashlib
import html
import itertools
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "tests"))
from compare import gallery
from scenarios import SCENARIOS, prepare, run_scenario
from terminal import CONTROL

REX = "/Applications/Rex.app/Contents/Helpers/Rex Server.rex/Contents/MacOS/rex"
THEMES = ("system", "light", "dark", "blood", "cosmic", "minimal")
LAYOUTS = ("rounded", "columns", "side", "single")
SIZES = {"narrow": (38, 24), "portrait": (38, 44), "standard": (80, 24),
         "desktop": (104, 28), "ultrawide": (180, 48)}
# Stable names for the paired captures shared in chat. Preserve 'narrow'
# for existing manifests and avoid duplicating the 38×24 case in all.
SIZES["mobile"] = SIZES["narrow"]


def cases(args):
    def selected(value, options):
        return options if value == "all" else [value]

    if args.scenario == "gallery":
        # Vary one axis at a time so the default review is short and comparable.
        for theme in THEMES:
            yield "overview", theme, "rounded", "standard"
        for layout in LAYOUTS[1:]:
            yield "overview", "system", layout, "standard"
        for size in SIZES:
            if size not in ("standard", "mobile"):
                yield "overview", "system", "rounded", size
    else:
        if args.size == "pair":
            sizes = ("mobile", "desktop")
        elif args.size == "all":
            sizes = [size for size in SIZES if size != "mobile"]
        else:
            sizes = (args.size,)
        yield from itertools.product(selected(args.scenario, SCENARIOS),
                                     selected(args.theme, THEMES), selected(args.layout, LAYOUTS),
                                     sizes)


def colors(theme):
    return ("#232734", "#fafbfd") if theme == "light" else ("#e0e5ef", "#11151e")


def align_wide_text(source):
    """Keep wide text in its two Rex cells when WebKit falls back to a narrower font."""
    def align(match):
        raw = match.group()
        if raw.startswith("<"):
            return raw  # Preserve markup, including links and their attributes.
        glyph = html.unescape(raw)
        # Leave joined emoji and combining marks to the text shaper.
        if (len(glyph) == 1 and unicodedata.category(glyph)[0] in "LNP" and
                unicodedata.east_asian_width(glyph) in ("W", "F")):
            return f'<span class="wide">{raw}</span>'
        return raw

    return re.sub(r"<[^>]*>|&#(?:[0-9]+|[xX][0-9A-Fa-f]+);|[^\x00-\x7f]", align, source)


def document(source, theme, images=""):
    fg, bg = colors(theme)
    return f"""<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
<style>
body {{margin:20px 24px;background:{bg};color:{fg}}}
div {{font-family:'OpenMono Nerd',Menlo,monospace!important;font-size:20px;
     line-height:24px;font-variant-ligatures:none}}
/* Rex exports SGR 7 as a CSS filter. On a transparent inline element
   that inverts only the glyphs. Swap the default terminal colors instead. */
div[style="display: inline;filter: invert(100%);"] {{
    filter:none!important;color:{bg};background:{fg}
}}
a {{color:inherit}}
.wide {{display:inline-block;width:24px;text-align:center}}
img {{position:absolute;object-fit:contain}}
</style>{align_wide_text(source)}{images}"""


def screen_text(source):
    text = html.unescape(re.sub(r"<[^>]*>", "", source))
    return "\n".join(line.rstrip() for line in text.splitlines()).rstrip() + "\n"


def verify_avatar_row(transcript, screen, y):
    # Fullscreen vamp paints the complete row with CUP + EL. The log and
    # Rex can lag one another even after a synchronized write finishes.
    # Compare the whole header, not just the two reserved spaces: on a
    # phone the line *below* the avatar has an empty gutter too.
    prefix = f"\x1b[{y + 1};1H\x1b[2K".encode()
    start = transcript.rfind(prefix)
    rows = screen.splitlines()
    if start < 0 or y >= len(rows):
        raise RuntimeError(f"Missing avatar row {y + 1}")
    start += len(prefix)
    end = re.compile(rb"\x1b(?:\[\d+;\d+H|_G|\[\?)").search(transcript, start)
    row = CONTROL.sub(b"", transcript[start:end.start() if end else None]).decode().rstrip()
    if rows[y] != row:
        raise RuntimeError(f"Rex and Kitty disagree on avatar row {y + 1}")


def kitty_images(transcript, expected, screen=None):
    """Rex HTML omits Kitty graphics. Replay vamp's PNG and placement records only."""
    payloads, placements = {}, {}
    position = transfer = None
    packets = rb"\x1b\[(\d+);(\d+)H|\x1b_G([^\x1b]*)\x1b\\"
    for y, x, packet in re.findall(packets, transcript):
        if y:
            position = (int(x) - 1, int(y) - 1)
            continue
        header, _, data = packet.decode("ascii").partition(";")
        fields = dict(pair.split("=", 1) for pair in header.split(","))
        action, image = fields.get("a"), fields.get("i")
        key = (image, fields.get("p"))
        if action == "t":
            transfer = image
            payloads[transfer] = bytearray()
        if data and transfer:
            payloads[transfer].extend(base64.b64decode(data, validate=True))
            if fields.get("m") == "0":
                transfer = None
        elif action == "p":
            if "x" in fields or not position:
                raise ValueError("Unsupported clipped or unpositioned Kitty image")
            placements[key] = (*position, int(fields["c"]), int(fields["r"]))
        elif action == "d" and fields.get("d") == "i":
            placements.pop(key, None)
        elif action == "d" and fields.get("d") == "I":
            placements = {k: v for k, v in placements.items() if k[0] != image}
    complete = bool(placements) if expected is None else len(placements) == expected
    if transfer or not complete:
        raise RuntimeError(f"Expected {expected} complete Kitty placements, found {len(placements)}")
    tags = []
    for (image, _), (x, y, width, height) in placements.items():
        if screen is not None and (width, height) == (2, 1):
            verify_avatar_row(transcript, screen, y)
        encoded = base64.b64encode(payloads[image]).decode("ascii")
        tags.append(f'<img alt="Attachment" src="data:image/png;base64,{encoded}" '
                    f'style="left:{24+x*12}px;top:{20+y*24}px;width:{width*12}px;height:{height*24}px">')
    return "".join(tags)


def synchronized_capture(transcript, capture, marker, expected, timeout=5):
    """Bracket the Rex snapshot with the same complete, append-only PTY paint."""
    deadline = time.monotonic() + timeout
    while True:
        before = transcript.stat().st_size
        source = capture()
        data = transcript.read_bytes()
        try:
            if len(data) != before:
                raise RuntimeError("Terminal changed during Rex capture")
            if not 0 <= data.rfind(b"\x1b[?2026h") < data.rfind(b"\x1b[?2026l"):
                raise RuntimeError("Incomplete terminal paint")
            screen = screen_text(source)
            if marker not in screen:
                raise RuntimeError(f"{marker!r} disappeared during capture")
            return source, kitty_images(data, expected, screen)
        except RuntimeError:
            if time.monotonic() >= deadline:
                raise
            # Discard BOTH halves. Never overlay later Kitty coordinates
            # on a cached HTML frame, even if the marker is still present.
            time.sleep(.025)


class Terminal:
    def __init__(self, args, case, renderer):
        self.rex, self.renderer, self.output = args.rex, renderer, args.out
        self.scenario, self.theme, layout, size = case
        self.cols, self.rows = SIZES[size]
        self.prefix = "-".join(case)
        self.frames = []

    def call(self, *args):
        return subprocess.run([self.rex, *args], stdout=subprocess.PIPE, text=True,
                              check=True, timeout=15).stdout

    def control(self, method, **kwargs):
        return json.loads(self.call("block", "call", "-b", self.block, method, json.dumps(kwargs)) or "{}")

    @contextmanager
    def launch(self, binary, h):
        env = {k: h.env[k] for k in ("HOME", "VAMPYRE_AGENT_DIR", "VAMPYRE_OFFLINE", "TMPDIR")}
        env.update(PATH="/usr/bin:/bin", TERM="xterm-256color", COLORTERM="truecolor",
                   LANG="en_US.UTF-8", TERM_PROGRAM="Rex")
        if self.scenario == "feedback":
            clipboard = h.dir / "clipboard"
            clipboard.mkdir()
            for name in ("pbcopy", "wl-copy"):
                stub = clipboard / name
                stub.write_text('#!/bin/sh\n/bin/cat > "$HOME/copied"\n')
                stub.chmod(0o700)
            env.update(PATH=f"{clipboard}:/bin", WAYLAND_DISPLAY="fixture", VAMPYRE_CLIPBOARD_OSC52="0")
        session = ["--session", h.directory / "Review retry logic.jsonl"] if self.scenario == "drafts" else ["--no-session"]
        command = [binary, "--model", "lab/demo", *session, "--offline", "--approve"]
        if self.scenario in ("attachments", "agents", "activity", "compare", "lanes", "bubbles", "handoff"):
            env["VAMPYRE_IMAGE_PROTOCOL"] = "kitty"
            self.transcript = h.dir / "terminal.log"
            # Set the nested PTY's grid AND pixel dimensions. Updating just
            # rows and columns leaves stale pixel counts from the outer PTY.
            command = ["/usr/bin/script", "-q", "-t", "0", self.transcript, sys.executable, "-c",
                       "import fcntl,os,struct,sys,termios; w,h=map(int,sys.argv[1:3]); "
                       "fcntl.ioctl(0,termios.TIOCSWINSZ,struct.pack('HHHH',h,w,w*12,h*24)); "
                       "os.execv(sys.argv[3],sys.argv[3:])",
                       str(self.cols), str(self.rows), *command]

        created = json.loads(self.call(
            "new", "vamp-visual-" + secrets.token_hex(5), "--cwd", h.cwd, "--shell=none", "--json",
            "--", "/bin/sh", "-c", 'exec /usr/bin/env -i REX_BLOCK="$REX_BLOCK" "$@"', "vamp",
            *(f"{k}={v}" for k, v in env.items()), *command))
        try:
            self.block = created["initial_windows"][0]["block_ids"][0]
            self.control("resize", columns=self.cols, rows=self.rows, cell_width_px=12, cell_height_px=24)
            actual = self.control("size")
            if (actual["columns"], actual["rows"]) != (self.cols, self.rows):
                raise RuntimeError("Rex did not apply the requested terminal size")
            self.wait("demo")
            self.palette()
            yield
        finally:
            h.release.set()
            self.call("kill", created["session_id"])

    def palette(self):
        fg, bg = colors(self.theme)
        self.send(f"\x1b]10;{fg}\x07\x1b]11;{bg}\x07")

    def send(self, text):
        self.call("send", "-b", self.block, "--", text)

    def key(self, key):
        self.call("send-key", "-b", self.block, key)

    def screen(self):
        return self.call("capture", "-b", self.block, "--trim")

    def wait(self, marker, *, absent=False):
        end = time.monotonic() + 10
        while True:
            screen = self.screen()
            if (marker in screen) != absent:
                return screen
            if time.monotonic() > end:
                raise RuntimeError(f"{self.prefix} timed out waiting for {marker!r}, absent={absent}\n{screen}")
            time.sleep(0.08)

    def row(self, marker):
        return next(i for i, line in enumerate(self.wait(marker).splitlines(), 1) if marker in line)

    def update_picture(self, key):
        # Toggling change outlines can leave the *text* of the toolbar
        # identical. Wait for the next completed image placement instead.
        start = self.transcript.stat().st_size
        self.send(key)
        end = time.monotonic() + 10
        while time.monotonic() < end:
            with self.transcript.open("rb") as stream:
                stream.seek(start)
                data = stream.read()
            if data.rfind(b"\x1b[?2026l") > data.rfind(b"\x1b_Ga=p,") >= 0:
                return
            time.sleep(.025)
        raise RuntimeError(f"{self.prefix} did not finish updating the picture")

    def motion(self, marker):
        # Cache first, render afterwards. Snapshotting in WebKit while a lap
        # is in progress would lose frames on the short vertical edges.
        started = time.monotonic()
        captures = []
        while time.monotonic() - started < 2:
            source = self.call("capture", "-b", self.block, "--format=html")
            now = time.monotonic()
            if marker not in html.unescape(re.sub(r"<[^>]*>", "", source)):
                continue
            if not captures or source != captures[-1][1]:
                captures.append((now, source))
            if now - captures[0][0] > 1.05:
                break
        if not captures or (len(captures) < 3 and "-rounded-" in self.prefix):
            raise RuntimeError("Did not observe the composer moving")
        for i, (when, source) in enumerate(captures):
            self.save(f"{i:02}-{round((when-captures[0][0])*1000):04}", marker, source)

    def snap(self, label, marker, *, pictures=0):
        self.wait(marker)

        def capture():
            return self.call("capture", "-b", self.block, "--format=html")

        if hasattr(self, "transcript"):
            source, images = synchronized_capture(self.transcript, capture, marker, pictures)
            return self.save(label, marker, source, images)
        return self.save(label, marker, capture())

    def save(self, label, marker, source, images=""):
        stem = self.output / f"{self.prefix}-{label}"
        # Derive the text from this same frame, even when a live clock is changing.
        screen = screen_text(source)
        if marker not in screen:
            raise RuntimeError(f"{marker!r} disappeared during capture")
        stem.with_suffix(".txt").write_text(screen)
        stem.with_suffix(".html").write_text(document(source, self.theme, images))
        subprocess.run([self.renderer, stem, str(self.cols), str(self.rows)], check=True, timeout=15)
        self.frames.append(stem.name)
        print(stem.with_suffix(".png"), flush=True)
        return stem.with_suffix(".png")


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", default="chat", choices=(*SCENARIOS, "all", "gallery"))
    parser.add_argument("--theme", default="system", choices=(*THEMES, "all"))
    parser.add_argument("--layout", default="rounded", choices=(*LAYOUTS, "all"))
    parser.add_argument("--size", default="standard", choices=(*SIZES, "pair", "all"))
    parser.add_argument("--binary", type=Path, default=ROOT / "vamp")
    parser.add_argument("--rex", default=shutil.which("rex") or REX)
    parser.add_argument("--out", type=Path, help="new or empty directory for this run")
    parser.add_argument("--list", action="store_true", help="print planned cases without running Rex")
    args = parser.parse_args()
    if args.scenario == "gallery" and (args.theme, args.layout, args.size) != ("system", "rounded", "standard"):
        parser.error("gallery uses a fixed matrix, use overview to select specific variants")
    if args.list:
        for case in cases(args):
            print("-".join(case))
        sys.exit()
    args.binary = args.binary.resolve()
    for program in (args.binary, args.rex, "swiftc"):
        if not shutil.which(str(program)):
            parser.error(f"missing executable {program}")
    if not args.out:
        args.out = ROOT / "build" / "visual-testing" / (time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2))
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    if any(args.out.iterdir()):
        parser.error(f"refusing to mix captures in {args.out}")
    return args


def main():
    args = arguments()
    plan = list(cases(args))
    report = {"binary": str(args.binary), "sha256": hashlib.sha256(args.binary.read_bytes()).hexdigest(),
              "sizes": SIZES, "cases": plan, "frames": [], "complete": False}
    manifest = args.out / "manifest.json"
    manifest.write_text(json.dumps(report, indent=2))
    with tempfile.TemporaryDirectory(prefix="vamp-render-") as tmp:
        renderer = Path(tmp) / "render"
        subprocess.run(["swiftc", HERE / "render.swift", "-o", renderer], check=True, timeout=120)
        for case in plan:
            term = Terminal(args, case, renderer)
            with prepare(*case[:3]) as h:
                with term.launch(args.binary, h):
                    run_scenario(term, h)
            report["frames"].extend(term.frames)
            manifest.write_text(json.dumps(report, indent=2))
    if hashlib.sha256(args.binary.read_bytes()).hexdigest() != report["sha256"]:
        raise RuntimeError("The binary changed during capture. Repeat with a stable build.")
    report["complete"] = True
    manifest.write_text(json.dumps(report, indent=2))
    gallery(args.out / "index.html", args.out)


if __name__ == "__main__":
    # Let context managers release the mock streams and dispose of the Rex session.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    main()
