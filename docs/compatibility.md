# Moving from Pi to blood pi

The compatibility target is the Pi 1.12.0 coding agent. The executable is `bpi` and the first blood pi release is `0.0.1`. [UPSTREAM](../UPSTREAM) pins the Pi and Cosmic revisions used in the comparison tests. Session format versions and provider protocol versions have their own numbering.

## Keep the two clients separate

| Pi | blood pi | What to check |
|---|---|---|
| `pi` | `bpi` | Update editor commands, shell aliases and RPC launchers. |
| `~/.pi/agent` | `~/.blood-pi/agent` | Each profile owns its credentials, sessions, preferences and project trust decisions. |
| `.pi/` in a project | `.blood-pi/` | Review project resources and MCP server commands before enabling them. |
| `PI_CODING_AGENT_DIR` | `BPI_AGENT_DIR` | The Pi variable still applies when the blood pi override is absent. |
| `PI_CODING_AGENT_SESSION_DIR` | `BPI_SESSION_DIR` | An explicit session location can point outside either profile. |
| `PI_PACKAGE_DIR` | `BPI_PACKAGE_DIR` | Selects the installation resources and guides. |

Starting `bpi` does not copy or synchronize a Pi profile. If you already have a copy, check paths inside settings, scripts and symlinks. Absolute paths keep their original destinations. Avoid sharing live lock files, sockets or Intercom registrations. Treat copies of `auth.json` as credentials. A later login, logout or refresh can change one profile independently.

For an individual conversation use `/export` with JSONL in Pi, then `/import` in blood pi. Use `bpi -c` to continue the most recent session for the current workspace. See [profiles and trust](configuration.md#profiles-and-trust) and [session storage](configuration.md#sessions-and-input) for details.

## Choose built-in features

Blood Pi uses the Cosmic interface for every plugin selection. Regular and fullscreen terminal rendering remain available. The default selection includes the seven [native Cosmic workflows](cosmic.md). Directory models are opt-in with `--plugin directory-models`.

```sh
bpi --offline --list-plugins
bpi --plugins mcp,codemode,llama
bpi --plugins subagents,ask-user
bpi --minimal
```

Use `--minimal` to start with all optional plugins off, then add individual built-ins with `--plugin`. The compatibility flag `-ne` or `--no-extensions` keeps them off even if another flag enables one. Remove `--preset` from old shell aliases. Legacy `BPI_PRESET` and `bpi.preset` values are ignored. To retain a limited set of features, select them explicitly.

The host accepts Pi resource packages for skills, prompts and themes. `-e` selects one for the current run. Existing extension entry points stay inactive. Public TypeScript and compiled Blood extensions, including the Rex side conversation, are deferred. The [Rex viewer integrations](tui.md#rex-and-other-terminals) work independently. [CodeMode](codemode.md) runs JavaScript in an isolated QuickJS worker. Only npm package operations consult `npmCommand`.

## What stays compatible

Interactive, print, JSON and RPC modes share the same session engine. Keep existing provider and model IDs, prompt template names, keybindings, Pi package manifest keys and JSON protocol field names. The [Blood API](sdk.md) uses the `pi` namespace. Check [MCP](mcp.md) for server diagnostics. An MCP server can write to stderr without disturbing the editor.

The distribution covers the terminal coding agent and the AI, agent, session, RPC and terminal libraries it uses. Standalone services and experiments in the Pi monorepo are outside this release. blood pi omits Pi usage analytics, tracking identifiers, the Radius introduction and extension changelog tracking. Model requests, explicit sharing, configured services and update checks can still use the network. See [configuration](configuration.md) for offline behavior and sharing destinations.

## Differences visible to clients

- A pending assistant `message_start` has an empty content list. Pi can include a partial first block if the stream advances before the event is written. Consume the subsequent updates and the final message to reconstruct the response.
- Cosmic can publish a completed report while its child process is still closing. A successful native `agent_await` reports the settled worker without a pending process cleanup flag. Use the state, report generation and outcome to decide whether to consume a report.
- Each subagent is a supervised Blood task in the parent process. Inherited histories share a read-only prefix. Tool permissions, subsequent messages and cancellation are scoped to the child. Separate worktrees are available to writers. Review shell and MCP permissions even for a read-only role.
- The default limit is 12 direct children per parent and the configurable maximum is 32. Higher loads in the benchmark use a dedicated driver. See [delegation and background tasks](cosmic.md) for session ownership and cleanup.

## Verify a checkout

From the source tree, set `PI_REFERENCE_BINARY` to a pinned Pi 1.12.0 executable and `PI_COSMIC_REFERENCE_DIR` to a matching Cosmic checkout with its dependencies installed.

```sh
export PI_REFERENCE_BINARY="$(command -v pi)"
export PI_COSMIC_REFERENCE_DIR="$PWD/../cosmic-pi"
make test
make test-optimized
```

For deeper checks, `make test-sanitizers` runs the Blood tests without cached verdicts. `make test-concurrency` builds a separate ThreadSanitizer host. It exercises messaging, session teardown, processes, MCP and the terminal. The tests stop on the first sanitizer error and allow 250 ms of sanitizer exit delay per process so the regular shutdown deadlines still apply.

The tests exercise the compiled executables in temporary profiles. Reference checks compare provider requests, event sequences, RPC operations, session handling, tool results, previews and terminal output. Local model fixtures let the tests exercise a full turn without using an account. See [benchmarks](../bench/README.md) for separate timing comparisons.
