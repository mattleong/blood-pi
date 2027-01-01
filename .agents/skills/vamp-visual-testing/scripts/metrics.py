#!/usr/bin/env python3
"""Inspect one local capture or compare BEFORE AFTER. Add --json for per-frame evidence.

Use --anchor 'Enter select' to track exact text across states. Positions are
[row, column] starting at 1. Only missing, malformed or inconsistent input
fails. Review apparent shifts, ellipses and contrast in the PNGs.
"""
import argparse
from collections import Counter
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import unicodedata

from compare import read


# The lab/demo model and the editor drafts belong to the offline scenarios.
# Restrict draft checks to states where the input is meant to be visible.
DRAFT = "Add a test for a timeout."
DRAFTS = {
    "overview": (DRAFT, {"tools"}),
    "drafts": (DRAFT, {"restored"}),
    "long": ("Add tests for both cases.", {"turns"}),
    "suggest": ("Check 界 @se", {"paths"}),
    "chat": (DRAFT, {"tools", "tool-focus", "expanded", "browse", "selection", "hover", "notification", "navigation", "more"}),
    "recovery": (DRAFT, {"error", "alternative", "more", "recovered"}),
    "attachments": ("Review this screenshot.", {"thumbnail", "preview", "dismissed", "keyboard"}),
}
CONTEXT = re.compile(r"\b(?:ctx|Context) +(?:[─━╸╺]+ +)?(?:\d+%|\?)|\b\d+% used\b")
HINT = re.compile(r"(?:Enter|Esc|Tab|(?:Ctrl|Alt|Option)\+\w|j/k|h/l|gg/G|↑↓|\?) +[a-z][a-z /-]*")


def cells(text):
    """Rex cell estimate. Skip controls, emoji runs and joiners rather than guessing."""
    width = 0
    for char in text:
        kind = unicodedata.category(char)
        if kind in {"Cc", "Cf", "Cn", "Cs"} or ord(char) >= 0x1F000 or char in "\ufe0e\ufe0f":
            return None
        if kind not in {"Mn", "Me"}:
            width += 2 if unicodedata.east_asian_width(char) in "WF" else 1
    return width


def luminance(value):
    """Relative luminance of the opaque hex and rgb() colors emitted by capture.py."""
    if re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        rgb = bytes.fromhex(value[1:])
    elif re.fullmatch(r"rgb\(\d+, *\d+, *\d+\)", value):
        rgb = list(map(int, value[4:-1].split(",")))
        if max(rgb) > 255:
            return None
    else:
        return None
    channels = (v / 255 for v in rgb)
    linear = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in channels)
    return sum(x * y for x, y in zip(linear, (0.2126, 0.7152, 0.0722)))


def colors(style, parent=("", "")):
    pairs = (part.split(":", 1) for part in style.split(";") if ":" in part)
    css = {k.strip(): v.strip() for k, v in pairs}
    if parent is None or css.keys() & {"filter", "opacity", "background-image"}:
        return None
    return css.get("color", parent[0]), css.get("background-color", css.get("background", parent[1]))


class Screen(HTMLParser):
    """Read the Rex preformatted div only. No WebKit, external CSS or image decoding."""

    def __init__(self, source):
        super().__init__()
        head, _, content = source.partition("</style>")
        body = re.search(r"body\s*\{([^}]*)\}", head)
        self.stack = [colors(body.group(1) if body else "")]
        self.parts = []
        self.row = 1
        self.minimum = None
        self.skipped = set()
        self.feed(content)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag in ("div", "span", "a"):
            self.stack.append(colors(dict(attrs).get("style") or "", self.stack[-1]))

    def handle_endtag(self, tag):
        if tag in ("div", "span", "a"):
            self.stack.pop()

    def handle_data(self, data):
        if len(self.stack) == 1:
            return
        self.parts.append(data)
        pair = self.stack[-1]
        for index, line in enumerate(data.split("\n")):
            self.row += int(index > 0)
            if not any(c.isalnum() for c in line):
                continue  # Rules, icons, cursor blanks and images are not text labels.
            fg, bg = map(luminance, pair or ("", ""))
            if fg is None or bg is None:
                self.skipped.add(self.row)
                continue
            ratio = (max(fg, bg) + 0.05) / (min(fg, bg) + 0.05)
            if self.minimum is None or ratio < self.minimum["ratio"]:
                self.minimum = dict(ratio=ratio, row=self.row, foreground=pair[0], background=pair[1])


