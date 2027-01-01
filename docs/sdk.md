# Embedding Vampyre

Choose a host by the boundary you need.

| Interface | Use it for |
|---|---|
| `vampyre.ai.complete` | A single typed provider request with no tool loop |
| `vampyre.Agent` | In-process tools, history, compaction, sessions and event handling |
| `vampyre.tui` | An independent editor or a terminal interface |
| `vamp --mode json` | Recording one invocation as events |
| `vampyre.rpc.Client` | A Blood application controlling a separate Pi or vamp process |
| `vamp --mode rpc` | A long-lived client written in any language |

The Blood sources are in this package. A local application can add an entry point alongside the examples or depend on the package using Blood's package tooling. The native plugin set is internal to this executable. Runtime registration of custom extensions is deferred.

## Run the examples

```sh
make examples
build/editor
build/rpc ./vamp provider/model "Read README.md" "Summarize it"
build/chat provider/model "Summarize the concept of structured concurrency."
build/session provider/model "Read README.md" "What command runs tests?"
```

Use a configured model in place of `provider/model`. The chat and session examples call the configured provider. For offline integration tests, `python3 tests/sdk.py` runs them against a temporary loopback fixture, including a tool call, a follow-up, failure cleanup and a Unicode editor test.

- [chat.blood](../examples/chat.blood) resolves a provider, selects a supported thinking level, obtains a credential and calls the typed AI client. Inspect `stop_reason` before using the content.
- [session.blood](../examples/session.blood) grants only `read`, sets project trust to false and keeps history in memory. Its `Log` layer observes tool starts. Give this example paths you are comfortable sharing with your chosen provider.
- [rpc.blood](../examples/rpc.blood) launches a separate process, records tool events and collects two responses out of order.
- [editor.blood](../examples/editor.blood) owns a terminal, applies keybindings, calculates the cursor in display cells and restores terminal state with `defer`.

### Provider identity

A transcript accepts a `vampyre.ai.ClientIdentity`. Set its `user_agent` for a custom HTTP client name or `attribution` to `.None` to omit provider-specific app attribution. The default identifies Vampyre, its release, and the Blood runtime. Pi services also get the upstream compatibility version. OpenRouter receives the `cli-agent` category and a referrer only if the host supplies an attribution URL. OpenCode receives a session ID for affinity even if app attribution is disabled. Configured headers take precedence.

## Host lifecycle

`std.sys.Host` supplies OS services at the entry point. `vampyre.Local` binds the native scheduler, service implementations and shared connections. It also supplies `vampyre.tui.SystemConsole` for word navigation and terminal wakeups. A host using only the standalone editor can install `vampyre.tui.SystemDictionary` for word navigation. A host that opens a terminal needs `vampyre.tui.WindowEvents` as well. Choose an interaction layer there too. `vampyre.Interaction.Quiet` is suitable for a print client. `vampyre.Interaction.Json` streams event records. A custom host can implement `vampyre.Interaction`, as the session example does.

Use one `vampyre.supervised()` scope per `vampyre.Local` installation. Within it, use `vampyre.with_agent(move options)` for a session. Both helpers are inline, so host callbacks execute on the owning task. The session helper reads configuration, opens a session, starts its services and defers cleanup. You can open another session after the first closes. The outer scope stops shared connections, closes the dispatcher and joins its workers on success and failure.

To manage the lifecycle explicitly, discover `vampyre.Paths`, load `vampyre.Config`, configure `vampyre.http.Routing` and call `vampyre.Agent.open`. Register `defer agent.close()` immediately after opening, before `agent.start()?`. The agent owns its active tool definitions. `agent.active.names()` returns the names, `contains(name)` tests membership, `lookup(name)` returns one definition and `list()` returns a copy of the selection. Closing consumes the agent. Supply `vampyre.Runtime` to the owner and `vampyre.Interaction` while driving turns. The CLI also handles terminal-specific trust and directory prompts. An embedded host should set `options.trust` intentionally and pick a session target without requiring a terminal picker.

| Method | Behavior |
|---|---|
| `prompt` | Prepare user input, expand templates and drive the turn. Some local commands produce no assistant message. |
| `submit` | Run a prepared prompt, including pending native notifications. |
| `prompt_and_wait` | Also process delegated results as in print mode. Returns control for unresolved parent questions. |
| `enqueue` | Queue a steering message or follow-up from the owning event pump. |
| `state`, `stats`, `last_text` | Inspect model, work state, usage and assistant text. |
| `change`, `navigate` | Change sessions and navigate the current branch. |
| `compact`, `reload` | Compact context or reload resources. |

