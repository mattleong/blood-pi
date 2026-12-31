# blood pi changelog

## [0.0.1]

### Pi compatibility

- Run blood pi with `bpi` in interactive, print, JSON, or RPC mode.
- Keep profiles in `~/.blood-pi/agent` and project resources in `.blood-pi/`.
- Read and continue Pi sessions, switch branches, compact long conversations, and export a self-contained HTML transcript.
- View a failed local MCP server’s diagnostics with `/mcp`. Its log output stays out of the editor.
- Use local prompts, skills, themes, and MCP servers. Run CodeMode scripts in the isolated JavaScript worker.

### Native features

- With compact tool calls and grouping enabled, Command trail keeps Bash commands visible and folds completed CodeMode file operations, adjacent edits and successful task waits. Expand a trail to inspect the individual calls.
- Preview Rounded frame (default), Three columns, Side inspector or Single line in `/cosmic-ui settings`. Choose a theme in `/settings`.
- The first reply text sends a single pulse around the Rounded frame. Copies, model switches and saved settings give brief feedback. Use **Reduce motion** for steady indicators.
- In Normal mode, `s` labels actions, `v` selects transcript rows for copying or quoting, and `a` shows live agent activity lanes.
- Compare screenshot pairs with `/compare`, Alt+A then `c` on attachments, or a click on a paired result. Both versions share the same zoom and position.
- Recognize subagent profiles by their pixel avatars. Open an update with Alt+O or dismiss it with Alt+X. Deferred questions stay in Activity.
- Ctrl+R finds settings and profiles. Ctrl+S saves a route. `/context` shows usage.
- Paste images with Ctrl+V. Press Alt+A to inspect attachments above the draft, use h/l to move and Esc to return to editing. On macOS, use Option for Alt.
- Use Alt+N for Normal mode, Alt+K for picker shortcuts and Alt+R to review an updated build. No default action requires a function key.
- Find unsent drafts in saved sessions by the pencil in Resume. Switching sessions or restarting with `/restart` keeps them in the current run.
- In fullscreen, click picker rows or right-click text to copy or quote it.
- Press `?` in Normal mode for shortcuts. Use J/K and Enter for individual tools, Ctrl+O for all tools and `[e` or `]e` to jump to errors.
- Use `/activity` to manage delegated agents, background tasks, and questions.
- Open `/subagents` to switch between live agent conversations. Tab hides the compact sidebar. Each agent keeps its own draft.
- Inspect nested tool previews and review changes in isolated Git worktrees.
- Configure OpenAI tiers, usage and image tools. Choose models per directory.
- Reply with `R` in Intercom. Lost receipts are checked without resending.
- Press `a` in the dashboard to jump to the next item needing attention.
- Bound the Intercom inbox and explain read-only agent permissions. Turning off incoming messages leaves discovery and latest replies visible.
- Run `bpi --list-plugins` to inspect the built-ins.

Public custom extensions are deferred. Existing TypeScript extension files are never executed by this build.
