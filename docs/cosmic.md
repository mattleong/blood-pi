# Native Cosmic features

Vampyre uses the Cosmic layout throughout. Select individual built-ins with `--plugins`. For example, `vamp --plugins subagents,ask-user` enables delegation and questionnaires. The `/subagents` and `/tasks` commands open their views when the corresponding feature is enabled. The persistent activity row, repository probes and `/activity` command come from `cosmic-ui`.

Use `/help` for the current session and `vamp --list-plugins` for the configured selection. The [configuration guide](configuration.md) explains how to save feature choices. Plugin files under `extensions/` store settings. vamp never loads user code from those files.

## See what is running

With Cosmic UI and subagents enabled, `/subagents` opens **1 Agents** and `/activity` opens **2 All work** in the same workspace. Press `1` or `2` or click a heading to change the list. Agents brings together active and finished conversations. All work includes background tasks and questionnaires. Each list remembers its own filter, selection and reading position. Work continues while you browse. On a narrow terminal the selected agent’s preview appears below the list. It leads with a pending question or the current assignment and latest update, followed by tool permissions and model details as space allows. Open `/tasks` or `/ask-user` to go directly to those tools.

| Key | Action |
|---|---|
| ↑ ↓ or j k | Move through rows or scroll details |
| ← → or h l | Fold, expand or inspect |
| Enter | Open an item or toggle a section |
| / | Filter by name, model or state |
| w | Jump to the next item awaiting input |
| f | Follow the newest output |
| z, t, r | Zoom, toggle technical details, refresh |
| ?, Esc, q | Show available actions, go back, close |

A row's available actions depend on its state. Read the confirmation before stopping a process, cancelling a question or closing a subagent family.

In fullscreen, hover over an item to preview it or click to open it. Scroll over the list to move between items or over the detail pane to read more. The bottom row shows the primary action on the left and the return shortcut on the right. Tap **? more** for the selected item’s actions. Esc closes help, clears the filter or leaves the detail view before returning to the displayed destination. Changing lists with a number or click adds no extra steps on the way back. Existing keybindings take priority, and digits stay in drafts and filter text.

### Live agent updates

Each profile has a stable two-cell avatar in the sidebar, live activity, updates and the recipient prompt. Kitty graphics show pixel characters. Other terminals use text silhouettes. The primary conversation keeps its plain `›`.

In the transcript, tap **▸ start 3 subagents** to see each name, assignment and model route. Tap again to collapse the details. Warnings and failures stay visible either way.

While agents are active, a single line above the draft shows their count. Tap **▸ 3 agents running** to show one row per agent. Tap it again to collapse the list. In Normal, press `A` or `Space a l` to toggle it. The list keeps the draft and caret in place. For long lists, scroll over the rows or tap the range on the right to advance. Tap an agent to open its conversation. **Responding** means the agent is streaming text.

The count disappears when all agents finish. Completed reports remain in the conversation and in `/subagents`. Questions, failures and delivery issues keep their own notices.

To switch by keyboard, press Alt+J (Option+J on macOS), choose **Switch agents** from the command palette or press `a` in Normal. Rebind the direct shortcut with `app.agent.switcher`. Existing bindings take priority if there is a conflict.

The switcher selects an agent waiting for your reply first, then one with a blocker, stall or delivery issue, then an agent with a pending parent question or visible finding. New requests leave your selection in place. The list shows the current assignment or question alongside each agent’s status. Phones show the selected task or request below the names when space allows. Press Enter or tap a name to open its chat. Press `1` or tap **1 dashboard** to leave the switcher and open the selected assignment in the full Agents workspace. There you can inspect the agent’s activity and tool permissions. Move with `j`/`k`, the arrow keys or the wheel. Tap the displayed keys to move, or choose **? more** for shortcuts such as `gg` for the first agent and `G` for the last. Choose **? less** or press Esc to hide the shortcuts.

In the agent editor, press Esc to enter Normal. **Esc switcher** then returns to the live list while the original assignment is still live. From there, **Esc draft** returns to editing and **Esc Normal** returns to the transcript. Press `i` or tap the **Draft** preview in the rounded composer to resume typing at the saved cursor position. `a` and `q` close the switcher, even with shortcuts visible.

When all live agents fit and share a routine phase, the switcher shows their phase once above the names. Distinct roles stay beside the names when space allows. Questions, tool calls and mixed activities keep their own status labels. A fraction such as **2/5** means the second of five live agents is selected.

