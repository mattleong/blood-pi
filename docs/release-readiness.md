# Vampyre 0.0.1 release readiness

**Recommendation — ship with caveats** for daily terminal work on Apple silicon macOS. The tested workflows cover a typical Pi session with the seven native Cosmic features. Use the installed build for everyday work within that scope, keeping the previous Pi profile available for extension-dependent tasks. The main migration risk is a workflow that still depends on a custom extension.

The executable is `vamp`. Source commit `e50ad862288679bfc032c03d7fc1f78f1533158a` contains the frozen program, worker, tests and measurement tools. [UPSTREAM](../UPSTREAM) pins Pi 1.12.0 and the Cosmic reference. The [M4 Pro results](../bench/RESULTS.md) identify the exact profile-guided executables. The [install and upgrade guide](../README.md#upgrade-a-source-installation) explains how to replace them together.

## Remaining issues in order of impact

| Severity | Finding | Consequence |
|---|---|---|
| Blockers | No unresolved crash, lost session, orphaned child or continuing allocation leak reproduced in the tested scenarios. | This assessment covers the completed workloads and termination paths on the hardware below. |
| Medium | The 24-hour idle allocation check is pending. | Long-session idle memory stability remains unconfirmed. The shorter checks below passed. |
| Medium | User-loaded extensions and the Rex side conversation are outside this release. | A workflow that requires one still needs its existing host. Local, Git and npm resource packages can supply prompts, themes and skills. |
| Medium | Provider requests, token refresh, device login, subscription reporting and image operations used controlled endpoints. | A live account, paid inference, live image generation and remote quota enforcement remain unverified. An offline credential check establishes configuration only. |
| Medium | The release build and installation checks ran on one M4 Pro with macOS 26.5.1. | Linux, Intel macOS, Windows, distribution signing and notarization are unverified. |
| Low | First execution of a newly linked image missed both launch targets. Other misses include editor RSS, cold and warm profiles, single-agent admission, messaging and input latency at 0, 8 and 64 streams. The review also records small CPU, job timing and heap increases. | See the [scorecard for completed measurements](../bench/scorecard-m4.json) and the [regression review](../bench/RESULTS.md#regression-review). |

The supported scope is the terminal coding agent and its libraries. [Moving from Pi](compatibility.md) lists intentional protocol, branding and product differences. The original release candidate offered two layouts. Current builds use the Cosmic interface throughout. Directory-specific models are opt-in. Switching presets does not start a TypeScript extension host.

## Verification

| Area | Evidence |
|---|---|
| Program and runtime | Blood 0.0.23 built the CLI, isolated QuickJS-NG worker and four examples. Type checking and lint passed for host and worker. All 384 Blood tests passed with AddressSanitizer, ThreadSanitizer and UndefinedBehaviorSanitizer in separate uncached runs. |
| Terminal and API | Standard and optimized builds each passed the same 655 integration tests with the Pi and Cosmic references enabled. These include interactive, print, JSON and RPC modes, skills, tools, project trust, session navigation, retries, compaction and permission boundaries. The count includes the comparisons below. |
| Pi comparisons | The provider harness exercised 40 scenarios using loopback services and compared requests, streamed updates and results. Sessions with tool calls moved from Pi to vamp and back, and in the reverse direction, preserving prior entries. |
| Native Cosmic | Tests exercised blocking and asynchronous questions, drafts and routing, supervised agents, profiles, worktrees, delegation, jobs, waits, logs, notifications, OpenAI tiers, usage, compaction and images. Other checks covered nested MCP and CodeMode previews, diffs, warnings, replay, the footer, Activity, settings, directory choices and permissioned Intercom delivery between Pi and vamp. |
| Real terminals | A detached Rex session exercised the installed program with a noisy MCP server and a local model. The configured Blender server returned 26 tools, with zero client stderr bytes. Its diagnostics stayed out of the editor in a 210 × 44 fullscreen PTY and a 57 × 46 regular PTY. Server discovery did not modify a scene. |
| Install and upgrade | A Git archive built and installed into paths with spaces from an empty user home and dependency cache. All nine locked dependencies verified and the lockfile stayed unchanged. The clean installation passed 33 targeted tests. A staged optimized install passed 94 targeted tests and 40 benchmark checks. |
| Configuration and persistence | An upgrade from the preceding development build kept a live RPC process responsive. Two relaunches preserved a named session, original log bytes, tool results, HTML export contents, settings and credentials. Masked API-key entry and provider-specific logout used an isolated home. |
| Concurrency and recovery | Twenty integration tests passed under ThreadSanitizer. Signal, EOF, explicit cancellation, session reset, MCP reconnect, worktree recovery and message delivery were exercised. Forced power loss, an uncatchable host kill and arbitrary commands that deliberately detach from their process group are outside the cleanup evidence. |

## Endurance and performance

Across three runs, 1,000 process-group cancellations per run left zero observed orphans, 1,000 session switches leaked zero descriptors and 64 concurrent streams lost zero events. Median live allocation growth after cleanup was 18,032 bytes for 10,000 agent lifecycles and 5,120 bytes for 100,000 messages. A separate host completed 10,240 inherited assignments across 160 sessions. Its final RSS was 62.5 MB, down from 460.8 MB on the original build.

**Pending — 24-hour idle test.** The frozen build passed its opening CPU check at 22:54 UTC on December 27, 2026. The 24-hour observation is running separately. Its final live allocation change, descriptor count and closing CPU check have yet to be verified. Earlier runs overlapped gaming and remain provisional. Neither partial data nor results from another build count toward the score.

The release met 16 of 17 original budgets and 23 of 32 measured v2 goals. One of the 33 goals remains pending. [Benchmark instructions](../bench/README.md) cover the quiet-system checks, exact timing boundaries, separate provider opt-in, input fingerprints, baseline selection and reproducible comparisons. These goals are regression checks. Everyday limits and lifecycle behavior stayed in place.

## Repeat the release checks

From a source checkout, follow the [setup instructions](../README.md#build-and-run). Point the two reference variables at the revisions in [UPSTREAM](../UPSTREAM). The Cosmic checkout must already have its dependencies installed.

```sh
export VAMPYRE_REFERENCE_BINARY="$(command -v pi)"
export VAMPYRE_COSMIC_REFERENCE_DIR="$PWD/../cosmic-pi"
make test
make test-optimized
make test-sanitizers
make test-concurrency
```

For local credentials, run `vamp auth check --provider PROVIDER --json --no-refresh` with the configured provider name. Avoid printing or sharing the credential itself. Use a separate profile for destructive or fault-injection tests. See [native plugin architecture](native-plugins.md), [the terminal guide](tui.md) and [configuration](configuration.md) for the operating model and troubleshooting.
