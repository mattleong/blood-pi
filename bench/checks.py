"""Fast verification of the benchmark fixtures and their error paths."""
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import compare
import conditions
import e2e
import large
import native
import processes
import run
import stability
import tool_catalog
from mock import provider, verify_starts
from pty_session import environment

ROOT = e2e.ROOT
BINARY = Path(os.environ.get("VAMPYRE_TEST_BINARY", ROOT / "vamp")).resolve()
DRIVER = Path(os.environ.get("VAMPYRE_BENCH_DRIVER", ROOT / "build/bench-native")).resolve()


class Metrics(unittest.TestCase):
    def test_distinct_terminal_observers_cannot_show_a_speedup(self):
        samples = [{"input.p95.ms": 2, "tui.64.frame.p95.ms": .19, "cancel.ms": 1}]
        old = {"samples": samples}
        new = {"samples": samples, "tui_observer": "dedicated"}
        for before, after in ((old, new), (new, old), (new, new)):
            prior = {"vamp": run.recompute(before)}
            rows = list(compare.rows({"cases": {"vamp": after}}, prior))
            for item in rows:
                if before == after or item["metric"] == "cancel.ms":
                    self.assertEqual(item["change_pct"], 0)
                else:
                    self.assertNotIn("change_pct", item)
                    self.assertEqual(item["review"], "observer-change")

    def test_terminal_reader_returns_the_suffix_after_the_matching_frame(self):
        import socket
        from pty_session import END, Session

        master, peer = socket.socketpair()
        with master, peer:
            session = Session(None, master.fileno())
            session.pending = b"spinner" + END + b"Z"
            peer.sendall(END + b"tail")
            self.assertEqual(len(run.render.keystrokes.measure(session, 1)), 1)
            self.assertEqual(peer.recv(1), b"Z")
            self.assertEqual(session.pending, b"tail")

    def test_sampler_counts_children_of_worker_threads_and_their_descendants(self):
        code = """
import subprocess, sys, threading
def supervise():
    with subprocess.Popen([sys.executable, '-c', 'import sys; sys.stdin.read()'], stdin=subprocess.PIPE) as p:
        print(p.pid, flush=True)
        sys.stdin.read()
        p.communicate()
t = threading.Thread(target=supervise)
t.start()
t.join()
"""
        parent = """
import subprocess, sys
with subprocess.Popen([sys.executable, '-c', sys.argv[1]], stdin=subprocess.PIPE) as p:
    sys.stdin.read()
    p.communicate()
"""
        with subprocess.Popen([sys.executable, "-c", parent, code], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as fixture:
            try:
                grandchild = int(fixture.stdout.readline())
                child, = processes.child_pids(fixture.pid)
                self.assertEqual(processes.child_pids(child), [grandchild])
                sample = processes.sample(fixture.pid)
                self.assertEqual(sample["processes"], 3)
                self.assertGreater(sample["rss_mb"], 0)
            finally:
                fixture.communicate(timeout=5)
            self.assertEqual(fixture.returncode, 0)

    def test_optimized_scorecard_matches_all_measured_programs_and_relinked_profile(self):
        manifest = {"inputs": {"source_sha256": "source"},
                    "outputs": {"vamp": "app", "bench-native": "driver", "vamp.profdata": "profile"}}
        for suite, keys in [("startup", {"binary_sha256": "app"}),
                            ("admission", {"driver_sha256": "driver", "binary_sha256": "app"}),
                            ("pressure", {"driver_sha256": "driver"}),
                            ("relink", {"profile_sha256": "profile"})]:
            with self.subTest(suite=suite):
                report = {"machine": {"source_sha256": "source"}, "settings": {"suite": [suite]},
                          "cases": {"vamp": keys.copy()}}
                compare.verify_build(report, manifest)
                for key in keys:
                    with patch.dict(report["cases"]["vamp"], {key: "old"}), self.assertRaises(ValueError):
                        compare.verify_build(report, manifest)
                with patch.dict(report["cases"]["vamp"], {}, clear=True), self.assertRaises(ValueError):
                    compare.verify_build(report, manifest)
                report["machine"]["source_sha256"] = "changed"
                with self.assertRaisesRegex(ValueError, "checkout"):
                    compare.verify_build(report, manifest)

    def test_companion_suites_only_fill_gaps_in_primary_measurements(self):
        files = []
        with tempfile.TemporaryDirectory() as tmp:
            for i, sample in enumerate([{"input.p95.ms": 7}, {"input.p95.ms": .5, "cancel.ms": 1}]):
                path = Path(tmp) / f"part{i}.json"
                path.write_text(json.dumps({"schema": 1, "cases": {"vamp": {"samples": [sample]}}}))
                files.append(path)
            result = list(compare.datasets(files, {}))
        self.assertEqual([(r["median"], r["source"]) for r in result], [(7, "part0.json"), (1, "part1.json")])
        self.assertFalse(result[0]["met"])
        self.assertNotIn("cancel.ms", compare.missing_goals(result))
        self.assertIn("soak.86400.delta.allocated_mb", compare.missing_goals(result))
        self.assertIn("cancel.ms", compare.missing_goals([{**result[1], "case": "pi"}]))

    def test_conditions_mark_a_run_without_changing_values_or_hiding_a_noisy_baseline(self):
        sample = {"input.p95.ms": .73}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "baseline.json"
            path.write_text(json.dumps({"schema": 1, "machine": {}, "cases": {"vamp": {"samples": [sample]}}}))
            conditions.mark(path, "gaming")
            result, = compare.datasets([path], {})
            self.assertTrue(result["provisional"])
            self.assertEqual(result["load"], "gaming")
            self.assertEqual(result["median"], .73)
            quiet = Path(tmp) / "new.json"
            quiet.write_text(json.dumps({"schema": 1, "machine": conditions.label("quiet"),
                                         "cases": {"vamp": {"samples": [sample]}}}))
            row, = compare.datasets([quiet], compare.merge([path]))
            self.assertFalse(row["provisional"])
            self.assertFalse(compare.measured_quiet(quiet))
            self.assertTrue(row["baseline_provisional"])
            with self.assertRaises(ValueError):
                conditions.mark(quiet, "unknown")
            self.assertEqual(json.loads(quiet.read_text())["machine"]["load"], "quiet")

    def test_checkpoint_replaces_snapshots_without_disturbing_readers(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "runs" / "sample.json"
            partial = output.with_name("sample.json.partial")
            report = {"machine": {}, "samples": [1]}
            conditions.checkpoint(report, output)
            with partial.open() as reader:
                report["samples"].append(2)
                conditions.checkpoint(report, output)
                self.assertEqual(json.load(reader)["samples"], [1])
            self.assertEqual(json.loads(partial.read_text()), report)
            self.assertFalse(output.exists())
            conditions.complete(report, output)
            self.assertEqual(json.loads(output.read_text()), report)
            self.assertFalse(partial.exists())

    @patch("conditions.sys.stderr")
    def test_quiet_check_requires_both_windows_and_keeps_measured_values(self, stderr):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"VAMPYRE_BENCH_LOAD": "unrecorded"}):
            for final, label in (([97] * 6, "quiet"), ([97] * 5 + [89], "mixed")):
                output = Path(tmp) / f"{label}.json"
                with patch.object(conditions, "idle_samples", side_effect=[[90] * 6, final]):
                    machine = conditions.capture(require_quiet=True)
                    self.assertTrue(machine["provisional"])
                    result = {"schema": 1, "machine": machine, "cases": {"vamp": [42]}}
                    if label == "quiet":
                        conditions.complete(result, output)
                    else:
                        with self.assertRaisesRegex(SystemExit, "provisional"):
                            conditions.complete(result, output)
                self.assertEqual(compare.measured_quiet(output), label == "quiet")
                saved = json.loads(output.read_text())
                self.assertEqual(saved["cases"], result["cases"])
                self.assertEqual(saved["machine"]["load"], label)
                self.assertEqual(saved["machine"]["provisional"], label == "mixed")
                self.assertEqual(saved["machine"]["idle_before"]["idle_pct"], [90] * 6)
                self.assertEqual(saved["machine"]["idle_after"]["idle_pct"], final)
                self.assertEqual(list(Path(tmp).glob("*.partial")), [])
            self.assertIn("after measurement", str(stderr.write.call_args_list))

    @patch("conditions.sys.stderr")
    def test_quiet_check_skips_busy_hosts_and_respects_declared_load(self, stderr):
        with patch.object(conditions, "idle_samples", return_value=[98, 89]) as sample:
            with patch.dict(os.environ, {"VAMPYRE_BENCH_LOAD": "gaming"}):
                with self.assertRaisesRegex(SystemExit, "competing load"):
                    conditions.capture(require_quiet=True)
                self.assertTrue(conditions.capture()["provisional"])
                self.assertIn("gaming", str(stderr.write.call_args_list))
                sample.assert_not_called()
            with patch.dict(os.environ, {"VAMPYRE_BENCH_LOAD": "quiet"}):
                with self.assertRaisesRegex(SystemExit, "Skipped"):
                    conditions.capture(require_quiet=True)
            sample.assert_called_once_with(6, 5)

    def test_nearest_rank_and_comparison(self):
        samples = list(reversed(range(1, 21)))
        self.assertEqual(native.p95(samples), 19)
        name = "cancel.ms"
        item = run.summary([{name: v} for v in samples], {name: {"median": 21}})[name]
        self.assertEqual((item["median"], item["p95"], item["change_pct"]), (10.5, 19, -50))
        self.assertEqual(item["over_goal"], 10.5)
        with self.assertRaises(ValueError):
            run.summary([{name: math.nan}], {})
        with self.assertRaises(AssertionError):
            native.p95([])

    def test_zero_goals_reject_one_failure_and_unchanged_old_files_work(self):
        name = "stream.64.dropped_events"
        stats = run.summary([{name: n} for n in (0, 1, 0)], {name: {"median": 0}})[name]
        self.assertEqual(stats["median"], 0)
        self.assertFalse(stats["v2_met"])
        self.assertNotIn("change_pct", stats)
        self.assertNotIn("v2_over_goal", stats)
        self.assertEqual(run.summary([{"startup.cold.ms": 5}], {})["startup.cold.ms"]["v2_goal"], 3)
        self.assertTrue(run.summary([{"startup.cold.ms": 5}], {})["startup.cold.ms"]["met"])
        self.assertFalse(run.summary([{"idle.0.cpu_pct": .1}], {})["idle.0.cpu_pct"]["met"])
        self.assertFalse(run.summary([{"resume.10000.ms": 100}], {})["resume.10000.ms"]["v2_met"])

    def test_investigate_regressions_outside_measured_noise(self):
        def status(old, new):
            baseline = run.summary([{"sample": x} for x in old], {})
            return run.summary([{"sample": x} for x in new], baseline)["sample"].get("review")
        self.assertIsNone(status([100] * 3, [104] * 3))
        self.assertEqual(status([100] * 5, [105] * 5), "investigate")
        self.assertEqual(status([100] * 4, [111] * 4), "justify")
        self.assertEqual(status([100], [111]), "repeat")
        self.assertEqual(status([90, 100, 110], [90, 110, 130]), "noisy")

    def test_reject_missing_admissions_and_duplicate_receipts(self):
        class Fake:
            class server:
                import threading
                allow = threading.Event()
                history_by_token = {}
            history = sequence = 0

            def invoke(self, *args, **kwargs):
                return {"results": [dict(outcome="started", launches=[dict(status="started",
                        writeIntent="read-only", context="fresh", runId="duplicate")] * 2)], "ns": 5}

        with self.assertRaisesRegex(AssertionError, "missing or duplicate"):
            native.Parent.start(Fake(), 2)
        self.assertTrue(Fake.server.allow.is_set())

    def test_foreground_generation_does_not_mask_failed_admission(self):
        with self.assertRaisesRegex(ValueError, "get_state_outcome_uncertain"):
            verify_starts([{"role": "tool", "content": [{"type": "text", "text":
                "Launched 1\nFailed starts (7)\n #1 [get_state_outcome_uncertain]: late"}]}])
        verify_starts([{"role": "user", "content": "Failed starts (8)"}])
        verify_starts([{"role": "tool", "content": "Started 8"}])

    def test_live_calls_require_explicit_opt_in(self):
        proc = subprocess.run([sys.executable, ROOT / "bench/e2e.py", "--model", "demo",
                               "--provider", "lab", "--key-env", "LAB_TEST_KEY"],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              env={"PATH": os.environ["PATH"], "LAB_TEST_KEY": "private"})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("disabled", proc.stderr)
        self.assertNotIn("private", proc.stdout + proc.stderr)