A clock (◷) marks a background task, with its latest output beside the task name. When several tasks are running on a phone, tap **more tasks** or use `/activity` for the full list.

**Needs your input** marks a questionnaire. **Waiting for reply** means an agent has asked its parent a question. The compact desktop sidebar uses **●** for active work, **input** for a questionnaire, **reply** for an agent asking you and **parent** for a question directed to another agent. Select a row to see its full status and assignment.

Press `t` or tap **t times** to see recent activity in the switcher. **t tasks** returns to the task view. If another binding uses `t`, the switcher offers `r` when available. Opening or closing the shortcut guide leaves the timing view, selection and draft in place. **Last event** shows when vamp last observed model or tool activity. **Now** means the current second. A quiet interval alone does not establish a stall. On phones the same time appears beside the agent when the name and status fit. A duration without “ago” shows the total time since the assignment started. The first minute appears as `<1m` on a phone. Wide screens label this clock **Elapsed**. In the switcher, **Events/s · 8s** charts the last eight seconds from left to right. Each bar counts events in one second, up to seven. A dot marks a quiet second.

### Attention

In the primary conversation, open `/attention` from the command palette or type `Space w` in Normal. The list groups questions, failures, running background tasks and updates, including unread session messages. Simply opening it leaves items unread. Enter reviews the selected item. For example, a failed request opens its recovery controls and still needs a separate confirmation to retry. If the item changed while the list was open, reopen Attention to refresh it.

Use `Space a w` or `/activity` to see all work. In an agent conversation, use Tab to choose a different agent or open `Space a` in Normal. The highlighted entry in the roster is a candidate. Until you open it, the named chat remains the recipient. Conversations keep their draft, caret and reading position when you switch.

### Messages and questions

While agents are active, routine progress and messages stay out of the fullscreen composer. Check the conversation or Activity for details. When no agents remain active, a recent message or finding can appear briefly above the editor. Updates appear one at a time, with room for up to 32 queued notices. Click the update or press Alt+O to open its conversation. Alt+X dismisses it. **Report ready** means the sender has finished and its report is unread. Findings expire after five seconds, including time spent behind the live count. Hover pauses the timer. You can review recent progress in Activity or reopen the conversation.

A question from a named subagent stays visible above your draft. Tap the question, choose **Answer** or press Alt+O to open the form. Choose **Later** or press Alt+X to leave it pending. On macOS, **Opt+O** and **Opt+X** are short for **Option+O** and **Option+X**. Opening a form never sends an answer. **Waiting** or **Waiting for you** means the current turn needs your input. The interrupt shortcut applies to that turn.

Choose **Resume** or press Alt+O to reopen the pending form. When the sender has finished and only its decision remains, the reminder keeps the sender and the question together. Multiple questions or a sensitive prompt use the public title instead. With room, **Report ›** opens the sender’s unread report separately. On phones, routine review counts can wait until the question clears. Reports remain available in Agents and Activity. The rounded composer keeps token counts visible in quieter text, with usage details on click.

Pending questions keep their shortcut while findings and messages wait in the queue. Their display timer resumes when the question clears. Enter Normal or scroll through history to see the deferred receipt. The command palette (Ctrl+R) offers **Answer question** or **Resume question** for the displayed request. Its entry identifies the sender or subject. You can also run `/ask-user` from the palette. Rebind the update shortcuts with `app.agent.openUpdate` and `app.agent.dismissUpdate`.

### Work with a subagent

In either list, **Enter open** opens the selected agent’s conversation. The label expands to **Enter open chat** on wider screens. Press `l` for the task and details or `m` for a quick note that returns to the list after sending. Press Esc or tap the return shortcut near the bottom right to go back. For a temporary look at All work from Agents, the earlier `A` shortcut still returns to Agents on Esc.

In an agent chat, **Tab list 2/3** means you’re in the second of three visible agent conversations. Press Tab or tap **Tab list** to focus the list, even when it’s already visible. The shortcut sits beside the recipient or above the list. On a small screen it can move to the top border of the draft or the row below it.

The ✓ beside an avatar marks the open conversation. Move the highlight and › together with ↑/↓ or j/k. If the composer says **To Token audit** and the footer says **Enter switch to Race review**, pressing Enter switches to Race review and preserves the Token audit draft. On narrow screens, **↵** means Enter. You can also tap a name. Neither action sends a message.

