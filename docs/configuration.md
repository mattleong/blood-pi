# Configuration

## Profiles and trust

Vampyre keeps its user profile in `~/.vampyre/agent`. It never imports `~/.pi` or reads a project's `.pi/` automatically. Copied settings, sessions, and credentials are independent after copying. A saved trust decision still applies to the same working directory. Explicit paths in settings, scripts, and symlinks can still refer to other locations.

Select a profile with `--agent-dir PATH` or `VAMPYRE_AGENT_DIR`. Set `--session-dir PATH` or `VAMPYRE_SESSION_DIR` for a separate session directory. Command-line paths take priority. Use `VAMPYRE_PACKAGE_DIR` to override the documentation directory.

| Location relative to the agent directory | Purpose |
|---|---|
| `settings.json` | Global preferences |
| `auth.json` | API keys and OAuth credentials |
| `models.json` | Custom providers and model overrides |
| `models-store.json` | Cached model catalog updates |
| `mcp.json` | Local and remote MCP servers |
| `keybindings.json` | Keyboard shortcuts |
| `trust.json` | Saved directory trust decisions |
| `prompts/`, `skills/`, `themes/` | Reusable resources |
| `sessions/` | Session trees grouped by working directory |

Project files live under `.vampyre/`. The first trust prompt opens on **Skip for now**. Enter or Esc continues without loading this folder’s project resources and saves no decision. To trust the project permanently, move down once with `j` or ↓ and press Enter on **Trust project folder**. **Trust (this session only)** loads local resources without saving trust. Temporary choices stay with that folder across `/reload` and session switches and expire when vamp exits.

`/trust` opens on **Cancel** and shows any saved decision. Enter on Cancel or Esc leaves it unchanged. Other choices save a rule for future runs. **Do not trust** saves a refusal for this project.

**Trust parent folder…** opens a separate review with **Cancel** selected. Check the parent path before choosing **Trust parent and subfolders**. Long paths wrap, with the target folder named in the heading when it fits. If the prompt warns that the path is incomplete, enlarge the terminal to verify the full path. Control characters appear as `\u` escapes and literal backslashes are doubled.

Saving the parent rule removes this project's saved decision and trusts existing and future sibling projects by default. Other, more specific rules still take precedence. Trusted projects can load local settings and start MCP servers that run commands.

Use `--approve` to allow the starting project or `--no-approve` to exclude project resources throughout a run. The global `defaultProjectTrust` accepts `ask`, `always` or `never`. Unattended runs treat an unanswered prompt as a refusal. A project cannot grant itself trust.

Session discovery can use the project's `sessionDir` before a trust decision. Set `VAMPYRE_SESSION_DIR` or pass `--session-dir` to skip that lookup. The command-line option takes priority.

Trust controls resource loading. Commands still run with your OS permissions. Review project instructions, server commands and packages before approving them. `--no-context-files` skips the automatic AGENTS.md and CLAUDE.md instructions. `--no-tools` keeps model requests free of tool definitions.

### Older profiles

vamp reads prompts under `commands/` if there is no `prompts/` directory at the same scope. It recognizes session logs stored directly under the agent directory and prefers a matching file under `sessions/`. Legacy keybinding names still work in memory. Opening a profile leaves these files in place.

An existing `auth.json`, including an empty object, takes precedence. When it is absent, vamp can read `oauth.json` and `apiKeys` in the global `settings.json`. A subsequent login, logout or token refresh writes the combined set of active credentials to `auth.json`. The original files can still contain secrets. Protect them and avoid deleting the current store while legacy values are present.

## Models and credentials

```sh
vamp auth login openai --api-key
vamp auth check --provider openai --json --no-refresh
vamp --list-models
vamp --model openai/gpt-4.1-mini -p "Write a one-line greeting."
vamp auth logout openai
```

Use `vamp auth login <provider>` for a supported account flow. `--no-browser` requests a device or manual flow where available. `/login` and `/logout` provide interactive management. `auth check` returns code 0 for ready, 1 for unavailable credentials, or 2 for invalid arguments or configuration. Treat output from `--credentials` and the credential printing commands as secret. Prefer a provider environment variable or the login prompt over a key in the command line.

In the terminal, `/login` keeps the authorization URL, device code and reply separate from the conversation. Use the copy shortcut shown in the dialog (Ctrl+X by default) for the full URL. For device login, press Enter to open the browser and copy the code. If a provider allows a manual redirect, paste the final URL into the masked field and press Enter. Escape cancels the login and restores your draft.

