# Native plugins

blood pi builds its features into the executable. Select them with [presets and settings](configuration.md) and inspect the result with `bpi --list-plugins`. A profile may name a built-in. It cannot supply executable code to the plugin registry.

## How a session is composed

The agent in `src/agent` owns the conversation, tool loop, session transitions and provider calls. Its `Interaction` service connects the same loop to print, JSON, RPC, terminal and [embedded](sdk.md) hosts. `pi.Local` installs the local services. `pi.supervised` scopes the scheduler and its tasks.

`src/plugins/plan.blood` resolves settings, environment, presets and command-line switches into a small set of enabled IDs. `src/plugins/composition.blood` attaches session state, tools and prompt sections. The implementations in `src/plugins/` can use direct Blood calls and declare service requirements with `needs`.

| Contribution | How the host uses it |
|---|---|
| Commands | `registry.blood` supplies names, descriptions, ownership and argument suggestions. `dispatch.blood` selects an inline action, an interactive view, or a command that waits for the current turn. |
| Tools | `tools.blood` identifies the owning family. The active loadout and caller restrictions control execution. `execution.blood` delegates validation and calls to that family. |
| Messages | `events.blood` delivers lifecycle changes to active subscribers. `mail.blood` collects pending notifications at turn boundaries. |
| Provider | Better OpenAI supplies tier selection, usage, images and the request projection for a compatible compaction checkpoint. |
| Presentation | Code Previews selects renderers from the enabled plan and the recorded call. Cosmic UI provides the footer and working row. Questions, agents and tasks contribute typed rows, details and actions to Activity. |

User-facing protocol records keep their Pi field names. For example RPC calls a built-in command's source `extension`. It also supplies a `builtin:` source path. The host never searches that path for code.

## Ownership and lifetime

- The session owns drafts, tool selection and plugin preferences. A child receives a restricted tool selection and a resolved profile. It can share provider resources and MCP connections without owning the parent's connection lifetime.
- Tools and replay share ownership rules. Restoring a transcript does not grant tools or establish a connection to render an old call.
- Services start work on demand. Starting an interactive session can publish an Intercom address or connect to a configured MCP server. Opening the tool list does not start a subagent, background command or CodeMode worker.
- The scheduler carries typed job handles. Native calls do not travel through a plugin subprocess. Guest JavaScript runs in the separate [CodeMode worker](codemode.md). MCP servers, shell jobs, and other blood pi sessions have their own external protocols.
- Reload validates the replacement configuration before retiring the current registrations. It releases old questionnaire drafts and stops subagents. Background tasks and their logs survive a reload when the same session keeps the plugin enabled. Disabling it or closing the session retires those jobs.

### Switching Intercom sessions

One publisher serves the current root session. Switching sessions closes the previous control channel, clears its mailbox and gives the replacement a new identity. The publisher retires the old address before it publishes a fresh socket and token. During rapid switches it picks up the latest active session and skips registrations that have already retired. A late request or error from an earlier session cannot reach the replacement mailbox.

On macOS the publisher reads the process start time through `proc_pidinfo` and formats it as the UTC timestamp used by Cosmic. It checks the record size and PID before accepting the timestamp. Linux uses `/proc`. A portable `ps` lookup remains available on macOS if the kernel lookup fails. Only the publisher's own identity is cached. A failed peer lookup alone never causes removal of a live session.

## Tool definitions

An agent owns a handle to its immutable tool definitions. The parent keeps at most two additional selections for delegation, one for readers and one for writers. Only children with the same nesting permissions and tool exclusions can reuse a selection. Roles with their own allow or deny rules always receive a separate selection.

Validation borrows the declaration for the duration of the call. The validator follows local and external JSON pointers into the schema without copying each subtree. It returns an owned argument object and errors, so coercion leaves the declaration and the caller's input intact. When embedding `pi.schema.compile`, keep the schema alive while the validator is in use.

Changing the parent's tools (including an MCP discovery result) invalidates both saved selections. Existing children retain their original definitions. A child can change its own tools without affecting any other agent. The supervisor releases a retained worker's handles when it discards that worker.

MCP catalogs use a separate immutable snapshot. The first child or tool call moves the server declarations into shared storage. Each session retains its own connection state, tool selection and set of loaded names. A session takes a writable copy when it receives a new list or needs to renegotiate an HTTP session. The last owner can reclaim the original declarations directly. A child's temporary handle never owns the server process.

## Inherited context

A fork starts at a specific parent session and leaf. Siblings starting from that leaf share one immutable branch. Each keeps its assignment, tools, credentials, local messages and cancellation state separate. Compaction or recovery that must edit the branch gives that child a private copy. The last reference releases the shared data.

A later launch can also reuse an earlier segment if the launch point is an ancestor in the same parent session. The new fork keeps the extra messages separately. An edit, compaction or questionnaire receipt can change how older entries project, so blood pi combines the segments before applying those records. After 64 segments it consolidates the log to bound traversal time. Restoring a writable branch reconnects the original entry IDs in order.

An in-flight tool call needs special care. Its parent has yet to receive a result, and another launch may see that result a turn later. For a long conversation, blood pi can reuse encoded rows up to the start of the current exchange. Each child then encodes the recent prompt and tool calls against its own launch point. The saved portion never ends between a call and its result.

On a long branch, Blood can encode the historical message rows once for compatible Chat Completions and Responses requests. This in-memory cache holds at most one format per branch and up to 1 MiB of encoded rows. It excludes headers, credentials and the child's instructions. Different model settings, images, cross-provider tool IDs and formats with mid-conversation updates can require a full projection. WebSocket continuations materialize the complete JSON object. HTTP streams can read the shared rows directly through retries.

A child waiting for its parent receives a dedicated reply channel. A reply that arrives before the child begins waiting stays with the run. An interrupt wakes that child. A tree stop wakes its affected descendants too.

For an example of a native feature, trace `background_task` from `src/plugins/background-task/declarations.blood` through its activation, registry, worker, notices, and Activity projection. The executable tests in `tests/plugins.py` and `tests/background.py` exercise selection, settings, reload and process cleanup.