class EndToEnd(unittest.TestCase):
    def test_mcp_catalog_round_trip(self):
        sample = tool_catalog.sample(BINARY, 4)
        self.assertGreater(sample["catalog.4.forward.ms"], 0)
        self.assertGreater(sample["catalog.4.launch.ms"], sample["catalog.4.forward.ms"])

    def test_removed_catalog_replays_once(self):
        sample = tool_catalog.replay(BINARY, 8)
        self.assertGreater(sample["catalog.8.remove.ms"], 0)
        self.assertGreater(sample["catalog.8.replay.ms"], 0)

    def test_agent_catalogs_share_one_server_and_complete(self):
        sample = tool_catalog.agents(BINARY, count=2, tools=4)
        for exposure in ("direct", "deferred"):
            key = f"catalog_agents.{exposure}.4.2"
            self.assertEqual(sample[f"{key}.processes"], 2)
            self.assertGreater(sample[f"{key}.parked.rss_mb"], 0)

    def test_catalog_requires_every_schema_in_order(self):
        entries = []
        for i in range(2):
            spec = tool_catalog.declaration(i)
            entries.append({"function": {"name": tool_catalog.PREFIX + spec["name"],
                                         "parameters": spec["inputSchema"], "description": spec["description"]}})
        with self.assertRaisesRegex(AssertionError, "expected 2"):
            tool_catalog.verify(entries[:1], 2)
        with self.assertRaisesRegex(AssertionError, "out of order"):
            tool_catalog.verify(entries[::-1], 2)
        entries[1]["function"]["parameters"].pop("required")
        with self.assertRaisesRegex(AssertionError, "changed schema"):
            tool_catalog.verify(entries, 2)

    def test_no_tools_or_credentials_in_report(self):
        with tempfile.TemporaryDirectory() as tmp, provider() as server:
            project, env = environment(Path(tmp).resolve(), url=server.url)

            def respond(peer, request):
                if request.get("tools"):
                    raise ValueError("tools enabled")
                return peer.reply("READY")

            server.parent = respond
            result = e2e.run(BINARY, project, env, "lab", "demo")
            self.assertEqual(result["usage"]["totalTokens"], 109)
            self.assertNotIn("local-benchmark", json.dumps(result))
            server.parent = lambda peer, req: peer.reply("WRONG")
            with self.assertRaisesRegex(RuntimeError, "completion marker"):
                e2e.run(BINARY, project, env, "lab", "demo")

    def test_native_driver_respects_local_transport_selection(self):
        for choice in ("default", "curl"):
            with self.subTest(choice=choice), patch.dict(os.environ, VAMPYRE_LOCAL_HTTP=choice):
                with native.driver(DRIVER) as host:
                    _, ids = host.start(1)
                    host.wait(ids)
                    received = host.server.first_encoding
                    self.assertIsNotNone(received)
                    self.assertEqual(received == "identity", choice == "default")

    def test_verify_both_history_modes(self):
        values = native.admission(DRIVER, [1, 4], history=True)
        self.assertEqual(set(values), {f"large.{mode}.{count}.ms" for mode in ("fresh", "fork") for count in (1, 4)})

    def test_verify_completions_after_admission(self):
        with native.driver(DRIVER) as host:
            _, ids = host.start(4)
            host.wait(ids)
            self.assertEqual(host.server.completed, set(ids.values()))
            host.reset()
            self.assertEqual(host.call("snapshot"), [])

    def test_supervised_delta_order(self):
        result = native.events(DRIVER, [4], chunks=9)
        self.assertEqual(result, {"stream.4.events": 36, "stream.4.dropped_events": 0})

    def test_history_and_transcript_are_actually_loaded(self):
        self.assertIn("resume.40.first_frame.ms", large.interactive(BINARY, [], count=40))
        small = large.native(DRIVER, count=40, lines=2500)
        self.assertEqual(set(small), {"resume.40.ms", "search.2500.ms", "search.2500.cached.ms"})

    def test_replies_and_stop_reach_target_worker(self):
        metrics = native.delivery(DRIVER, 16)
        self.assertEqual(metrics["message.samples"], 16)
        self.assertEqual(metrics["cancel.samples"], 16)

    def test_private_workspace_and_release(self):
        self.assertGreater(native.worktree(DRIVER)["worktree.launch.ms"], 0)

    def test_child_cleanup_preserves_each_usage_record_until_session_replacement(self):
        result = native.recovery(DRIVER, 2)
        self.assertEqual(result["lifecycle.session.usage_entries"], 10)
        self.assertGreaterEqual(result["lifecycle.session.entries"], 10)
        self.assertGreater(result["lifecycle.session.entry_storage_mb"], 0)

    def test_session_and_mailbox_cleanup(self):
        results = stability.switches(DRIVER, 3)
        self.assertEqual(results["sessions.3.leaked_fds"], 0)
        self.assertGreater(results["sessions.3.peak_sample_threads"], 0)
        self.assertGreater(results["sessions.3.registration.ms"], 0)
        self.assertGreater(stability.messages(DRIVER, 37, False)["messages.37.seconds"], 0)

    def test_cancel_and_output_ownership(self):
        stopped = stability.cancellations(DRIVER, 3)
        self.assertEqual(stopped["cancel.3.observed_pids"], 6)
        self.assertEqual(stopped["cancel.3.orphans"], 0)
        self.assertGreater(stability.output(DRIVER, 1_000_000)["output.1000000.dropped_bytes"], 0)

    def test_shared_branch_memory_compares_equally_sized_parents(self):
        values = native.sharing(DRIVER, [2], settle=.01)
        fresh, fork = [values[f"sharing.{mode}.2.delta.rss_mb"] for mode in ("fresh", "fork")]
        self.assertAlmostEqual(values["sharing.extra.2.rss_mb"], fork - fresh)
        self.assertIn("sharing.fork.2.cleanup.delta.rss_mb", values)
        self.assertGreater(values["sharing.fork.2.rested.threads"], 0)

    def test_advancing_parent_does_not_change_prior_forks(self):
        values = stability.branches(DRIVER, 4, 128, False)
        self.assertEqual(values["branches.4.128.verified"], 4)
        self.assertGreater(values["branches.4.128.admit.followups.mean.ms"], 0)
        self.assertIn("branches.4.128.parked.delta.rss_mb", values)

    def test_only_the_cold_snapshot_can_wait_for_a_startup_helper(self):
        with patch.object(stability, "census", side_effect=[dict(processes=2), dict(processes=1, rss_mb=12)]):
            self.assertEqual(stability.pressure_snapshot(101, False, "cold"), {"rss_mb": 12})
        with patch.object(stability, "census", return_value=dict(processes=2)), \
                patch.object(stability.time, "monotonic", side_effect=[1, 4]):
            with self.assertRaisesRegex(AssertionError, "surviving helper at cold"):
                stability.pressure_snapshot(101, False, "cold")
        for stage in ("parked", "cleanup"):
            with patch.object(stability, "census", side_effect=[dict(processes=2), dict(processes=1)]):
                with self.assertRaisesRegex(AssertionError, "surviving helper at " + stage):
                    stability.pressure_snapshot(101, False, stage)

    def test_wide_bursts_replace_the_parent_but_reuse_the_process(self):
        values = stability.pressure(DRIVER, 13, 2, 64, False)
        for field in ("rss_mb", "threads"):
            prefix = "pressure.13x2.64."
            delta = values[prefix + "cleanup.2." + field] - values[prefix + "cleanup.1." + field]
            self.assertEqual(values[prefix + "after_warmup.delta." + field], delta)
        self.assertEqual(values["pressure.13x2.64.verified"], 26)

    def test_setup_batches_do_not_reduce_stream_overlap(self):
        metrics = run.render.sample(DRIVER, [], 5, 24, timed=True, batch_size=2)
        self.assertEqual(metrics["overlap"], 5)
        self.assertEqual(metrics["input.samples"], 24)
        self.assertEqual(run.interactive_memory.probe(BINARY, [], 5, .1, 2)["processes"], 1)

    def test_projection_permits_are_released_before_the_stream_barrier(self):
        result = native.streaming(DRIVER, [8], "fork", rows=192)
        self.assertEqual(result["stream.8.overlap"], 8)

    def test_parallel_streams(self):
        self.assertEqual(native.streaming(DRIVER, [4])["stream.4.overlap"], 4)


if __name__ == "__main__":
    unittest.main()
