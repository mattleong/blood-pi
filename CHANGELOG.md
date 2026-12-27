# blood pi changelog

## [0.0.1]

### Pi compatibility

- Run blood pi with `bpi` in interactive, print, JSON, or RPC mode.
- Keep profiles in `~/.blood-pi/agent` and project resources in `.blood-pi/`.
- Read and continue Pi sessions, switch branches, compact long conversations, and export a self-contained HTML transcript.
- View a failed local MCP server’s diagnostics with `/mcp`. Its log output stays out of the editor.
- Use local prompts, skills, themes, and MCP servers. Run CodeMode scripts in the isolated JavaScript worker.

### Native features

- Choose the default Cosmic layout or switch to classic. The blood pi wordmark adapts to the terminal width.
- Use `/activity` to manage delegated agents, background tasks, and questions.
- Inspect tool previews, including nested calls, and review changes in isolated Git worktrees.
- Configure OpenAI tiers, usage, compaction, and image tools. Opt into per-directory model choices.
- Discover and message other local sessions with Intercom. Use `/intercom receive off` to decline incoming messages.
- Run `bpi --preset classic` for the classic layout or `bpi --list-plugins` to inspect the built-ins.

Public custom extensions are deferred. Existing TypeScript extension files are never executed by this build.