Esc returns to the original draft and restores the previous list layout. A second Tab folds the list. Typing prose or pasting text resumes the original draft at its saved caret. In the editor, j and k type ordinary letters.

**Edit/write tools off** disables those two tools. Enabled shell or MCP tools can still change files. On phones, **edit/write off · Shell/MCP may write** keeps both facts together above the draft. **Edit/write allowed** means the role permits those tools. Only enabled tools are available. Check the access note above the agent’s composer before sending a request.

| Key | In the dashboard |
|---|---|
| ↑ ↓ or j k | Select an agent and preview its assignment, recent activity and results |
| Enter or o | Open the selected agent’s live conversation |
| m | Send a quick note or reply without opening the conversation |
| t | Toggle technical details, including the workspace and write access |
| Tab | Focus the agent list, then hide it on the next press |
| 1, 2 | Switch between Agents and All work |
| a | Jump to the next item needing attention, including items in folded branches |
| w | Cycle through questions and requests for a parent reply |
| Option+↑ ↓ on macOS, Alt+↑ ↓ elsewhere | Switch agents while in a conversation |
| Esc | Leave a conversation without stopping the agent |
| q | Leave the workspace without stopping work |
| x | Request a stop for the selected running agent and its subagents, then confirm |

Look to the right of the name for activity. A long title gives way to a short state label. When even the label won’t fit, ● marks running work, ○ queued or paused work, ? a question, ✓ a completed item and ! a failure or blockage. When that row already shows the current activity, the chat header can show the role beside the recipient.

A number next to a session counts unread messages. Open the conversation to clear it. A review count marks agent results awaiting review. Opening the agent conversation clears the marker for that assignment. A ! flags delivery trouble and ⚠ flags a possible stall. The stall warning is advisory. It appears after two minutes without activity, five minutes in a tool, or three consecutive tool failures. The main prompt summarizes outstanding items in one line and drops the line when clear.

In fullscreen, click a live row or a name in the agent list to open its conversation. Check the recipient and role at the top. On a phone, routine activity can appear beside the workspace above the draft. Waiting and error states stay beside the recipient. When the sidebar and draft already name the agent, the header shows the role and activity. On phones, the avatar marks the draft. The draft keeps its name label if the header shortens the name.

Enter sends to the current agent. A reply, resume or remapped key gets an explicit hint at the lower left. The lower right shows where Esc takes you. Esc first enters Normal. Use `i` to resume the same draft, or follow **Esc Agents** or **Esc switcher** to the previous list. When the dashboard is one step back, **← Back to chat** at the top of the list takes you straight to the original prompt. Leaving a conversation keeps the draft and lets the agent continue working.

On wide terminals, the 25-column list starts docked beside the chat with the editor active. Below 70 columns, the list opens above the chat and folds away when you choose a recipient. Option+↑/↓ (Alt+↑/↓ outside macOS) switches conversations immediately. Below 20 columns or 14 rows on a narrow terminal, Tab returns to the full Agents view. Press Enter on an agent to resume. Highlighting another agent leaves its unread results marked for review.

Type into the selected agent’s editor and press Enter to send guidance, answer its question or resume a resumable agent. Each agent keeps its draft and caret while you switch. Returning to the same assignment resumes your reading position if you scrolled away from the bottom. An explicit link or a new request for input can take priority. Press `?` in the dashboard for all actions and `t` for technical details, including identifiers. If the assignment changes while you type, check the draft before pressing Enter again. A reply uses the existing worker and its permissions. You can still expand tool output with Ctrl+O and toggle thinking with Ctrl+T.

The status above the editor follows your latest message. The inspector keeps the last five with short excerpts. The same states apply to Intercom between updated Vampyre sessions.

| Receipt | Meaning |
|---|---|
| Queued | The recipient accepted the message. It may still be waiting for a turn or for an interruption to end. |
| Delivered to context | The recipient saved the message or answer into the conversation. |
| Acknowledged | The model responded with text or a tool call using that context. A response cut short by the output limit cannot acknowledge a message. Check the reply or report to see what it did. |
| Undelivered | The assignment ended or paused before the message entered context. Review it before resending. |
| Failed | A send was refused or the turn failed after delivery. Check for partial work. |
| Unconfirmed | A receipt was lost or expired. Check with the recipient before resending. |
| Inbox accepted | A peer running an older protocol confirmed arrival only. |

The receipts are live, in-memory status. No offline mailbox or automatic replay survives a restart. Tools can check recent outgoing messages with a targeted `agent_read` or `session_read`. The UI shows the latest reply independently of the receipt. That reply can be about another task.

