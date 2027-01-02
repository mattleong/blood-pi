# Terminal guide

Start `vamp` in a terminal. The guide uses Alt for the Option key on macOS. Use `/help` for commands, `/hotkeys` for the resolved keyboard shortcuts, and `/settings` for preferences. The [Cosmic guide](cosmic.md) covers Activity, questions and tool previews.

## Development and restart

Use `/version` for the running build ID, development mode and resolved executable path. The ID stays tied to the running program even when your agent replaces the file on disk. `vamp --version` prints the release number alone for scripts.

- Run `/restart` whenever you want to reopen the same session with the executable at that path. With a draft open, use Ctrl+R and select `/restart` in the command palette.
- Launch `./vamp --dev` to watch a checkout build. Launching an installed `vamp --dev` watches the installed copy. Your agent needs to put its finished build at the path shown by `/version`. Neither command builds, installs or watches source files.
- When **Update ready** appears above the editor, press Alt+R (`app.build.review`) to focus it. On narrow screens this reveals the actions. Move with h/l or the arrow keys, confirm with Enter and return to typing with Escape. In fullscreen you can also click an action. **Later** keeps a small reminder. **Dismiss** hides this offer.
- Choose `--dev=auto` for automatic restart after a verified change. It waits for a pause in typing and for dialogs, model turns, tools, subagents and background tasks to finish. The notice shows what is holding up the restart, including counts of active agents and tasks. Press Alt+R to cancel a pending restart. A running or paused task may keep a restart waiting until you resolve it in Activity.
- Use `/reload` for changes to themes, skills, prompts, context files and keybindings.

Only use development mode with a trusted executable and build directory. The watcher checks that the file has stabilized, rejects links and group- or world-writable files, and runs a compatibility probe on the replacement. These checks catch incomplete or incompatible builds. Anyone who can replace the watched binary can run code as you. Prefer replacing the executable atomically.

Restart reopens the selected session branch and restores the model, thinking level, text cursor, pasted content, image attachments, scroll position, tool expansion and dashboard sidebar preference. Services such as MCP and Intercom reconnect on startup. Session-only trust decisions may prompt again. Live process handles, editor undo history and temporary popup menus do not carry over.

### Recovery

A check mark confirms a successful restart, copy, reload or preference change for about two seconds. A restart shows **Session restored**. Run `/version` to check the build identifier. Repeated confirmations share one count. Consecutive identical informational notices also show a count in the transcript. Warnings and errors stay available for review.

Vampyre writes a private, one-use handoff under `restarts/<id>.json` in the agent directory. It includes drafts and attachments for the current session and any sessions you switched away from. Saved sessions are reopened from their original file. Fresh sessions and `--no-session` conversations travel inside the handoff, which is deleted on successful restoration. Treat a leftover file as sensitive.

If launch fails after shutdown, use a compatible build in the original working directory with the same profile and launch options and add `--restart-state <id>` using the file name without `.json`. Omit the original prompt, file arguments and session selection flags. Keep `--no-session` if it was in use. A changed session file can prevent recovery. Inspect it before deciding how to continue.

## Moonrise

A new fullscreen session opens with a full-width animated banner above the Vampyre logo. The logo, shortcuts and editor are visible from the first frame. Typing and pasting go straight into the draft without interrupting the animation. After 2.5 seconds the bats have flown past and only the stars and clouds move. Switching focus keeps the banner in place. If a menu or a small window hides it, it returns when the welcome screen has room again. Sending a message clears it. Resuming a session skips the animation.

Rex and other Kitty graphics terminals show pixel art. Other color terminals draw the same scene with half-block characters. Small windows, regular scrollback and `NO_COLOR` keep the static welcome. Turn on **Reduce motion** in `/settings` to skip the animation or **Quiet startup** to hide the welcome entirely.

## Compose a message

