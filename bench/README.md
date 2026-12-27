# Measuring bpi

Use a release build on an otherwise quiet machine. Python 3.9 or later drives the PTY, process sampler and loopback server. The native entry in [driver.blood](driver.blood) uses the same session, plugin dispatcher, tool validation and provider code as the CLI. No benchmark mode is exposed in the installed application.

See the [M4 Pro results](RESULTS.md) for the three-client comparison, the goals that remain open and the regression review. The [machine-readable scorecard](scorecard-m4.json) contains the target rows and the filenames of the raw samples in the source checkout.

## Repeat a release comparison

Run these commands from the repository root when the machine is free. Each target trains or reuses the same optimized app and benchmark driver. Use a fresh output directory for each revision. The saved measurements under `bench/baselines/quiet-original*` give every build the same pre-optimization comparison on an M4 Pro. For meaningful comparisons, record your own local baseline on other machines.

```sh
out=build/moonshot-$(date -u +%Y%m%d-%H%M%S)
make bench-moonshot BENCH_RESULTS="$out"
make bench-reference BENCH_RESULTS="$out" PI_REFERENCE_BINARY="$(command -v pi)" \
    PI_COSMIC_REFERENCE_DIR="$PWD/../cosmic-pi"
make bench-idle-day BENCH_RESULTS="$out"
make bench-scorecard BENCH_RESULTS="$out"
```

The first target measures all finite workloads, including 128-agent admission and rendering, and writes a Markdown scorecard plus a build manifest. The second compares against Pi 1.12.0 and the prepared Cosmic checkout. The third keeps one terminal idle for 24 hours. Keep the build unchanged between commands. Each measurement checks CPU activity at both ends. If another activity interrupts the run, keep the provisional file and choose a new output directory.

The final target reads those files without launching anything. It requires complete coverage, verified build fingerprints and qualifying CPU samples. It writes `complete.md` for the two goal sets and `complete.json` with every measurement and its comparison. Live allocation counts require macOS `heap(1)`. To inspect the targets without a baseline or check the reference runs separately, use the reader directly.

```sh
python3 bench/compare.py "$out/core.json" --build "$out/build.json" --require-quiet --require-complete \
    --include "$out/scale.json" "$out/endurance.json" "$out/relink.json" "$out/idle-day.json" \
    --markdown > "$out/complete.md"
python3 bench/compare.py "$out/comparison.json" --build "$out/build.json" --require-quiet --all
```

## Record competing load

Set `BPI_BENCH_LOAD` to `gaming`, `busy` or `mixed` to label exploratory numbers as provisional. The JSON records this status and the host load averages. `bench/compare.py` warns when the measurements or the comparison baseline are provisional. The default is `unrecorded`. Set `quiet` only after other work stops.

```sh
python3 bench/conditions.py
python3 bench/conditions.py --mark gaming build/earlier-run.json
```

The first command checks six 5-second system-wide CPU intervals on macOS or Linux. By default it succeeds when every interval is at least 90% idle. This helps spot contention before running a test. It cannot detect competing GPU work or rule out later interruptions. The second command marks a completed file after a disruption is discovered. It preserves all measurements. Use a different output path for a quiet rerun.

For a comparison, pass `--require-quiet` to `run.py`, `endurance.py` or `relink.py` after other work has stopped.

```sh
python3 bench/run.py --require-quiet --suite startup --repeat 5 --out build/quiet-startup.json
```

The guard skips the run if you declared competing work or any of the six initial samples is below 90% idle. It records both 30-second windows in the report. The file stays provisional until the closing window passes. A busy finish saves the measurements with `load=mixed` and exits with a failure status. Flag any activity during the run separately with `--mark`. Add `--require-quiet` to `compare.py` to check that all inputs and baselines have both successful CPU observations. A manual `quiet` label alone does not satisfy this check.

## Run the suite

From the repository root, build both executables from the same checkout.

```sh
export PATH="$HOME/.blood/bin:$PATH"
make bench-build
python3 bench/checks.py
python3 bench/probes/checks.py
python3 bench/run.py --suite all --repeat 5 --idle 5 --out build/results.json
python3 bench/compare.py build/results.json --baseline bench/baselines/quiet-original-m4.json
```

