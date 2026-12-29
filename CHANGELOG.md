# blood pi changelog

## [0.0.1]

### Pi compatibility

- Run blood pi with `bpi` in interactive, print, JSON, or RPC mode.
- Keep profiles in `~/.blood-pi/agent` and project resources in `.blood-pi/`.
- Read and continue Pi sessions, switch branches, compact long conversations, and export a self-contained HTML transcript.
- View a failed local MCP server’s diagnostics with `/mcp`. Its log output stays out of the editor.
- Use local prompts, skills, themes, and MCP servers. Run CodeMode scripts in the isolated JavaScript worker.

### Native features

- Preview Rounded frame (default), Three columns, Side inspector or Single line in `/cosmic-ui settings`. Choose a theme in `/settings`.
- Ctrl+R finds settings and profiles. Ctrl+S saves a route. `/context` shows usage.
- Paste images with Ctrl+V and manage previews above the draft with F2.
- In fullscreen, click picker rows or right-click text to copy or quote it.
- Track work, expand tools (Ctrl+O) and jump to errors in Normal mode (`[e`, `]e`).
- Use `/activity` to manage delegated agents, background tasks, and questions.
- Open `/subagents` to switch between live agent conversations. Tab hides the compact sidebar. Each agent keeps its own draft.
- Inspect nested tool previews and review changes in isolated Git worktrees.
- Configure OpenAI tiers, usage and image tools. Choose models per directory.
- Reply with `R` in Intercom. Lost receipts are checked without resending.
- Press `a` in the dashboard to jump to the next item needing attention.
- Bound the Intercom inbox and explain read-only agent permissions. Turning off incoming messages leaves discovery and latest replies visible.
- Run `bpi --list-plugins` to inspect the built-ins.

Public custom extensions are deferred. Existing TypeScript extension files are never executed by this build.