## Choose a footer layout

Open `/cosmic-ui settings`. The heading tells you whether changes save to **Global** or **Project**. **Enter turn on** and **Enter turn off** save immediately. In search results, **Enter reveal** takes you to the setting without changing it.

Choose **Footer layout** and press Enter. Use `j` and `k` or the arrow keys to preview a layout. The checkmark stays beside the saved layout. Enter saves the preview, Esc cancels it and `q` closes the settings panel. If the destination changes while the panel is open, reopen it to review the new scope before saving.

| Layout | Where to look | Direct command |
|---|---|---|
| Rounded frame (default) | Workspace and usage above the draft, model, provider and context below | `/cosmic-ui settings layout rounded` |
| Three columns | Model and provider, workspace, then usage in three groups below the draft | `/cosmic-ui settings layout columns` |
| Side inspector | Model, provider and context beside the draft, workspace and usage below | `/cosmic-ui settings layout side` |
| Single line | One row with the model, provider, thinking level, folder, branch and context percentage | `/cosmic-ui settings layout single` |

The primary prompt is `›`. When you enter a subagent conversation, the prompt includes the recipient, for example `Reviewer ›`. The footer follows that agent’s model. The context percentage reflects the latest reported context size. A question mark means no current measurement is available.

With the default **Auto** density, the rounded frame keeps the context percentage visible. At 72 columns or wider, spare space above the draft shows session input and output tokens. The workspace, session name, costs and subscription limits take priority. Click the percentage for the session and last turn, or use `/context` for a breakdown. **Comfortable** density also offers token counts on narrow screens when space and subscription limits permit.

Single line leaves out diff counts and subscription windows. In fullscreen, click the workspace for Git details or the context percentage for available subscription limits. Narrow windows drop the workspace first to keep the current route visible.

Three columns and Side inspector stack below the editor at widths under 72 columns or heights under seven rows. Rounded frame stacks below 24 columns. Very small windows prioritize the draft. The selected layout returns when there is room. Density is independent of layout. Try `/cosmic-ui settings density compact` or `/cosmic-ui settings branch off`.

The choice is stored as `footer.layout` in `~/.vampyre/agent/extensions/cosmic-ui.json`. An existing `.vampyre/extensions/cosmic-ui.json` in a trusted project overrides inherited fields and receives changes for that project. Hiding the footer preserves the layout choice.

## Answer a question

Ask the agent to check with you before making a decision. `ask_user` pauses for one questionnaire. While the form is open it replaces its own pending tool card and the waiting indicator. The final receipt stays in the transcript. A question may accept a single choice, several choices or text.

**Number keys only move focus in vamp.** Original Cosmic Pi commits or toggles a choice with one digit. In vamp, type its number, use `j` and `k` or the arrows, or tap the choice in fullscreen. Repeating a digit or a tap still only moves focus. **Enter sends #2** means pressing Enter sends choice 2. **Enter select** saves it for review or returns you to an unfinished note. On a multiple-choice question, Space or Enter toggles the focused choice. Move to Submit or Continue and press Enter. Use Tab and Shift+Tab to switch questions and review the answers before sending.

Short forms show all descriptions when they fit. On a phone, **Custom answer**, **n Note** and **b later** share a row when there’s room. The final row shows what Enter and Esc will do. Press or tap **? more** for the full list, movement keys and how to resume later. Press Esc to leave help.

The phone preview below the list follows the focused choice. **Preview only** means the agent receives the answer and any saved note without the preview text. To write your own reply, focus **Custom answer** and press Enter to start editing.

Press `n` or tap **Note** to edit a note. If the note action scrolls out of view during single-question help, look for **[n] Note** beside the scroll position. While typing an answer or note, number keys enter text. **Enter save note** attaches the note to the draft.

The form honors remapped navigation keys and leaves those digits out of the focus hint. Bare `1` through `6` cannot confirm or cancel. If you bind either action to a choice number, vamp uses the next nonnumeric binding for that action, falling back to Enter for confirmation or Esc for cancellation when only choice numbers are bound. This change applies to the terminal questionnaire. RPC answer handling is unchanged.

During text entry use Shift+Enter for a newline and Ctrl+G for an external editor. Press or tap **Esc back** to keep unfinished text or close help. To answer later, press `b` outside text entry or tap **b later**. This keeps the draft in the session. Use **Resume** or `/ask-user` to return. **Esc on the main form cancels the request.** Keep credentials out of answers. The agent receives them and the conversation can be saved.

