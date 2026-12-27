"""Measure the first exec of a freshly linked app separately from profile startup."""
import argparse
import hashlib
import json
import os
import re
import time
import subprocess
import tempfile
from pathlib import Path

import conditions
from metrics import GOALS, V2, recompute, summary
from run import ROOT, host, interactive, table
from pty_session import environment, terminal


def phase_timings(binary, preset):
    """Time exec to the first frame and the interval within Blood's main."""
    result = {}
    with tempfile.TemporaryDirectory(prefix="bpi-phases-") as tmp:
        project, env = environment(Path(tmp).resolve(), preset=preset)
        env.update(BPI_TIMING="1", BPI_STARTUP_BENCHMARK="yes")
        for label in ("new_image", "second_exec"):
            with terminal(binary, project, env) as child:
                data = child.pending
                stop = time.monotonic() + 5
                while not child.done and time.monotonic() < stop:
                    data += child.read(.1)
            phases = dict((k.decode(), float(v)) for k, v in re.findall(rb"  ([a-zA-Z.]+): ([\d.]+)ms", data))
            if child.status != 0 or not {"installServices", "interactiveMode.init", "TOTAL"} <= phases.keys():
                raise RuntimeError("Incomplete first-frame phase report")
            key = f"startup.{label}"
            total = phases.pop("TOTAL")
            if abs(total - sum(phases.values())) > .01:
                raise RuntimeError("Startup phases do not add up")
            result[f"{key}.ms"] = child.startup_ms
            result[f"{key}.main.ms"] = total
            result[f"{key}.outside_main.ms"] = child.startup_ms - total
            for name, elapsed in phases.items():
                result[f"{key}.phase.{name}.ms"] = elapsed
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--repeat", type=int, default=5)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--profile", type=Path, help="matching bpi.profdata from make optimized")
    cli.add_argument("--baseline", type=Path)
    cli.add_argument("--idle", type=float, default=2)
    cli.add_argument("--phases", action="store_true", help="also sample the startup timer inside the agent")
    cli.add_argument("--preset", choices=("classic", "cosmic"))
    conditions.add_guard(cli)
    opt = cli.parse_args()
    if opt.idle <= 0 or opt.repeat < 1:
        cli.error("Use a positive repeat count and idle interval")
    reference = json.loads(opt.baseline.read_text())["cases"] if opt.baseline else {}
    baseline = recompute(reference.get("bpi", {}))
    flags = []
    data = dict(samples=[], images=[])
    if opt.profile:
        profile = opt.profile.resolve(strict=True)
        data["profile_sha256"] = hashlib.sha256(profile.read_bytes()).hexdigest()
        flags = ["--pgo", f"use={profile}"]
    report = dict(schema=1, machine=host(opt.require_quiet), settings=dict(suite=["relink"], repeat=opt.repeat,
                  preset=opt.preset, phases=opt.phases, idle_seconds=opt.idle), cases={"bpi": data}, goals=GOALS, v2_goals=V2)
    opt.out.parent.mkdir(parents=True, exist_ok=True)
    partial = opt.out.with_name(opt.out.name + ".partial")
    for i in range(opt.repeat):
        with tempfile.TemporaryDirectory(prefix="bpi-fresh-") as dest:
            # Each new path uses a distinct basename so the native launcher
            # and code signature can change even with a deterministic linker.
            binary = Path(dest) / Path(dest).name
            print(f"Fresh build {i + 1}/{opt.repeat}", flush=True)
            subprocess.run([os.environ.get("BLOOD", "blood"), "build", "bpi.main", "--release", *flags, "-o", binary], cwd=ROOT, check=True)
            if opt.phases:
                observation = phase_timings(binary, opt.preset)
            else:
                timings = interactive(binary, [], opt)
                observation = {"startup.new_image.ms": timings["startup.cold.ms"],
                               "startup.second_exec.ms": timings["startup.warm.ms"]}
            digest = hashlib.sha256(binary.read_bytes()).hexdigest()
            if digest in data["images"]:
                raise RuntimeError("Linker reused an identical image. Cannot establish a new-image baseline.")
            data["images"].append(digest)
            data["samples"].append(observation)
            data["metrics"] = summary(data["samples"], baseline)
            partial.write_text(json.dumps(report, indent=2) + "\n")
    table(report)
    conditions.complete(report, opt.out)


if __name__ == "__main__":
    main()
