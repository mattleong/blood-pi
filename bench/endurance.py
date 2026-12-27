"""Long-running stability checks for a release build. No provider account required."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

from metrics import GOALS, V2, recompute, summary
import conditions
import native
from run import ROOT, host, table
import stability

BATCH = ("lifecycle", "pressure", "branches", "messages", "cancel", "sessions", "output")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", nargs="+", choices=(*BATCH, "all", "soak"), default=["all"],
                        help="all excludes the 24-hour soak, which is explicit")
    parser.add_argument("--quick", action="store_true", help="small fixtures for checking the harness")
    parser.add_argument("--seconds", type=int, help="duration of the idle soak, default 86400 (quick 2)")
    parser.add_argument("--interval", type=int, default=300, help="seconds between idle samples")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--bpi", type=Path, default=ROOT / "bpi")
    parser.add_argument("--driver", type=Path, default=ROOT / "build/bench-native")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--heap", action=argparse.BooleanOptionalAction, default=sys.platform == "darwin",
                        help="live allocation samples via macOS heap(1), default enabled on macOS")
    conditions.add_guard(parser)
    args = parser.parse_args()
    seconds = args.seconds if args.seconds is not None else (2 if args.quick else 86400)
    if min(seconds, args.interval, args.repeat) < 1:
        parser.error("Choose a positive duration, interval and repeat count")
    if args.heap and (sys.platform != "darwin" or not shutil.which("heap")):
        parser.error("--heap requires macOS heap(1). --no-heap only reports resident memory.")
    suite = [*BATCH] if "all" in args.suite else [s for s in BATCH if s in args.suite]
    if "soak" in args.suite:
        suite.append("soak")
    if args.seconds and "soak" not in suite:
        parser.error("--seconds applies only to --suite soak")
    driver = args.driver.resolve()
    binary = args.bpi.resolve()
    case = dict(samples=[])
    if any(s in BATCH for s in suite):
        case["driver_sha256"] = hashlib.sha256(driver.read_bytes()).hexdigest()
    if "soak" in suite:
        case["binary_sha256"] = hashlib.sha256(binary.read_bytes()).hexdigest()
    previous = {}
    if args.baseline:
        previous = recompute(json.loads(args.baseline.read_text())["cases"]["bpi"])
    report = dict(schema=1, machine=host(args.require_quiet), settings=dict(suite=suite, repeat=args.repeat, quick=args.quick,
                  heap=args.heap, soak_seconds=seconds, interval=args.interval),
                  goals=GOALS, v2_goals=V2, cases={"bpi": case}, observations=[])
    if args.baseline:
        report["baseline"] = {"name": args.baseline.name}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    partial = args.out.with_name(args.out.name + ".partial")

    def flush():
        case["metrics"] = summary(case["samples"], previous)
        stage = partial.with_suffix(".writing")
        stage.write_text(json.dumps(report, indent=2) + "\n")
        stage.replace(partial)

    def checkpoint(observation):
        report["observations"].append(dict(repeat=i + 1, **observation))
        flush()

    for i in range(args.repeat):
        values = {}
        case["samples"].append(values)
        for name in suite:
            print(f"Run {i + 1}/{args.repeat} · {name}", file=sys.stderr, flush=True)
            if name == "lifecycle":
                data = native.recovery(driver, 32 if args.quick else 10000, args.heap)
            elif name == "branches":
                data = stability.branches(driver, 4, 128, args.heap) if args.quick else stability.branches(
                    driver, 16, 1024, args.heap)
            elif name == "pressure":
                data = stability.pressure(driver, 3, 2, 64, args.heap) if args.quick else stability.pressure(
                    driver, 64, 8, 1024, args.heap)
            elif name == "messages":
                data = stability.messages(driver, 600 if args.quick else 100000, args.heap)
            elif name == "cancel":
                data = stability.cancellations(driver, 12 if args.quick else 1000)
            elif name == "sessions":
                data = stability.switches(driver, 16 if args.quick else 1000)
            elif name == "output":
                data = stability.output(driver, 2_000_000 if args.quick else 1_000_000_000)
            elif name == "soak":
                data = stability.soak(binary, seconds, args.interval, args.heap, checkpoint)
            values.update(data)
            flush()
    table(report)
    conditions.complete(report, args.out)


if __name__ == "__main__":
    main()