In the terminal, `ask_user_async` lets the agent work independently until it needs an answer. `ask_user_async_control` checks, awaits or cancels the request. A child can raise a question through its supervisor. Use `m` on that child to reply. The parent can also identify the child with `askedBy` when presenting a form. RPC supports blocking questions through the [UI protocol](sdk.md). Print mode has no questionnaire tools.

When a question names a subagent in `askedBy`, vamp uses that agent’s visible Rex pane if one is attached. The answer goes to the session that asked. The parent can then pass the decision to the child. To move a draft back to the main terminal, use `/ask-user` or **Answer here** in Activity. If the pane closes, the latest draft reopens in the parent. Ctrl+G transfers the draft to the parent for editing.

## Delegate work

Try `/parallel-review src/agent` for a targeted review, `/gather-context <task>` for investigation or `/review-loop <task>` for a bounded implement-and-review workflow. These are prompt templates. The active model decides when to launch children. Each child can make billable model calls.

`agent_start` accepts a batch. Each entry supplies a task and profile. The five profiles are `explorer`, `planner`, `reviewer`, `oracle` and `worker`. A worker can write. Give a reader a focused task using fresh context, or choose `fork` to carry over the current branch. `auto` lets the profile policy decide. A start receipt acknowledges admission. Use `agent_await` with run IDs for completion and `agent_read` with agent IDs for inspection. `agent_send` sends a message. `agent_lifecycle` interrupts a run or stops a family.

A read-only role cannot use the `edit` and `write` tools. Its conversation identifies the blocked tools beside the composer. A launch note lists any withheld tools and explains when the role already shares the checkout. A request for a private worktree needs a writer. The inspector displays the agent’s access alongside the assignment. Allowed shell commands and MCP tools can still modify files, even for a read-only role. To limit an agent to inspection, restrict its role’s `tools.allow` list and review any MCP tools you include.

Subagents run as Blood tasks within the session. The child’s usage card includes a turn after its tools finish. The session records charges when the provider responds. An empty answer, an output limit, or a provider error leaves the assignment failed. `agent_read` can show partial output. Check existing changes before explicitly asking the agent to continue, since it may already have written files. There’s no automatic retry on the next profile candidate after a task was issued.

Live launch and wait rows show progress without consuming a report. Reopening a transcript shows elapsed time at the recorded receipt. Time away from the terminal never counts as additional work. The answer marker for a child's question stays on the branch where the reply was sent.

Reloading or leaving a session saves completed reports and lists the unfinished workers that stopped. Neither operation starts a new model turn. Moving to a different branch stops workers from the branch you left. Review partial changes in the checkout before asking another agent to continue.

A finished child can remain available for another message. Its saved status can omit the transient subprocess cleanup notice you see in Cosmic Pi. Stopping an agent also stops its descendants, including any commands still running for them.

In Activity press Enter or `o` on a live agent to open its conversation. Use `l` to inspect it, `m` to send a message, `e` to rename, `i` to interrupt a run, `u` to resume it or `x` to stop the agent and its descendants. Interrupting one agent leaves its children running. A saved transcript can preserve results, while live workers belong to the running parent.

From the agent composer, Esc enters Normal. The next Esc returns to the view that opened the conversation. After tapping a live row, that view is the primary chat. After opening a conversation from the switcher, Agents or Activity, it’s the list you came from. The label beside Esc names the destination. Esc hides a Rex reader pane. The worker keeps running. Ctrl+C clears a nonempty reply. With an empty reply it interrupts an active worker.

### Edit subagent profiles

