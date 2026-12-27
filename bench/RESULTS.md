# blood pi 0.0.1 on an M4 Pro

The release met **16 of 17 original budgets** and **23 of 32 measured Moonshot v2 goals**. The remaining goal, live allocation growth after 24 hours idle, is pending.

With 64 children inheriting a shared 1,024-message history, resident memory fell from 250.58 MB to 50.10 MB. The first execution of a newly linked app still took 332.2 ms. Launching the same executable again took 4.52 ms.

These results use a 24 GB Apple M4 Pro, macOS 26.5.1 and Blood 0.0.23. The release uses the profile-guided app `b0dfa514489e` and benchmark driver `663c1d890abb`. The comparison build is the release build before the performance work, app `d8b7f9b9f5c4` and driver `2d26c91e5668`. The changes include both code and compiler optimization. The frozen inputs match commit `e50ad86`. Some measurements predate the first commit, so the source digest in the manifest identifies the checkout. [UPSTREAM](../UPSTREAM) identifies the reference clients.

## Comparing three clients

The table compares three clients run in rotation. Each used temporary profiles and local model fixtures. The Cosmic reference loaded all nine workspace entry points. A dash means the client has no corresponding workload in this suite.

| Workload | blood pi | Pi | Pi + Cosmic |
|---|---:|---:|---:|
| Fresh profile, ms | 3.048 | 202.1 | 3700 |
| Warm profile, ms | 2.291 | 144.2 | 995.9 |
| Idle CPU, % | 0.009406 | 0.006285 | 1.165 |
| Idle RSS, MB | 7.7 | 147.3 | 308 |
| Resume to first frame, 10,000 messages, ms | 36.02 | 404.3 | 4075 |
| Admit 1 fresh, ms | 0.1424 | — | 1105 |
| Admit 4 fresh, ms | 0.2248 | — | 1162 |
| Admit 8 fresh, ms | 0.3382 | — | 1583 |
| Editor + 8 waiting children, MB | 14.7 | — | 3157 |
| Input p95, foreground only, ms | 0.3645 | 1.727 | 1.814 |
| Input p95, 8 children, ms | 0.4431 | — | 2.497 |

The eight-agent measurement starts in an initialized parent, times the whole read-only batch through the admission receipt and verifies each child's report outside the timer. The native host admits tasks inside one process. Cosmic starts Pi RPC children. There is no worktree setup or remote inference in this measurement. The reference harness permits early replies to overlap later admissions. The native fixture holds model replies until admission completes.

Cold profile startup uses an executable that has already run. The second launch reuses the profile. The clients have different features, so the vanilla and Cosmic columns answer different questions.

## Scorecard

**Before** and **Release** show medians from the native matrix. The three-client run above is independent and uses 48 keystrokes per load level. The native matrix uses 64. Each p95 row shows the median of the per-run percentiles. The range spans the smallest and largest results across repeats. **Bold limits were missed**. Zero-tolerance checks must pass every repeat. For other goals, the benchmark compares medians before rounding.

### Launch and history

| Workload | Before | Release | Release range | Original | v2 |
|---|---:|---:|---:|---:|---:|
| First execution of a new image, ms | 333.8 | 332.2 | 320.4–426.4 | **≤ 30** | **≤ 50** |
| Second execution, ms | 5.444 | 4.521 | 3.866–5.109 | ≤ 10 | — |
| Fresh profile, ms | 4.098 | 3.085 | 3.061–5.082 | ≤ 30 | **≤ 3** |
| Warm profile, ms | 3.329 | 2.32 | 2.279–3.094 | ≤ 10 | **≤ 2** |
| Editor RSS, MB | 11.65 | 7.684 | 7.684–7.7 | ≤ 12 | **≤ 6** |
| Idle CPU, % | 0.04527 | 0.009927 | 0.008429–0.01136 | < 0.1 | < 0.01 |
| Load 10,000 messages, ms | 22.76 | 18.47 | 17.99–18.49 | — | < 100 |
| Search 100,000 lines, ms | 74.09 | 10.97 | 10.83–11.1 | — | < 20 |

Five distinct binaries linked with the same profile test first execution. A separate five-image diagnostic reported a median 320.73 ms total, 7.07 ms in the instrumented code from main to the first draw, and 313.38 ms outside it. This last interval includes launching the process, runtime initialization and delivering the frame. It does not isolate any one OS service. Each column is summarized independently, so medians may not sum exactly.

