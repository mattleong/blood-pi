"""Read benchmark JSON without building or running the programs again."""
import argparse
import json
import sys
from pathlib import Path

from metrics import GOALS, STRICT, V2, recompute, summary


def load(path):
    data = json.loads(path.read_text())
    if data.get("schema") != 1:
        raise ValueError(f"Unknown benchmark schema in {path}")
    return data


def verify_build(report, manifest):
    """Keep separate runs of one optimized release together, including relinks."""
    source = manifest.get("inputs", {}).get("source_sha256")
    if not source or report.get("machine", {}).get("source_sha256") != source:
        raise ValueError("checkout digest differs from the training manifest")
    target = report["cases"].get("vamp", {})
    outputs = manifest.get("outputs", {})
    # A fresh executable has a different digest on every launch. Its profile
    # and checkout identify the trained release used to produce it.
    if "relink" in report.get("settings", {}).get("suite", []):
        required = {"profile_sha256": "vamp.profdata"}
    else:
        artifacts = {"binary_sha256": "vamp", "driver_sha256": "bench-native"}
        required = {key: name for key, name in artifacts.items() if key in target}
        if not required:
            raise ValueError("no measured vamp executable or driver digest")
    for key, name in required.items():
        if not outputs.get(name) or target.get(key) != outputs[name]:
            raise ValueError(f"{name} digest differs from the training manifest")


def measured_quiet(path):
    """Only paired CPU observations can qualify a report for a guarded comparison."""
    machine = load(path).get("machine", {})
    if path.suffix == ".partial" or machine.get("provisional", True) or machine.get("load") != "quiet":
        return False
    for key in ("idle_before", "idle_after"):
        check = machine.get(key, {})
        readings = check.get("idle_pct", [])
        if (not check.get("passed") or check.get("seconds_per_sample", 0) < 5 or
                len(readings) < 6 or min(readings) < 90):
            return False
    return True


def merge(files):
    merged = {}
    for path in files:
        result = load(path)
        for label, target in result["cases"].items():
            record = merged.setdefault(label, {})
            for name, stat in recompute(target).items():
                record[name] = {**stat, "source": path.name,
                                "provisional": result.get("machine", {}).get("provisional", False) or path.suffix == ".partial"}
    return merged


def rows(current, previous):
    for label, target in current["cases"].items():
        prior = previous.get(label, {})
        for name, stat in summary(target["samples"], prior, target.get("tui_observer")).items():
            yield {"case": label, "metric": name, **stat,
                   "baseline_source": prior.get(name, {}).get("source"),
                   "baseline_provisional": prior.get(name, {}).get("provisional", False)}


def datasets(paths, previous):
    """Supplement the primary matrix without replacing any of its samples."""
    seen = set()
    for path in paths:
        data = load(path)
        machine = data.get("machine", {})
        for row in rows(data, previous):
            key = row["case"], row["metric"]
            if key not in seen:
                seen.add(key)
                yield {**row, "source": path.name, "load": machine.get("load", "unrecorded"),
                       "provisional": machine.get("provisional", False) or path.suffix == ".partial"}


def missing_goals(records):
    covered = {r["metric"] for r in records if r["case"] == "vamp"}
    return sorted((set(GOALS) | set(V2)) - covered)


def markdown(records):
    print("| Case | Metric | Runs | Median | Range | Original | v2 | Baseline | Change | Review | Source |")
    print("|---|---|---:|---:|---:|---|---|---:|---:|---|---|")
    for stat in records:
        def goal(prefix):
            if prefix + "goal" not in stat:
                return "—"
            op = "<" if stat["metric"] in STRICT else "≤"
            outcome = "met" if stat[prefix + "met"] else "miss"
            return f'{op} {stat[prefix + "goal"]:g} {outcome}'
        base = f"{stat['baseline']:.5g}" if "baseline" in stat else "—"
        change = f"{stat['change_pct']:+.1f}%" if "change_pct" in stat else "—"
        source = stat["source"].replace("|", "&#124;").replace("`", "&#96;")
        print(f'| {stat["case"]} | `{stat["metric"]}` | {stat["n"]} | {stat["median"]:.5g} | '
              f'{stat["min"]:.5g}–{stat["max"]:.5g} | {goal("")} | {goal("v2_")} | '
              f'{base} | {change} | {stat.get("review", "")} | `{source}` |')