- `/subagents profiles` lists the five roles. The heading identifies the built-in or named base set. A star beside a role marks a session override. **Parent** follows the caller’s model at each launch. A named model stays fixed, even if it happens to be the same model the caller uses now.
- Open a role directly with `/subagents profiles explorer` or find it with Ctrl+R. On **Primary model** (**Model** on a phone), use `h` and `l`, ← and →, or tap **‹** and **›** to cycle through compatible models. Each step updates the draft. Ctrl+S saves the whole role to the destination in the heading. Use `j` and `k` to move between fields.
- Press Enter on the model to search the full list, including custom IDs and choices that require an effort or tier reset. Search by `provider/model` even when the label reads `model via provider`. The **Effort** column compares the levels this role would use. The checkmark identifies the current draft choice.
- In the picker, highlight or tap a model, then press **Ctrl+S** to save that choice and all pending role edits directly. **Save to session** affects only the current session. **Save to project set** and **Save to global set** update the named set. To keep editing first, press **Enter** or double-click the model. The role editor shows **Unsaved** until you save or discard the draft.
- **Effort** shows the role’s default at a level the current model supports. Under **Context**, `auto` starts explorers and reviewers fresh. An oracle needs a saved branch it can fork. Planners and workers can fork a saved branch on the same model when it fits, otherwise they start fresh.
- **Edit/write tools** controls the `edit` and `write` tools for each model in a profile. **Off** withholds both. **Allowed** still respects the session’s enabled tools and any role restrictions. The profile editor flags shell commands or MCP tools in the session that may still change files. Check the role’s tool list before assuming it can only inspect files.
- **Add fallback** opens the model picker. At launch, vamp selects the first eligible model. Once the task starts, a failure does not trigger a retry on another model. Tab switches candidates. Use Alt+↑ or Alt+↓ to reorder them.
- **Review reset** returns you to the draft to check an effort or tier change before saving. **Other provider/model…** asks for the ID and shows whether confirming it will update the draft or save the role. With no matching model, the save shortcut is inactive.
- Esc returns from a field picker. In the editor, Esc discards the draft. The **Save** row and Ctrl+S apply the entire role, including all fallbacks. If you remap Save, the picker keeps its confirm and cancel keys. Printable save keys work while browsing and enter text while searching.
- When shell commands or MCP can change files, their warning stays visible in the role editor and access picker. Other field pickers repeat it when adding a candidate or saving pending access changes. Disable, reset and undo take effect immediately. You can clear a session override only when one exists.
- **Save as a set** snapshots all five roles. From the role list, choose **Saved profiles**, press Tab or use `/subagents profiles saved` with an optional filter such as `project Studio`. An empty list offers to create your first set. Otherwise, Enter edits the highlighted set. Press `?` to see extra shortcuts, including Tab for actions such as preview, copy, rename, change default and delete.
- Editing a saved role updates its file. You can undo that change while the set stays open. To use the saved routes now, press Tab on the set’s role list and confirm. This replaces the current branch’s route overrides with a snapshot of the set. Returning to configured defaults drops both the snapshot and your session route edits.

### Change subagent settings

- `/subagents settings` opens the other subagent preferences. Tab switches between session, global and trusted project settings. The session host and writer workspace are file preferences for future launches. Try `/settings max depth` to find a field directly.
- A checkmark in a value picker marks the current choice for that scope. **Inherit** shows the fallback value. Choosing it clears the override at the selected scope. Session settings then follow the loaded configuration, project settings follow global settings and global settings return to their built-in defaults.
- The value picker tells you when a saved change takes effect. Session changes apply immediately. Global and project limits and delegation take effect on `/reload` or in a new session. The **Custom…** prompt keeps the save destination in view.
- `/subagents doctor` checks the current configuration. If another process edits the file while a form is open, reopen it to review the new values.
- `/subagents settings session delegation encouraged` adjusts the current branch. Choose `normal`, `encouraged` or `orchestration`.
- `/subagents settings global maxDirectChildren 8` updates the limit for later sessions. `maxDepth` and `maxActiveRuns` bound nesting and total concurrency. Use `/reload` after global or project changes. Configuration lives in `subagents.json`.
- `/subagents settings global sessionHost rex` allows `p` on a child to open a Rex pane. Choose `headless` for the built-in viewer. Host and writer preferences apply to subsequent launches. By default they’re saved to the trusted project or, outside a trusted project, globally. Choose `global` or `project` to target a file explicitly. Project preferences take precedence.

A draft stays tied to the question or assignment on screen when you began typing. If the target changes, review the draft before sending it again. A long-running tool (five minutes), three failed tools in a row, or two minutes of inactivity can show a stall indicator. These indicators never stop an agent.

`agent_read` inspects a result without consuming it. An ended wait leaves undelivered reports for the next wait or notification. The parent receives the report path and, when space permits, the complete text. The retained copy holds up to 16,384 UTF-16 code units. Private files under `subagents/reports` in the agent directory hold up to 1,048,576 units plus a truncation marker. Cleanup runs on archive activity and removes old private reports after seven days or to bring their combined size back under 64 MiB. Keep a separate copy of anything you need long term.

