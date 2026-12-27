# Reading the M4 Pro measurements

Each `.json` file is the raw output of one benchmark invocation. The filenames identify the build and workload. Each `.build` file is the unedited JSON training manifest for an optimized pair of executables. Pass it to `bench/compare.py --build` to check the recorded checkout and binaries. For newly linked launch probes the reader checks the profile in place of an executable hash.

| Group | Scope |
|---|---|
| `quiet-original*` | Release from before performance changes. Replayed with the dedicated PTY observer so both versions use the same timing boundary. |
| `quiet-optimized*` and `quiet-comparison-m4.json` | Intermediate profile-guided build. The three-client run uses the same manifest as the native runs. |
| `quiet-release*` | Profile-guided build including the background log reader, Intercom process identity cache and child receipt changes. |
| `quiet-tuned*` | Intermediate build with borrowed validation schemas, one Intercom publisher across session changes and coalesced editor updates during streaming. |
| `quiet-native*` | Profile-guided build used in the [M4 Pro results](../RESULTS.md). It also reads the process start time through the macOS kernel for Intercom. |
| `archive/early/` | Development samples collected before load checks. Many have different settings, coverage or observation methods. |
| `archive/gaming/` | Provisional samples collected during gaming. |
| `archive/mixed/` | Provisional samples with competing work or a failed CPU window. |

The candidate scorecard covers the main file, `-128`, `-endurance` and `-relink`. The 24-hour idle result is **pending**. Local `*-24h-m4.json` outputs here are ignored until reviewed. Only `quiet-native-repeat-24h-m4.json` was started on the frozen build after gaming ended. The earlier `idle-24h`, `quiet-optimized-24h`, `quiet-release-24h`, `quiet-tuned-24h` and `quiet-native-24h` measurements overlapped gaming. Treat those local files as mixed load even if the closing CPU test passes.

Use the main file first, then `-128`, `-endurance`, `-relink` and a verified day-long measurement if available. Use the reverse order for `--baseline`. Separate files such as `-comparison`, `-phases` and `-recovery` answer narrower questions and do not replace the main matrix.

Use `--require-quiet` to check the opening and closing observations on both sides of a comparison. A quiet window describes the CPU at that boundary. It cannot certify that an entire day was free of other activity. Never merge provisional runs into a quiet scorecard.

See [the benchmark guide](../README.md) for reproduction commands and definitions.