A local OpenAI-compatible server can be declared in `models.json`. Set `LAB_API_KEY` in the launching shell and adjust the endpoint and model ID to match your server.

```json
{
  "providers": {
    "lab": {
      "api": "openai-completions",
      "baseUrl": "http://127.0.0.1:8080/v1",
      "apiKey": "$LAB_API_KEY",
      "models": [
        {
          "id": "demo",
          "name": "Local Demo",
          "reasoning": false,
          "input": ["text"],
          "contextWindow": 32768,
          "maxTokens": 4096
        }
      ]
    }
  }
}
```

Select it with `vamp --model lab/demo`. For reasoning models, use `--thinking high` or suffix a model with `:high`. `--models` restricts cycling to a comma-separated list of patterns. `/model` selects a model, `/scoped-models` controls cycling and `/thinking` changes the reasoning level. Available levels depend on the model.

Use a leading dollar sign for an environment variable such as `$LAB_API_KEY`. A bare string is interpreted literally. A leading `!` in a credential source invokes a shell command. Only use commands you trust. Keep secrets out of directories that get committed.

For ordinary API keys, a command-line override takes precedence, followed by stored credentials, provider configuration and provider environment variables. A variable in a stored credential's `env` overrides the same process variable. Substitutions run once. Stored key commands are cached across agents in one host, including failures. Saving a key again resets its cache entry. Commands in `models.json` resolve for each request. A `--no-refresh` check leaves stored commands unevaluated. With `--credentials` that can print the command itself.

## Settings

Trusted project settings overlay the global file. `/reload` keeps the last valid settings for a file that cannot be parsed. It still applies changes in the other file. Deleting a settings file removes its overrides. Use `/settings` to edit preferences. Here is one configuration for the example model.

```json
{
  "defaultProvider": "lab",
  "defaultModel": "demo",
  "theme": "system",
  "tuiMode": "fullscreen",
  "defaultTools": ["read", "bash", "edit", "write", "grep", "find", "ls"],
  "cacheWarming": "off",
  "retry": { "enabled": true, "maxRetries": 3 },
  "compaction": { "enabled": true, "reserveTokens": 8192, "keepRecentTokens": 10000 },
  "vampyre": {
    "plugins": { "directory-models": true, "intercom": false }
  }
}
```

Use `vamp --list-plugins` to see which plugins are enabled. Use `vampyre.plugins` for per-feature defaults. Every selection uses the Cosmic interface. `--plugins` replaces the selection with a comma-separated list, then `--plugin` and `--no-plugin` apply explicit changes. `--no-mcp` disables MCP. `--no-extensions` is a compatibility switch that disables all optional built-ins.

The terminal groups consecutive routine tool calls by default. Set `"groupToolCalls": false` to keep each one visible. Set `"reducedMotion": true` to replace the animated working marker with a steady diamond. Both are top-level settings and take effect immediately when changed through `/settings`. See the [terminal guide](tui.md) for colors, shortcuts and the context inspector.

### Context, traffic and costs

- `/session` shows token counts, cost and context usage. `/compact` requests a summary and keeps recent context. Use `compaction.modelOverrides` keyed by `provider/model` to customize the reserve and recent-token limits.
- `cacheWarming` is global and defaults to `idle`. Supported warming requests can incur provider charges. Use `off` to disable them. Use `streaming` to restrict them to active work. `VAMPYRE_CACHE_RETENTION` controls provider cache retention where supported.
- `retry.enabled` controls automatic retries. `retry.maxRetries` and `retry.baseDelayMs` limit the retry loop. Provider-level settings live in `retry.provider`. `httpIdleTimeoutMs` defaults to 300000 and `websocketConnectTimeoutMs` defaults to 15000. Use `0` or `"disabled"` to disable either timeout.
- Local model calls to a plain HTTP loopback address such as `http://127.0.0.1:8080/v1` use Blood sockets. They request uncompressed responses and support both chunked and fixed-length streaming. Set `VAMPYRE_LOCAL_HTTP=curl` if a server requires compression or to diagnose a transport difference. HTTPS, proxies and signed requests continue through curl. The client selects a transport before sending the request.
- `httpProxy` is global. HTTP routing also honors proxy environment variables and no-proxy exclusions. `--offline` or `VAMPYRE_OFFLINE=1` suppresses automatic remote lookups. It does not prevent a model call, a shell command or an explicitly configured server from using the network.
- `vamp update --models` refreshes catalogs. `vamp update --self` runs the command configured through `selfUpdateCommand` or `VAMPYRE_SELF_UPDATE_COMMAND`. Vampyre has no default release feed. Set `VAMPYRE_RELEASE_URL` to a trusted JSON endpoint (`version`, optional `note` and `packageName`) to enable version checks. `VAMPYRE_SKIP_VERSION_CHECK=1` disables the startup check.

