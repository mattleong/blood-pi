"""Compare first and repeat execution without terminal or model work."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import compare
import conditions
import metrics
import run
from pty_session import environment


# A minimal program and one with the same code and a larger constant section.
# Keep the payload in the image without scanning it at run time.
CONTROL = r"""
#include <unistd.h>
static const char data[SIZE] __attribute__((used)) = { [0] = 'x', [SIZE - 1] = '\n' };
int main(void) { return write(1, data, 1) == 1 ? 0 : 1; }
"""


def measure(path, cwd, env, expected):
    start = time.perf_counter_ns()
    with subprocess.Popen([path, "--version"], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, bufsize=0) as child:
        if not select.select([child.stdout], [], [], 20)[0]:
            child.kill()
            raise TimeoutError(f"No response from {path.name}")
        byte = child.stdout.read(1)
        first = time.perf_counter_ns()
        try:
            rest, _ = child.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
            raise
        if child.returncode or not byte or byte + rest != expected:
            raise RuntimeError(f"Unexpected output or exit status from {path.name}")
    return (first - start) / 1e6


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=run.ROOT / "build" / ".optimized")
    parser.add_argument("--repeat", type=int, default=6)
    parser.add_argument("--out", type=Path, required=True)
    conditions.add_guard(parser)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("Use a positive repeat count")
    app = (args.build / "vamp").resolve(strict=True)
    profile = (args.build / "vamp.profdata").resolve(strict=True)
    size = app.stat().st_size
    cc = os.environ.get("CC", "cc")
    cases = {name: dict(samples=[], images=[], sizes=[]) for name in ("tiny", "padded", "vamp")}
    cases["vamp"]["profile_sha256"] = hashlib.sha256(profile.read_bytes()).hexdigest()
    compiler = run.command(cc, "--version")
    if not compiler:
        parser.error(f"Could not identify the C compiler {cc}")
    settings = dict(suite=["relink", "exec-control"], repeat=args.repeat, release_bytes=size,
                    compiler=compiler.splitlines()[0],
                    probe_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    report = dict(schema=1, machine=run.host(args.require_quiet), settings=settings, cases=cases)
    compare.verify_build(report, json.loads((args.build / "build.json").read_text()))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    partial = args.out.with_name(args.out.name + ".partial")
    with tempfile.TemporaryDirectory(prefix="vamp-exec-") as tmp:
        root = Path(tmp).resolve()
        cwd, env = environment(root)
        version = subprocess.check_output([app, "--version"], cwd=cwd, env=env, timeout=20)
        names = list(cases)
        for i in range(args.repeat):
            for name in names:
                case = cases[name]
                binary = root / f"{root.name}-{name}-{i}"
                if name == "vamp":
                    subprocess.run([os.environ.get("BLOOD", "blood"), "build", "vamp.main", "--release",
                                    "--pgo", f"use={profile}", "-o", binary], cwd=run.ROOT, check=True)
                else:
                    payload = 2 if name == "tiny" else size
                    subprocess.run([cc, "-Os", "-x", "c", "-", f"-DSIZE={payload}", "-o", binary],
                                   input=CONTROL, text=True, check=True)
                    if name == "padded" and abs(binary.stat().st_size - size) > size * .05:
                        raise RuntimeError("Control size differs from the app by more than five percent")
                expected = version if name == "vamp" else b"x"
                sample = {f"exec.{key}.ms": measure(binary, cwd, env, expected) for key in ("first", "repeat")}
                digest = hashlib.sha256(binary.read_bytes()).hexdigest()
                if digest in case["images"]:
                    raise RuntimeError(f"{name} reused an executable")
                case["images"].append(digest)
                case["sizes"].append(binary.stat().st_size)
                case["samples"].append(sample)
                case["metrics"] = metrics.summary(case["samples"], {})
                binary.unlink()
                print(i + 1, name, sample, flush=True)
            names = names[1:] + names[:1]
            partial.write_text(json.dumps(report, indent=2) + "\n")
    conditions.complete(report, args.out)


if __name__ == "__main__":
    main()
