"""Distinguish per-message growth from retained state across session changes."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time

# Share the release suite's local provider, receipts and CPU guards. This
# optional diagnostic is fingerprinted separately from the training inputs.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import conditions
import metrics
import native
import run
import stability
from processes import threads


def exchange(parent, count):
    receipt = parent.call("messages", count=count)
    native.verify(receipt["received"] == count, "incomplete mailbox delivery")


def finish(parent, pending):
    parent.reply(next(iter(pending)))
    parent.wait(pending)
    parent.reset()


def retention(driver, batches, batch_size, switches, heap):
    result = {}

    def record(pid, name):
        snapshot = stability.census(pid, heap)
        native.verify(snapshot.pop("processes") == 1, "unexpected helper process")
        snapshot.pop("cpu_ns")
        snapshot["threads"] = threads(pid)
        snapshot["fds"] = sum(stability.stable_descriptors(pid).values())
        result.update({f"{name}.{k}": v for k, v in snapshot.items()})
        return snapshot

    # Do not replace this child between observations. Its mailbox is fully
    # drained after every batch, including the short warmup.
    with native.driver(driver) as parent:
        pid = parent.child.pid
        pending = parent.idle(1)
        exchange(parent, 120)
        first = record(pid, "mail.warm")
        for i in range(1, batches + 1):
            exchange(parent, batch_size)
            last = record(pid, f"mail.after.{i * batch_size}")
        result.update(stability.delta(f"mail.{batches * batch_size}", first, last))
        finish(parent, pending)

    # Repeat session changes with no child, a completed assignment, and a
    # waiting child that exchanges messages. Start each mode in a new host.
    for mode in ("empty", "fresh", "waiting"):
        with native.driver(driver) as parent:
            pid = parent.child.pid
            ids = set()
            prefix = f"rotation.{mode}"
            record(pid, prefix + ".cold")
            for i in range(1, switches + 1):
                if mode == "fresh":
                    _, pending = parent.start(1)
                    parent.wait(pending)
                    parent.reset()
                elif mode == "waiting":
                    pending = parent.idle(1)
                    exchange(parent, 120)
                    finish(parent, pending)
                session = parent.call("new-session")["id"]
                native.verify(session and session not in ids, "missing or reused session")
                ids.add(session)
                if i & (i - 1) == 0 or i == switches:
                    time.sleep(.05)
                    native.verify(not parent.call("snapshot"), "old session still visible")
                    last = record(pid, f"{prefix}.after.{i}")
                    if i == 32:
                        warm = last
            if switches > 32:
                result.update(stability.delta(f"{prefix}.{switches}.since_32", warm, last))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver", type=Path, default=run.ROOT / "build/.optimized/bench-native")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--quick", action="store_true", help="short correctness check only")
    parser.add_argument("--heap", action=argparse.BooleanOptionalAction, default=sys.platform == "darwin")
    conditions.add_guard(parser)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    if args.heap and (sys.platform != "darwin" or not shutil.which("heap")):
        parser.error("--heap requires macOS heap(1)")
    driver = args.driver.resolve()
    batches, batch_size, switches = (2, 120, 4) if args.quick else (10, 100000, 1024)
    settings = dict(suite=["retention"], repeat=args.repeat, heap=args.heap, quick=args.quick,
                    batches=batches, batch_size=batch_size, switches=switches,
                    probe_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    case = dict(samples=[], driver_sha256=hashlib.sha256(driver.read_bytes()).hexdigest())
    report = dict(schema=1, machine=run.host(args.require_quiet), settings=settings,
                  goals=metrics.GOALS, v2_goals=metrics.V2, cases={"vamp": case})
    args.out.parent.mkdir(parents=True, exist_ok=True)
    partial = args.out.with_name(args.out.name + ".partial")
    for i in range(args.repeat):
        print(f"Run {i + 1}/{args.repeat} · mailbox and session retention", file=sys.stderr, flush=True)
        case["samples"].append(retention(driver, batches, batch_size, switches, args.heap))
        case["metrics"] = metrics.summary(case["samples"], {})
        stage = partial.with_suffix(".writing")
        stage.write_text(json.dumps(report, indent=2) + "\n")
        stage.replace(partial)
    conditions.complete(report, args.out)


if __name__ == "__main__":
    main()
