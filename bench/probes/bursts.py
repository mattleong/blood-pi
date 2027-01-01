"""Track the same host over many inherited sessions, including every cleanup."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import conditions
import metrics
import run
import stability


def series(values, width, batches, rows):
    prefix = f"pressure.{width}x{batches}.{rows}"
    if values[f"{prefix}.verified"] != width * batches:
        raise RuntimeError("Missing or duplicate completions")
    stages = ("parked", "cleanup")
    fields = [key.removeprefix(f"{prefix}.cold.") for key in values if key.startswith(f"{prefix}.cold.")]

    def snapshot(stage):
        return {k: values[f"{prefix}.{stage}.{k}"] for k in fields}

    samples = [{stage: snapshot(f"{stage}.{i}") for stage in stages} for i in range(1, batches + 1)]
    # Keep the entire trajectory, but only compare defined checkpoints across runs.
    summary = {f"{prefix}.verified": width * batches}
    for stage in stages:
        for k in fields:
            column = [sample[stage][k] for sample in samples]
            key = f"{prefix}.{stage}"
            summary[f"{key}.peak.{k}"] = max(column)
            summary[f"{key}.end.{k}"] = column[-1]
            for start in (1, batches // 2):
                summary[f"{key}.since_{start}.delta.{k}"] = column[-1] - column[start - 1]
    return summary, dict(cold=snapshot("cold"), batches=samples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver", type=Path, default=run.ROOT / "build/.optimized/bench-native")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--batches", type=int, default=160)
    parser.add_argument("--width", type=int, default=64)
    parser.add_argument("--rows", type=int, default=1024)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--heap", action=argparse.BooleanOptionalAction, default=sys.platform == "darwin")
    conditions.add_guard(parser)
    args = parser.parse_args()
    if args.batches < 2 or min(args.repeat, args.width, args.rows) < 1:
        parser.error("Use at least two batches and positive counts")
    if args.heap and (sys.platform != "darwin" or not shutil.which("heap")):
        parser.error("--heap requires macOS heap(1)")
    driver = args.driver.resolve(strict=True)
    case = dict(samples=[], observations=[], driver_sha256=hashlib.sha256(driver.read_bytes()).hexdigest())
    settings = dict(suite=["bursts"], repeat=args.repeat, heap=args.heap, batches=args.batches,
                    width=args.width, rows=args.rows, probe_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    report = dict(schema=1, machine=run.host(args.require_quiet), settings=settings, cases={"vamp": case})
    args.out.parent.mkdir(parents=True, exist_ok=True)
    partial = args.out.with_name(args.out.name + ".partial")
    for i in range(args.repeat):
        print(f"Run {i + 1}/{args.repeat} · {args.batches} inherited sessions", flush=True)
        data = stability.pressure(driver, args.width, args.batches, args.rows, args.heap)
        sample, observations = series(data, args.width, args.batches, args.rows)
        case["samples"].append(sample)
        case["observations"].append(observations)
        case["metrics"] = metrics.summary(case["samples"], {})
        stage = partial.with_suffix(".writing")
        stage.write_text(json.dumps(report, indent=2) + "\n")
        stage.replace(partial)
    conditions.complete(report, args.out)


if __name__ == "__main__":
    main()