`/subagents doctor` also summarizes recent child warnings. The private `subagents/child-warnings.json` record keeps the last 200 valid entries with bounded text and common credential patterns redacted. Avoid putting secrets in warnings.

### Review a writer's worktree

Choose `/subagents settings global writerWorkspace worktree` for isolated Git workspaces or `shared-checkout` for direct edits. An individual worker launch can request `isolation: "worktree"`. A worktree isolates checked-out files. Shell commands still have your user permissions.

Ask the parent to review and test changes before applying them. `agent_worktree` lets it list workspaces and review the worker diff. Use the review's `revisionId` to prepare a test checkout, run checks in `preparedCwd` and apply the reviewed revision. Preparation alone runs no tests. If the parent or worker changes, inspect the new state. A revision can be sent back for further work, including conflict resolution. Recheck the diff after a revision. Applying transfers changes to the parent working tree and releases the associated checkouts.

Review pages use UTF-16 offsets. Pass the returned `nextOffset` unchanged to fetch the next page. The summary identifies binary changes, file modes, additions, deletions and credential files left out of the patch. A regular `.worktreeinclude` file at the checkout root can copy up to 256 local files totaling 64 MiB into the worker and test checkouts. Included files stay outside the proposal even if the worker stages them. Choose patterns carefully because the worker and setup hooks can read the copies.

Applying preserves the parent index. A changed HEAD, changed staging area, modified proposal file or replaced checkout blocks publication. Unrelated edits made after testing stay in the parent and generate a warning to rerun tests. Cancelling setup or a removal hook stops its process group. Once publication starts, it runs to completion. If an interruption left the record in `integrating`, discard can roll back files that still match either reviewed version. It refuses to overwrite a newer edit.

After a session ends, `agent_worktree list` identifies adoptable proposals. Review one to take ownership. A live session or writer blocks takeover. At session startup, a background check can retire proposals in the current checkout that have been inactive for at least 30 days. It keeps the patch under `subagent-worktrees/<workspaceId>/revision.diff` in the agent directory. Unreadable records, missing identities and worker-created credential files need manual attention.

## Manage a long-running command

Ask the agent to start a local build with `background_task` and report failures. `start` accepts a command, working directory, display name, timeout and notification policy (`exit` or `failure`). Use `list`, `status` or `logs` for inspection. A cursor supports incremental reads. `wait` can await exit or matching output. Interrupting the wait leaves the underlying command running.

Use `/tasks` to inspect output. `x` stops a running process group and `c` clears finished entries and their logs. The model can use `stop`, `stop_all` and `clear`. Switching or closing the owning session cleans up live jobs. Save important output to a file before leaving.

`/tasks settings` controls concurrency, retained entries, timeouts and log budgets in `extensions/background-task.json`. Defaults allow eight concurrent tasks with 256 KiB per log and 2 MiB of combined log retention. Older output can be discarded.

## Use OpenAI features

`/openai settings` edits `extensions/better-openai.json`. Check account eligibility and cost before using priority tiers or image generation.

- `--fast` and `/openai fast` select priority service for supported OpenAI models. `--ultrafast` and `/openai ultrafast` target `openai-codex/gpt-6.2-sol` in this version. An incompatible selection pauses the tier. `/openai settings fast.enabled off` disables it.
- `/openai usage` requests subscription usage and reset information when supported. When subscription data is available, the footer prioritizes the remaining allowance. Click it in fullscreen for session totals. Hiding the usage segment stops automatic refresh. A transient error can leave an older reading marked stale. Switching accounts clears it. Open **Diagnostics** in the settings menu to inspect eligibility, request status, or a redacted configuration.
- `/openai settings compaction.enabled on` opts in to native compaction on compatible models. The session stores an encrypted prefix and retains the original dialogue for tree navigation. A model change or an edit to a covered turn restores the dialogue. If the provider rejects compaction, the ordinary summarizer uses the restored history and keeps a safe tail after the checkpoint.
- `/openai image <prompt>` requests an image. `openai_image` supports generation and edits with input images, PNG, JPEG or WebP output and explicit save options. The default project location is `.vampyre/generated-images/`. Global saves go to `generated-images/` under the agent directory. Use `none` to skip the file save, or `custom` with `saveDir` or `VAMPYRE_IMAGE_SAVE_DIR`. Inputs must stay in the workspace, with up to five different files, 20 MiB each and 50 MiB total. The tool validates returned pixels before publishing the file. Press Esc to interrupt an interactive request. A cancelled request clears its progress row.