Start with a shorter run when iterating. The macOS-only `--heap` option runs `heap --noContent` on the benchmark's own process during recovery and history sharing, outside any timed loop.

```sh
python3 bench/run.py --suite admission delivery --repeat 3 --sizes 1 8 32 --out build/agents.json
python3 bench/run.py --suite catalog --repeat 5 --out build/catalog.json
python3 bench/run.py --suite catalog-agents --repeat 3 --out build/catalog-agents.json
python3 bench/run.py --suite tui --strokes 48 --repeat 3 --out build/interactive.json
python3 bench/run.py --suite sharing --heap --repeat 3 --out build/sharing.json
python3 bench/run.py --suite sharing --sizes 64 --heap --settle 8 --repeat 3 --out build/rested.json
python3 bench/run.py --suite recovery --lifecycles 1000 --heap --repeat 3 --out build/memory.json
python3 bench/run.py --suite startup --preset classic --repeat 7 --out build/classic.json
python3 bench/run.py --suite admission tui --sizes 128 --repeat 5 --out build/extra-load.json
python3 bench/relink.py --repeat 5 --out build/first-launch.json
python3 bench/relink.py --phases --repeat 5 --out build/first-phases.json
```

Each run creates temporary homes, workspaces and agent directories. The default suites use an isolated local Chat Completions model with streaming replies, fixed credentials and retries disabled. Git worktrees, background processes, PTYs and sockets are real. No model account, network service or access to your normal sessions is needed. The startup case opens a blank project with the mock model already selected. The loaded suites use the default Cosmic features. Use a local filesystem and leave the terminal benchmark in the foreground.

### Profile-guided build

Use Python 3.9 or later and the LLVM profile tools that match the compiler. On macOS the build calls `xcrun llvm-profdata`. Elsewhere it uses `llvm-profdata` on PATH. To select a specific executable, set `LLVM_PROFDATA` to its path.

`make optimized` builds two instrumented release executables. Each trains in temporary homes, with a separate output directory for its LLVM counters. The CLI recipe covers default and classic launch, draft editing, listing commands, foreground and child streams, idle children, transcript restoration and direct MCP discovery. The benchmark host covers fresh and inherited admission, history sharing, messaging, cancellation, lifecycle cleanup, background jobs, editing during streaming, resume and search. The two profiles stay separate. The last step recompiles both release executables with their own merged profiles. The app uses the ordinary isolated CodeMode worker.

The build writes input and output fingerprints to `build/.optimized/build.json`. Pass a saved manifest to `compare.py --build` to verify the checkout, app and driver digests in the current measurements. For freshly linked executables it verifies the checkout and the app profile. Baselines can come from earlier builds. Matching builds are reused. Run `python3 bench/optimize.py --force` after building the worker to retrain from scratch. A change to a source file during training stops publication. Keep any compiler coverage diagnostics with the build log. Unexercised paths can still affect production behavior and latency. Both release variants run the same integration tests.

```sh
make optimized
make test-optimized
dir="$PWD/build/.optimized"
python3 bench/run.py --bpi "$dir/bpi" --driver "$dir/bench-native" \
    --suite all --repeat 5 --idle 5 --out build/optimized-results.json
python3 bench/run.py --bpi "$dir/bpi" --driver "$dir/bench-native" \
    --suite admission tui --sizes 128 --repeat 5 --out build/optimized-extra.json
python3 bench/relink.py --profile "$dir/bpi.profdata" --repeat 5 --out build/optimized-first.json
python3 bench/compare.py build/optimized-results.json --baseline build/results.json --all
```

Use the same `--bpi` and `--driver` options with `endurance.py`. On macOS, add `--heap` to both main measurements when comparing live allocations. Use `--profile` only with the matching checkout and compiler. The initial executable measurement always relinks an image. It records the merged profile digest separately.

### Forward an MCP catalog

The `catalog` suite loads 1, 32, 128 and 512 direct tools from a disposable stdio MCP server. The `launch.ms` interval starts before spawning `bpi` and includes Python peer startup. The `forward.ms` interval starts when the peer has serialized `tools/list` and is about to write it. Both end when the loopback server has read the last byte of the first inference request. The second interval includes a local timestamp write, pipe I/O, schema validation, tool selection, prompt preparation, serialization and request transport. Both processes read the system monotonic clock. After the timer stops, the harness checks the sole request, every tool name, description, parameter schema and order, the assistant reply and the client exit code.

