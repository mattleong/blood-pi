---
name: bpi-visual-testing
description: Capture and compare Blood Pi terminal screens in disposable Rex sessions. Use for bpi UI work, screenshot requests, theme and footer reviews, responsive layouts, and visual regression checks in this repository.
---

# Blood Pi visual testing

Run from the Blood Pi checkout on macOS. Use the local Rex CLI, Python 3 and the Xcode command line tools. The runner finds Rex on PATH or in /Applications/Rex.app. Pass `--rex /path/to/rex` for another local installation. Use the Rex skill for CLI troubleshooting.

Choose the build deliberately. For source changes, build the checkout with `make` first. The default is `./bpi`. Pass `--binary ./build/.optimized/bpi` only when testing that specific build. The runner neither installs a binary nor restarts the user's session.

## Pick the smallest useful run

```sh
visual=.agents/skills/bpi-visual-testing/scripts
python3 "$visual/capture.py" --scenario chat --theme cosmic
python3 "$visual/capture.py" --scenario agents --size all
python3 "$visual/capture.py" --scenario gallery
```

| Scenario | What to inspect |
| --- | --- |
| `overview` | Two real file reads, syntax colors, assistant reply, draft and footer |
| `chat` (default) | Streaming and completed text, tool hover, Ctrl+R palette, restart notice and preserved draft |
| `agents` | Two live subagents, selected conversation, Tab toggling the sidebar or narrow list |
| `dialog` | A blocking questionnaire with the second choice highlighted, followed by submission |
| `recovery` | Simulated HTTP 429, Vim-style action selection and successful retry with draft intact |
| `attachments` | A screenshot from this run dropped into the editor, thumbnail, hover and dismissal |
| `gallery` | Eleven overview cases varying one setting at a time across every theme, footer and width |
| `all` | All six interaction scenarios at the selected settings |

- `--theme` accepts `system` (default), `dark`, `light`, `blood`, `cosmic`, `minimal` or `all`.
- `--layout` accepts `rounded` (default), `columns`, `side`, `single` or `all`.
- `--size` accepts `narrow` (38×24), `standard` (80×24, default), `ultrawide` (180×48) or `all`.
- Use `--list` to preview combinations. Multiple `all` flags multiply the work. Gallery has a fixed matrix.

The runner prints absolute PNG paths and an offline index. Each run uses a fresh directory under `build/visual-testing/` or a new or empty `--out` directory. Keep artifacts out of Git. Each frame includes styled HTML and plain text. Check `manifest.json` for the binary SHA-256 and completion status. A timeout or incomplete manifest is a failed run. Inspect the last screen before changing a check.

## Compare a change

Capture before editing or rebuilding. Then repeat with the same settings and compare the results. Use fresh paths for subsequent runs.

```sh
visual=.agents/skills/bpi-visual-testing/scripts
run=$(mktemp -d /tmp/bpi-review.XXXXXX)
python3 "$visual/capture.py" --scenario overview --size all --out "$run/before"
# Apply the requested change and rebuild here.
python3 "$visual/capture.py" --scenario overview --size all --out "$run/after"
python3 "$visual/compare.py" "$run/before" "$run/after"
```

Open `after/comparison.html` for matched frames, missing states and expandable text diffs. Keep the directories together. PNG byte differences can reflect timers, agent IDs, terminal fonts or display scale. Inspect the actual images. If the previous build is unavailable, label the results as current only.

## Review and share

Inspect the PNGs before reporting. Check text hierarchy, focus, contrast, consistent accents, readable file paths, code colors, wrapping, clipped hints, provider visibility, agent identity and preservation of the draft. Check the relevant keyboard path and how overlays dismiss. Watch for stray server output. Pair visual review with relevant behavioral tests under `tests/`.

Share representative screenshots inline as work progresses using `![description](/absolute/path/to/frame.png)`. Label the build or change, width, theme and state. For a theme audit show each requested theme. Link the full gallery for larger runs. Describe any defect or untested path explicitly.

## Boundaries

Each case uses an isolated temporary home, agent directory and project, a loopback mock provider and its own Rex session. Keep `--approve` confined to these fixed fixtures. Never point the runner at live user data or send input to an existing pane. Only close the session returned by this run.

The PNGs are WebKit renderings of Rex's terminal HTML. The renderer uses OpenMono Nerd with a Menlo fallback. Attachment checks replay the actual Kitty PNG packets and placements that Rex omits from HTML. They simulate a terminal path drop and mouse motion. They cannot verify Finder delivery, the system clipboard, physical pointer handling or the native Rex compositor. Report those separately when directly tested.