In six additional rounds a 33 KB program that writes one byte first produced output after 216.8 ms. The same program with a 15 MB constant section took 304.8 ms and a newly linked `bpi --version` took 321.8 ms. Their second executions measured 4.02, 4.12 and 3.78 ms respectively. These [control runs](README.md#inspect-startup-phases) time a pipe, so they cannot stand in for the interactive score. They show that much of the initial delay also affects programs with no editor.

Loading history times the session engine. The first-frame comparison above also pays for process startup and terminal rendering.

### Agents

| Workload | Before | Release | Release range | Original | v2 |
|---|---:|---:|---:|---:|---:|
| Admit 1 fresh, ms | 0.235 | 0.1332 | 0.1262–0.1387 | ≤ 1 | **≤ 0.05** |
| Admit 8 fresh, ms | 1.137 | 0.331 | 0.3147–0.3483 | ≤ 10 | ≤ 0.5 |
| Admit 32 fresh, ms | 3.662 | 1.414 | 1.004–1.52 | ≤ 50 | ≤ 2 |
| Admit 64 fresh, ms | 6.28 | 3.264 | 3.052–3.812 | — | ≤ 4 |
| Admit 128 fresh, ms | 20.55 | 7.952 | 7.527–8.765 | — | ≤ 8 |
| Message p95, µs | 65.17 | 12.83 | 12–20 | ≤ 50 | **≤ 10** |
| Cancel acknowledgement, µs | 41.88 | 5.875 | 5.583–6.042 | ≤ 1000 | ≤ 15 |
| 1,000 lifecycles, s | 1.79 | 0.3394 | 0.3386–0.3406 | — | ≤ 1 |
| Host + 8 fresh, MB | 19.15 | 12.24 | 12.14–12.26 | ≤ 40 | — |
| Host + 32 fresh, MB | 40.32 | 25.74 | 25.67–25.82 | ≤ 100 | — |
| Editor + 8 fresh, MB | 24.54 | 14.75 | 14.63–14.84 | ≤ 40 | ≤ 16 |
| Editor + 32 fresh, MB | 47.32 | 28.28 | 28.16–28.3 | ≤ 100 | ≤ 32 |
| Editor + 64 fresh, MB | 75.66 | 46.76 | 46.56–46.81 | — | ≤ 48 |
| Host + 8 inherited, MB | 54.21 | 19.19 | 19.17–19.22 | — | ≤ 25 |
| Host + 32 inherited, MB | 141.6 | 32.59 | 32.47–33 | — | ≤ 50 |
| Host + 64 inherited, MB | 250.6 | 50.1 | 50.04–50.14 | — | ≤ 80 |

Main runs cover 1, 4, 8, 16, 32 and 64 children with fresh and inherited contexts. Only the benchmark driver permits more than 32 direct children. It submits groups of at most 32 within one timer. The separate 128-child measurements are stress tests. The editor rows include its process tree. The host rows measure the session engine without a UI. RSS is summed in decimal MB, so pages shared across processes can be counted more than once.

A separate isolated writer took 178.3 ms to launch with a real Git worktree, then 125.0 ms to finish and release it. The test uses a small disposable checkout with an unstaged change. Repository size, hooks, network and provider response time can change what you see in practice.

### Interactive rendering

| Workload | Before | Release | Release range | Original | v2 |
|---|---:|---:|---:|---:|---:|
| Worst frame p95, ms | 0.3468 | 0.153 | 0.1515–0.1535 | ≤ 4 | — |
| Worst input p95, ms | 0.998 | 0.6536 | 0.6367–0.6747 | ≤ 4 | — |
| Input p95 at 0 children, ms | 0.4416 | 0.4155 | 0.4119–0.4183 | — | **≤ 0.2** |
| Input p95 at 8 children, ms | 0.6032 | 0.4036 | 0.3591–0.4603 | — | **≤ 0.3** |
| Input p95 at 64 children, ms | 0.9289 | 0.5102 | 0.4866–0.5375 | — | **≤ 0.5** |
| Input p95 at 128 children, ms | 0.9391 | 0.8322 | 0.6894–0.939 | — | ≤ 1 |
| Frame p95 at 64 children, ms | 0.305 | 0.1326 | 0.1288–0.153 | — | ≤ 0.2 |
| Dropped events at 64 children | 0 | 0 | 0 | — | 0 |

Input latency runs from sending a real byte through the PTY to reading the complete synchronized frame containing the new draft. Frame timing measures work inside the renderer. The two worst-case rows take each run's highest p95 over all six nonzero main loads, then the median across runs. The 128-child test is reported separately.

### Endurance

| Workload | Before | Release | Release range | Original | v2 |
|---|---:|---:|---:|---:|---:|
| Growth after 10,000 lifecycles, MB | 0.05584 | 0.01803 | 0.01803 | — | < 2 |
| Growth after 100,000 messages, MB | 0.00368 | 0.00512 | 0.00512 | — | < 1 |
| Growth after 24 hours idle, MB | — | Pending | — | — | < 2 |
| Orphans after 1,000 stops | 0 | 0 | 0 | — | 0 |
| Leaked FDs after 1,000 switches | 0 | 0 | 0 | — | 0 |
| 1 GB of output, peak extra RSS in MB | 1.868 | 1.524 | 1.507–1.524 | — | < 10 |

The first three rows measure live allocation growth with macOS `heap --noContent`. RSS can remain higher after allocator pages become reusable. The 10,000-lifecycle repeats took a median 3.55 s. The median cleanup increase was 18,032 bytes and the largest was 0.018 MB. After 100,000 messages, the median change was 5,120 bytes. Every cancellation run observed 2,000 PIDs across 1,000 process groups and confirmed all had exited.

**Pending — 24 hours idle.** The active run on the frozen app passed its opening CPU check on December 27, 2026 at 22:54 UTC. Its last heap measurement and closing CPU check are outstanding. The score excludes this goal. Earlier runs overlapped gaming and are provisional regardless of their closing readings.

## How memory behaves after a burst

The matched fresh and inherited tests start from the same 1,024-message parent. The extra live allocations for giving 64 children its history fell from 154.56 MB to 2.07 MB. Children share the immutable prefix. Each sees the history at its own launch point and keeps subsequent turns private. The benchmark verifies the exact ordered history each child receives.

Eight back-to-back batches of 64 inherited children showed a median change of 2,000 bytes between the first and the last cleanup. Over those same checkpoints, RSS changed by 3.87 MB. On the earlier build it changed by 93.34 MB. The Blood task pool keeps idle workers available after a burst.

In a separate recovery run, 64 inherited children left 68 threads at the first cleanup. After six minutes the same process had 13. Live allocations fell from 73.80 MB to 15.89 MB. RSS was still 41.84 MB and the macOS physical footprint was 17.30 MB. The process stayed open between measurements.

### Reusing one process over 160 sessions

In a separate [repeated-session test](README.md#track-repeated-inherited-sessions), each build completed 160 batches of 64 agents. All 10,240 children saw the expected history, contacted the parent and finished. Between sessions 80 and 160, post-cleanup RSS increased by 0.79 MB in the release and by 11.47 MB on the original build. Over that same interval the release added 640 bytes of live allocations. Each line represents one complete run.

![Post-cleanup RSS over 160 sessions. The original build ended at 460.75 MB and blood pi ended at 62.50 MB.](memory-m4.svg)

## Regression review

The comparison script checks medians and flags increases of at least 5% that exceed its estimate of measurement noise. These are prompts for investigation. Three runs give limited evidence, especially for sub-millisecond latencies. Follow-up runs below are separate measurements. They do not replace scores in the main matrix.

The main comparison flagged 29 increases beyond the noise threshold. Of those, 24 exceeded 10%. Five involved CPU, three involved the time to observe background jobs or deliver their notifications, and 21 involved retained heap objects or bytes. Byte deltas below use decimal units. The object counts come from macOS `heap`. Two snapshots can have different object counts even when similar numbers of bytes are live.

### Idle workers and shell jobs

In the short idle windows, CPU rose for 8 and 32 fresh children and 4, 16 and 32 inherited children. The largest relative change was 26% at 8 fresh children, from 0.00609% to 0.00766% of one core. The increase is small in absolute terms, at most 0.0016 percentage points. The five-second samples do not establish whether it persists over longer periods. The separate editor-only CPU result is close enough to the 0.01% limit that some repeats exceeded it.

Waiting for all ready markers took 2.89 ms for 4 processes and 1.53 ms for 64, up 18% and 7% respectively. At 32 processes, the time from releasing the jobs to collecting the last notification rose 12%, from 8.91 to 9.98 ms. Each job runs in a real shell. The notification measurement includes dispatch, shell exit, process scheduling and the collector's 1 ms polling interval. The largest increase was 1.06 ms. All notification counts, exit statuses, logs and process cleanup checks passed. These are open timing regressions. Longer quiet repeats of the CPU and job measurements were not completed for this candidate.

### Objects retained after cleanup

- **One batch.** Both fresh and inherited workers retained more objects at all six batch sizes after the first cleanup. A single fresh child left an additional 67,472 bytes, and a single inherited child left an additional 70,432 bytes. After 64 inherited children the number of additional objects rose from 390 to 809, while the live byte count increased by 90,736 bytes, or 0.13%. The RSS change fell from 252.2 to 41.3 MB. A diagnostic on an intermediate build reclaimed 45,888 bytes in 174 objects by clearing cached tool sets after 64 children. A second clear freed nothing. This explains part of the difference. The exact origin of the remaining objects is unresolved.
- **Repeated work.** Clearing workers after 1,000 assignments left 48 additional objects against the warmed count, compared with 2 previously. That difference cost 3,680 bytes. The session keeps accounting entries for each turn. After replacing the session, growth dropped from 55,840 to 23,104 bytes. Eight batches of 64 inherited workers left 163 more objects than the original build relative to a cold process. From the first cleanup to the eighth both builds added just one object at the median.
- **Diverging histories.** With 16 children started at successive points in a changing parent history, post-cleanup growth rose 5.35% from 13.864 to 14.605 MB. The RSS increase fell from 77.56 to 21.07 MB. The test checked the ordered history at both turns for each child. The additional 0.74 MB remains unexplained. The longer run above exercises repeated shared histories, so it cannot rule out growth specific to divergent histories.
- **Messages.** After draining 100,000 messages the waiting worker's host retained 23,696 bytes in 66 additional objects against its warm measurement, up from 4,816 bytes in 13. After session replacement the increase was 5,120 bytes in 18 objects, up from 3,680 in 9. A separate three-run check kept the same child parked and emptied its mailbox ten times after 100,000 messages each. At one million deliveries, RSS, live bytes and object counts were unchanged from the warm measurement in every run. In separate processes, the median change in live bytes between session switches 32 and 1,024 was zero with either a completed worker or a waiting worker in each session. All descriptor samples in that probe stayed at eight.

### Repeatability of short timings

Eleven additional runs per build confirmed the direction of the admission and messaging changes. At eight agents the median went from 1.154 ms to 0.382 ms. Message p95 went from 56.88 to 10.46 µs, still above the 10 µs goal. The release's 32-agent admission ranged from 1.13 to 2.37 ms around a 1.74 ms median. The 2 ms goal is a median target. A single batch can take longer.

For these checks, see the `-admit` and `-retention` measurements in `bench/baselines/`. They use the same frozen app or benchmark driver as the main table.

## Reproduce the measurements

Run the [release comparison](README.md#repeat-a-release-comparison) from the source tree. The archived JSON retains the samples for the completed measurements. The commands below reproduce this snapshot. They intentionally omit the day-long test and the completeness check. The full release procedure requires both. Each quiet input passed six five-second CPU readings at or above 90% idle before and after measurement. This checks both ends of a run. It cannot establish continuous system-wide inactivity. Earlier development, gaming and mixed-load results live under `bench/baselines/archive/` and are excluded here.

```sh
set -e
base=bench/baselines
python3 bench/compare.py "$base/quiet-native-m4.json" \
    --include "$base/quiet-native-128-m4.json" "$base/quiet-native-endurance-m4.json" \
              "$base/quiet-native-relink-m4.json" \
    --build "$base/quiet-native-m4.build" --require-quiet \
    --baseline "$base/quiet-original-relink-m4.json" "$base/quiet-original-endurance-m4.json" \
               "$base/quiet-original-128-m4.json" "$base/quiet-original-m4.json" \
    --json
python3 bench/compare.py "$base/quiet-native-comparison-m4.json" --require-quiet \
    --build "$base/quiet-native-m4.build" --all
```

LLVM reported one stale `std.sync.wait_nap` function in each fresh training cycle, with a discarded count upper bound of zero. The manifest records the compiler, profile and executable hashes. All of the measured workloads used local fixtures.
