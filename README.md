# Vampyre

Vampyre is a terminal coding agent written in [Blood](https://blood-lang.org/). Run it with `vamp`. It supports the session and RPC formats of [Pi 1.12.0](https://github.com/earendil-works/pi/tree/99807607b652a36197568751315ed14405b5c9d4) and includes native versions of the [Cosmic Pi](https://github.com/mattleong/cosmic-pi) workflows. [UPSTREAM](UPSTREAM) records the exact reference revisions.

The Cosmic interface has a live status row, a responsive footer and a shared Activity manager. Press Ctrl+R to search commands, settings and models. Use `/context` to inspect token usage and compaction. `vamp --minimal` turns off optional plugins while keeping the same layout.

## Build and run

The primary development target is Apple silicon macOS. Install Blood 0.0.30 and the Xcode Command Line Tools with Apple Clang 17 or newer. The build uses Make, Python 3 for native binding verification, a C compiler, curl, tar and shasum. Its first run fetches the pinned Blood dependencies and verifies the QuickJS-NG source archive against a SHA-256 digest.

```sh
make
./vamp --version
./vamp --list-plugins
./vamp
```

Use `/login` for an account login or set an API key for a provider. Choose a model with `/model`. Use `/hotkeys` for the active keyboard shortcuts and `/help` for commands. The default tools can read, write and execute commands with your user permissions. Start in a directory you trust.

Install under `~/.local` with `make install` or set `PREFIX` to an absolute path. Put `$PREFIX/bin` on your PATH. The installer puts the binaries, examples, docs and notices together in `$PREFIX/libexec/vamp`. The only command linked into `bin` is `vamp`. A source checkout also works directly. Keep `vamp-js` beside `vamp` for CodeMode.

For a profile-guided build, run `make optimized` and use `./build/.optimized/vamp`. It trains locally with synthetic conversations and produces a separate benchmark driver. Run `make test-optimized` before `make install-optimized`. See [the training recipe](bench/README.md#profile-guided-build) for prerequisites and how to reproduce measurements.

You can build just the host with `make deps && blood build --release` and use `./vamp --no-plugin codemode`. The isolated CodeMode runtime is built with `make worker`. The agent and its worker run without Node.js or npm. An optional `npm:` resource source or a user-configured MCP server may need them.

## Work on Vampyre from inside Vampyre

Start `./vamp --dev` in the checkout and have your agent build the replacement at that path. Press Alt+R (Option+R on macOS), then Enter to restart when the new build is ready. Use `/restart` for a manual restart in any interactive session. Both paths resume your conversation and draft. Use `/version` to check the running build and executable path. [Development and restart](docs/tui.md#development-and-restart) covers automatic restart, recovery and the difference between a checkout and an installed copy.

## Upgrade a source installation

Use the same prefix and build type as the installation you want to replace. Keep the previous checkout or a copy of its install tree for rollback. Finish active work before restarting the editor. From the updated checkout, run the following for a profile-guided installation.

```sh
make test-optimized
make install-optimized
command -v vamp
vamp --version
vamp --offline --no-approve --list-plugins
```

For a standard build use `make test` and `make install` instead. If you chose a custom prefix, pass the same `PREFIX` to the install target. Check that `command -v vamp` points to that prefix. The installer updates `bin/vamp` and `libexec/vamp` and leaves your profile in place. Run `vamp -c` from the original workspace to continue a session. See [profiles and trust](docs/configuration.md#profiles-and-trust) before moving credentials or project settings between installations.

To roll back the program, reinstall the earlier revision under the same prefix. Reinstalling leaves subsequent session and credential changes intact. A rollback across incompatible data formats would also require a compatible profile backup. Protect any backup of `auth.json` as you would your API keys.

## Try it

Vampyre keeps global settings, credentials, and sessions in `~/.vampyre/agent`. It reads project resources from `.vampyre/`. Existing `.pi` directories stay separate by default. To use another profile, set `VAMPYRE_AGENT_DIR` or pass `--agent-dir PATH`. See [profiles and trust](docs/configuration.md#profiles-and-trust) for how explicit overrides work.

```sh
vamp --no-session --no-approve
vamp --tools read,grep,find,ls -p "Explain the test layout."
vamp -c
vamp --mode json -p "Review the last change."
vamp --mode rpc
```

`--no-session` keeps the conversation in memory. `--no-approve` skips project resources. `--offline` suppresses automatic remote checks and package fetches. An explicit prompt can still reach the selected model. See [configuration](docs/configuration.md) for isolation, resources, providers and session storage.

## Choose features

```sh
vamp --list-plugins
vamp --plugins ask-user,subagents
vamp --plugins mcp,codemode,code-previews
vamp --no-plugin intercom
vamp --plugin directory-models
```

The built-ins are statically linked Blood modules. The agent, provider clients, tool execution, session storage and rendering share a process. Subagents use scoped Blood tasks. Shell jobs, MCP servers, optional Rex viewers and the QuickJS guest have separate process lifetimes.

Pi resource packages can contribute prompts, skills and themes. User-written TypeScript, JavaScript and compiled Blood extensions are deferred. `-e` accepts a resource package. It never evaluates package extension entry points. The Rex side-conversation extension is outside this release.

## Guides

- [Moving from Pi](docs/compatibility.md) maps profile locations, built-ins, compatible interfaces and intentional differences.
- [Native Cosmic features](docs/cosmic.md) covers questions, delegation, worktrees, background tasks, OpenAI, previews, Activity and Intercom.
- [Terminal guide](docs/tui.md) covers keyboard input, themes, menus, transcript search and Rex.
- [Configuration](docs/configuration.md) covers model selection, auth, sessions, tools and packages.
- [MCP](docs/mcp.md) covers local and remote servers, authentication and tool exposure.
- [CodeMode](docs/codemode.md) covers the guest runtime and nested tools.
- [Native plugin architecture](docs/native-plugins.md) describes registration, ownership and cleanup.
- [Embedding](docs/sdk.md) covers the Blood API, JSON events and RPC.
- [Release readiness](docs/release-readiness.md) records the checks, known limitations and remaining verification gaps for 0.0.1.
- [M4 Pro results](bench/RESULTS.md) compares Vampyre, Pi and Pi + Cosmic and tracks the launch, memory and responsiveness goals.
- [Benchmark guide](bench/README.md) describes how to run the workloads and compare results over time.

## Development

```sh
make compose        # Regenerate native bindings after changing plugin manifests
make check          # Verify bindings, type checks and lint for the host and worker
make check-plugins  # Check core-only, opt-in, isolated and leave-one-out builds
make unit           # Blood tests and benchmark harness checks
make examples       # Chat, editor and supervised session programs
make test           # All of the above and executable integration tests
make test-sanitizers # Rerun Blood tests with address, thread and undefined behavior checks
make test-concurrency # Run threaded integration cases under ThreadSanitizer
make bench-quick    # Short release benchmark
make bench          # Full deterministic matrix
make bench-moonshot # Optimized build, load checks, scale and endurance scorecard
make bench-idle-day # Separate 24-hour idle run
```

Tests use Python 3, loopback model fixtures and temporary profiles. The integration suite uses Git, OpenSSL 3, PTYs and the operating system's command-line tools. Set `VAMPYRE_REFERENCE_BINARY` to the pinned Pi installation to enable its lock and cross-session interoperability tests. Those tests use a sibling `../cosmic-pi` checkout for the Intercom reference. The benchmark suite has separate, opt-in commands for the upstream comparisons and live-provider tests.

For a live Pi + Cosmic comparison, use the revisions in [UPSTREAM](UPSTREAM) and an existing checkout with its dependencies installed. This exercises agent discovery, a complete child assignment, report delivery and background tasks through CodeMode. The test checks both model-facing results and saved display data with a local mock provider.

```sh
make check-cosmic VAMPYRE_REFERENCE_BINARY="$(command -v pi)" VAMPYRE_COSMIC_REFERENCE_DIR="$PWD/../cosmic-pi"
make bench-reference VAMPYRE_REFERENCE_BINARY="$(command -v pi)" VAMPYRE_COSMIC_REFERENCE_DIR="$PWD/../cosmic-pi"
```

Run `make` again after changing either executable. `vamp update --self` needs an explicit update command for source builds. Keep the two executables on the same revision.

See [LICENSE](LICENSE), [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES) and [runtime/licenses](runtime/licenses).