The primary prompt starts with `›`. A subagent’s name appears before it when you are writing to that agent. Change the default Rounded frame in [Footer layout](cosmic.md#choose-a-footer-layout) under `/cosmic-ui settings`.

Type `/` to browse commands. Use Tab to complete the selection. Type `@` followed by a path fragment to search the project, or press Tab to complete an ordinary path. The file menu waits 20 ms after typing stops. Tab bypasses that delay. Inspect suggested paths before sending. A leading `!` runs a shell command with the result in the conversation. A leading `!!` keeps the output out of model context. Commands run with your user permissions.

| Default | Action |
|---|---|
| Enter | Submit, or steer a running turn |
| Alt+Enter | Queue a follow-up |
| Alt+Up | Restore queued text to the editor |
| Shift+Enter or Ctrl+J | Insert a newline |
| Up, Down | Move through wrapped lines, then prompt history |
| Ctrl+Page Up, Ctrl+Page Down | Scroll through a long draft |
| Tab | Complete |
| Ctrl+G | Open the draft with `externalEditor`, `VISUAL`, `EDITOR` or `nano` |
| Ctrl+A, Ctrl+E | Move to line start or end |
| Alt+B, Alt+F | Move by word |
| Ctrl+U, Ctrl+K | Cut to line start or end |
| Ctrl+Y, Alt+Y | Yank, then cycle through cuts |
| Ctrl+− | Undo |
| Ctrl+V | Paste from the system clipboard |
| Alt+A | Move between the editor and attached images |
| Alt+E | Focus the latest error’s actions and keep your draft |
| Alt+O / Alt+X | Open or dismiss an [agent update](cosmic.md#live-agent-updates), or answer a question now or later |
| Ctrl+X | Copy the latest assistant message |
| Esc, then `i` | Enter Normal in the fullscreen composer, then return to Insert at the same caret |
| Space in Normal | Open actions for the current view, or type the rest of a shortcut immediately |
| Ctrl+R | Search chat actions, commands, settings and models |
| Alt+J | Switch between live agents in fullscreen |
| Ctrl+O | Expand or collapse tool results. On the welcome screen, toggle the shortcut guide independently of tool output |
| Ctrl+T | Toggle thinking block visibility |
| Shift+Tab | Cycle thinking level |
| Ctrl+L | Select a model |
| Ctrl+P, Ctrl+Shift+P | Cycle enabled models in either direction |

Use `/model` or Ctrl+L to pick a model. **Enter use now** switches this session to the selected model. **Ctrl+S set default** also saves it as your global default and, if needed, adds it to your current cycle list. Read the selected model’s context size, image support and reasoning capability below the list. Search by provider, ID, display name, or label. Type `default` to find the saved default. Tab switches between all configured models and your cycle list without losing the search. An exact, unambiguous `/model provider/id` switches directly when the model is in scope.

Use `/scoped-models` to choose the models for Ctrl+P. Enter toggles a row. Ctrl+A and Ctrl+X enable or clear every visible match. Ctrl+P toggles the entire provider of the selected row. Alt+Up and Alt+Down reorder the enabled models. Ctrl+C clears a search. Esc closes the list and keeps your changes for this session. Ctrl+S saves them in `settings.json`. Unavailable models stay visible so you can keep or remove them. With no available selections, cycling uses all configured models.

On the first line, Up moves to the start of the draft. Press Up again to browse the 100 most recent distinct prompts. Down past the newest prompt restores your draft and cursor. On macOS, word navigation uses the system dictionary for unspaced East Asian text. Other platforms keep consecutive East Asian letters together.

Pastes over 10 lines or 1,000 UTF-16 units appear as numbered markers. Move over a marker or delete it in one step. Undo restores the marker and its contents. The complete text goes into the submitted prompt. Bracketed paste preserves literal marker text inside a large paste.

When a terminal turns Shift+Enter into an ordinary Enter, end a line with a backslash and press Enter. On macOS, Alt shortcuts may require configuring Option as Meta in the terminal. For text, the terminal's regular Paste command also works. For images, press Ctrl+V in vamp or right-click the input line in fullscreen. The terminal's own paste shortcut usually delivers only text.

### Attach images

Drop one or more image files into the terminal, or copy an image and press Ctrl+V. A card appears above your text for each image. Terminals that support Kitty or iTerm2 graphics show thumbnails when there's room. Other terminals show compact labels.

Terminals usually send drops as pasted paths. Pasting just the absolute paths or local `file://` URLs of images also attaches them. A drop can contain up to 16 PNG, JPEG, WebP, GIF or BMP files totaling at most 64 MiB. The files must be readable on the machine running vamp. Mixed drops, unreadable paths, paths inside prose and drops into shell or slash commands stay as text.

On macOS you can also copy files in Finder and press Ctrl+V. Mixed Finder selections insert paths on separate lines. In shell mode, copied paths are quoted as individual arguments.

In fullscreen, click a thumbnail or press Alt+A to inspect it. The larger preview shows its dimensions and filename when available. With multiple images, the counter identifies the current attachment. Press Esc to return to editing. A single visible card expands in place so you can still see your draft and use the close button.

- Click **×** to remove a picture in fullscreen. Click the card or press Alt+A (`app.attachments`) to focus it. Backspace at the beginning of the draft focuses the last card.
- Move with `h` and `l`, Left and Right, or Shift+Tab and Tab. Press `x`, Delete or Backspace to remove the focused image. Press `i`, Esc or Enter to return to the editor.
- To inspect fine detail, focus the image and press `z` or click **z zoom**. On terminals with inline images, the full-screen viewer opens at 2× in the upper left. Drag the image or pan with `hjkl` or the arrow keys. Use `+` and `-` to zoom, `0` to fit, and Esc or **×** to return to the same attachment. If `z` is already bound, look for `+ zoom` instead. The viewer leaves the draft and original file intact.
- Press Enter in the editor to send with or without text. For a model that accepts images, vamp submits the original through the usual image resizing and validation steps. For text-only models, choose **Choose compatible model** to keep your draft and attachments or **Remove images** to keep just the text. Enter in the editor still sends paths when the strip says **Sends as file path**. Vampyre creates owner-only temporary files only on submission.
- `/compare` and `/restart` keep attachments. Remove them before running other slash commands or shell commands. Ctrl+C in the editor clears the whole draft, including attachments.

### Compare screenshots

The fullscreen viewer compares images locally. It requires **Show images** and Kitty or iTerm image support. Opening or closing a comparison keeps your unsent images and text in the editor.

- Drop or paste images in before/after order. Press Alt+A then `c`, or click **c compare** on the focused strip. With several pairs, focus either member of the pair you want.
- For tool results in the primary conversation, click a screenshot to open its pair. Press Alt+N then `c` or run `/compare` to start at the latest pair. Draft images take priority for the keyboard command. Result images pair backward from the newest, skipping an unmatched oldest image. This works in restored sessions too.
- For files, run `/compare "before shot.png" "after shot.png"`. Supply more pairs in the same command to move through a review. Quote paths with spaces. The command reads the files on the machine running vamp.

| In the viewer | Action |
| --- | --- |
| Hold Space or press and hold the image | Peek at the other version. Release to return to the pinned version |
| `h` / `l` or click Before / After | Pin a version. After is the default |
| `j` / `k` | Next / previous pair |
| `d` | Toggle outlines around changed regions |
| `+` / `-` / `0` | Zoom in, zoom out or fit both images |
| Drag the image, use arrows or press `H` `J` `K` `L` | Pan both versions together. Moving the pointer while pressing ends the temporary peek |
| Esc, `q` or **×** | Close the viewer |

The bold **Before** or **After** tab identifies the image on screen, including during a peek. Tap either tab to pin it or **Diff** to toggle the outlines. Shaded controls accept taps. On monochrome terminals they’re underlined. Tapping the Space control switches sides even if the keyboard supports press and release.

In both viewers, the zoomed view names the region in view, such as **Upper left** or **Center**. The header shows the top-left pixel coordinates when space permits. Scrollbars appear in the free margins beside and below the image. When an attachment fills the available height, look beside the region name for a shorter horizontal scrollbar. Each solid segment shows the position and extent of the visible area along that axis. Tap a track to move or drag its solid segment. Tap the zoom level or **0 fit** to see the whole image again. Touch gestures need a terminal that forwards mouse events.

Space toggles on terminals that send only a plain space. The viewer requests key releases using the [Kitty keyboard protocol](https://sw.kovidgoyal.net/kitty/keyboard-protocol/) and restores the normal keyboard mode on exit.

The viewer aligns the top left corners and pads different sizes with transparent pixels. The count compares full-resolution RGBA pixels. Nearby changes share an outline so text edits are easier to see. Local files are limited to 32 MiB each and the aligned canvas to 16,777,216 pixels. Only the active pair is decoded for comparison. Zoom and position stay fixed when switching sides.

### Clipboard and queued input

Over SSH or Mosh, vamp also sends copied text to the terminal using OSC 52. Set `VAMPYRE_CLIPBOARD_OSC52=1` to request this locally. This route accepts up to 75,000 bytes of text and requires terminal support.

Esc dismisses the topmost layer, including completion. From the fullscreen editor, Esc enters Normal even with an empty draft or an active response. With the default bindings, two quick Esc presses from Insert interrupt a running turn. The two presses must be less than half a second apart. When idle with an empty draft and no attachments, the same sequence opens the session tree by default. Ctrl+C copies a fullscreen selection or clears the editor. Two presses within half a second exit. You can also press Ctrl+D on an empty editor or use `/quit`.

While a reply streams, Enter steers the next turn and Alt+Enter waits for the agent to finish its tool calls. A queued skill or template uses its contents at the time you submitted it. Alt+Up puts the queue back in the editor. A prompt entered during manual compaction starts once compaction finishes.

You can open `/tree` and search while the current response continues. The agent only interrupts a running turn once you confirm the branch and summary choice. If compaction is still running when you confirm, wait for it to finish and try again.

Run a shell command with `!command`. Its output streams alongside a pending reply and enters the transcript after that turn. Use `!!command` to keep the command and its output out of later model requests. Both forms are recorded in saved sessions. The terminal shows the last 20 screen lines as the command runs. Ctrl+O expands earlier output, including commands waiting for an assistant reply to finish. If the result exceeds the context limit, look for the full output path below it.

In fullscreen, double Esc interrupts a streaming response first. Repeat to stop a remaining shell command. When only the shell is running, double Esc cancels it. A separate `app.interrupt` shortcut such as Ctrl+G acts directly. In regular scrollback mode, Esc still interrupts in one press.

## Find an action

In fullscreen, press Ctrl+R or click `›` on the first line of the composer. With quiet startup, you can also click the **actions** hint in the empty composer. It disappears when you start typing. Search the transcript, copy or quote lines, browse messages, jump to a visible item or expand tool output. The menu only offers actions that apply to the current chat. Esc dismisses the menu and preserves the draft and cursor.

In an agent conversation, Ctrl+R opens actions for that agent’s chat. Tap the actions hint below the composer or **Normal** when shown. Enter sends a message to the named agent. The left edge calls out special cases such as replying to a question or resuming a session. The right edge names the Esc destination. Normal and temporary selections show their own controls here. In the Agents dashboard, Tab toggles the list.

To inspect one result, choose **Expand 2 reads** or the matching action for the focused tool. With no visible focus, the menu uses the last expandable heading on screen. You can do this while typing in either chat. The action stays attached to that result as new replies arrive. If the group changes, close and reopen the menu to choose again. **Expand all tool details** and Ctrl+O still apply to the whole conversation.

The fullscreen welcome panel stays visible alongside startup warnings, including disconnected MCP servers. It clears when the conversation begins. While it’s visible, tap **Find actions** for the palette or **Search all shortcuts** for the **Shortcut reference**. Both keep your unsent draft. Tap the **Draft** preview to return to the saved cursor. Ctrl+O shows a short guide sized to the screen. Tap **/hotkeys** there to see every section.

In the main palette, search for `quote lines` and press Enter to select lines. To look up the keys without starting a selection, search for `keys quote` and press Enter. This opens the read-only reference with `quote` already in the search field. You can also type `/hotkeys quote` in the editor or the palette.

With the search empty, **Essentials 1/8** means you’re in the first of eight sections. Press Tab or tap **Tab → Agents** for the next section. Shift+Tab goes back. On a narrow terminal, **Tab next** appears when the destination name won’t fit. The selected row shows alternate bindings or how to reach the right mode.

Type an action or chord to search all sections. Try `/hotkeys quote` or `/hotkeys ctrl+r`. An arrow between shortcuts means to press them in sequence. You can search for `Alt+N then v` or `Option+N → v` with the default bindings. Enter and Esc leave the guide without running an action. If you came from the palette, your search is still there. Esc again returns to the draft. Use `/hotkeys --text` for a reference in the transcript. Regular mode always uses the text version.

In a searchable list, press `/` or tap the leading slash in the empty field. Type a term, move with ↑ and ↓, then press Enter to choose the highlighted item. The arrow keys work both while typing and while browsing. If you remapped a key, follow its displayed binding.

With a caret in the field, you can type immediately. Here `j` and `k` type letters. Click inside the query to position the caret. In the palette, typing `session` shows `/ session` and can find a visible file called `session.ts`. Type `/session` to put the command first. The slash touches the command name. For a literal leading slash, type it twice or paste the text. Esc closes the palette in one step.

With **/ search** or **Normal** and no caret, `j` and `k` move through the list. Press `/` or paste a term to start fresh, or press `i` to continue editing the current filter. In lists that open this way, a letter without a shortcut also starts a search. For a word beginning with a shortcut, press `/` first, as in `/image`.

When you start a search or edit from Normal, Esc restores the previous filter, caret and selected result. That includes a leading `/` used to prefer a command over a file with the same name. To keep the new filter and move through its matches with `j` and `k`, use Alt+N (`app.navigation`).

Use Page Up or Page Down to move by the visible list height. Home and End move to the first and last item when the filter is empty. Use Ctrl+Home and Ctrl+End while editing a filter. The Esc hint tells you where you’ll return. **Esc show all** removes the filter, **Esc restore** restores the previous filter and **Esc palette** returns to the palette with your search intact.

In Settings, profiles, Models and Resume, look at the bottom left for the highlighted action and the bottom right for the return key and help. Long key bindings wrap on narrow screens. Press `?` or Alt+K (`app.menu.help`) to see additional shortcuts above that row. Esc closes the guide first and preserves your filter and selection.

When `?` opens help, paste a question mark or type `\?` to search for one. In a Resume regular expression, `?` and `\?` keep their regex meanings. If you move help off Alt+K, you can type `?` directly in the search unless you’ve bound it to another action.

In fullscreen, click a row to focus it or double-click a searchable result to choose it. Confirmation dialogs require a keyboard decision. Click inside the editor to position the cursor. Clicking an autocomplete suggestion fills in the text for review.

In a searchable picker, the footer names the highlighted action. When space permits, **Tab section** appears on a section divider and **Tab scope** or **Ctrl+S save** appears beside the title. On narrower screens, look in the footer for these shortcuts. In a conversation, **1–4 of 9** means the first four actions in this section are visible. Use ↓ to see the rest. **Tab → Quick access** names the next section. Press Tab or tap that label to go there.

Click or tap **? more** or **? less** to toggle the guide. Tap a return shortcut such as **Esc back**, **Esc close** or **Esc restore** to follow it. **Tab section** and **Tab scope** work in their displayed positions. These targets follow your remapped keys. Shortcuts for changing, saving, discarding or deleting data are keyboard-only.

Press Ctrl+R (`app.palette`) or type `/palette`. With an empty filter, Tab jumps to the next section and Shift+Tab to the previous one. When there are actions for the current conversation, **In this chat** comes first. **Recent** remembers the last five commands, settings and models you chose. It never keeps file paths or chat actions. **Quick access** keeps context, model and settings together. In a conversation, look for Resume in **Sessions** and Activity in **Agents & tools**. Typing searches every group. Move with ↑ and ↓, then press Enter. Try `/palette model` or `/palette group tools`.

Highlight an action to see its shortcut. An arrow means to press the keys in sequence. For example, `Option+N→v` enters Normal and selects lines. If the sequence would crowd the title or hide the difference between **Markdown** and **Rendered**, open **? more** to see it. You can also search for the sequence itself.

In a conversation, the palette shows one section at a time to leave room for the latest reply and your draft. Typing searches all sections immediately. An agent’s action menu searches only that chat’s actions. Both menus keep following new output while you’re at the bottom. If you’ve scrolled back, they keep your place.

In an empty workspace, popovers fit their contents. A short model list takes less space than the settings catalog. Within each picker the search and action rows stay put as you filter. The palette, agent actions and shortcut reference keep the search field, first result and bottom controls in place as you narrow or clear a search. On a narrow screen, `╰` under an action marks a tappable description. Tap the title or that description to select the action and tap again to run it. A note above the list explains the current choice. Open **? more** for longer descriptions and shortcuts.

The lower left shows what Enter does. The return key on the right names the destination. **Esc draft** and **Esc chat** return to the main editor and agent chat. **Esc Normal** returns to the transcript if you opened actions from Normal. In a temporary list search, Esc first restores the list. **Esc palette** in the shortcut reference restores the original palette and its filter.

The model picker uses `model via provider` when it fits, with `provider/model` as the shorter reference. In `/resume`, check the project, message count and age below the selected session. Ctrl+P switches that line to the session filename.

Selecting a core setting focuses its row in Settings. Search for a subagent role, saved set or plugin setting to open its editor directly. Exact command names come first. For example, `context` selects `/context` and `footer context` finds the footer setting. Selecting a prompt or skill inserts its command for editing. Escape returns to your draft. The palette remembers up to five selections until you quit. Use `/resume` to search saved sessions.

**Spark** marks a finished answer with ✦. A hollow ◇ marks a progress update, a reply still streaming, or an interrupted response. Longer answers have a thin line down the left margin. These marks stay out of search results, copied text and quotes. Terminals narrower than 16 columns use the available space for text.

After a reply finishes in fullscreen, its actions appear in the space below the answer when the composer is empty and nothing else needs attention. The first time there’s room, **Esc Normal** and **Ctrl+R actions** appear above the composer. Both shortcuts are clickable. The reply actions brighten on hover and step aside while a success confirmation is visible. Hover over the answer to reveal them sooner. Typing clears the extra rows without moving the conversation. Hover over the answer to reveal its actions again while drafting.

Tap **Quote reply** to insert its Markdown at the cursor or **Copy** to put it on the clipboard. For part of an answer, tap **Select lines**, tap the line to extend to, then choose **Enter quote** (**↵ quote** on small screens) or **y copy**. If the links are hidden, tap the composer’s `›` to reach these actions in the command palette. Quoting keeps the draft unsent and takes one undo to reverse.

Look under **In this chat** for actions you can use right now. On screens with room for the draft preview, tap **Draft** to resume at the original cursor. Search for `quote lines` to select text, `find in chat` to search, or `jump file` to label visible targets. These actions use the fullscreen transcript. When you cancel a selection or finish a jump, you return to the draft or Normal, depending on where you started. Enter on selected lines inserts a quote in your draft. A live agent, draft image or unresolved error adds a shortcut to the relevant controls. Nothing is sent when choosing these actions.

From a draft, **Quote last reply** is normally first after a completed answer. A pending question or error takes priority. Check the lower left for **Enter quote** before accepting. The next actions open visible files, starting with a saved **Snapshot** when available. In Normal, the current tool keeps its place ahead of reply actions.

**Quote last reply** inserts the answer with its original Markdown. **Copy or quote lines** lets you choose the rendered text. For example, a bold word becomes `> **twice**` with the full reply or `> twice` when you select the displayed line. Either quote goes into your draft at the cursor, stays unsent and takes one edit to undo. This works in both primary and agent conversations.

The full reply is fixed when the palette opens. Thinking, tool output and unfinished responses are excluded. If you open the palette during streaming, reopen it after the turn ends. The shortcut stays hidden in command and shell drafts.

To read a linked source file directly, press Ctrl+R and type its name, such as `session.ts`. Choose **View session.ts:1** marked **On disk** to read the project file at the referenced line. Esc returns to the draft or Normal where you started. Press `i` to edit your draft from either route. The palette offers up to six visible project file links from completed assistant replies when terminal hyperlinks are enabled. It checks the [source preview restrictions](#inspect-details) again when you press Enter. If the reference changes or the file is unavailable, reopen the palette to refresh the choices.

The palette and inspector can open while a response streams. Commands and setting or model changes selected through the palette wait for the turn to finish. Chat actions and the inspector open immediately.

## Change a setting

Type `/settings` to browse, or include a search such as `/settings max depth`. The list includes individual settings from enabled plugins, subagent roles and saved profile sets. Tab opens the section picker. Choose **All** to start with **Quick access** and browse by section. A count next to the section name shows your position within it. Use `/` to search across sections in one ranked list. The count in the title then refers to matching settings. Each section remembers its filter and selection until you close settings. Switches show **On** or **Off**. **Configure ›** opens a group of options.

- Press `/` to start a new search or `i` to edit the current filter. You can also type `theme` directly or paste a setting name. Spaces work inside a query. Underlines show where your query matches a visible label. You can also find items by their section or internal setting name. Use the arrow keys to pick a match and Enter to edit it. Returning from an editor keeps your filter and selection.
- While browsing, use `j` and `k` to move. **Global · Saves now** means a toggle changes your global setting immediately. An active project override stays in effect. Enter or Space toggles a switch or opens the available choices. In core settings, `h` and `l` or ← and → cycle and save values immediately where the guide shows **h/l change**.
- **Thinking per model** opens a model picker. Choose a model to see the available effort levels. A checkmark identifies its saved global preference, if any. Saving a level for the active model also updates this session. A project preference for that model stays in place.
- Check the save destination in a scoped editor. Tab changes the destination where offered. In [subagent profiles](cosmic.md#edit-subagent-profiles), use `h` and `l` or tap **‹** and **›** to cycle models in the draft. Enter opens the full list. Inside the list, Ctrl+S accepts the highlighted model and saves the role to the displayed destination. Enter returns to the draft for further edits.
- Press `?` while browsing to see more shortcuts. Esc closes help first. While editing a filter, **Esc restore** takes you to your previous search and selection. **Esc show all** returns to the full list. Press Ctrl+U or click **clear** when shown to clear the input and keep searching. Press `q` while browsing to go back.

## Use Vim keys

In fullscreen, **Insert** is the default for composing. The caret marks the active text field. In a subagent chat, the Insert label helps distinguish the draft from the agent list. Every ordinary letter and space belongs to the draft or active text field. **Esc** from the composer enters **Normal**. Alt+N (`app.navigation`) also works. Press **`i`** to resume typing at the same cursor while reading, selecting lines, choosing a jump label or inspecting a file. Close a search field first. On macOS, Alt is Option.

In the main chat, the rounded composer folds into two lines while you read. The **Draft** line shows a preview and any attachment count. Click it or press `i` to return to the original caret. Your text, attachments and quote formatting stay intact.

### Find actions with Space

In Normal, press **Space**. Pause for about 200 ms to see the available keys, or type the full sequence without waiting. Once the guide appears, submenus open immediately. Esc or Backspace goes up one level and closes the guide at the root. You can click a key, a label or the return control. If a list exceeds the available height, use the arrows or wheel to scroll.

While the guide is open, the mode indicator stays in place and the conversation shortcuts disappear. Close the guide to bring them back. Sequences in the primary conversation depend on the current session, visible content and enabled plugins.

| Keys in Normal | Destination |
| --- | --- |
| `Space a a`, `Space a p` | Agent dashboard, profiles |
| `Space a l` | Show or hide the running agents above the draft |
| `Space a s`, `Space a w` | Switch live agents, all work |
| `Space c c`, `Space c v` | Context inspector, select lines |
| `Space f`, `Space t` | Files and references, tools |
| `Space m m`, `Space m e` | Model, thinking level |
| `Space s r`, `Space s t` | Resume, session tree |
| `Space w` | Attention |
| `Space ,`, `Space ?`, `Space p` | Settings, shortcut reference, command palette |

Ctrl+R and slash commands remain available. For example, `Space a p` opens the same profiles as `/subagents profiles`. An agent conversation offers its own chat actions. In the dashboard conversation, `Space a n` and `Space a p` select the next and previous agents when present. Space in a focused roster, a file, a list in Normal or a selection offers controls for that surface. In the image comparison viewer, Space keeps its existing preview behavior.

Set `"app.leader": "ctrl+space"` in `keybindings.json` to change the prefix. Use `"leader.agents": "z"` to move the Agents group and `"leader.agents.profiles": "r"` to change its Profiles key. Each menu selector is one printable character. Use `[]` to disable a binding. Explicit selectors win over defaults. A prefix that conflicts with an existing command or reader motion is unavailable. Setting `app.navigation` to `[]` also disables Esc entry into Normal.

### Read the conversation

In Insert, Tab completes a word, command or path. Esc closes suggestions first. In Normal, Enter expands or collapses the highlighted tool. Use `J` or `K` to focus another group. The badge above the folded draft shows what you’re doing. **Normal** lets you move through the chat. **Select** shows the number of lines you can quote or copy. **Jump** labels the items you can open. **File** lets you read a source or captured result. The main action sits on the left. On the right, **i edit** resumes the draft and **Esc** names the way back from a nested view.

Press or tap **? more** (**?** on a narrow screen) for additional commands. In Normal, look under **Chat** for actions and **Move** for navigation. Use **h/l** for the previous or next prompt and **J/K** for the next or previous tool. When selecting lines or reading a long file, **Ctrl+U/D** moves half a page up or down and **Ctrl+B/F** moves a full page. You can tap either key in a pair. The keyboard shortcuts below still work when the labels don’t fit.

Esc takes one step back. With help open, **Esc close help** (**Esc back** on narrow screens) keeps your place. Once help closes, the label beside **? more** shows your next destination. For example, selecting lines from the command palette while editing gives you **Esc draft**. Starting with `v` in Normal gives you **Esc Normal**. Press `i` or tap the folded draft to resume typing from either route. On a phone, look for **i edit** beside the draft or under **? more** when the draft needs the space.

In Normal, **? more** puts **a agents** and **]e next error** first when live agents or unresolved errors are available. If Enter controls the only tool group in the chat, the phone guide leaves out the other tool shortcuts. Their keys still work.

In a read-only file, Esc or `q` returns to the draft or Normal in one step. If you opened the file through Jump, use `s` to choose another label. Look for **s show labels** beside a short file or under **? more** while the original targets are still available. When the entire file fits, **y copy path** replaces the scroll hint. On a phone, a short file opened directly from the draft shares one row with **y copy path** and **Esc draft**. Copying takes you back to your draft or Normal. The guide shows page controls for longer files and pan and wrap controls for wide lines when space permits.

In the primary conversation, Esc at the top of Normal returns to the draft. In a child conversation it returns to the surface that opened the agent. Press `i` to edit the current recipient’s draft. To interrupt a running response from Normal, return to Insert with `i` and press Esc twice quickly. A separately bound interrupt key also works directly in Normal.

From the primary chat, press Ctrl+R and search for `/hotkeys` to look up shortcuts or `/subagents` to view agents. Press Enter to open the result without replacing your draft. With live agents in Cosmic, `a` opens the switcher directly from Normal.

| Normal | Action |
| --- | --- |
| `j` / `k` | Scroll down / up one row |
| Ctrl+D / Ctrl+U | Move down / up half a page |
| Ctrl+F / Ctrl+B | Move down / up one page |
| `gg` / `G` | Jump to the beginning / latest message |
| `h` / `l` | Jump to the previous / next prompt |
| `J` / `K` | Focus the next / previous tool or group |
| `s` | Label visible tools, paths, links and agents |
| `v` | Start a temporary selection for copying or quoting |
| `A` | Expand or collapse the live agent count without moving the draft cursor |
| `a` | Open the live agent switcher in the primary conversation |
| `c` | [Compare screenshot pairs](#compare-screenshots) in the primary conversation |
| Enter | Expand or collapse a focused tool or group, or the single visible result offered by the reader |
| `?` | Show or hide shortcuts |
| `[e` / `]e` | Jump to the previous / next active error in the primary conversation |
| `/` | Find in the transcript. Esc closes search first |
| `n` / `N` | Repeat the last search forward / backward |
| `i` or `q` | Return to editing |
| Esc | Close the guide or return to editing without stopping an active turn |

If just one expandable result is visible when you enter Normal, look for **Enter expand** or **Enter collapse**. Tap the label or press Enter to toggle the tool at either width. Space opens the action menu directly. You can also tap **?** and choose **Space actions**. You can inspect that result without moving the transcript first. Until you choose it, `v` still starts on the reply. With multiple visible results, focus one with `J` or `K`, or open actions with Ctrl+R.

On terminals with pointer reporting, tap **? more**, **? less**, **Esc** or **i edit** in the reader controls. Tap a motion in the guide to move without closing it. For paired keys such as **j/k** or **h/l**, tap the letter for the direction you want. You can also tap the visible controls for selecting, copying, quoting, inspecting a file or expanding a tool. A quote remains in the draft of the current conversation. Opening an external link still takes an explicit keypress.

**Jump to an item.** Press `s` and type the one or two letters shown, or tap the label. For example, `[a] Expand` opens the tool group in place and `[s] Read` reads a project file from disk at the referenced line. This can differ from the recorded tool result. `Link` previews the actual destination. In tight spaces the labels shorten to keys. You can also tap the marked path or link itself. An agent opens its conversation. Press `y` in the file viewer to copy the path. Backspace or Esc resets a partial label. Labels stay tied to their original targets through streaming updates. From the labels in Normal, press Esc then `s` for a fresh set.

**Read a source file.** The reader keeps the text it opened. Reopen **On disk** to see later edits. Long lines wrap by default. A `↳` in the gutter marks a continuation. Press `w` to toggle wrapping. Scroll by display row with `j`/`k` or the mouse wheel, use the page keys or jump with `gg`/`G`. Pan with `h`/`l`. Press `0` to return to the left edge and restore your wrap setting. The reader shares the [click preview](#inspect-details) file restrictions and limits each line to 512 bytes.

**Find or copy lines in a file.** Press `?` to see the available file actions. Tap **/ find text** or press `/`, type a literal, case-sensitive search and press Enter. The current hit uses a contrasting accent. Use `n` and `N` for the next and previous hits. Once you have matches, you can also tap the corresponding letter in **n/N matches** in help. Esc while typing restores the earlier position and search. Press `v` to start a line selection, extend it with `j` or `k` and press `y` to copy. Esc cancels the selection first. Without a selection, `y` copies the path. The reader searches and copies the redacted preview, including its 512-byte limit per line. The original expanded tool output can show more than the preview.

**Inspect other destinations.** For web links and files the reader cannot display, Jump shows the destination first. Press `y` to copy the reference or Esc to return to the labels. Links open in the browser only when you press Enter with **Enter open** visible. The destination must fit in the preview and pass the URL checks.

**Select and ask.** Press `v` on a focused tool or on the current page. In Markdown prose, `v` selects a whole line even when it wraps. A `›` in the left margin marks the end you’re moving. Copied text and quotes omit that marker. Press `j` or `k` to extend by one line, or tap a visible line to move that end of the selection. While **Select** is active, tapping a link or tool row selects text there. Explicit line breaks and separate list items stay separate. Code, tables and tool output use screen rows. For a line taller than the screen, use the half-page or page keys to inspect it before extending further. Use `gg` or `G` to select to the beginning or end.

Press `y` to copy, or Enter to insert a Markdown quote at the draft cursor for review. The quote is one undoable edit and works in a subagent reply too. Esc retraces one step to the draft or Normal. Press `i` to resume typing from either route. If the selected text changes during streaming or reflow, press `v` to reselect it.

In the draft, lines starting with `> ` use the theme’s quote colors and italics. The `>` and any Markdown remain editable. A `↳` marks each wrapped continuation and stays out of the message. Your own text returns to its usual style on the next unquoted line.

To browse a filtered list, press Alt+N or tap **Normal** beside the movement keys. If space is tight, open the shortcut guide to find the same control. Use `j`, `k`, `gg`, `G`, Ctrl+D and Ctrl+U to move. Press `i` or Alt+N again, or tap **i edit**, to resume at the same caret. Click inside the filter to position the caret anywhere else. The filter and selected result stay in place as you switch.

Tab uses the list’s section, scope or other named action where available. In a plain list such as Models with no cycle configured, Tab moves to the next result. Shift+Tab moves back a result or section. If you reassign or disable `tui.input.tab`, the original Tab and Shift+Tab keys stop moving through the list.

In navigation, press Enter to select and `q` to go back. In Settings, `/` starts a fresh filter and `h` and `l` adjust values where indicated. In other lists, `l` selects and `h` goes back. A confirmation still requires the confirm key. In the tree and session picker, leave navigation before using editing shortcuts such as Ctrl+D to delete a session.

## Recover from errors

A live failure adds controls next to the affected request. Amber marks a recoverable problem and red calls for intervention. You can keep typing. Successful recovery leaves a short green confirmation. Reopening a saved session shows the original record without reactivating old actions.

Press Alt+E (`app.recovery.focus`) to focus the latest live error without running an action. In fullscreen, clicking the **Alt+E actions** hint also moves focus. Clicking a specific action runs it. If Alt+E already has a custom binding, assign another key to `app.recovery.focus`. In Normal use `[e` and `]e` to move between errors. In regular mode Alt+N also focuses the latest error.

Use `j` or `l` for the next action and `k` or `h` for the previous one. Left and Right also move between actions. In fullscreen, Up and Down move between stacked actions or scroll one line when the actions sit side by side. Ctrl+U and Ctrl+D scroll half a page. Enter runs the highlighted action. If you scroll away, the first Enter brings the action back into view for review.

In fullscreen, the **Resolve** controls sit above the composer. The highlighted choice stays with the failed request. The hints show **h/l** for a row of choices and **j/k** for a column. Both key pairs work in either layout. Tap the confirm key or its label to run that choice. **Enter return** brings a hidden choice back into view without running it. With a rounded composer, tap the folded **Draft** line to resume editing at the saved cursor, even from help.

Press `?` for extra commands above the controls. **Esc back** on a phone or **Esc close help** on a wider screen closes help without changing the selection. **Esc draft** returns to typing. Press `i` to return directly. Use `d` to toggle details and `y` to copy diagnostics. Diagnostics are bounded and filter common credentials. Review them before sharing. Full tool output can include sensitive values.

- **Provider requests** show the automatic retry countdown in the working row. Cancel the wait, switch models, or retry once automatic attempts stop. Signing in leaves retry under your control. A request that never passed the credential check stays in the editor.
- **Tools** let you inspect failures and expand the recorded output. Vampyre offers **Rerun** only for recognized test commands such as `pnpm test` and `cargo test`. Confirm before running the command in the current workspace. Actions that need an idle agent wait for the turn to finish.
- **MCP** lets you inspect the available diagnostics or reconnect. A lost reply leaves the operation’s outcome unknown. Reconnect only restores the connection. Check the server before repeating a write.
- **Subagents** let you inspect the conversation and any partial work. **Resume** opens a prompt for follow-up instructions when the assignment supports continuation.

## Inspect details

In fullscreen, click the model, context meter, workspace or usage totals for details. The card opens near the clicked cell and stays put when you move the pointer. Press Esc, type or click elsewhere to dismiss it. Moving the pointer can still highlight menu entries, but it never opens a tooltip.

For controls that already have a click action, such as a live agent, tool heading or reply action, use **Alt+click** (Option+click on macOS) for details if your terminal forwards the modifier. A normal click still performs the action.

Click a source path in a message to preview up to five syntax-highlighted lines. A suffix like `:42` starts the preview at line 42. Previews are local and limited to recognized source files inside the working directory, up to 256 KiB. Hidden paths, binary files and some credential filenames are excluded. Redaction is best effort. The preview doesn't add file contents to your prompt. Mouse features require a terminal that forwards mouse events.

## Inspect context

Use `/context` to see a snapshot of the active branch. The top line uses the last valid provider count plus an estimate for later messages. Before the first response, it uses an estimate. After compaction, the count can remain pending until the next response.

The source bars are shares of the local token estimate. Provider accounting can differ. The largest messages are identified by position and type so the inspector need not display their contents. Auto-compaction uses the current model’s reserve and recent-token settings. The preview describes the prospective cut when available. Opening the view never runs compaction. Scroll with `j` and `k` or the arrow keys. Ctrl+D and Ctrl+U move half a page, and `gg` and `G` jump to the ends. Close with Esc, `q` or `h`. In fullscreen terminals at least 126 columns by 12 rows, the inspector opens alongside the conversation. Click the conversation to close it. Narrowing the window restores the inline inspector.

## Follow work

The working row starts with the current operation. Elapsed time and a streaming rate can appear after the first second. A tilde marks a smoothed live estimate. The rate after a response uses reported output tokens. Retry delays count down. File operations show a basename and shell commands keep arguments private.

On the first response text, a single pulse travels clockwise around all four edges of the colored Rounded frame. It settles in under a second. A successful copy briefly highlights the source text when visible, a model switch highlights the new route, and a saved setting shows a check beside the value. Select **Reduce motion** in `/settings` for a steady working marker and text confirmations without these effects.

With code previews enabled, three or more consecutive successful inspections, file changes with diffs or matching MCP results can fold into a single row. A pair of consecutive successful reads also folds once the answer starts. Both filenames appear when space permits. MCP results indicate receipt. Successful agent and background task reports share a summary when they arrive in one batch or in consecutive notices at most one second apart. A reply or other intervening message keeps the reports separate.

Choose **Compact** under **Collapsed tool calls** in `/settings` to fold consecutive routine work into a row such as **✓ 3 reads · 1 edit · 4 commands ▸**. Counts include calls inside CodeMode, not the script wrapper. A reply, a running operation, a warning or a failed call breaks the group. A failed nested call stays visible even when the script handled the error. A normal wait for a task to exit shows **still running** without a warning. Consecutive exit checks for the same task show the latest outcome; expand to see each check.

1. Open a mixed group to see individual tools. A group of just inspections still opens directly to the results.
2. Open **codemode** to see its calls in execution order. The summary shows operation counts and measured line changes when available.
3. Open a call to see its output underneath. You can leave multiple results open to compare them. Text returned by the script itself appears under **Script output**. Close a parent to fold its results.

Click a row in fullscreen, or use `J` and `K` in Normal mode to focus a row and Enter to toggle it. Ctrl+O expands or collapses all results, including the JavaScript source. Older sessions may have only arguments or an error for a call. Vampyre never reruns a tool or reads a file to reconstruct missing output.

Turn off **Group tool calls** to keep every top-level tool separate. CodeMode calls remain individually expandable. **Preview** keeps inline content and can group routine CodeMode runs.

## Read equations and diagrams

Vampyre renders inline math in `$…$` and `\(…\)`. Put `$$…$$` or `\[…\]` on separate lines to stack fractions, align matrices and place operator limits above and below the baseline. If the layout is too wide, widen the terminal to switch from the source to the equation. Unknown commands and incomplete expressions remain visible. Inline code and fenced code stay literal. Use `\$` for a literal dollar sign.

Fenced `mermaid` diagrams adapt to the terminal width. The Mermaid setting controls whether vamp renders diagrams during streaming, after completion, or as source. These display choices leave the original text in session history, RPC and model requests.

## Navigate the transcript

A colored vertical mark identifies each prompt. On narrow screens the prompt drops its extra padding. Related tool calls sit together. With timing enabled, headings omit durations below 100 ms. Alt+click a tool heading in fullscreen to see its exact recorded duration. Prose wraps at 104 cells on wide screens. Code blocks and tables can use the full width.

In **Compact**, a single blank line separates a block of tools from the conversation on each side. A failed task shows its exit code beside the title when it fits. A distinct failure reason appears underneath. **Preview** keeps a blank line between expanded inspection results. Tap the group heading to collapse them together. On narrow screens, expanded source previews put the line number beside the code. A subtle tint marks each new line in color themes with plain tool backgrounds. A `↳` in place of a number continues the same source line. It lines up with the last digit when space allows, moving left when an expression needs the room. The original indentation stays visible.

In fullscreen, tap the filename or the underlined **Snapshot** link on an expanded read to inspect the result saved in the conversation. The link shortens to **Saved** on crowded rows. It appears when a complete source read fits the preview limits and the heading has room. The reader filters common credentials and lets you scroll or unwrap the saved text even if the file has changed or disappeared. Esc returns you to the draft or Normal. A separate disclosure arrow still toggles the tool output. Dragging across the filename selects text.

Press Ctrl+R and type a visible filename. **On disk** reads the project file when you open it. **Snapshot** shows what the tool read earlier. The palette prioritizes the first exact filename or stem match in the action list. If both versions appear, add `on disk` or `snapshot` to your search. For example, type `session` to find `session.ts`, check the source beside its name and press Enter. Type `/session` for the command. Jump and clicking a file reference in a reply inspect the project file on disk. Alt+click a Snapshot heading for details about the saved result.

For a short capture, the reader can keep the next assistant reply above the code when the whole reply is visible and fits in the spare space. This text is for context. Return to the conversation to follow a link.

`vamp --tui-mode fullscreen` uses the alternate screen. With `--tui-mode regular` the terminal keeps the normal scrollback. The defaults below apply to fullscreen.

- While you read above the latest message, the view tracks the first visible message and your line within it. Incoming messages and changes to earlier tool output preserve that position when space permits. Ctrl+End resumes following the conversation.
- Page Up and Page Down scroll a page. Ctrl+Home and Ctrl+End go to the top and bottom. Ctrl+Up and Ctrl+Down jump between prompts.
- Ctrl+Shift+F opens **Find** below the transcript. Type a search term, including literal characters such as `?` and `i`. The count shows which match you’re on. Enter or Ctrl+G selects the next match. Shift+Enter or Ctrl+Shift+G selects the previous one. You can also tap the displayed controls. Esc closes search and returns to editing or browsing.
- Use the mouse wheel to scroll. Click a tool heading to expand or collapse it.
- Drag to highlight text in the chat history or your draft. Releasing the mouse copies the selection by default. Set `fullscreenCopyOnSelect` to `false` to copy only with Ctrl+C. In the draft, type or paste to replace the selection, or press Esc to deselect without changing the text.
- Right-click transcript text to copy the line or selection, quote it in your draft, or paste text. Right-click a hyperlink to copy its target. Esc dismisses the menu.
- Follow URLs and existing local file references with your terminal’s link gesture, often Cmd+click or Ctrl+click. A reference such as `src/main.blood:42` links to the file and keeps the line number visible.
- Set `fullscreenExitOutput` to `transcript` or `resume-hint` for the text left on exit. `fullscreenScrollbar` accepts `auto`, `always` or `hidden`.

### Sessions

Use `/name` to label the current session and `/session` to see token usage and costs. `/resume` opens the session selector. Ctrl+N filters named sessions, Ctrl+P shows paths, Ctrl+S changes the sort order and Ctrl+R renames a session. Tab changes the search scope. In Normal, Ctrl+D moves half a page.

In Resume, `/review` searches for `review`. When you type a second separator in the same word, `/projects/demo` keeps its leading slash. Paste a path to search for it exactly as typed, or use `//projects` to include a leading slash in a single name. Double quotes search for a phrase and `re:` starts a regular expression.

**Switch with a draft open.** Press Ctrl+R in the editor and choose `/resume` or `/new`. In Resume, `●` marks the current session and `✎` marks a session with an unsent draft. When you return to the same saved session, vamp restores its draft, cursor, pasted text and attachments. Each running instance can hold up to 16 inactive drafts totaling 128 MiB. If the current session has no saved file or the limit would be exceeded, send or clear the draft first. `/restart` carries drafts forward. Exiting normally discards them.

**Delete a session.** Press Ctrl+D in the Resume filter and check the session name and workspace. **Cancel** is selected first. Choose **Move to Trash** with `j`, Down or a click, then press Enter. If `trash` is unavailable, the action reads **Delete permanently**. The confirmation warns when deleting will discard a draft. If `trash` fails, vamp keeps the session and draft.

If the stored working directory has disappeared, choose Continue to work in your current folder with the same session. The original directory remains in its header, so you get the same choice next time. Fork starts a new session in the current directory and preserves the old file. Cancel keeps your current session open.

`/tree` follows the branches of this session. Type to filter. Ctrl+O cycles the filters. Ctrl+T hides tools, Ctrl+U shows user messages, Ctrl+L shows labeled entries and Ctrl+A shows all entries. Shift+L edits a label and Shift+T toggles timestamps. Use Alt+Left and Alt+Right to fold and expand branches. Enter selects an entry. Switching branches changes future conversation context. Your files stay as they are on disk.

`/fork` makes a new session from an earlier user message. `/clone` duplicates the current position. `/new` starts over. See [sessions and input](configuration.md#sessions-and-input) for storage and command-line flags.

## Change shortcuts

Save a JSON object in `keybindings.json` under the agent directory. Each value can be a key, a list of alternatives or an empty list to remove a binding. Current namespaced keys take precedence over legacy spellings.

```json
{
  "app.model.select": "ctrl+q",
  "tui.input.newLine": ["shift+enter", "ctrl+j"],
  "app.message.copy": []
}
```

Use `/reload` after editing and check `/hotkeys`. Choose distinct chords your terminal forwards. Modal views and the editor can assign different meanings to the same key.

## Choose a theme

Pick `system`, `light`, `dark`, `blood`, `cosmic` or `minimal` in `/settings`. The last three are dark color palettes for the same layout. Blood pairs rose with apricot, Cosmic pairs violet with sky blue, and Minimal pairs pearl with a restrained blue on graphite.

Headings, tool actions and the current selection share the main accent. File paths, inline code, links, commands and measured values share a second color. Descriptions and hints use quieter text. The selection arrow and bold label work with `NO_COLOR` too.

In the composer, the model uses the accent. The folder, provider, token counts, cost and context percentage use the value color. The context meter switches to the warning color at 75% and the error color at 90%.

The system theme uses terminal palette and foreground/background reports. Terminals without color reports keep their own ANSI colors. For automatic switching use `vamp --use-theme light/dark` or set `"theme": "light/dark"` in `settings.json`. The first name is used on light backgrounds. Either name can be a custom theme. A reported background takes priority over a light/dark notification, then `COLORFGBG`.

Save custom JSON files in `themes/` under the agent directory or in `.vampyre/themes/` in a trusted project. Use `/reload` before selecting a new theme. A theme can override a subset of colors.

- Set `userMessageText` for prompts, `text` for replies, `mdStrong` for bold phrases and `toolTitle` for tool names.
- Paths (`toolTarget`) and values such as commands and token counts (`uiValue`) follow `mdCode` unless overridden. Inline code and links keep their own colors inside bold text.
- The spark and answer headings use `accent`. Use `replyRail` for the vertical line and `activityTarget` for filenames and commands in compact, successful tool summaries. Custom themes default to `dim` and `toolTarget` for these two roles.
- Set `syntaxMeta` to color shebangs, Python decorators and C preprocessor directives independently of interface descriptions.

For example, save this as `harbor.json`.

```json
{
  "name": "harbor",
  "vars": { "sea": "#59C5C8", "foam": "#C3F3E2" },
  "colors": {
    "accent": "sea",
    "border": "sea",
    "mdHeading": "foam",
    "success": 78
  }
}
```

Colors accept palette indices from 0 to 255, RGB hex values, variables, `okhsl()` expressions and the empty string for the terminal default. Set `NO_COLOR=1` for plain output. True-color rendering uses terminal capabilities or the `terminal.trueColor` override. `markdown.mermaid` controls diagram rendering with `off`, `final` or `streaming`. Complex or incomplete diagrams can fall back to text.

## Rex and other terminals

Rex supports inline images, links, progress and session status. In Rex, a child opened with `p` in Activity has its own viewer. The parent owns the running agent. Use `/hide` in the viewer to dismiss it, then `p` to reopen. Check the action hints before interrupting or stopping a child.

Set `VAMPYRE_PROGRAM_STATUS=0` to disable session status or `VAMPYRE_PROGRAM_STATUS=1` to send it without negotiation. By default vamp asks the terminal first. A legacy Alt chord can arrive as two separate reads. The editor waits up to 10 ms after Escape locally and 100 ms on SSH. Set `VAMPYRE_TUI_ESC_TIMEOUT` to a positive number of milliseconds to adjust that delay.

`VAMPYRE_IMAGE_PROTOCOL` accepts `kitty`, `iterm2`, `none` or `0`. `VAMPYRE_TRUE_COLOR` and `VAMPYRE_HYPERLINKS` accept `1` or `0`. Explicit protocol, color and link settings in `settings.json` take precedence over the environment.

The display detects Kitty and iTerm image protocols where available. Under tmux or screen it defaults to text fallbacks for images. The editor checks tmux in the background. It can show plain URLs while waiting and redraw them as links when the attached client advertises `hyperlinks`. A timeout after two seconds leaves the plain URLs in place. Set `VAMPYRE_HYPERLINKS=0` to skip the check and disable links. Override protocol detection with `terminal.images` set to `"kitty"`, `"iterm2"`, `"auto"` or `false`. Set `terminal.imageWidthCells` for the preferred width. Fullscreen iTerm output also takes the available height into account. If the terminal captures a shortcut first, choose another binding in vamp or the terminal.