def show(records):
    print(f"{'case':<8} {'metric':<48} {'n':>3} {'median':>12} {'p95':>12} "
          f"{'budget':>9} {'v2':>9} {'baseline':>12} {'delta':>10}  review")
    for stat in records:
        def bound(prefix):
            if prefix + "goal" not in stat:
                return ""
            flag = " " if stat[prefix + "met"] else "!"
            return f"{stat[prefix + 'goal']:g}{flag}"
        base = f"{stat['baseline']:.4f}" if "baseline" in stat else ""
        change = f"{stat['change_pct']:+.1f}%" if "change_pct" in stat else ""
        print(f"{stat['case']:<8} {stat['metric']:<48} {stat['n']:>3} {stat['median']:>12.4f} "
              f"{stat['p95']:>12.4f} {bound(''):>9} {bound('v2_'):>9} {base:>12} {change:>10}  "
              f"{stat.get('review', '')}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path)
    parser.add_argument("--include", nargs="+", type=Path, default=[],
                        help="supplement missing measurements with more files, first value wins")
    parser.add_argument("--require-complete", action="store_true",
                        help="also fail for unmeasured vamp goals across both target sets")
    parser.add_argument("--baseline", nargs="+", type=Path, default=[],
                        help="one or more older runs. Last file wins per case and metric")
    parser.add_argument("--all", action="store_true", help="include metrics without a target")
    parser.add_argument("--case", action="append")
    formatting = parser.add_mutually_exclusive_group()
    formatting.add_argument("--json", action="store_true")
    formatting.add_argument("--markdown", action="store_true")
    parser.add_argument("--build", type=Path,
                        help="verify all current vamp results against an optimized build.json manifest")
    parser.add_argument("--require-quiet", action="store_true",
                        help="require passing CPU windows in every input, including the baseline")
    parser.add_argument("--check", action="store_true",
                        help="exit 1 for any measured vamp regression budget missed")
    parser.add_argument("--check-v2", action="store_true", help="also enforce measured aspirational v2 goals")
    opt = parser.parse_args()
    if opt.build:
        manifest = json.loads(opt.build.read_text())
        for path in [opt.result, *opt.include]:
            try:
                verify_build(load(path), manifest)
            except ValueError as exc:
                parser.error(f"{path.name}: {exc}")
    if opt.require_quiet:
        invalid = [p.name for p in [opt.result, *opt.include, *opt.baseline] if not measured_quiet(p)]
        if invalid:
            parser.error("Missing or failed quiet checks in " + ", ".join(invalid))
    entries = [r for r in datasets([opt.result, *opt.include], merge(opt.baseline))
               if (not opt.case or r["case"] in opt.case) and (opt.all or r["metric"] in GOALS or r["metric"] in V2)]
    if not entries:
        parser.error("No matching measurements. Use --all to include untargeted metrics.")
    questionable = {r["source"] for r in entries if r["provisional"]}
    questionable.update(r["baseline_source"] for r in entries if r["baseline_provisional"])
    if questionable:
        warning = "Provisional results under load or incomplete: " + ", ".join(sorted(questionable))
        print(warning, file=sys.stderr)
        if opt.markdown:
            print(f"> **{warning}**\n")
    if opt.json:
        print(json.dumps(entries, indent=2))
    elif opt.markdown:
        markdown(entries)
    else:
        show(entries)
    if opt.require_complete:
        missing = missing_goals(entries)
        if missing:
            print("Unmeasured vamp goals: " + ", ".join(missing), file=sys.stderr)
            sys.exit(1)
    for enabled, prefix, label in [(opt.check, "", "budget"), (opt.check_v2, "v2_", "v2")]:
        if not enabled:
            continue
        native = [r for r in entries if r["case"] == "vamp" and prefix + "goal" in r]
        if not native:
            parser.error(f"No vamp {label} targets to check")
        if any(not row[prefix + "met"] for row in native):
            sys.exit(1)


if __name__ == "__main__":
    main()
