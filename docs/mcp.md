# MCP servers

The native MCP client can launch local stdio servers and connect to streamable HTTP endpoints. These are separate programs or services with their own permissions. A server can run commands, see the arguments passed to it, and return untrusted text. Review the server before enabling it.

Use `/mcp` to inspect connection state and tools. Use `--no-mcp` to skip the client for a run. MCP is enabled by default. When starting with `--minimal`, add `--plugin mcp` and, for script-only exposure, `--plugin codemode`.

## Configure a server

```sh
vamp mcp list --json
vamp mcp add local-files --exposure deferred -- /absolute/path/to/server --stdio
vamp mcp add remote --url https://example.org/mcp --bearer-token-env-var MCP_TOKEN
vamp mcp remove local-files
```

Replace the example paths and endpoints with servers you use. Add `--local` for a trusted project's `.vampyre/mcp.json`. The user file is `mcp.json` in the agent directory. Keep credentials in environment variables or the login store. For an OAuth server, use `vamp mcp login remote` and `vamp mcp logout remote`. The add command also supports explicit client registration settings. See `vamp mcp --help`.

```json
{
  "autoEnableCodemode": true,
  "mcpServers": {
    "notes": {
      "command": "/absolute/path/to/notes",
      "args": ["--stdio"],
      "exposure": "codemode",
      "toolExposure": {
        "search": "direct",
        "archive_*": "deferred",
        "delete": "hidden"
      }
    },
    "remote": {
      "url": "https://example.org/mcp",
      "enabled": false,
      "headers": { "Authorization": "Bearer ${MCP_TOKEN}" }
    }
  }
}
```

Use HTTPS for network endpoints. Plain HTTP is allowed on loopback. Server names may contain letters, digits, hyphens and underscores. File-based stdio entries accept `cwd`, `args` and `env`. The default request timeout is 60 seconds.

## Tool visibility

| Exposure | What the model sees |
|---|---|
| `direct` | The function declaration is available immediately after connection. |
| `deferred` | The agent can discover and load the declaration with `tool_search`. |
| `codemode` | The tool is available through the isolated scripting runtime. This is the default. |
| `hidden` | The tool is excluded from discovery and calls. |

Exact `toolExposure` names win over wildcard rules. An exposed name has the form `mcp__server__tool`. Hyphens become underscores and very long or conflicting names can receive a short hash. Rely on discovery for the exact names. The available resource operations include `list_mcp_resources`, `list_mcp_resource_templates` and `read_mcp_resource` when the server advertises resources.

An explicit `--tools` list keeps indirect MCP tools available to CodeMode and `tool_search`. Adding a server pattern like `--tools 'codemode,mcp__notes__*'` restricts MCP access to the matching tools. An exclusion such as `--exclude-tools 'mcp__notes__delete*'` applies to script calls and discovery as well. Only `*` is a wildcard.

For a CodeMode server, query `await describeNamespace("notes")` for the registered operations. A guest can call `await tools.mcp.notes.search({query: "meeting"})` when an operation with that signature exists. The parent handles the transport and authentication. Code previews preserve the nested call tree. See [CodeMode](codemode.md).

## Connection lifecycle

Each root session owns its MCP connections. Children share them and route responses by JSON-RPC request ID. A server advertising `tools.listChanged` can refresh its tools while the session is idle. The last complete list stays usable until the replacement arrives. The 2026-07-28 protocol uses `subscriptions/listen` for these notifications.

Local servers write JSON-RPC to standard output. Standard error is drained separately, even while you type. If a server fails to connect, `/mcp` and `vamp mcp list` can show the last 2,000 characters of its diagnostics with terminal control sequences removed. The buffer stays in memory. Check diagnostics for sensitive content before sharing them.

If a local server exits, the next call can reopen it. A network failure during a tool call leaves its outcome uncertain. vamp reports the failure without repeating the call. A stateful HTTP server can explicitly reject an expired session with 404. In that case vamp establishes a new session and retries once.

Use `/mcp` to inspect the servers, `/mcp reconnect [server]` to reconnect and `/mcp login [server]` or `/mcp logout [server]` for OAuth. An open session that requires sign-in checks again before the next prompt if you sign in from another terminal.

During browser authorization, use the displayed copy shortcut for the full URL if it wraps or the browser fails to open. Return through the browser callback to complete sign-in. Escape cancels the pending login. The authorization URL stays out of the chat and session history.

### Local checks

```sh
python3 tests/mcp.py
python3 tests/mcp_http.py
python3 tests/mcp_changes.py
python3 tests/codemode.py
```

The tests start isolated servers and exercise tool discovery, resources, cancellation, transport errors, authentication and structured output. They do not use a personal MCP configuration.