## Sessions and input

The `bash` tool receives `VAMPYRE_SESSION_ID`, `VAMPYRE_REASONING_LEVEL`, `VAMPYRE_MODEL` and `VAMPYRE_PROVIDER` for the active session and model. `VAMPYRE_SESSION_FILE` is present for sessions with a file. Background tasks do not receive these variables.

```sh
vamp --session-id research -n "Review"
vamp --continue
vamp --resume
vamp --session research
vamp --fork research
vamp --no-session --tools read,ls -p @README.md "Summarize the build instructions."
```

For the first prompt, vamp joins trimmed piped input, `@file` attachments in argument order and the first message. Later messages start new turns. Quote a path that includes spaces, as in `vamp -p "@My notes.txt" "Summarize"`. Empty files are skipped. Text attachments lose an initial UTF-8 byte-order mark and keep the rest of their whitespace. Paths are resolved in the launch directory even when resuming another project. Each attachment is limited to 128 MiB and piped input to 256 MiB.

Images are detected by content. vamp converts BMP files to PNG and applies the selected model's image limits when each prompt reaches the agent, including queued prompts. Set `images.autoResize` to `false` to keep original dimensions. Use `images.blockImages` to withhold image data from model requests. Images can still be present in session history.

`--session` accepts a path or session ID. Session files use Pi's versioned JSONL format. Each entry can point to its parent, so a transcript can include branches. Use `/tree` to navigate, `/fork` to branch from a message, `/clone` to duplicate the active path, `/export` to write a local HTML or JSONL copy and `/import` for JSONL. A local HTML export preserves the complete tree. A JSONL export follows the selected branch.

`/share` asks for confirmation and starts with Cancel selected. Both destinations receive the current branch, including any summaries already on it. Inspect the contents first. System instructions, tool definitions, thinking, commands, output, images and paths may contain secrets. There is no automatic redaction.

- `"sessionShareDestination": "auto"` uses a signed-in Radius organization at `radius.pi.dev` when available and otherwise offers GitHub.
- `"radius"` shares only to that organization and requires a login.
- `"gist"` runs `gh gist create --public=false`. Anyone with the link can view the HTML. `VAMPYRE_SHARE_VIEWER_URL` overrides the link prefix. It does not change the upload destination.

`--no-session` avoids saving the conversation history. It still uses the selected configuration, and other features can create artifacts such as images, logs or worktrees. Commands launched through `!` enter context. Use `!!` to exclude the shell result from model context.

## Tools, resources and packages

The ordinary tools are `read`, `bash`, `edit` and `write`. Use `--tools read,grep,find,ls` for an explicit selection, `--tools +grep,+find` to add tools, or `--exclude-tools` for exclusions. Inspect the active set with `/tools`. Resume and branch navigation restore the tools recorded on that branch, even across compaction. An explicit list replaces that selection. `+name` and `-name` adjust it. Exclusions remain in force. Reloading adds new defaults without dropping current tools. Pi’s `powershell` declaration is recognized and reports its Windows requirement on macOS. Use `--no-builtin-tools` when a session should rely on other registered tools.

Place Markdown templates under `prompts/`, skill directories with `SKILL.md` under `skills/`, and theme JSON files under `themes/`. The same names work under a trusted project's `.vampyre/`. vamp also looks in `~/.agents/skills` and trusted ancestral `.agents/skills` directories. Use `/reload` after editing resources. `--skill`, `--prompt-template` and `--theme` add explicit paths. `--no-skills`, `--no-prompt-templates` and `--no-themes` disable discovery.

```sh
vamp install ../team-resources
vamp list
vamp config
vamp remove ../team-resources
```

Local directories, Git repositories and `npm:` packages can supply resources. Add `--local` to manage project resources. `-e PATH` supplies a temporary resource package. A manifest can select paths through its `pi.prompts`, `pi.skills` and `pi.themes` fields. Package extension entry points and npm lifecycle scripts are disabled.

The npm transport is optional. Only npm sources use `npmCommand`, an argv array such as `["npm", "--registry", "https://registry.npmjs.org"]`. Local resources and CodeMode do not need it. Interactive update checks skip local directories and pinned versions. `vamp update --extensions` updates managed resource packages.
