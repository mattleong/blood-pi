"""Record benchmark load conditions without inspecting other applications."""
import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

LOADS = ("unrecorded", "quiet", "busy", "gaming", "mixed")


def label(load):
    if load not in LOADS:
        raise ValueError(f"VAMPYRE_BENCH_LOAD must be one of {', '.join(LOADS)}")
    return {"load": load, "provisional": load in ("busy", "gaming", "mixed")}


def add_guard(cli):
    cli.add_argument("--require-quiet", action="store_true",
                     help="check six 5s CPU windows at each end and require >=90%% idle")


def observation(samples=6, seconds=5, threshold=90):
    idle = idle_samples(samples, seconds)
    return dict(idle_pct=idle, seconds_per_sample=seconds, mean_idle_pct=statistics.mean(idle),
                minimum_required=threshold, passed=min(idle) >= threshold)


def capture(require_quiet=False):
    conditions = label(os.environ.get("VAMPYRE_BENCH_LOAD", "unrecorded"))
    if require_quiet:
        if conditions["provisional"]:
            raise SystemExit("A competing load was declared. Wait for it to end and unset VAMPYRE_BENCH_LOAD.")
        print("Checking CPU activity for 30 seconds before measurement", file=sys.stderr, flush=True)
        before = observation()
        if not before["passed"]:
            raise SystemExit(f"Skipped measurement. CPU idle percentages were {before['idle_pct']}")
        # A partial report has no closing window. It stays provisional.
        conditions.update(provisional=True, idle_before=before)
    elif conditions["provisional"]:
        print(f"Provisional measurements under load ({conditions['load']})", file=sys.stderr)
    if hasattr(os, "getloadavg"):
        conditions["load_average"] = os.getloadavg()
    return conditions


def partial_path(output):
    return output.with_name(output.name + ".partial")


def checkpoint(report, output):
    """Publish a whole snapshot without truncating the previous one."""
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = partial_path(output)
    pending = partial.with_suffix(".writing")
    pending.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    pending.replace(partial)


def complete(report, output):
    """Publish a complete result, preserving measurements even on a busy finish."""
    machine = report["machine"]
    guarded = "idle_before" in machine
    if guarded:
        print("Checking CPU activity for 30 seconds after measurement", file=sys.stderr, flush=True)
        after = observation()
        machine.update(idle_after=after, **label("quiet" if after["passed"] else "mixed"))
    if output:
        if guarded:
            checkpoint(report, output)
        partial_path(output).replace(output)
    if guarded and machine["provisional"]:
        raise SystemExit(f"Results are provisional. Closing CPU idle percentages were {after['idle_pct']}")


def mark(path, load):
    """Tag a completed measurement if competing activity was identified later."""
    if path.suffix != ".json":
        raise ValueError(f"Only completed JSON reports can be tagged: {path.name}")
    doc = json.loads(path.read_text())
    if doc.get("schema") != 1 or "machine" not in doc or "cases" not in doc:
        raise ValueError(f"Unknown benchmark schema: {path.name}")
    doc["machine"].update(label(load))
    temp = path.with_suffix(".tagging")
    temp.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    temp.replace(path)


def ticks():
    fields = [int(n) for n in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
    return sum(fields), fields[3] + fields[4]


def idle_samples(count, seconds):
    if sys.platform == "darwin":
        # Discard the first row, which covers the entire time since boot.
        output = subprocess.check_output(["iostat", "-n", "0", "-c", str(count + 1), "-w", str(seconds)],
                                         text=True, env={**os.environ, "LC_ALL": "C"})
        values = [int(line.split()[2]) for line in output.splitlines()
                  if line.strip() and line.split()[0].isdigit()]
        if len(values) != count + 1:
            raise ValueError("Unexpected iostat output")
        return values[1:]
    if sys.platform.startswith("linux"):
        samples = []
        first = ticks()
        for _ in range(count):
            time.sleep(seconds)
            last = ticks()
            samples.append(round(100 * (last[1] - first[1]) / (last[0] - first[0]), 1))
            first = last
        return samples
    raise RuntimeError("Automatic idle samples require macOS or Linux")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--mark", choices=("gaming", "busy", "mixed"), help="flag completed results as provisional")
    cli.add_argument("reports", nargs="*", type=Path)
    cli.add_argument("--samples", type=int, default=6)
    cli.add_argument("--seconds", type=int, default=5)
    cli.add_argument("--min-idle", type=float, default=90)
    opt = cli.parse_args()
    if opt.mark:
        if not opt.reports:
            cli.error("--mark requires at least one completed benchmark file")
        for path in opt.reports:
            mark(path, opt.mark)
        return
    if opt.reports:
        cli.error("Use --mark to tag completed reports")
    if min(opt.samples, opt.seconds) < 1 or not 0 < opt.min_idle <= 100:
        cli.error("Use positive intervals, sample counts and an idle percentage through 100")
    stats = observation(opt.samples, opt.seconds, opt.min_idle)
    print(json.dumps(stats))
    sys.exit(0 if stats["passed"] else 1)


if __name__ == "__main__":
    main()
