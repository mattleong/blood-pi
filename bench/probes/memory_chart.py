"""Plot post-cleanup RSS for the same inherited workload on two builds."""
import argparse
from html import escape
import math
from pathlib import Path
import statistics
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import compare


def read_trace(source):
    report = compare.load(source)
    settings = report["settings"]
    if settings["suite"] != ["bursts"] or not compare.measured_quiet(source):
        raise ValueError(f"Expected a completed quiet bursts run in {source}")
    case = report["cases"]["vamp"]
    width, n, rows = (settings[k] for k in ("width", "batches", "rows"))
    key = f"pressure.{width}x{n}.{rows}.verified"
    traces = case["observations"]
    if (len(case["samples"]) != len(traces) or len(traces) != settings["repeat"] or
            any(sample[key] != width * n for sample in case["samples"]) or
            any(len(t["batches"]) != n for t in traces)):
        raise ValueError(f"Incomplete observations in {source}")
    data = [[batch["cleanup"]["rss_mb"] for batch in t["batches"]] for t in traces]
    if any(v <= 0 or not math.isfinite(v) for trace in data for v in trace):
        raise ValueError(f"Invalid RSS in {source}")
    return settings, [statistics.median(values) for values in zip(*data)]


def chart(before, after):
    cfg, a = read_trace(before)
    other, b = read_trace(after)
    if cfg != other:
        raise ValueError("Compare runs with matching settings, probe and repeat count")
    n, width, rows = cfg["batches"], cfg["width"], cfg["rows"]
    scale = max(max(a), max(b)) / 5
    unit = 10 ** max(0, math.floor(math.log10(scale)))
    step = math.ceil(scale / unit) * unit
    left, right, top, bottom = 64, 732, 90, 350

    def x(index):
        return left + (right - left) * index / (n - 1)

    def y(value):
        return bottom - (bottom - top) * value / (step * 5)

    title = "Resident memory after each session (MB)"
    note = f"{width:,} agents per session with {rows:,} inherited messages each"
    if cfg["repeat"] > 1:
        note += f' · Median of {cfg["repeat"]} runs'
    desc = f"{note}. After {n:,} sessions, {a[-1]:.2f} MB before and {b[-1]:.2f} MB after."
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 418" role="img" aria-labelledby="title desc">',
           f'<title id="title">{title}</title><desc id="desc">{escape(desc)}</desc>',
           '<rect width="920" height="418" fill="#ffffff"/>',
           '<g font-family="Helvetica Neue,Arial,sans-serif" font-size="15" fill="#455468">',
           f'<text x="24" y="34" font-size="23" font-weight="600" fill="#182132">{title}</text>',
           f'<text x="24" y="60" font-size="16">{escape(note)}</text>']
    for i in range(6):
        at = y(i * step)
        svg += [f'<path d="M{left} {at}H{right}" stroke="#dae0e7"/>',
                f'<text x="{left - 11}" y="{at + 5}" text-anchor="end">{i * step}</text>']
    for i in sorted({0, n - 1, *(n * k // 4 - 1 for k in range(1, 4) if n * k >= 4)}):
        svg.append(f'<text x="{x(i):.2f}" y="377" text-anchor="middle">{i + 1}</text>')
    svg += ['<text x="398" y="403" text-anchor="middle">Completed sessions</text>',
            '<text x="754" y="95" font-weight="600">Final RSS</text>']
    for values, color, label, row in [(a, "#7046ae", "Before", 135), (b, "#007463", "After", 244)]:
        points = " ".join(f"{x(i):.2f},{y(v):.2f}" for i, v in enumerate(values))
        svg += [f'<polyline points="{points}" stroke="{color}" fill="none" stroke-width="3" stroke-linejoin="round"/>',
                f'<circle cx="{right}" cy="{y(values[-1]):.2f}" r="4" fill="{color}"/>',
                f'<path d="M755 {row-6}h20" stroke="{color}" stroke-width="3"/>',
                f'<text x="783" y="{row}">{label}</text>',
                f'<text x="754" y="{row+32}" font-size="22" font-weight="600" fill="{color}">{values[-1]:.2f} MB</text>']
    return "\n".join(svg + ["</g></svg>", ""])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("before", type=Path)
    cli.add_argument("after", type=Path)
    cli.add_argument("--out", type=Path, required=True)
    opt = cli.parse_args()
    opt.out.write_text(chart(opt.before, opt.after), encoding="utf-8")
