"""Fast correctness checks for the optional launch and memory diagnostics."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import bursts
import first_exec

ROOT = bursts.run.ROOT
APP = Path(os.environ.get("VAMPYRE_TEST_BINARY", ROOT / "vamp")).resolve()
DRIVER = Path(os.environ.get("VAMPYRE_BENCH_DRIVER", ROOT / "build/bench-native")).resolve()


class ProbeTests(unittest.TestCase):
    def test_waits_for_complete_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd, env = first_exec.environment(Path(tmp).resolve())
            version = subprocess.check_output([APP, "--version"], cwd=cwd, env=env, timeout=10)
            self.assertGreater(first_exec.measure(APP, cwd, env, version), 0)
            with self.assertRaisesRegex(RuntimeError, "Unexpected output"):
                first_exec.measure(APP, cwd, env, version[:1])

    def test_rejects_failed_launch_even_with_expected_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd, env = first_exec.environment(Path(tmp).resolve())
            bad = cwd / "failed"
            bad.write_text("#!/bin/sh\nprintf x\nexit 1\n")
            bad.chmod(0o700)
            with self.assertRaisesRegex(RuntimeError, "Unexpected output"):
                first_exec.measure(bad, cwd, env, b"x")

    def test_rejects_missing_completion(self):
        with self.assertRaisesRegex(RuntimeError, "completion"):
            bursts.series({"pressure.2x4.16.verified": 7}, 2, 4, 16)

    def test_counters_follow_real_sessions(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "bursts.json"
            subprocess.run([sys.executable, bursts.__file__, "--driver", DRIVER, "--out", out,
                            "--no-heap", "--width", "2", "--batches", "4", "--rows", "16"],
                           stdout=subprocess.PIPE, check=True, timeout=60)
            report = json.loads(out.read_text())
        case = report["cases"]["vamp"]
        sample, = case["samples"]
        trace, = case["observations"]
        batches = trace["batches"]
        prefix = "pressure.2x4.16."
        self.assertEqual(sample[prefix + "verified"], 8)
        self.assertEqual(len(batches), 4)
        for stage in ("parked", "cleanup"):
            self.assertIn("rss_mb", batches[0][stage])
            for key in batches[0][stage]:
                column = [step[stage][key] for step in batches]
                name = prefix + stage + "."
                self.assertEqual(sample[name + "peak." + key], max(column))
                self.assertEqual(sample[name + "end." + key], column[3])
                self.assertEqual(sample[name + "since_1.delta." + key], column[3] - column[0])
                self.assertEqual(sample[name + "since_2.delta." + key], column[3] - column[1])


if __name__ == "__main__":
    unittest.main()
