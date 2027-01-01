---
name: vamp-visual-testing
description: Capture and compare Vampyre terminal screens in disposable Rex sessions. Use for vamp UI work, screenshot requests, theme and footer reviews, responsive layouts, and visual regression checks in this repository.
---

# Vampyre visual testing

Run from the Vampyre checkout on macOS. Use the local Rex CLI, Python 3 and the Xcode command line tools. The runner finds Rex on PATH or in /Applications/Rex.app. Pass `--rex /path/to/rex` for another local installation. Use the Rex skill for CLI troubleshooting.

Choose the build deliberately. For source changes, build the checkout with `make` first. The default is `./vamp`. Pass `--binary ./build/.optimized/vamp` only when testing that specific build. The runner neither installs a binary nor restarts the user's session.

## Pick the smallest useful run

```sh
visual=.agents/skills/vamp-visual-testing/scripts
python3 "$visual/capture.py" --scenario chat --theme cosmic --size pair
python3 "$visual/capture.py" --scenario all --theme cosmic --size pair --binary ./build/.optimized/vamp
python3 "$visual/capture.py" --scenario long --size portrait
python3 "$visual/capture.py" --scenario agents --size all
python3 "$visual/capture.py" --scenario gallery
```

| Scenario | What to inspect |
| --- | --- |
| `overview` | Two real file reads, syntax colors, assistant reply, draft and footer |
| `chat` (default) | Streaming, finished reply with an empty composer, first typed draft, unmatched Tab, idle Esc to inspect tools, selection, tool hover, Ctrl+R palette, quote search, restart, draft restoration, Normal help, the Space root and Agents submenu and quoting a completed reply |
| `agents` | Two live subagents, direct Alt+J switcher, roster, All work, conversation, filtering chat actions over a draft and using Tab, j and Enter to switch recipients |
| `keys` | A shortcut lookup, return to the same filter and draft, then selecting lines from the draft and from Normal |
| `handoff` | A specific agent report, a three-line draft, Later, the Resume question action and reopening the same question with Alt+O |
| `lanes`, `bubbles` | Activity traces from simultaneous streams, selection, direct entry, a finding and a deferred-input prompt |
| `navigation` | Tap-to-select a range, open an indexed file through the palette, use Jump labels, find and select source lines, then quote transcript lines |
| `compare` | Two captures from this run, the pinned after view, a Space-down peek and changed-region outlines |
| `pulse` | Timed samples of the first response on the composer border. Use Rounded for motion. The frame suffix gives elapsed milliseconds. |
| `feedback` | Copied text, switched model and checked setting. The clipboard writers are private test stubs. |
| `dialog` | A blocking questionnaire with the second choice highlighted, followed by submission |
| `recovery` | Simulated HTTP 429, Vim-style action selection and successful retry with draft intact |
| `attachments` | A screenshot from this run dropped into the editor, thumbnail, click preview, dismissal, keyboard inspection, full-size zoom and pan |
| `home`, `empty` | Startup, expanded shortcuts, quiet editor and slash menu |
| `long`, `suggest` | Multi-turn replies, inline code, fences, command, model and file completion |
| `inspect`, `activity` | Context estimates, concurrent agents and a session-owned test process across Attention, All work and Agents |
| `settings`, `profiles` | Search, shortcuts, inline changes, receipt, palette and reversible profile model changes |
| `pickers`, `decisions` | Model, Resume, project trust, sibling scope and its confirmation, rename and delete. All changes are cancelled. |
| `drafts` | Leave a draft in a saved session, open a second session, find the pencil in Resume and restore the original draft |
| `style`, `syntax` | Live footer and code preview, applied value and filter |
| `gallery` | Thirteen overview cases varying one setting at a time across every theme, footer and grid |
| `all` | All 27 interaction scenarios at the selected settings |

- `--theme` accepts `system` (default), `dark`, `light`, `blood`, `cosmic`, `minimal` or `all`.
- `--layout` accepts `rounded` (default), `columns`, `side`, `single` or `all`.
- `--size` accepts `narrow` or `mobile` (38×24), `portrait` (38×44), `standard` (80×24, default), `desktop` (104×28), `ultrawide` (180×48), `pair` (mobile and desktop) or `all` (five distinct sizes). Use the pair for comparisons in chat. Check portrait separately for whitespace and reading flow with the phone keyboard closed.
- Use `--list` to preview combinations. Multiple `all` flags multiply the work. Gallery has a fixed matrix.

The runner prints absolute PNG paths and an offline index. Each run uses a fresh directory under `build/visual-testing/` or a new or empty `--out` directory. Keep artifacts out of Git. Each frame includes styled HTML and plain text. Check `manifest.json` for the binary SHA-256 and completion status. A timeout or incomplete manifest is a failed run. Inspect the last screen before changing a check.

## Compare a change

Capture before editing or rebuilding. Then repeat with the same settings and compare the results. Use fresh paths for subsequent runs.

```sh
visual=.agents/skills/vamp-visual-testing/scripts
run=$(mktemp -d /tmp/vamp-review.XXXXXX)
python3 "$visual/capture.py" --scenario overview --size all --out "$run/before"
# Apply the requested change and rebuild here.
python3 "$visual/capture.py" --scenario overview --size all --out "$run/after"
python3 "$visual/compare.py" "$run/before" "$run/after"
python3 "$visual/metrics.py" "$run/before" "$run/after" --anchor "Esc close" --json > "$run/metrics.json"
```

Open `after/comparison.html` for matched frames, missing states and expandable text diffs. Keep the directories together. PNG byte differences can reflect timers, agent IDs, terminal fonts or display scale. Inspect the actual images. If the previous build is unavailable, label the results as current only.

For a review inside vamp, use `/compare "before.png" "after.png"` with the actual screenshot paths. You can pass several pairs in sequence. If the user wants the comparison in the conversation, return the two images in before/after order using the image-capable read tool. Keep each pair adjacent. Click either result or use Alt+N then `c` to open the viewer. Never send a screenshot containing private user data to a provider without authorization.

Run `metrics.py` on a single capture for draft visibility, provider and model labels, repeated shortcuts, estimated overflow and contrast. Pass `--anchor` repeatedly to track the row and column of specific labels. These diagnostics help find frames to review. A missed label can be intentional, such as a hidden editor beneath a dialog. Verify visual clipping, contrast and focus using the PNGs. For script checks, run `python3 -B -m unittest discover -s "$visual" -p 'test_*.py'`.

## Review and share

Inspect the PNGs before reporting. Check text hierarchy, focus, contrast, consistent accents, readable file paths, code colors, wrapping, clipped hints, provider visibility, agent identity and preservation of the draft. Check the relevant keyboard path and how overlays dismiss. Watch for stray server output. Pair visual review with relevant behavioral tests under `tests/`.

Share representative screenshots inline as work progresses using `![description](/absolute/path/to/frame.png)`. Label the build or change, width, theme and state. For a theme audit show each requested theme. Link the full gallery for larger runs. Describe any defect or untested path explicitly.

## Boundaries

Each case uses an isolated temporary home, agent directory and project, a loopback mock provider and its own Rex session. Keep `--approve` confined to these fixed fixtures. Never point the runner at live user data or send input to an existing pane. Only close the session returned by this run.

The PNGs are WebKit renderings of Rex's terminal HTML. The renderer uses OpenMono Nerd with a Menlo fallback. Attachment, avatar and comparison checks replay the actual Kitty PNG packets and placements that Rex omits from HTML. Input is simulated, including path drops, pointer events and Space press and release. These checks cannot verify Finder delivery, the system clipboard, physical pointer handling or the native Rex compositor. Report those separately when directly tested.
