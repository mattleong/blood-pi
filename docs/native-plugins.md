# Native plugins

Vampyre builds its features into the executable. Select them with [plugin settings](configuration.md) and inspect the result with `vamp --list-plugins`. A profile may name a built-in. It cannot supply executable code to the plugin registry.

## How a session is composed

The agent in `src/agent` owns the conversation, tool loop, session transitions and provider calls. Its `Interaction` service connects the same loop to print, JSON, RPC, terminal and [embedded](sdk.md) hosts. `vampyre.Local` installs the local services. `vampyre.supervised` scopes the scheduler and its tasks.

`src/plugins/catalog.json` is the ordered list of compiled plugins and their stable bit positions. Each entry names a directory under `src/plugins/`. Its `plugin.json` binds contributions to ordinary Blood functions. These are trusted **source files**, not user configuration. Neither the installed host nor a profile reads them at runtime.

`make compose` runs `scripts/compose.py` to emit `src/plugins/bindings.blood`. This checked-in file contains the closed IDs, typed dispatch, state slots, service bundles and worker jobs. Blood checks function signatures, ownership, `needs` and `fails`. There is no dynamic lookup of function names, runtime plugin loader or event serialization. `make check` and the standard Make builds reject stale bindings.

`src/plugins/plan.blood` resolves defaults, settings and command-line switches into a session's enabled IDs. Session hooks test the owning bit before entering a subscriber. UI callbacks with no agent borrow an already selected surface. Process shutdown releases resources even after the session has gone away. Approval, tool admission and journal ordering remain host responsibilities.

## Choosing an extension point

Every new extension point must be an **event**, a **provider** or a **contribution**. Reuse an existing one first. If none fits, reconsider which part of the operation the host should own before adding a hook. Declare the dispatch policy in `HOOKS` in `scripts/compose.py`, not in individual manifests. The policy belongs to the caller's contract, not to the first implementation.

| Kind | Policy | Contract |
|---|---|---|
| Event | `broadcast` | Notify all active subscribers, e.g. `session_ready`. No return value. |
| Contribution | `collect` | All active contributors update a host-owned accumulator, e.g. `tools` or `activity`. No return value or early success. |
| Provider | `any_true` | Stop at the first `true`, otherwise return `false`, e.g. `busy`. |
| Provider | `first_some` | Return the first `Some`, otherwise `None`, e.g. `detail`. Decline targets you do not own. |
| Provider | `single` | At most one compiled provider, e.g. `footer_settings`. Specify the fallback for an absent or inactive provider. |

Dispatch follows catalog order, not bit or flag order. A failing hook propagates the failure immediately. Never rely on a short-circuit query to collect contributions or run cleanup. Test a new shared contract with two subscribers and with each disabled.

## Built-in contributions