While a turn runs, `Interaction.emit` receives typed events. `poll` runs with mutable access to the agent, so the host can deliver edits to the queue or request cancellation. Do not block a callback waiting for another event from that same turn. Worker tasks receive their own input and report progress to the owner. Keep a single owner for each mutable agent.

## Blood RPC client

Use `vampyre.rpc.with_client(options)` inside `std.sys.Host`. The callback gets a mutable client. The scope closes stdin, waits for the child to exit and reaps it even if the callback fails. `vampyre.rpc.Options` accepts an executable path, working directory, provider, model, arguments and environment overrides. Both Pi and vamp understand the same commands.

Use `client.call(.GetCommands)?` for a single request or `client.send(command)?` for a ticket. `client.wait(ticket)?` can collect replies in any order. A timeout leaves a request pending for later collection. An unsuccessful response raises `vampyre.Problem`. `client.state()` and `client.stats()` decode typed records.

For noninteractive turns, `client.prompt_and_wait(text)?` collects events through `agent_settled`. For a live interface, send `.Prompt` and call `client.poll(timeout_ms)?` in your event loop. Drain events with `client.take_event()`, use `client.respond(id, answer)?` for a blocking UI request, and check `client.ready(ticket)` before collecting a reply. `client.next(timeout_ms)?` waits specifically for an event. `client.stderr()` returns up to the most recent MiB of diagnostic text.

## JSON and RPC

JSON mode starts with a session header and writes newline-delimited event objects. In RPC mode send one compact JSON object per line to stdin, read stdout continuously and keep diagnostics on stderr. A string `id` lets you correlate a `type: "response"` record to a command. Successful responses carry `success: true` and optional `data`. Failure responses include `error`. The process remains available after a malformed request.

```sh
printf '%s\n' '{"id":"state","type":"get_state"}' '{"id":"cmd","type":"get_commands"}' |
  vamp --mode rpc --no-session --no-approve --offline
```

To drive a turn, write `{"id":"p1","type":"prompt","message":"Summarize the project."}` and keep stdin open. A successful response to the prompt means it was accepted. Follow `message_update` events for streaming text and `message_end` for complete records. Use `agent_settled` to establish idle, including retry and compaction work. Correlate nested tool events with `toolCallId` and `parentToolCallId`. An active `abort` is acknowledged after the original work settles.

An accepted prompt reports `started`, `queued` or `handled`. Use `prompt` for a native command that should run during an active turn. Explicit `steer` and `follow_up` requests accept user messages and templates. They reject native commands.

Multiple `bash` requests can run alongside the model. Give each request a unique string ID so you can match `bash_execution_update` deltas and the final response. Results reach the requesting client as they finish. The session records them after the current agent turn, preserving the order of model tool calls and their results. `abort_bash` stops the user shell commands independently of the model. Switching sessions or disconnecting also stops them.

| Group | Commands |
|---|---|
| Conversation | `prompt`, `steer`, `follow_up`, `clear_queue`, `abort` |
| Model | `get_available_models`, `set_model`, `cycle_model`, `get_available_thinking_levels`, `set_thinking_level`, `cycle_thinking_level` |
| Policies | `set_steering_mode`, `set_follow_up_mode`, `set_auto_compaction`, `set_auto_retry`, `abort_retry` |
| Sessions | `new_session`, `switch_session`, `set_session_name`, `fork`, `clone`, `get_fork_messages`, `compact`, `export_html` |
| Inspection | `get_state`, `get_session_stats`, `get_entries`, `get_tree`, `get_messages`, `get_last_assistant_text`, `get_commands` |
| Shell | `bash`, `abort_bash` |

For noninteractive startup in another project, use `--session /absolute/session.jsonl` to open in the recorded directory or `--fork ID` for a new session in the launch directory. A cross-project `--session ID` can ask a human to confirm a fork on standard input and output before RPC starts.

The typed request definitions in `src/cli/rpc_types.blood` use snake_case command names and camelCase fields on the wire. A concurrent `prompt` requires `streamingBehavior` of `steer` or `followUp`. The Pi-compatible UI envelopes use `extension_ui_request` and `extension_ui_response` even for built-ins. Show notifications immediately. For a question return the same `id` with the requested value or cancellation. See `tests/cli.py` and `tests/questionnaires.py` in the source checkout for RPC and questionnaire examples.