The `remove.ms` and `replay.ms` measurements start at the same response boundary. They open a saved session after its server removes all 32, 128 or 512 tools. The first resume records the removals and the next resume replays them. Each check opens the JSONL session to verify that each tool was added and removed once. Stale tools in the provider request fail the run.

The `catalog-agents` suite parks eight explorers against a single peer with 256 direct tools, then repeats the run with the same tools deferred. Every provider request must show the expected set. The process tree must contain exactly one host and one server. The standalone `rss_mb` includes the MCP process. The `parent.rss_mb` and `parked.rss_mb` numbers cover only the app before and after launching the children. Add `--heap` on macOS to record live allocations in the app at both points. Each child must finish and write a verified report.

### Compare local model transports

The mock server uses the same loopback path as a local inference server. Use the same release binaries for both runs. `machine.bpi_local_http` records the selection. The default uses Blood sockets for this provider. The curl run exercises subprocess creation and upload costs. Neither timing represents internet latency or model inference.

```sh
BPI_LOCAL_HTTP=curl python3 bench/run.py --suite recovery delivery inherited sharing --repeat 3 --out build/curl.json
python3 bench/run.py --suite recovery delivery inherited sharing --repeat 3 --baseline build/curl.json --out build/local.json
```

## Terminal timing

Each run uses a dedicated PTY reader outside the process serving mock model streams. It inherits the same terminal descriptor as the launcher. The reader sends one byte, waits for the complete draft prefix and times through the end of the synchronized frame. Reader startup, transferring results and the variable pauses between strokes are outside the per-key timer. OS scheduling and terminal I/O are included. Frame time is the separate interval inside the native renderer.

The reader runs for all three clients. The case records `tui_observer` as `dedicated`. Older results shared a Python interpreter with the mock server, so many active streams could delay reading an already rendered key. When observer types differ, the report marks terminal metrics `observer-change` and omits percentage changes. Rerun both binaries with one harness to compare revisions.

## Compare other builds

The reference commands require a Pi executable and a prepared Cosmic checkout with its normal dependencies, including a Node version that can execute its TypeScript benchmark. Paths default to `pi` on PATH and `../cosmic-pi`. The reference harness reads the sibling workspace manifests. It leaves that checkout unchanged.

```sh
python3 bench/run.py --cases bpi pi cosmic --pi "$(command -v pi)" --cosmic ../cosmic-pi \
    --suite startup admission tui ui-memory large --sizes 1 4 8 --strokes 48 --idle 5 --repeat 3 \
    --out build/comparison.json
python3 bench/compare.py build/comparison.json --all --baseline \
    bench/baselines/quiet-comparison-m4.json
```

