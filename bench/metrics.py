"""Summaries shared by the release runner, endurance probes and comparisons."""
import json
import math
from pathlib import Path
import statistics

HERE = Path(__file__).resolve().parent
GOALS = json.loads((HERE / "targets.json").read_text())
V2 = json.loads((HERE / "targets-v2.json").read_text())
STRICT = {"idle.0.cpu_pct", "lifecycle.10000.cleanup.delta.allocated_mb",
          "messages.100000.cleanup.delta.allocated_mb", "soak.86400.delta.allocated_mb",
          "resume.10000.ms", "search.100000.ms", "output.1000000000.peak_delta.rss_mb"}


def _judge(name, rec, goals, prefix):
    if name not in goals:
        return
    limit = goals[name]
    # Leaked descriptors, orphans and event loss must be zero in every run.
    measured = rec["max"] if limit == 0 else rec["median"]
    rec[prefix + "goal"] = limit
    rec[prefix + "met"] = measured < limit if name in STRICT else measured <= limit
    if limit:
        rec[prefix + "over_goal"] = measured / limit


def compare_to(stat, old):
    """Flag candidates for investigation. The noise estimate is descriptive."""
    if "median" not in old:
        return
    base = old["median"]
    delta = stat["median"] - base
    stat.update(baseline=base, change=delta)
    if not base:
        if delta > 0:
            stat["review"] = "new-positive"
        return
    percent = 100 * delta / abs(base)
    stat["change_pct"] = percent
    if percent < 5 or base < 0:
        return
    if min(stat["n"], old.get("n", 0)) < 3 or "mad" not in old:
        stat["review"] = "repeat"
        return
    # Two robust standard deviations of the difference of medians, using
    # a normal approximation. Re-run noisy or small samples before attribution.
    noise = 2 * 1.2533 * 1.4826 * math.sqrt(
        old["mad"] ** 2 / old["n"] + stat["mad"] ** 2 / stat["n"])
    stat["noise"] = noise
    if delta <= noise:
        stat["review"] = "noisy"
    else:
        stat["review"] = "justify" if percent > 10 else "investigate"


def summary(records, previous, tui_observer=None):
    metrics = {}
    for row in records:
        for name, value in row.items():
            if not math.isfinite(value):
                raise ValueError(f"{name} returned {value}")
            metrics.setdefault(name, []).append(value)
    result = {}
    for name, samples in metrics.items():
        n = len(samples)
        median = statistics.median(samples)
        stat = dict(n=n, median=median, min=min(samples), max=max(samples),
                    p95=sorted(samples)[math.ceil(.95 * n) - 1],
                    mad=statistics.median(abs(v - median) for v in samples))
        _judge(name, stat, GOALS, "")
        _judge(name, stat, V2, "v2_")
        prior = previous.get(name, {})
        if name.startswith(("tui.", "input.", "frame.")):
            stat["tui_observer"] = tui_observer or "shared"
            if prior and prior.get("tui_observer", "shared") != stat["tui_observer"]:
                stat["review"] = "observer-change"
                prior = {}
        compare_to(stat, prior)
        result[name] = stat
    return result


def recompute(case):
    """Derive current thresholds and dispersion even from older schema-1 files."""
    if not case.get("samples"):
        return case.get("metrics", {})
    return summary(case["samples"], {}, case.get("tui_observer"))
