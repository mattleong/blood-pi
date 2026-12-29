#!/usr/bin/env python3
"""Create an offline gallery or pair two BPI captures by scenario, settings and state."""
import argparse
from difflib import unified_diff
from html import escape
import json
import os
from pathlib import Path
import re
from urllib.parse import quote


PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'">
<title>Blood Pi visual review</title>
<style>
body {background:#11151e;color:#e0e5ef;font:16px system-ui;margin:3vw auto;width:94%;max-width:1800px}
h1 {letter-spacing:-.04em} h2 {font-size:18px;color:#dac3ff;overflow-wrap:anywhere}
p,summary {color:#abbad1} summary {cursor:pointer} section {border-top:1px solid #364057;margin:32px auto}
article {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,480px),1fr));gap:20px}
figure {margin:0;min-width:0} img {display:block;width:100%;margin:10px 0;border:1px solid #364057;border-radius:8px}
pre {overflow:auto} code {color:#83caff} figcaption {font-size:14px}
</style><h1>Blood Pi <span style="color:#f49bb5">/</span> Visual review</h1>
"""


def read(folder):
    data = json.loads((folder / "manifest.json").read_text())
    if not data["complete"] or not data["frames"]:
        raise ValueError(f"Incomplete run in {folder}")
    for name in data["frames"]:
        if not re.fullmatch("[a-z0-9-]+", name):
            raise ValueError("Unexpected frame name")
        for ext in (".txt", ".png"):
            if not (folder / (name + ext)).is_file():
                raise FileNotFoundError(folder / (name + ext))
    return data


def gallery(output, after, before=None):
    runs = [("Before", before, read(before)), ("After", after, read(after))] if before else [
        ("Capture", after, read(after))]
    names = dict.fromkeys(name for _, _, data in runs for name in data["frames"])
    parts = [PAGE, f"<p>{len(names)} screens · Select an image to inspect it at full size.</p>"]
    for name in names:
        parts.append(f"<section><h2>{name.replace('-', ' · ')}</h2><article>")
        texts, images = [], []
        for label, folder, data in runs:
            digest = escape(data["sha256"][:12])
            parts.append(f"<figure><figcaption>{label} &nbsp; <code>{digest}</code></figcaption>")
            if name in data["frames"]:
                image = folder / f"{name}.png"
                src = quote(os.path.relpath(image, output.parent))
                parts.append(f'<a href="{src}"><img loading="lazy" alt="{label} {name}" src="{src}"></a>')
                texts.append((folder / f"{name}.txt").read_text().splitlines(keepends=True))
                images.append(image)
            else:
                parts.append("<p>Missing from this run</p>")
            parts.append("</figure>")
        parts.append("</article>")
        if len(images) == 2:
            match = images[0].read_bytes() == images[1].read_bytes()
            parts.append("<p>Identical PNG files</p>" if match else "<p>PNG files differ</p>")
            if texts[0] != texts[1]:
                diff = "".join(unified_diff(*texts, fromfile="before", tofile="after"))
                parts.append(f"<details><summary>Terminal text changes</summary><pre>{escape(diff)}</pre></details>")
        parts.append("</section>")
    with output.open("x") as stream:
        stream.write("\n".join(parts) + "\n</html>\n")
    print(output.resolve(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--out", type=Path, help="new HTML file, defaults to comparison.html in AFTER")
    args = parser.parse_args()
    gallery(args.out or args.after / "comparison.html", args.after, args.before)