def positions(rows, pattern):
    for row, line in rows:
        for match in re.finditer(pattern, line):
            col = cells(line[:match.start()])
            yield [row, col + 1 if col is not None else None]


def measure(folder, name, scenario, state, size, anchors):
    lines = (folder / f"{name}.txt").read_text().splitlines()
    screen = Screen((folder / f"{name}.html").read_text())
    rendered = "".join(screen.parts).rstrip().splitlines()
    if not rendered or [line.rstrip() for line in rendered] != lines or len(screen.stack) != 1:
        raise ValueError(f"{name} has empty or inconsistent HTML and text")

    def rows(predicate):
        return [i for i, line in enumerate(lines, 1) if predicate(line)]

    # Limit the search to the bottom five rows used by the fixture editor and status fields.
    height = size[1] if size else len(lines)
    footer = list(enumerate(lines, 1))[max(0, height - 5):height]

    def locate(pattern):
        return next(positions(reversed(footer), pattern), None)

    draft, states = DRAFTS.get(scenario, ("", ()))
    # A reader replaces the editable prompt with a folded preview. Match
    # its complete rail at the foot of the screen, never quoted history.
    parked = None
    if state in states and len(lines) >= 2 and lines[-1].startswith("╰"):
        border = re.fullmatch(r"╭─ Draft  ?(" + re.escape(draft) + r") ─*╮", lines[-2])
        if border:
            parked = [len(lines) - 1, border.start(1) + 1]
    hints = Counter(part.strip() for line in lines for part in line.split(" · ")
                    if HINT.fullmatch(part.strip()))
    return dict(
        anchors={key: list(positions(enumerate(lines, 1), re.escape(key))) for key in anchors},
        provider=locate(r"(?<![\w-])lab(?![\w-])"), model=locate(r"(?<![\w-])demo(?![\w-])"),
        context=locate(CONTEXT), draft_expected=state in states,
        draft=locate(r"(?<=› )" + re.escape(draft)) if state in states and not parked else None,
        parked_draft=parked,
        ellipsis_rows=rows(lambda line: "…" in line.replace("/…/", "/")),
        path_elision_rows=rows(lambda line: "/…/" in line),
        repeated_hints=sorted(key for key, count in hints.items() if count > 1),
        wide_rows=rows(lambda line: (cells(line) or 0) > size[0]) if size else None,
        unchecked_width_rows=rows(lambda line: cells(line) is None) if size else None,
        excess_rows=max(0, len(lines) - height) if size else None,
        weakest_text=screen.minimum, unchecked_contrast_rows=sorted(screen.skipped),
    )


def inspect(folder, anchors=()):
    data = read(folder)
    if data["complete"] is not True or not isinstance(data["sha256"], str):
        raise ValueError(f"Invalid manifest in {folder}")
    cases = {}
    for case in data["cases"]:
        if not (isinstance(case, list) and len(case) == 4
                and all(isinstance(x, str) and x for x in case)):
            raise ValueError(f"Invalid case {case!r}")
        prefix = "-".join(case) + "-"
        if prefix in cases:
            raise ValueError(f"Duplicate case {prefix}")
        cases[prefix] = case
    frames = {}
    covered = set()
    for name in data["frames"]:
        prefixes = [p for p in cases if name.startswith(p) and name != p]
        if len(prefixes) != 1 or name in frames:
            raise ValueError(f"Duplicate or unmatched frame {name}")
        prefix, = prefixes
        covered.add(prefix)
        case = cases[prefix]
        state = name[len(prefix):]
        size = None  # Legacy captures lack grid sizes.
        if "sizes" in data:
            size = data["sizes"][case[3]]
            if not (isinstance(size, list) and len(size) == 2
                    and all(type(v) is int and v > 0 for v in size)):
                raise ValueError(f"Invalid grid for {name}")
        frames[name] = dict(case=case, state=state, grid=size,
                            **measure(folder, name, case[0], state, size, anchors))
    if missing := cases.keys() - covered:
        raise ValueError(f"Cases without frames {sorted(missing)}")
    return dict(sha256=data["sha256"], cases=len(cases), frames=frames)


