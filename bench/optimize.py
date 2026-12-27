"""Build profile-guided releases using disposable, local sessions."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

import background
import interactive_memory
import large
import native
import render
import tool_catalog
from pty_session import environment, terminal
from run import ROOT, reference_version, sources

# Blood scans non-hidden package paths and rejects resource symlinks there.
OUTPUT = ROOT / "build/.optimized"
RESOURCES = ("README.md", "CHANGELOG.md", "docs", "bench", "examples")
BLOOD = os.environ.get("BLOOD", "blood")
ENTRIES = {"bpi": "bpi.main", "bench-native": "pi.main"}


def profile_command():
    if "LLVM_PROFDATA" in os.environ:
        return [os.environ["LLVM_PROFDATA"]]
    if sys.platform == "darwin":
        return ["xcrun", "llvm-profdata"]
    return ["llvm-profdata"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def train_app(binary):
    with tempfile.TemporaryDirectory(prefix="bpi-train-") as temp:
        project, env = environment(Path(temp).resolve())
        for i in range(24):
            args = ["--preset", "classic"] if i % 4 == 1 else []
            with terminal(binary, project, env, args=args) as app:
                if i % 3 == 1:
                    app.send(b"working draft")
                    app.frames(b"working draft")
                    app.send(b"\x15")
        for args in (["--list-plugins"], ["--help"], ["--list-models", "lab"]):
            subprocess.run([binary, *args], cwd=project, env=env,
                           stdout=subprocess.DEVNULL, timeout=30, check=True)
    render.sample(binary, (), 0, 24)
    render.sample(binary, (), 4, 24)
    interactive_memory.probe(binary, (), 4, .3)
    large.interactive(binary, (), 300)
    tool_catalog.sample(binary, 16)


def train_driver(binary):
    native.admission(binary, [1, 8])
    native.sharing(binary, [4])
    native.delivery(binary, 16)
    native.recovery(binary, 32)
    background.batch(binary, 2, .05)
    render.sample(binary, (), 4, 24, timed=True)
    large.native(binary, count=300, lines=5000)


def compile_entry(stage, name, entry):
    raw = stage / (name + ".raw")
    raw.mkdir()
    binary = stage / name
    build = [BLOOD, "build", entry, "--release", "-o", binary, "--pgo"]
    subprocess.run([*build, f"generate={raw}"], cwd=ROOT, check=True)
    print(f"Training {entry} with temporary profiles and loopback traffic", flush=True)
    if name == "bpi":
        train_app(binary)
    else:
        train_driver(binary)
    profiles = sorted(raw.glob("*.profraw"))
    if not profiles:
        raise RuntimeError(f"No LLVM profile written for {entry}")
    profile = stage / (name + ".profdata")
    subprocess.run([*profile_command(), "merge", *profiles, "-o", profile], check=True)
    # Keep the entry points separate. The native driver has benchmark-only
    # commands and relaxed concurrency limits that must stay out of bpi.
    subprocess.run([*build, f"use={profile}"], cwd=ROOT, check=True)
    if name == "bpi":
        print(f"Built bpi {reference_version(binary)}", flush=True)
    else:
        native.admission(binary, [1])


def inputs():
    def version(*command):
        return subprocess.check_output([*command, "--version"], text=True).strip()

    return dict(source_sha256=sources(), worker_sha256=digest(ROOT / "bpi-js"),
                platform=platform.platform(), compiler=version(BLOOD),
                llvm_profdata=version(*profile_command()), flags=["--release", "--pgo"])


def current(expected):
    manifest = OUTPUT / "build.json"
    if not manifest.is_file():
        return False
    if any((OUTPUT / name).resolve() != ROOT / name for name in RESOURCES):
        return False
    record = json.loads(manifest.read_text())
    if record.get("inputs") != expected:
        return False
    return all((OUTPUT / name).is_file() and digest(OUTPUT / name) == record["outputs"].get(name)
               for name in [*ENTRIES, "bpi-js", *(key + ".profdata" for key in ENTRIES)])


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--force", action="store_true", help="retrain even if all inputs and outputs match")
    args = cli.parse_args()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    expected = inputs()
    if not args.force and current(expected):
        print("Profile-guided releases match this checkout")
        return
    with tempfile.TemporaryDirectory(prefix=".training-", dir=OUTPUT.parent) as work:
        stage = Path(work)
        shutil.copy2(ROOT / "bpi-js", stage / "bpi-js")
        for name in RESOURCES:
            (stage / name).symlink_to(Path("../..") / name)
        for name, entry in ENTRIES.items():
            compile_entry(stage, name, entry)
        if inputs() != expected:
            raise RuntimeError("Sources or toolchain changed while training. Run make optimized again.")
        outputs = {p.name: digest(p) for p in stage.iterdir() if not p.is_symlink() and p.is_file()}
        report = {"inputs": expected, "outputs": outputs}
        (stage / "build.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        for p in stage.iterdir():
            if p.name != "build.json" and (p.is_symlink() or p.is_file()):
                p.replace(OUTPUT / p.name)
        (stage / "build.json").replace(OUTPUT / "build.json")
    print(f"Optimized binaries and training profiles in {OUTPUT}")


if __name__ == "__main__":
    main()