## Inspect tool results

`/code-previews settings` adjusts code colors, collapsed line counts, word emphasis, diff intensity and rendering per tool. Use `/code-previews health` for diagnostics. Settings live in `code-previews.json`. For example, `/code-previews settings editCollapsedLines all` keeps the whole diff visible. Select `inherit` to drop an override.

The default syntax palette, `terminal`, follows the active Vampyre theme. A fixed `shikiTheme` overrides it even when the terminal switches between light and dark. Use `/code-previews settings shikiTheme terminal` to follow the active theme again.

Read the status and warnings alongside each preview. Expand results for more context. While the model writes a [CodeMode](codemode.md) script, the preview follows the latest lines of JavaScript. This is a draft, not a record of execution. When execution starts, Compact mode shows a single **codemode** row. Completed routine runs can fold together with neighboring tools in an [activity summary](tui.md#follow-work). Open the summary to see the tools, then open a script or call to inspect it. Ctrl+O reveals the full program and all results. [MCP](mcp.md) calls can also appear under their parent. Reopening a conversation uses the saved messages and nested records. A replay does not run the original tool again.

In compact mode, a `•` marks a returned result, `≈` marks an unconfirmed result and `⚠` flags an issue such as a partial resource listing. MCP previews check the stored server and tool against the recorded alias. Ctrl+O expands the call, including arguments, failed servers, pagination and the path to any saved output. Long or ambiguous JSON stays in its original form. Preview redaction is a display aid. Treat session files and saved output as sensitive.

## Contact another session

When Intercom is enabled, `/subagents` also lists other live sessions under **Sessions**. Press `s` to jump there, then select a session. Enter opens its conversation, `m` opens the message editor and `r` refreshes. Use `t` to verify the session ID and full directory. Esc keeps a draft for that specific running session. Ctrl+C clears it. Enter in the editor sends directly to the other session’s main agent, which can start a billable turn. The recipient treats the message as a peer request under its own permissions. You cannot control its workers. If a session restarts or two instances share its ID, select the intended live recipient again.

Between updated Vampyre sessions, press `R` to reply to the newest incoming message. Use `[` and `]` to select an earlier or later incoming message first. The editor quotes the target. Esc saves the target with your draft and `m` reopens it. Clear a saved draft with Ctrl+C before changing its target. When an agent needs to answer a specific message it can pass the incoming message ID as `replyTo` to `session_send`. Both endpoints check that the message belongs to this conversation.

Each thread shows a window of eight recent excerpts with local times. The peer’s latest assistant output is separate and can concern a different task. Read receipts do not mark messages as read in the dashboard. A peer that closes before you inspect an alert can leave a read-only **Local history** row. Older clients without an instance identifier still deliver notices to the main transcript.

The inbox holds up to 128 pending messages or 1 MiB of UTF-8 message and sender data. When full, it explicitly refuses new sends. Each turn admits up to 12 queued Intercom messages in arrival order. The sender keeps up to 128 outstanding sends separately from its last 128 settled sends. At capacity, the sender refuses another send before contacting the inbox. It checks outstanding receipts in batches of up to 64, backing off to ten seconds between checks. This never resends a message. If the recipient disappears or has already forgotten a receipt, the sender may be unable to confirm it for the rest of the session. The recipient keeps pending receipts and the latest 128 settled receipts. An accepted message whose receipt has expired is marked Unconfirmed and frees its outbox slot. The local conversation index retains the last 128 incoming excerpts and resets when you switch sessions or restart.

Open two interactive or RPC sessions under the same agent directory. Give each a distinct `/name`. `/intercom list` discovers live sessions for the current local user. Ask the agent to use `session_list`, `session_read` for the latest response or `session_send` with the recipient's ID. A busy recipient can queue a message. The initial send receipt confirms inbox acceptance only. A missing receipt can mean a lost acknowledgement, so check before resending.

Use `/intercom receive off` for the current session to decline incoming messages. This leaves discovery and latest-reply access available. Disable `intercom` entirely to stay outside the registry. Peer requests carry no extra user authority. Verify the recipient before sending sensitive content.

## Remember a directory's model

Enable `directory-models` explicitly. The plugin stores choices in `directory-models/` under the agent directory. A new session can restore a saved model and thinking level for its directory. Explicit model or thinking flags and resumed sessions take precedence. Compare the current selection with `/directory-models status`. Use `/directory-models forget` to remove the saved choice.
