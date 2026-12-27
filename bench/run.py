"""Reproducible bpi, upstream Pi and Cosmic benchmark driver."""
import argparse
import datetime
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import background
import conditions
import interactive_memory
import large
import native
import processes
from metrics import GOALS, V2, recompute, summary
import render
import tool_catalog
from processes import sample
from pty_session import CLOCK, entries, environment, terminal

ROOT = Path(__file__).resolve().parents[1]
SUITES = ("startup", "admission", "memory", "delivery", "stream", "history", "inherited", "sharing", "recovery", "events", "tui", "ui-memory", "background", "worktree", "large", "catalog", "catalog-agents")


def command(*args, cwd=ROOT):
    try:
        return subprocess.check_output(args, cwd=cwd, text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def sources():
    """Keep uncommitted builds distinguishable even before the first commit."""
    h = hashlib.sha256()
    for pattern in ("package.*", "src/**/*.blood", "bench/*.blood", "bench/*.py", "bench/targets*.json"):
        for path in sorted(ROOT.glob(pattern)):
            h.update(path.relative_to(ROOT).as_posix().encode() + b"\0")
            h.update(hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()


def host(require_quiet=False):
    now = datetime.datetime.now(datetime.timezone.utc)
    info = dict(utc=now.isoformat(timespec="seconds"), os=platform.platform(),
                python=platform.python_version(), cpu=platform.machine(), cores=os.cpu_count(),
                blood=command("blood", "--version"), node=command("node", "--version"),
                commit=command("git", "rev-parse", "--verify", "HEAD"),
                source_sha256=sources(), dirty=bool(command("git", "status", "--porcelain")))
    info.update(conditions.capture(require_quiet))
    info["process_tree"] = processes.TREE_SOURCE
    info["bpi_local_http"] = "curl" if os.environ.get("BPI_LOCAL_HTTP") == "curl" else "default"
    if sys.platform == "darwin":
        info.update(cpu=command("sysctl", "-n", "machdep.cpu.brand_string"),
                    ram_bytes=int(command("sysctl", "-n", "hw.memsize")))
    return info


def reference_version(binary):
    with tempfile.TemporaryDirectory(prefix="pi-version-") as tmp:
        project, env = environment(Path(tmp).resolve())
        return subprocess.check_output([binary, "--version"], cwd=project, env=env,
                                       text=True, timeout=20).strip()


def interactive(binary, workspace, options):
    with tempfile.TemporaryDirectory(prefix="bpi-bench-") as tmp:
        project, env = environment(Path(tmp).resolve(), workspace, preset=options.preset)
        result = {}
        for key in ("cold", "warm"):
            with terminal(binary, project, env, startup_timeout=120 if workspace else 30) as child:
                result[f"startup.{key}.ms"] = child.startup_ms
                if key == "cold":
                    continue
                child.drain(1)
                first = sample(child.pid)
                before = CLOCK()
                child.drain(options.idle)
                last = sample(child.pid)
                wall = CLOCK() - before
                if last["cpu_ns"] < first["cpu_ns"]:
                    raise RuntimeError("Nonmonotonic process tree CPU sample")
                if last["processes"] != first["processes"]:
                    result["idle.0.start_processes"] = first["processes"]
                result["idle.0.cpu_pct"] = 100 * (last["cpu_ns"] - first["cpu_ns"]) / wall
                for k, v in last.items():
                    if k != "cpu_ns" and (v or k != "footprint_mb"):
                        result[f"idle.0.{k}"] = v
                if workspace:
                    # Detect failed extension activation outside the timing window.
                    child.send(b"/activity\r")
                    child.frames(b"Esc Close", 5)
                    child.send(b"\x1b")
                    child.drain(.12)
        return result


def reference_admission(cosmic):
    # Run the checked-in harness verbatim. It asserts every receipt and every
    # completion outside the timer and leaves credentials out of its children.
    output = subprocess.check_output(["node", "scripts/bench-runtime.ts", "--subagent-start"],
                                     cwd=cosmic, text=True, timeout=85)
    data = re.findall(r"agent_start × (\d+) through prompt admission: ([0-9.]+) ms", output)
    if sorted(int(i) for i, _ in data) != [1, 4, 8]:
        raise RuntimeError(f"Incomplete admission batch\n{output}")
    return {f"admit.fresh.{count}.ms": float(value) for count, value in data}


def table(results):
    from compare import show
    show([{"case": label, "metric": name, **stat}
          for label, case in results["cases"].items() for name, stat in case["metrics"].items()])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bpi", type=Path, default=ROOT / "bpi")
    parser.add_argument("--pi", type=Path, default=Path(shutil.which("pi") or "pi"))
    parser.add_argument("--cosmic", type=Path, default=ROOT.parent / "cosmic-pi")
    parser.add_argument("--cases", nargs="+", choices=["bpi", "pi", "cosmic"], default=["bpi"])
    parser.add_argument("--suite", nargs="+", choices=("all", *SUITES), default=["startup"])
    parser.add_argument("--driver", type=Path, default=ROOT / "build/bench-native")
    parser.add_argument("--sizes", nargs="+", type=int, choices=(*native.SIZES, 128), default=native.SIZES)
    parser.add_argument("--strokes", type=int, default=64, help="single-byte PTY keystrokes per load level (20–80)")
    parser.add_argument("--ui-batch-size", type=int, default=32,
                        help="max children per agent_start when setting up the loaded TUI (1–32)")
    parser.add_argument("--deliveries", type=int, default=128, help="delivery sample size rounded up to 16")
    parser.add_argument("--lifecycles", type=int, default=1000)
    parser.add_argument("--heap", action="store_true",
                        help="also count live Darwin allocations during sharing and lifecycle recovery")
    parser.add_argument("--preset", choices=["classic", "cosmic"])
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--idle", type=float, default=5, help="idle sampling interval in seconds")
    parser.add_argument("--settle", type=float, default=0,
                        help="additional seconds before a post-cleanup sharing census")
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--out", type=Path)
    conditions.add_guard(parser)
    opt = parser.parse_args()
    if "all" in opt.suite:
        opt.suite = list(SUITES)
    if 128 in opt.sizes and set(opt.suite) - {"admission", "tui", "startup", "delivery"}:
        parser.error("128 is an extra admission and tui load point. Run those suites separately.")
    if opt.heap and (sys.platform != "darwin" or not {"recovery", "sharing", "catalog-agents"}.intersection(opt.suite) or not shutil.which("heap")):
        parser.error("--heap requires --suite recovery, sharing, catalog-agents or all and macOS heap(1)")
    if not 1 <= opt.ui_batch_size <= 32:
        parser.error("Choose 1–32 agents per TUI setup batch")
    if not 20 <= opt.strokes <= 80:
        parser.error("Choose 20–80 PTY strokes")
    if opt.repeat < 1 or opt.idle <= 0:
        parser.error("Use a positive repeat count and idle interval")
    if opt.settle < 0 or opt.settle and "sharing" not in opt.suite:
        parser.error("--settle is a nonnegative delay for the sharing suite")
    if opt.deliveries < 1 or opt.lifecycles < 1:
        parser.error("Use positive delivery and lifecycle counts")
    if "bpi" in opt.cases and opt.preset == "classic" and set(opt.suite) - {"startup"}:
        parser.error("Agent measurements use the cosmic preset")
    requires_driver = "bpi" in opt.cases and (set(opt.suite) - {"startup", "ui-memory", "catalog", "catalog-agents"}
                         or ("ui-memory" in opt.suite and max(opt.sizes) > 32))
    if requires_driver:
        opt.driver = opt.driver.resolve()
        if not opt.driver.is_file():
            parser.error(f"Missing {opt.driver}. Build it with blood build pi.main --release -o {opt.driver}")
    previous = json.loads(opt.baseline.read_text()) if opt.baseline else {}
    baseline = {key: recompute(case) for key, case in previous.get("cases", {}).items()}
    results = dict(schema=1, machine=host(opt.require_quiet), settings=dict(repeat=opt.repeat,
                   idle_seconds=opt.idle, suite=opt.suite, preset=opt.preset, sizes=opt.sizes,
                   ui_batch_size=opt.ui_batch_size,
                   deliveries=opt.deliveries, lifecycles=opt.lifecycles, strokes=opt.strokes, heap=opt.heap, settle=opt.settle),
                   cases={}, goals=GOALS, v2_goals=V2)
    if previous:
        results["baseline"] = {"name": opt.baseline.name, "machine": previous.get("machine", {}),
                               "settings": previous.get("settings", {})}
    cosmic = opt.cosmic.resolve()
    workspace = entries(cosmic) if "cosmic" in opt.cases else []
    for label in opt.cases:
        binary = (opt.bpi if label == "bpi" else opt.pi).resolve(strict=True)
        target = dict(samples=[])
        if "tui" in opt.suite:
            target["tui_observer"] = "dedicated"
        # Separate first execution of a newly linked program from first use
        # of a profile. Install no settings in the directory to be timed.
        if "startup" in opt.suite:
            target["bpi" if label == "bpi" else "pi"] = reference_version(binary)
            target["startup_prime"] = "--version"
        if label == "bpi" and requires_driver:
            target["driver_sha256"] = hashlib.sha256(opt.driver.read_bytes()).hexdigest()
        if label == "cosmic":
            target.update(workspace=command("git", "rev-parse", "HEAD", cwd=cosmic), entries=len(workspace))
        results["cases"][label] = target
    for i in range(opt.repeat):
        for label in opt.cases:
            print(f"Run {i+1}/{opt.repeat} · {label}", file=sys.stderr, flush=True)
            binary = (opt.bpi if label == "bpi" else opt.pi).resolve()
            values = {}
            if "startup" in opt.suite:
                values.update(interactive(binary, workspace if label == "cosmic" else [], opt))
            if "large" in opt.suite:
                values.update(large.interactive(binary, workspace if label == "cosmic" else []))
                if label == "bpi":
                    values.update(large.native(opt.driver))
            if "tui" in opt.suite:
                values.update(render.suite(opt.driver if label == "bpi" else binary, workspace if label == "cosmic" else [],
                                           opt.sizes, opt.strokes, label == "bpi", opt.preset, opt.ui_batch_size))
            if "ui-memory" in opt.suite and label != "pi":
                values.update(interactive_memory.suite(binary, workspace if label == "cosmic" else [],
                                                       opt.sizes, opt.idle, opt.driver, opt.ui_batch_size))
            if "admission" in opt.suite and label == "cosmic":
                values.update(reference_admission(cosmic))
            if label == "bpi":
                if "catalog" in opt.suite:
                    values.update(tool_catalog.suite(binary))
                if "catalog-agents" in opt.suite:
                    values.update(tool_catalog.agents(binary, opt.heap))
                if "admission" in opt.suite:
                    values.update(native.admission(opt.driver, opt.sizes))
                if "memory" in opt.suite:
                    values.update(native.memory(opt.driver, opt.idle, opt.sizes))
                if "delivery" in opt.suite:
                    values.update(native.delivery(opt.driver, opt.deliveries))
                if "stream" in opt.suite:
                    values.update(native.streaming(opt.driver, opt.sizes))
                if "events" in opt.suite:
                    values.update(native.events(opt.driver, opt.sizes))
                if "history" in opt.suite:
                    values.update(native.admission(opt.driver, opt.sizes, history=True))
                if "inherited" in opt.suite:
                    values.update(native.inherited(opt.driver, opt.sizes, opt.idle))
                if "sharing" in opt.suite:
                    values.update(native.sharing(opt.driver, opt.sizes, opt.heap, opt.settle))
                if "background" in opt.suite:
                    values.update(background.suite(opt.driver, opt.sizes, opt.idle))
                if "worktree" in opt.suite:
                    values.update(native.worktree(opt.driver))
                if "recovery" in opt.suite:
                    values.update(native.recovery(opt.driver, opt.lifecycles, opt.heap))
            target = results["cases"][label]
            if not target["samples"]:
                if label != "bpi" and "pi" not in target:
                    target["pi"] = reference_version(binary)
                target["binary_sha256"] = hashlib.sha256(binary.read_bytes()).hexdigest()
            target["samples"].append(values)
            target["metrics"] = summary(target["samples"], baseline.get(label, {}), target.get("tui_observer"))
            if opt.out:
                # Preserve completed cases if a later reference cannot start.
                opt.out.parent.mkdir(exist_ok=True, parents=True)
                progress = opt.out.with_name(opt.out.name + ".partial")
                pending = progress.with_suffix(".writing")
                pending.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n")
                pending.replace(progress)
    table(results)
    conditions.complete(results, opt.out)


if __name__ == "__main__":
    main()