Pi contributes startup, memory, interactive resume and input latency while the foreground model streams. Pi with Cosmic adds the reference admission harness and loaded PTY runs at 1, 4 and 8 children. The reference load uses the upstream default child limits. Higher native loads and internal frame timing have no upstream equivalents. Avoid projecting unmeasured points. The historical 1.36, 1.92 and 3.05 second admission medians for 1, 4 and 8 agents are context only. The executable reference is [bench-subagent-start.ts](https://github.com/mattleong/cosmic-pi/blob/a9d7fe4d72f8575936fcf775f72c00c09f0c41f5/scripts/bench-subagent-start.ts).

A slow reference can hit Cosmic's own child handshake timeout before any stream starts. Use `--ui-batch-size 4` for a separate comparison with at most four launches per setup call. Apply it to both programs. This changes only how the PTY workloads reach full concurrency. Input timing still requires every requested stream plus the foreground model to be live together. The idle sample still requires all children to be waiting, with every report verified afterwards. The admission harness always times exactly one full 1, 4 or 8 child call. Record handshake failures separately.

## Inspect startup phases

In a terminal run `BPI_TIMING=1 BPI_STARTUP_BENCHMARK=1 bpi --no-session --no-approve --offline`. The command draws the initial frame, drains terminal replies for up to 150 ms and exits without sending a prompt. It writes the phase breakdown to stderr. `TOTAL` ends at the initial draw. It excludes OS process launch, time before CLI argument parsing, reply draining and cleanup. Use the external interactive startup measurement below for the actual release budget.

Pi's `PI_TIMING` and `PI_STARTUP_BENCHMARK` also work. A `BPI_` value wins when both are set. Timing alone is available in print, JSON and RPC modes. The startup benchmark switch requires a terminal.

Use this separate control to see how much first-execution delay also affects a program with no editor. It needs the local C compiler and the profile from `make optimized`.

```sh
python3 bench/probes/first_exec.py --repeat 6 --require-quiet --out build/first-exec.json
python3 bench/compare.py build/first-exec.json --build build/.optimized/build.json --all --require-quiet
```

Each round links a tiny program that writes one byte, the same program with a constant section about the size of `bpi`, and a new release build of `bpi` invoked with `--version`. The order rotates each round. The timer starts before launch and stops at the first byte on a pipe. Each executable runs twice and must exit successfully with the expected output. The probe records sizes and hashes and rejects reused images. Linking, hashing and exit checks stay outside the timer. Results characterize this host and launch path. They cannot isolate a particular OS service or replace the interactive PTY measurements.

## Timing boundaries

| Suite | What the numbers include |
| --- | --- |
| `startup` | A 120 × 40 PTY is ready before the timer starts. Release a waiting process into exec and wait for bracketed paste, the model label and the end of a synchronized frame. Run `--version` once with a separate disposable home before the suite. Cold uses a new user profile. Warm uses a second process in that profile. No OS file-cache flush. Files without `startup_prime` may include a first-ever executable launch in the initial cold sample. |
| `relink.py` | First exec of each newly built release binary, followed by a second exec. Each executable has a distinct digest. Build time is outside the timer. macOS first-launch processing can dominate. |
| `admission` | Start inside the ready Blood host immediately before tool preparation. Stop after native `agent_start` returns its receipts. Include validation, child session construction, permissions and scheduling. Exclude parent startup, interprocess command I/O, receipt export and waiting for inference. A local server holds replies until admission returns. Child work may start concurrently. |
| `history` | Same interval as admission with 1,024 parent messages. Fresh explorers see no history. Forked explorers must receive every numbered row in order. The ordinary admission case seeds one row. |
| `catalog` | From process launch or the serialized MCP response to receipt of the complete first model request. See [the catalog fixture](#forward-an-mcp-catalog). |
| `catalog-agents` | Host and process tree memory with eight children and 256 tools. Direct and deferred exposures use identical schemas. |
| `worktree` | A separate writer launch in a temporary Git repository with a dirty tracked file. Time launch including snapshot, checkout and prompt admission. Time completion and cleanup separately, verifying dirty file and index preservation. |
| `stream` | Release all local streams at one barrier. Report start through all HTTP requests ready, release through verified completion and end-to-end wall time. Each child gets 50 deltas with a 3 ms delay, then its completion marker. |
| `memory` | Fresh agents waiting in `agent_contact_parent`, with each waiting state verified. Sample the native host and all descendants, then answer every question and verify every report. |
| `sharing` | Seed both parents with identical 1,024-message histories. Compare fresh children and children that inherit the branch. Record the parent, all children waiting for replies and the same parent after cleanup. `sharing.extra` subtracts each parent's starting allocation and the fresh-child cost. Pass `--heap` to distinguish live allocations from resident pages. `--settle 8` records an extra census after eight idle seconds, including the remaining OS thread count. The mock checks every history row in order and every child must finish. |
| `inherited` | Repeat streaming and memory with forked contexts of 1,024 rows. The fresh-idle targets apply only to fresh agents. |
| `ui-memory` | Use the uninstrumented release on a PTY through 32 children. For 64 use the widened measurement host with frame timing disabled. Confirm every child is waiting via `agent_read`. Sample the whole process tree with the foreground model idle, send replies and verify every saved report. |
| `events` | Park every stream at the same barrier, emit 50 distinct text deltas per child, then compare the supervisor's live view against the entire ordered stream before allowing completion. Fail on missing, reordered or duplicated content. Verify every finished report. |
| `large` | Restore a 10,000-message linear JSONL branch. Time the ready agent through session replacement and separately measure process launch through a first frame containing the final message. Verify all message ordinals outside the native timer. Search 100,000 styled rows using the real transcript search, including first index construction, then measure a follow-up query. Check every matching row. |
| `delivery` | From native tool preparation through the targeted worker accepting an `agent_send` reply, in microseconds. For stop, measure through the child observing the cancellation, in milliseconds. Report subsequent batch drain separately. Use 128 recipients each by default, in fresh groups of 16 waiting children. |
| `tui` | Keep the foreground and all selected children streaming throughout editing. Time single-byte PTY writes through the first synchronized frame showing the changed draft. Vary cadence. The instrumented build also times layout through terminal write, after rate limiting. Retain editing-window samples and report the worst loaded per-size p95 for each metric. |
| `background` | Real shell children blocked on individual FIFOs. Verify readiness, log content, counts, waits, exit status, notification delivery, clear and process cleanup. Time release through all notifications separately from dispatch. |
| `recovery` | Warm up eight children, reset, run 1,000 complete lifecycles in batches of eight and sample every batch. Check the 50-leaf retention bound. Compare warmed, retained, cleared and replacement-session memory in one process. Check every billed turn. `entry_storage_mb` is the allocated capacity of the session's entry vector times the compiled entry size. It excludes indices and separately allocated data. Optional live allocation counts distinguish allocated bytes from RSS. |

With `relink.py --phases` the benchmark requests the built-in first-frame diagnostic. The inner timer starts at the beginning of Blood's `main` and ends immediately after the first draw. `outside_main.ms` subtracts that duration from the PTY measurement. It includes the launch barrier, exec, loader, runtime initialization and terminal delivery. It cannot attribute the delay to a particular OS service. The phases are printed after terminal restoration and stay outside the timed interval.

## Check endurance

Run the short fixtures before the full matrix. The default `all` covers the seven finite workloads. The 24-hour idle run requires `--suite soak`. It keeps a single uninstrumented interactive session open with offline settings and checks that it stays alive. Monitor the `.json.partial` file between checkpoints. The completed result replaces it atomically.

```sh
python3 bench/endurance.py --quick --suite all soak --out build/endurance-smoke.json
python3 bench/endurance.py --suite all --out build/endurance.json
python3 bench/endurance.py --suite branches --repeat 3 --heap --out build/branches.json
python3 bench/endurance.py --suite soak --interval 300 --out build/idle-day.json
python3 bench/compare.py build/endurance.json --all
```

| Suite | Verification |
| --- | --- |
| `lifecycle` | Complete 10,000 assignments and compare warmed live allocations with those remaining after resetting the workers and switching session. The normal `recovery` suite measures the separate 1,000-cycle time goal. |
| `pressure` | Keep one process alive through eight batches of 64 children inheriting a 1,024-message log. Record parked and post-session thread counts, live allocations and RSS each time. Show growth from cold and after the first entire batch. Verify the actual history, all 512 reports and each session’s usage ledger. |
| `branches` | Begin with 1,024 messages. Start one child, add a message to the parent, then start another until 16 are parked. Append one more message before replying in reverse order. The mock checks every row in order on each child's first and second request. Report first admission, mean subsequent admission, resident memory and optional live allocations before launch, while parked and after cleanup. |
| `messages` | Send 100,000 numbered messages through the registered child's mailbox route to its parent. Drain in groups of 12, construct the prompts and verify order, sender, recipient and a final empty mailbox. Compare both parked and post-cleanup allocations against a warmed run. This isolates delivery from transcript persistence and model replies. |
| `cancel` | Start 1,000 shell jobs in groups of eight. Observe the shell and its sleep child alive before using `stop_all`. Require a stopped receipt for each and check both process IDs for up to two seconds after each batch. |
| `sessions` | Switch to 1,000 distinct sessions after ten warmups. Count open descriptors by type with `proc_pidinfo` on macOS or procfs on Linux. Sample peaks for descriptors and threads every 50 switches. Outside the timer, wait for exactly one live Intercom registration, check that the socket and credentials changed and that the old socket is gone, then compare stable descriptor counts by type. `registration.ms` includes the final registry read and any wait with 1 ms polling. |
| `output` | Pipe one decimal GB through a background task. Sample the host's RSS every 3 ms, verify the final log marker, the amount evicted by the bounded log and producer cleanup. This samples the agent's incremental memory while draining output. Idle memory separately counts every process. |
| `soak` | Wait 86,400 monotonic seconds after a one-second warmup. Record elapsed time, wall time, CPU, RSS, physical footprint, descriptor counts and live allocation changes. Shorter `--seconds` runs have distinct metric names. |

On macOS the endurance runner calls `heap --noContent` outside timed intervals. Use `--no-heap` to collect only process metrics. Other platforms omit live allocation values. Quick runs use smaller, separately named workloads and cannot satisfy the full-size goals.

## Separate mailbox traffic from session changes

The endurance test compares the first waiting child to another in a new session. To find out whether growth follows message volume or session replacement, run the optional retention probe after `make optimized`.

```sh
python3 bench/probes/retention.py --require-quiet --repeat 3 --out build/retention.json
python3 bench/compare.py build/retention.json --require-quiet --build build/.optimized/build.json --all
```

The first phase sends 120 warmup messages, then drains ten batches of 100,000 on the **same** waiting child. It checks sender, recipient, sequence, prompt contents and an empty queue. The second phase opens three independent hosts. Each switches through 1,024 sessions, either empty, after a completed assignment, or after an exchange with a waiting child. All assignments must complete and each replacement must have a unique session ID and no children from the previous session.

Read `mail.1000000.delta.allocated_mb` alongside `rotation.waiting.1024.since_32.delta.allocated_mb`. Check the cold snapshot and the samples at every power of two before concluding that early growth has leveled off. Compare thread and descriptor counts at the same points. The allocation numbers require macOS `heap(1)`. The diagnostic records its own script digest alongside the release and driver fingerprints. Use `--quick --no-heap` for a short correctness check.

## Measure cleanup after a wide burst

A worker can finish before the Blood task pool retires its OS thread. Use the same host to capture four states. `parent` includes the seeded history. `parked` includes every waiting agent. `cleanup` samples 250 ms after all replies, completions and the session reset. `rested` waits an additional `--settle` seconds.

```sh
python3 bench/run.py --suite sharing --sizes 64 --heap --repeat 1 --settle 360 \
    --bpi build/.optimized/bpi --driver build/.optimized/bench-native \
    --require-quiet --out build/after-burst.json
python3 bench/compare.py build/after-burst.json --all
```

Allow at least twelve minutes for one fresh and one inherited branch. Read thread count together with live allocations, physical footprint and resident memory. A thread can keep memory allocated even when some of its pages are no longer resident. Compare the retained pool with `pressure`, `lifecycle` and `soak` to distinguish a one-time increase from continuing growth.

## Track repeated inherited sessions

Before the first pressure sample the observer allows up to two seconds for a transient registration helper to exit. This covers clients that use `ps` for the initial Intercom identity. A helper still present at any waiting or cleanup checkpoint fails the run immediately.

```sh
python3 bench/probes/bursts.py --heap --require-quiet --out build/bursts.json
python3 bench/compare.py build/bursts.json --all --build build/.optimized/build.json --require-quiet
```

This longer diagnostic repeats the pressure workload in one host for 160 batches of 64 agents, giving 10,240 verified completions. Each session starts with 1,024 history rows. Every agent has to read the right history, ask its parent a question and complete after the parent replies. The host switches sessions after each batch. The observer samples all children waiting together and samples again 250 ms after each cleanup. Read `cases.bpi.observations` for the full sequence. The summary reports the peak, final level and changes since the first and halfway points. These are separate from the 10,000-lifecycle budget. To check the setup quickly, use `--batches 4 --width 3 --rows 16 --no-heap`.

To plot the cleanup measurements from two builds, run this command with results from matching quiet runs. The chart uses the median across repeats at each session.

```sh
python3 bench/probes/memory_chart.py build/before/bursts.json build/after/bursts.json --out build/memory.svg
```

## Reading the output

`run.py` writes a JSON object with `schema`, `machine`, `settings`, `goals` and per-client `cases`. Each case includes the raw measurements from every repeat, summaries, and executable hashes. New runs also record a checkout digest, Git revision when available, toolchain and machine information. The checkout digest identifies the source at launch. Rebuild after editing to ensure it corresponds to the binary. A `.partial` file contains completed rounds if a later measurement fails.

Use `--baseline FILE` with `run.py` to include percentage changes in each metric. The offline reader accepts several older runs. For a given case and metric, the last matching file supplies its comparison. Inspect the settings before attributing a difference to a code change, particularly for CPU, memory, strokes, concurrency and loopback streaming.

```sh
python3 bench/compare.py build/results.json --case bpi --all --json > build/trends.json
python3 bench/compare.py build/results.json --case bpi --check
```

`--check` enforces measured `bpi` regression budgets in [targets.json](targets.json). `--check-v2` enforces measured [aspirational targets](targets-v2.json). Neither flag requires that unrelated suites ran. A `!` marks an exceeded limit. A zero target is checked against the maximum across all repeats. CPU, cleanup growth, search, resume and incremental output memory use strict upper bounds.

Results retain all samples, medians, median absolute deviations (MAD), min, max and nearest-rank p95. For a metric named `p95` the median summarizes the per-run p95 values. Use comparable settings on the same machine. A slowdown of at least 5% prompts review. With fewer than three samples per side the report asks for a repeat. Otherwise it compares the change against twice the estimated standard deviation of the median difference, using 1.4826 × MAD to estimate each run's deviation and a normal approximation. A change within that range is flagged as noisy. Reproduce changes on a quiet system before drawing conclusions. Investigate sustained increases of 5–10% and explain or fix increases above 10%.

RSS is in decimal MB, summed across the app and its descendants. Shared pages can contribute to several processes. macOS reports summed physical footprint separately. CPU uses process-tree user and system time divided by elapsed wall time, with one saturated core equal to 100 percent. Sampling includes reaped-child counters and currently visible descendants. The fixture server and Python launcher are outside that tree. The report identifies the process sampler in `machine.process_tree`. It uses `proc_listchildpids` on macOS and per-thread children in procfs on Linux where available. The recovery timer includes each sample. `lifecycle.N.sampling.seconds` isolates that cost. Historical runs without this field used a system-wide `ps` per batch and need a matched rerun for lifecycle comparisons. Short windows, retirement of idle worker threads, machine load and filesystem caches all affect results. Linux uses procfs and has no Darwin footprint counters.

The scale matrix is 1, 4, 8, 16, 32 and 64 children. The public limit is 32 direct children. The benchmark host alone allows 128 simultaneous children. It submits groups of up to 32 in one timed interval. Pass `--sizes 128` to `--suite admission tui` for the extra load point. The installed limit stays at 32. All timing cases check receipts, distinct children and successful completion. Native admission uses `agent_await` in groups of up to 12 after stopping the timer. Every expected report must end with the assigned token. Loaded PTY tests read saved reports independently. Cancellation expects stopped agents and measures the drain separately.

To audit coverage across the main run, load tests, new images, and endurance probes, use files from the same revision. The first file containing each metric supplies its samples. This keeps the separate 128-child test from replacing the main matrix's worst input latency. Baselines use the last matching file per metric. The Markdown and JSON reports retain source names.

```sh
python3 bench/compare.py build/results.json --case bpi --markdown --require-complete \
    --include build/extra-load.json build/first-launch.json build/endurance.json build/idle-day.json \
    --baseline bench/baselines/quiet-original-relink-m4.json bench/baselines/quiet-original-endurance-m4.json \
      bench/baselines/quiet-original-128-m4.json bench/baselines/quiet-original-m4.json > build/scorecard.md
```

`--require-complete` fails if either target set includes an unmeasured metric. Add `--check` or `--check-v2` to require acceptable values too. Omit `--require-complete` when the soak is still running.

## Optional live round trip

This deliberately separate command sends one real prompt, which may incur a charge. Pass a provider's environment variable **name**, never its value. The invocation uses the provider's public endpoint and an empty working directory. It disables tools, plugins, automatic discovery, retries and persistent session storage. The result contains model and provider IDs, usage and total duration including startup, network and inference. The script suppresses raw provider output.

```sh
python3 bench/e2e.py --live --provider openai --model gpt-4.1-mini \
    --key-env OPENAI_API_KEY --out build/live.json
```

The routine suite and verifier do not run this command with live credentials. The verifier sends the same fixed prompt to a local test server.