def compare(before, after):
    old, new = before["frames"], after["frames"]
    changes, unmatched = {}, []
    for name in sorted(old.keys() & new.keys()):
        a, b = old[name], new[name]
        if any(a[k] != b[k] for k in ("case", "state", "grid")):
            unmatched.append(name)
            continue
        diff = {k: [a[k], b[k]] for k in a if a[k] != b[k]}
        if diff:
            changes[name] = diff
    return dict(matched=len(old.keys() & new.keys()) - len(unmatched),
                removed=sorted(old.keys() - new.keys()), added=sorted(new.keys() - old.keys()),
                incompatible=unmatched, changes=changes)


def describe(report):
    frames = report["frames"]
    print(f'{report["sha256"][:12]}  {report["cases"]} cases, {len(frames)} frames')
    if any(f["grid"] is None for f in frames.values()):
        print("  missing grid dimensions, width and height unchecked")
    for key in ("provider", "model", "context", "draft"):
        eligible = [f for f in frames.values() if key != "draft" or f["draft_expected"]]
        label = "context indicator (including ?)" if key == "context" else key
        if eligible:
            visible = sum(bool(f[key]) for f in eligible)
            folded = sum(bool(f["parked_draft"]) for f in eligible) if key == "draft" else 0
            note = f" ({folded} folded)" if folded else ""
            print(f"  {label} visible {visible + folded}/{len(eligible)}{note}")
    contrast = [(f["weakest_text"]["ratio"], name, f["weakest_text"]["row"])
                for name, f in frames.items() if f["weakest_text"]]
    print(f"  measured text contrast in {len(contrast)} frames")
    if contrast:
        ratio, name, row = min(contrast)
        print(f"  minimum {ratio:.2f}:1 in {name} row {row}")
    drafts = {}
    for name, frame in frames.items():
        notes = [f"{k}={frame[k]}" for k in ("wide_rows", "excess_rows", "ellipsis_rows",
                                             "repeated_hints", "unchecked_width_rows",
                                             "unchecked_contrast_rows") if frame[k]]
        notes.extend(f"{key!r}={value}" for key, value in frame["anchors"].items() if value)
        missing = [key for key in ("provider", "model", "context") if not frame[key]]
        if missing:
            notes.append(f'no footer match for {", ".join(missing)}')
        if frame["draft_expected"] and not frame["parked_draft"]:
            if not frame["draft"]:
                notes.append("draft not visible")
            elif frame["draft"] != drafts.setdefault(tuple(frame["case"]), frame["draft"]):
                notes.append(f'draft moved to {frame["draft"]}')
        if notes:
            print(f'  {name}  {", ".join(notes)}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path, nargs="?")
    parser.add_argument("--anchor", action="append", default=[], help="track a literal, repeatable")
    parser.add_argument("--json", action="store_true", help="print evidence and before/after values")
    args = parser.parse_args()
    if any(not key.strip() or "\n" in key or "\r" in key for key in args.anchor):
        parser.error("use nonempty single-line anchors")
    try:
        result = {"before": inspect(args.before, args.anchor)}
        if args.after:
            result["after"] = inspect(args.after, args.anchor)
            result["comparison"] = compare(result["before"], result["after"])
    except (ValueError, OSError, KeyError, TypeError, IndexError) as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    describe(result["before"])
    if args.after:
        describe(result["after"])
        delta = result["comparison"]
        print(f'{delta["matched"]} matched, {len(delta["changes"])} with changed measurements')
        for key in ("removed", "added", "incompatible"):
            if delta[key]:
                print(f'  {key}  {", ".join(delta[key])}')
        for name, fields in delta["changes"].items():
            print(f'  {name}  {", ".join(fields)}')


if __name__ == "__main__":
    main()