| Contribution | How the host uses it |
|---|---|
| Commands | One declaration supplies the menu, completions, RPC discovery and handlers. `view` borrows the display during a turn, `menu` handles interactive commands and `run` is the shared non-modal path. |
| Settings | Register `preferences` and `edit_preference` together on a command. Settings and the command palette share its stable row keys. The host checks availability again before opening the editor. |
| Tools | `tools` associates exact names or dynamic matchers with a family, argument preparation, execution and optional renderer. Most plugins add declarations with the `tools` hook. Dynamic catalogs and capability providers can contribute earlier (see [tool selection](#tool-selection)). An optional `enabled` predicate can further restrict availability. Neither that predicate nor a renderer grants permission. |
| Session | `session_ready` distinguishes fresh sessions, resumes and reloads. `selection_changed` sees the final model and thinking level. `branch_leaving` and `branch_ready` bracket navigation. |
| Turns | `before_prompt`, `sections` and `turn_inputs` run on real turns, not on passive inspection. `watching` and `notices` participate in the existing session mailbox. |
| Providers | Hooks can observe provider start, set request options, project a checkpoint, offer compaction, or record the tier of a prepared request. |
| Messages | `saved` runs after a successful journal append. Turn, reply and delivery callbacks borrow only the session's native state. The host retains delivery order and abort handling. |
| Display | Meter slots belong to the panel. A meter can report a deadline and publish quotas; the host polls every active meter before refreshing the display. |
| Activity | Contributors add rows, report whether they have work, and handle details and actions. The host revalidates the target before dispatch. |
| Lifetime | `quiesce` stops publishers and dependent workers before `retire` can retain session state. `park` releases work owned by a child before it is retained. |

## Adding a built-in

1. Create `src/plugins/<name>/plugin.json` and the Blood implementation. Use `directory-models` for a small stateful command or `background-task` for a tool with workers. The supported hook signatures are in `HOOKS` in `scripts/compose.py`.
2. Add one entry to `src/plugins/catalog.json` with a unique unused bit (0–31). Keep existing bit assignments and order. Put settings paths that require project trust in `project_files`; the trust check can test existence before resolving the plan, without opening the settings.
3. Run `make compose`, commit the generated bindings with the manifest, and run `make check` and `make check-plugins`. Add tests for selection, disabled behavior, reload and cleanup where relevant.

For a small example, see `tests/fixtures/plugin-probe/`. Its session hook initializes a private counter. The `/probe` command increments it and the `probe_count` tool reads it. It has no special host code. A plugin that adds a new tool should test its declared names against its manifest using `check_declarations` and specify any restrictions on calls from CodeMode.

## Removing a built-in

Remove its directory and its catalog entry, then run `make compose`. No other plugin or host file should need changing. This is different from `--minimal`, which selects an empty plan in the installed binary. Both retain the ordinary file and shell tools and the provider APIs.

Shared code must not name another plugin's generated ID, worker job or state slot. Use one of these interfaces instead:

- **Typed subscribers** for session behavior. Declare the callback in `plugin.json`; put its implementation and positive tests inside the plugin.
- **Capabilities** for features a host or another plugin may need to query. `Plan.supports` tests the mask of installed providers. With no providers the mask is zero. A capability is not permission to call a tool.
- **Optional host interfaces** for operations such as preparing an inherited request or rendering an existing record. A name in `ports` selects the plugin's Blood implementation. With no compiled provider, the composer includes the corresponding `src/plugins/ports/<name>.blood.in` fallback. The fallback must preserve normal host behavior or report that the operation is unavailable. It must not simulate a live service. A compiled provider still has to respect the active session's plan.
- **Shared records and UI primitives** for stored data. Types under `src/plugins/records/` and display support under `src/tui/` can outlive a live implementation. Rendering old messages cannot create a worker, revive a subscription or grant a tool.

`make check-plugins` uses disposable source trees. It builds and exercises an empty catalog, the probe by itself, a probe and companion together, and a build with each catalog entry omitted in turn. The companion case checks contribution order, independent selection, reload and cleanup. It also type-checks each built-in alone. These checks include the alternate benchmark and example entry points. To reproduce one case with the Blood toolchain on your path:

```sh
python3 -B scripts/check-plugins.py --case core --case companion
python3 -B scripts/check-plugins.py --case without-subagents --case only-subagents
```

User-facing protocol records keep their Pi field names. For example RPC calls a built-in command's source `extension`. It also supplies a `builtin:` source path. The host never searches that path for code.

## Ownership and lifetime

- The session owns drafts, tool selection and plugin preferences. A child receives a restricted tool selection and a resolved profile. It can share provider resources and MCP connections without owning the parent's connection lifetime.
- Tools and replay share ownership rules. Restoring a transcript does not grant tools or establish a connection to render an old call.
- Services start work on demand. Starting an interactive session can publish an Intercom address or connect to a configured MCP server. Opening the tool list does not start a subagent, background command or CodeMode worker.
- The scheduler carries typed job handles. Native calls do not travel through a plugin subprocess. Guest JavaScript runs in the separate [CodeMode worker](codemode.md). MCP servers, shell jobs, and other Vampyre sessions have their own external protocols.
- Saving a preference does not replace the active plugin plan or change CodeMode exposure. Reload validates the replacement configuration before retiring the current registrations. It releases old questionnaire drafts and stops subagents. Background tasks and their logs survive a reload when the same session keeps the plugin enabled. Disabling it or closing the session retires those jobs.

### Switching Intercom sessions

One publisher serves the current root session. Switching sessions closes the previous control channel, clears its mailbox and gives the replacement a new identity. The publisher retires the old address before it publishes a fresh socket and token. During rapid switches it picks up the latest active session and skips registrations that have already retired. A late request or error from an earlier session cannot reach the replacement mailbox.

On macOS the publisher reads the process start time through `proc_pidinfo` and formats it as the UTC timestamp used by Cosmic. It checks the record size and PID before accepting the timestamp. Linux uses `/proc`. A portable `ps` lookup remains available on macOS if the kernel lookup fails. Only the publisher's own identity is cached. A failed peer lookup alone never causes removal of a live session.

## Tool selection

`src/tools/contributions.blood` assembles a fresh batch on each rebuild. Use the simplest phase that fits:

1. **Sources** (`tool_sources`) append initial declarations and request capabilities. For example, MCP requests `ScriptTools` when automatic script exposure is needed. Requests do not enable plugins. A source can also supply groups of previously discovered names and the action that loaded each group.
2. **Providers** (`tool_providers`) see the complete list of requests, regardless of catalog order. CodeMode contributes its declaration on request or explicit selection. `Agent.extra_tools()` returns the declarations from these first two phases.
3. **Registrations** (`tools`) append ordinary plugin tools. With an explicit `--tools` list, initial declarations follow pattern order and registrations follow catalog order. Disabled tool collection skips all three phases.
4. **Selection and publication** stay with the host. Only a selected discovery action can restore its authorized matches. Exclusions still apply, and discovered names cannot unlock other groups. After `restrict_tools`, the agent replaces its active definitions. A failed selection leaves the previous definitions intact.

A branch loadout change emits `loadout_changed` before collection so sources can restore their own discovery state. A catalog refresh rebuilds without resetting that state. For the system prompt, `tool_guides` records namespaces already described, then `tool_hints` can describe the remainder. Neither grants access.

## Tool definitions

An agent owns a handle to its immutable tool definitions. The parent keeps at most two additional selections for delegation, one for readers and one for writers. Only children with the same nesting permissions and tool exclusions can reuse a selection. Roles with their own allow or deny rules always receive a separate selection.

Validation borrows the declaration for the duration of the call. The validator follows local and external JSON pointers into the schema without copying each subtree. It returns an owned argument object and errors, so coercion leaves the declaration and the caller's input intact. When embedding `vampyre.schema.compile`, keep the schema alive while the validator is in use.

Changing the parent's tools (including an MCP discovery result) invalidates both saved selections. Existing children retain their original definitions. A child can change its own tools without affecting any other agent. The supervisor releases a retained worker's handles when it discards that worker.

MCP catalogs use a separate immutable snapshot. The first child or tool call moves the server declarations into shared storage. Each session retains its own connection state, tool selection and set of loaded names. A session takes a writable copy when it receives a new list or needs to renegotiate an HTTP session. The last owner can reclaim the original declarations directly. A child's temporary handle never owns the server process.

## Inherited context

A fork starts at a specific parent session and leaf. Siblings starting from that leaf share one immutable branch. Each keeps its assignment, tools, credentials, local messages and cancellation state separate. Compaction or recovery that must edit the branch gives that child a private copy. The last reference releases the shared data.

A later launch can also reuse an earlier segment if the launch point is an ancestor in the same parent session. The new fork keeps the extra messages separately. An edit, compaction or questionnaire receipt can change how older entries project, so Vampyre combines the segments before applying those records. After 64 segments it consolidates the log to bound traversal time. Restoring a writable branch reconnects the original entry IDs in order.

An in-flight tool call needs special care. Its parent has yet to receive a result, and another launch may see that result a turn later. For a long conversation, Vampyre can reuse encoded rows up to the start of the current exchange. Each child then encodes the recent prompt and tool calls against its own launch point. The saved portion never ends between a call and its result.

On a long branch, Blood can encode the historical message rows once for compatible Chat Completions and Responses requests. This in-memory cache holds at most one format per branch and up to 1 MiB of encoded rows. It excludes headers, credentials and the child's instructions. Different model settings, images, cross-provider tool IDs and formats with mid-conversation updates can require a full projection. WebSocket continuations materialize the complete JSON object. HTTP streams can read the shared rows directly through retries.

A child waiting for its parent receives a dedicated reply channel. A reply that arrives before the child begins waiting stays with the run. An interrupt wakes that child. A tree stop wakes its affected descendants too.

For an example of a native feature, trace `background_task` from `src/plugins/background-task/plugin.json` through its declarations, activation, registry, worker, notices, and Activity projection. The executable tests in `tests/plugins.py` and `tests/background.py` exercise selection, settings, reload and process cleanup.
