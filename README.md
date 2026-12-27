# tmux-agent-panes

Run a coding agent interactively in the current tmux pane. Herdr Core owns
the terminal so you can leave the pane and reattach later. The plugin browses
local Core terminals across all sessions on the current tmux server.

![Native Agents dashboard with status groups and a terminal preview](docs/screenshots/dashboard.png)

[Project wiki](docs/wiki/index.md) · [Upstream status](docs/wiki/upstream-status.md) · [Roadmap](docs/wiki/roadmap.md)

## Install

Requires tmux 3.6+, [Herdr Core](https://github.com/herdrdev/herdr-core#install)
(`hc`), Python 3, Bash, and fzf on PATH. Tested with Herdr Core 0.1.20, 0.1.21 and 0.1.23.

With [TPM](https://github.com/tmux-plugins/tpm), add this to your tmux configuration
and press `prefix + I`. Add `~/.tmux/plugins/tmux-agent-panes/bin` to your shell
PATH when using TPM's default plugin directory.

```tmux
set -g @plugin 'junousia/tmux-agent-panes'
```

For a manual install, clone the release and add its `bin` directory to your
shell PATH.

```sh
git clone --branch v0.54.0 https://github.com/junousia/tmux-agent-panes.git ~/.local/share/tmux-agent-panes
```

Add the following line to your tmux configuration and reload it.

```tmux
run-shell '~/.local/share/tmux-agent-panes/tmux-agent-panes.tmux'
```

### Check your installation

Open **`hr setup`** in a terminal for [interactive settings](docs/profiles.md#interactive-settings).
From the Agents dashboard press **Ctrl-B** to configure the selected
agent, manage mailboxes, or change shortcuts, notifications and colors.

![Interactive settings](docs/screenshots/settings.png)

Run `hr setup check` to see which executables this shell selects.
For an optional [worker profile](docs/profiles.md#first-time-setup)
with Python 3.11+, run `hr setup init --agent codex` and then
`hr codex-worker`. Choose claude or kiro for other clients.
Use `hr setup example` to preview all profiles. Init never overwrites
your configuration.

## Quick start

`prefix` means your configured tmux prefix, which defaults to Ctrl-B.

1. In a tmux pane in the checkout you want to work in, run `hr codex`,
   `hr claude`, or `hr kiro`. Use the agent interactively in that pane.
2. Press **Ctrl-Backslash** to return to the shell while the agent keeps
   running in Core.
3. Press **`prefix + A`** to open Agents. Select an agent and press **Enter**
   to focus its pane or reattach it in a new window. **Ctrl-S** attaches
   the same agent in a new split to the right.
4. When you need to answer an agent, use **`prefix + Alt-a`** to jump to a
   waiting agent. Use **`prefix + Alt-b`** to return to your previous pane.

Open **hr setup → Environment** to [forward exported names](docs/profiles.md#forwarding-shell-variables)
to every new interactive agent. The default list is empty. For a single
launch use `hr --env ANTHROPIC_BASE_URL claude`. Core persists overrides
on disk, so only forward non-secret values.

Resuming with `hr claude --resume`, `hr codex resume` or `hr kiro --resume`?
[Reconnect your mailbox](docs/messaging.md#reopening-a-conversation) when
hr finds a matching terminal in this directory.

Run `hr --version` to see which plugin your shell uses, even outside tmux.
Inside tmux, `hr doctor` compares that installation with the running bridge
and reports tool versions, [Core send guards](docs/troubleshooting.md#server-send-guards), readiness and live update counters.
Use `hr doctor --json` for scripts.
See [diagnosing picker load](docs/troubleshooting.md#diagnosing-picker-load).

### Agent commands

Arguments after the program go to the agent. The launcher adds `--no-daemon`
for Codex. An optional Bash or Zsh function can route plain interactive
`codex` launches through Core and forward other calls to Codex.

    codex() {
      if [ "$#" -eq 0 ] && [ -n "$TMUX" ] && [ -t 0 ] && [ -t 1 ]; then
        tmux-agent-panes run codex
      else
        command codex "$@"
      fi
    }

With Kiro CLI installed, `hr kiro` launches `kiro-cli chat` in the foreground.
For example, `hr kiro --agent reviewer` selects your reviewer profile.
If Kiro has exited, run `hr kiro --resume` in the same checkout to reopen
the most recent conversation. Use `hr kiro --resume-id SESSION_ID` to pick
the session ID shown by Kiro on exit. [Kiro session management](https://kiro.dev/docs/cli/chat/session-management/)

Interactive Kiro versions with OSC 7501 support report permission requests,
questions, and turn state directly to Core. If you have disabled program
status with `KIRO_NO_PROGRAM_STATUS=1`, unset it in the launching shell to
receive these updates. [Kiro terminal UI documentation](https://kiro.dev/docs/cli/terminal-ui/#program-status-for-supporting-terminals)

Windows with automatic naming show the attached program's name. After detach,
tmux resumes its usual naming for the active pane. Agent attachments suppress
terminal-driven tmux pane title changes so rapid updates do not repeatedly
redraw the status bar. The Agents picker still displays Core's titles. Set
`@agent-panes-terminal-titles on` to allow applications to set the tmux pane title.

## Controls

| Key after prefix | Action | Override |
| --- | --- | --- |
| A | Browse terminals with a screen preview. Enter focuses the attached pane or opens a new attachment. | @agent-panes-agents-key |
| Alt-a | Jump to the only blocked terminal or pick among several. | @agent-panes-attention-key |
| Alt-i | Open the attention inbox and history. | @agent-panes-inbox-key |
| Alt-b | Retrace jumps to your previous splits, skipping closed panes. | @agent-panes-back-key |
| W | Toggle the floating Agents monitor in this window. | @agent-panes-monitor-key |

Use `hr setup → Keyboard shortcuts` or set binding options before loading the plugin. Use `off` to skip a binding.

## Documentation for AI agents

Run `hr --llms` for the [short index](llms.txt). Each installed copy
includes the [full agent reference](bin/llms-all.txt). Reading it works
offline without tmux, Core or a running bridge.

```sh
hr --llms messaging    # requests, results and wake-ups
hr --llms teams        # artifacts and supervised missions
hr --llms api          # method fields and MCP permissions
hr --llms all          # full guide for a context file
```

For project instructions, use this short prompt to save context.

> Run `hr --llms` first and read only the relevant topics with
> `hr --llms TOPIC`. Check `hr capabilities` for the installed JSON API.

## Headless access for scripts and agents

Use `hr agent` and `hr api` directly against local Herdr Core, even when
tmux is stopped. Existing foreground launches and tmux commands keep
their normal behavior.

```sh
hr capabilities
hr agent list
hr agent start --cwd "$PWD" -- codex
```

![Captured CLI output from a private Core session without tmux](docs/screenshots/headless.png)

The [headless API guide](docs/headless.md) covers guarded sends, waits,
JSON errors and an external timer example.

### Persistent tasks

Save a command once and track each detached run across terminal sessions.
This example requires jq.

```sh
id=$(hr task create -- /bin/sh -c 'echo ready' | jq -er .result.task_id)
hr task run "$id" --key demo
hr task status "$id"
hr task history "$id"
```

![Captured task run and history](docs/screenshots/tasks.png)

See [task recovery and retries](docs/headless.md#persistent-tasks) before
automating launches. Use `hr -- PROGRAM` for executables named after an hr subcommand.

### Agent profiles

Define [foreground profiles](docs/profiles.md) in
`~/.config/tmux-agent-panes/agents.toml` with Python 3.11+.

```toml
[agents.architect]
command = "codex"
role = "coordinator"
team = "app"
```

Run `hr architect` to launch in this pane with a bound mailbox.
`hr profile list` checks the configuration. MCP and wake-ups are opt-in.

In **Prefix + A**, search by team or skill and press **Ctrl-K** to inspect
the selected [agent card](docs/profiles.md#agent-cards). Use
`hr agent find --skill python --idle` to discover available teammates.
[Card exchange and the local A2A gateway](docs/profiles.md#local-a2a-gateway)
are optional.

Share [versioned plans, decisions and reports](docs/teams.md) across worktrees using `hr artifact`.

[Supervised missions](docs/teams.md#supervised-missions) assign parallel work to bound teammates and collect explicit results for operator review.

### Agent conversations

**Prefix + A → Ctrl-F** opens the operator’s conversation list. Enter
shows the full request, delegation and result history across teams.
Use **Tab** inside a thread to select a wake by recipient and message ID.
**Ctrl-Y** approves a pending notice. **Ctrl-X** cancels the selected wake.
A submitted notice and an explicit result are separate events.

![Conversation list rendered from an isolated mailbox](docs/screenshots/conversations.png)

Bind live agents from an operator shell, then use the CLI or opt-in MCP
tools inside those agents. Agents must check their inbox. By default delivery never
types into a pane or wakes a model automatically.

```sh
hr agent list
hr message bind codex t1
hr message bind claude t2
hr message request claude "Review the retry changes"
```

Check [delivery receipts](docs/messaging.md#delivery-receipts) with `hr message status REQUEST_ID`.
See [agent mailboxes](docs/messaging.md) for team roles, forwarding and
MCP setup. Use `hr -- message` to launch a program literally named message.

Use [`--wake-on-result`](docs/messaging.md#wake-the-requester-on-a-final-result)
to resume a requesting agent when its teammate finishes. Upgrade all
clients sharing an existing mailbox before running
[`hr setup upgrade-mail`](docs/messaging.md#upgrading-an-existing-mailbox) for revision 3.

[Optional wake-ups](docs/messaging.md#optional-wake-ups) can notify idle agents of new requests after approval or from a trusted sender.
Agents that stay in `done` can receive [opt-in unguarded notices](docs/messaging.md#optional-wakes-after-done).
Read the input risks before enabling this option.
Use [delayed wake-ups](docs/messaging.md#delayed-wake-ups) to make a request visible now and notify the recipient later. Keep `hr wake serve` running or schedule `hr wake tick`.

![Reviewing a pending wake-up in an isolated demo](docs/screenshots/wake-review.png)

### Automation

**Prefix + A → Ctrl-P** opens the [operations dashboard](docs/teams.md#operations).
From the selected row, press **Ctrl-K** for an agent card, **Ctrl-F** for
a thread or wake, or **Ctrl-E** for a task or schedule. **Esc** returns
to the refreshed record.

![Operations rendered from an isolated demo](docs/screenshots/operations.png)

[Watchers](docs/watchers.md) run preflight scripts on a schedule and send
new alerts to a mailbox or a uniquely matching idle specialist. Configure
them in **hr setup → Watchers**, preview with `hr watcher run NAME --dry-run`
and start the opt-in runner with `hr watcher serve`. Empty and repeated
checks stay quiet. Upgrade all clients sharing a mail ledger together
before running `hr setup upgrade-mail`.

**Prefix + A → Ctrl-E** opens saved tasks, schedules, approvals and run history.
**Tab** cycles through triggers, workflows and runner status. **Ctrl-W**
opens conditional watchers. Viewing these records never starts a runner.
The runner works independently of tmux. No schedules or services are installed.

![Automation dashboard with saved tasks](docs/screenshots/schedules.png)

| Command | Use |
| --- | --- |
| `hr health --verify` | [Runner status, queue counts and local integrity checks](docs/teams.md#local-health) |
| `hr trigger` | [Event-driven tasks, review requests and blocked reminders](docs/triggers.md) |
| `hr schedule` | [Recurring tasks and approvals](docs/automation.md#recurring-schedules) |
| `hr workflow` | [Parallel checks and dependencies](docs/automation.md#workflows) |
| `hr mcp` | [Optional local MCP server](docs/automation.md#mcp) |
| `hr guard` | [Repository launch budgets and audit](docs/automation.md#repository-controls) |

Schedules and workflows require Python 3.9+. MCP requires the optional
Python SDK. See [first unattended run](docs/automation.md#first-unattended-run).

## GitHub and GitLab

Run `hr forge` for the current checkout or
`hr forge t3` for a live agent.
The bridge uses `gh` or `glab` to find open pull or merge requests from
the same project and branch. Use `--refresh` to bypass the one-minute cache.

Use `hr forge --ci` to include checks and jobs once. Background requests
start only when you explicitly watch a checkout.

```sh
hr forge t3 --watch     # follow the branch in agent t3's checkout
hr forge --watches      # list watches on this tmux server
hr forge t3 --unwatch   # stop watching that checkout
```

![Agents showing CI results alongside independent agent states](docs/screenshots/agents-ci.png)

The same status appears in [tmux-git-workspaces](https://github.com/junousia/tmux-git-workspaces)
v0.14.0 and newer. A watch lasts until you stop it, the bridge restarts,
or the next refresh detects a different branch or project. See the
[setup, limitations and roadmap](docs/forge.md).

### Review and pipeline alerts

After `hr forge t3 --watch`, the first lookup is quiet. Subsequent checks
report newly opened reviews, failed or recovered CI, review decisions and
approval changes. Press **prefix + Alt-i** and search for `kind:ci`,
`kind:review` or `kind:approval`. Enter opens a linked agent. Acknowledging
an alert only changes your Inbox.

![Demo Inbox with a permission prompt, CI failure, change request and approval](docs/screenshots/forge-inbox.png)

A watch started without an address links to the only live agent in the
checkout, if there is one. With no clear target, the Inbox shows a checkout
alert. Set `@agent-panes-toast-forge off` to silence these toasts while
keeping Inbox updates. See [alert behavior and limits](docs/forge.md#alerts).

### Optional CI investigations

Automation starts **off**. To see which future failures would reach an
idle agent, replace `t3` with its address from `hr list`.

```sh
hr forge t3 --watch
hr forge t3 --dry-run-ci
hr forge --automation
hr forge --stop-auto
```

To authorize sending for one hour, run `hr forge t3 --auto-ci` after
stopping the dry run. This permits delivery without further confirmation
for that agent and watched branch. **Stop with `hr forge --stop-auto`.**
The watch stays active. The agent retains its usual permissions.

![Automation status captured in a private tmux server with simulated CI](docs/screenshots/automation.png)

See [scope, rate limits and audit history](docs/forge.md#ci-automation).

### Git & CI in Agents

Open **prefix + A**, select an agent and press **Ctrl-G** or choose
**Git & CI** from **Ctrl-O**. From Workspaces, press **Ctrl-O** on a
checkout to open its Agents dashboard, then **Ctrl-G** on the agent.

![Native Agents with GitLab job results and recent automation decisions in a private demo](docs/screenshots/git-controls.png)

- **Watch branch** starts an agent-specific watch using `origin`. Start
  custom remote or self-managed GitLab watches with `hr forge` first.
- **Reviews & jobs** lists the last watch results. Use **Ctrl-R** to reload
  the bridge snapshot. For job logs and review threads, open the alert
  in Inbox.
- **Start dry run** or **Enable CI investigations** appears for the idle
  agent that owns the watch when no server rule is active. The confirmation
  shows the scope. **Ctrl-Y** applies the change and **Esc** backs out.
- **Automation history** shows decisions across the tmux server. **Stop
  automation** ends the server rule. **Stop watching** affects everyone
  sharing the selected checkout.

The native dashboard pauses preview capture while this panel is open.
Opening the panel adds no polling. The classic fzf picker is unchanged.

### Check for overlapping work

Install [tmux-git-workspaces v0.15.0](https://github.com/junousia/tmux-git-workspaces/releases/tag/v0.15.0)
or newer and reload tmux configuration. In **prefix + A**, select an agent
and press **Ctrl-W** or choose **Worktrees** from **Ctrl-O**.

The browser shows agent names, addresses and states by checkout, local
Git changes and upstream divergence. A shared checkout is a reason to
coordinate edits. The plugin cannot attribute a file to a particular agent.

![Git worktrees with two test agents sharing a checkout](https://raw.githubusercontent.com/junousia/tmux-git-workspaces/v0.15.0/docs/screenshots/worktree-browser.png)

Press **Enter** to open a checkout or **Ctrl-N** to preview a separate
detached worktree. **Ctrl-Y** confirms creation at the highlighted commit.
This opens a shell. Existing agents and uncommitted changes stay where
they are. Use **Ctrl-R** to refresh the snapshot.

### Delegate a task

Open **prefix + A**, select an agent in the checkout and press **Ctrl-T**
or choose **Tasks** under **Ctrl-O**. The same panel is available from
checkout-scoped Agents in Workspaces.

1. Choose **Compose task**, enter one line of up to 2,000 characters and
   press **Enter** to save. Leave drafts here while agents are busy.
2. Open a draft with **Enter**. Highlight one idle agent or use **Space**
   to mark up to three in this checkout. Press **Enter** to preview.
3. Check every recipient and the exact prompt. **Ctrl-Y** submits the same
   prompt to each selected agent. **Esc** returns to the queue without
   sending. No transcript or terminal output is included.
4. Check **Delivery history**. *Submitted* means Core accepted input.
   *Skipped* means the bridge withheld it. For *unconfirmed*, check the
   agent before repeating the task. Results appear in each agent's terminal.

![Two isolated Core agents selected for a parallel review](docs/screenshots/task-preview.png)

**Ctrl-E** edits a saved draft, **Ctrl-X** opens a discard confirmation
and **Ctrl-R** refreshes the queue. In the editor, use the arrows to move,
**Ctrl-A** or **Ctrl-E** to jump to either end and **Ctrl-U** to clear.

The queue is manual. Drafts never send automatically when an agent becomes
idle. The bridge keeps up to 64 drafts and 50 delivery receipts per server
in memory, shared between clients and filtered by checkout. Restarting it
clears both. Avoid secrets. Agents share the working tree and retain their
usual permissions. For parallel reviews, ask for findings only to avoid
conflicting edits.

## Agents dashboard

Open **prefix + A** to browse the current server's local agents. Type to
filter by name, address, checkout, status or title. Search matches characters
in order, and separate words can match different fields. The selection stays
with the same agent as the list changes. Use **Ctrl-U** to clear the query.

| Key | Action |
| --- | --- |
| ↑ / ↓ or Page Up / Page Down | Select an agent |
| Enter / Ctrl-S | Focus or attach the agent / open another view in a split |
| Tab | Cycle through status, workspace, repository and ungrouped views |
| Ctrl-N | Edit the selected agent's display name. Enter saves and Esc cancels. Clear the name to restore the default. |
| Ctrl-O | Search actions by name, shortcut or description |
| Ctrl-B | Settings · profiles, mailboxes, teams, shortcuts and notifications |
| Ctrl-G | Open Git & CI for this agent |
| Ctrl-W | Browse Git worktrees with tmux-git-workspaces v0.15.0 or later |
| Ctrl-K | Agent card · workspace, branch, skills, assignments and reported activity |
| Ctrl-P | Operations · agents, missions, tasks, schedules, triggers and mail |
| Ctrl-F | Conversations · review requests, wake approvals and results |
| Ctrl-E | Automation · tasks, schedules, triggers, workflows, runners and watchers |
| Ctrl-T | Compose a task, choose recipients or check delivery history |
| Ctrl-/ | Hide or show the preview |
| Ctrl-Y / Ctrl-V | Page up / down in the preview |
| Ctrl-L | Toggle continuous preview of the selected agent |
| Ctrl-R | Refresh the list and selected preview immediately |
| Esc | Close the dashboard |

Press **Ctrl-O** and type a goal like `schedule`, `draft` or `wake`.
The second line explains the selected action. **Ctrl-U** clears the action
filter. **Esc** returns to the original agent search. With no agent selected,
the menu shows only tools that work without one.

![Searching for wake actions](docs/screenshots/agent-actions.png)

To connect an agent, open its card with **Ctrl-K** and press **Ctrl-B**.
Choose a mailbox or create one and confirm the binding. For a connected
agent the same shortcut opens its permissions and wake settings directly.
New mailboxes start with manual delivery. **Esc** returns to the card.

On a connected card, **Ctrl-F** shows conversations involving that mailbox,
including delegated work. Enter opens the full thread. Wake controls apply
only to notices addressed to the selected mailbox. Press **Esc** twice to
return to the card. From the main Agents list, **Ctrl-F** still opens all mail.

With mouse reporting enabled, click a row to select, double-click to open
or right-click for actions. The wheel changes selection over the list and
scrolls terminal output over the preview.

Workspace grouping uses the launch checkout. Repository grouping puts linked
Git worktrees under their shared repository while retaining the individual
checkout on each row. Grouping never changes Workspaces navigation.

Use `hr list` to find an agent's address. For example, `hr name t3 "API review"`
sets a display name and `hr name t3` clears it. Names appear in the dashboard,
monitor, inbox and workspace feed. They survive bridge restarts on the same
tmux server. Your shell prompt, tmux window name and Core command stay intact.

### Find a specific request

Press **prefix + Alt-a** to jump straight to a single waiting agent. When
several need input, Attention opens the dashboard with only waiting agents.
As you answer requests elsewhere, those rows disappear. Leave the live
dashboard open to see new requests arrive.

![Attention filtered to permission requests in a demo session](docs/screenshots/attention.png)

Both native dashboards accept exact, case-insensitive filters alongside
fuzzy search. Every word must match. **Ctrl-U** clears the search.

| Search | Matches |
| --- | --- |
| `kind:permission api` | Permission requests matching the fuzzy text `api` |
| `state:waiting agent:kiro-cli` | Waiting agents reporting the program name `kiro-cli` |
| `state:working` | Agents currently working |
| `id:t1` | Only terminal t1, even if t10 is also open |

Use the state names `waiting` (or `blocked`), `working`, `error`, `done`,
`idle` or `live`. Agent names and request kinds depend on what Core reports.

### Live updates and compatibility

The default dashboard updates on bridge events and holds the selected
preview in memory. It redraws only changed rows in each column. Terminal
colors are preserved and long lines are clipped. Narrow windows put the
preview below the list when there is room. Set `NO_COLOR=1` for monochrome.

The preview starts at the last nonblank line of the captured screen. When
the screen is taller than the preview, the heading shows the visible range.
Use **Ctrl-Y** and **Ctrl-V** or the mouse wheel to review the captured rows.

For continuous output, press **Ctrl-L**. This mode checks only the selected
agent, starting at one second and backing off to eight seconds when unchanged.
It stops when you hide the preview or close the popup. On slower hosts,
leave it off and use **Ctrl-R** when you need fresh output.

```tmux
# Optional defaults
set -g @agent-panes-group workspace
set -g @agent-panes-preview-live on
```

`@agent-panes-group` accepts `status` (default), `workspace`, `repository`
or `none`. Use `set -g @agent-panes-picker-live off` for a snapshot on open.
The native dashboard requires a 0.10 or newer bridge. Older bridges and
`set -g @agent-panes-ui fzf` use the [classic picker](docs/screenshots/agents.png).

The classic Agents and Attention pickers
follow events with fzf 0.73 or newer. Their live preview cache keeps one
attached screen in the private popup directory until normal close. With an
older fzf they open a snapshot. A single waiting agent remains a direct jump.
**Prefix + Alt-b** retraces up to 32 jumps per tmux client.

## Attention inbox

Press **prefix + Alt-i** to see pending requests, errors, completed turns and
exits across all sessions on this tmux server. Requests for input come first,
oldest first. The inbox uses the reason Core reports. An unspecified request
appears as **input**. The native popup follows incoming requests and changes
from other clients. Selection stays on the same item while it remains visible,
even when several requests come from the same agent.

Search by typing, or combine filters like `kind:permission id:t1`. Here
`id:` matches the terminal address. In History, try `state:snoozed` or
`state:acknowledged`. Press **Ctrl-U** to clear the search. Use the arrow
keys, Page Up and Page Down, or the mouse wheel to move. Double-click to open.

Set `@agent-panes-picker-live off` for manual refresh. Older bridges and
`@agent-panes-ui fzf` use the classic snapshot popup.

![Live Inbox with permission, question and completion rows](docs/screenshots/native-inbox.png)

| Key | Action |
| --- | --- |
| Enter | Open the agent if it is still running. Opening leaves the item pending. |
| Ctrl-A | Acknowledge the item and move it to history. |
| Ctrl-X | Dismiss the item. History records it as dismissed. |
| Ctrl-S | Snooze the agent for ten minutes. Press again in history to wake it early. |
| Ctrl-O | Open actions for the selected item in the native popup. |
| Ctrl-H | Switch between the inbox and recent history. |
| Ctrl-R | Reload the current view. |
| Esc | Close the popup. |

Acknowledging an item never answers a question or approves an action. A new
request gets a new ID. **Prefix + Alt-a**, the floating monitor and the
status count still show agents waiting for input, including acknowledged
and snoozed requests. Use **prefix + Alt-b** to return after opening an agent.

### Inspect a failed CI job

Open **prefix + Alt-i**, type `kind:ci` and select a watch alert. Press
**Ctrl-O**, choose **Inspect CI jobs** and press **Enter**. Select a job
and press **Enter** again to fetch its log. Scroll with the arrow keys,
pan with **← / →** and press **Esc** to go back one level.

![Native Inbox showing a simulated GitLab test failure](docs/screenshots/ci-log.png)

The bridge keeps job lists for up to 200 alerts in memory. After a restart,
use `hr forge --ci` for current checks and start a new watch for future alerts.
The viewer shows up to 200 lines. **Logs may contain secrets even after
redaction.** See [job inspection limits](docs/forge.md#job-inspection).

### Investigate a job or review thread

In the native Inbox or History, select a watch alert and press **Ctrl-O**.
Choose **Inspect review threads** to read GitHub inline comments and replies
or GitLab discussions. Open a thread or job log and press **Ctrl-D**.

- Pick an **idle** agent in the same checkout, or start Codex, Claude or
  Kiro if available on the bridge PATH.
- For a new agent, choose the watched checkout or a separate detached Git
  worktree at the displayed commit. The latter excludes uncommitted changes.
- Review the destination, path, commit and exact prompt. **Ctrl-Y** confirms
  once. **Esc** backs out. The prompt references a job or comment by ID.
  Comment bodies and log lines stay in the viewer.

![Confirmation for a simulated GitLab failure in the native Inbox](docs/screenshots/investigation.png)

New agents start in Core without taking focus. Open **prefix + A** to attach.
The prompt asks for read-only investigation. The agent retains its usual
permissions. See [investigation limits and cleanup](docs/forge.md#investigations).

### Shell commands

Run these inside tmux. The first column of `hr inbox` is the item ID.
`hr list` shows Core addresses such as `t3`. Replace the sample IDs below
with your own.

```sh
hr list
hr inbox
hr jobs ITEM_ID
hr jobs ITEM_ID --log JOB_ID  # both jobs commands support --json
hr history
hr next
hr back
hr ack 512716d657b2
hr dismiss cb499a639dab
hr snooze 5b61a0fe7e13 20m
hr snooze 5b61a0fe7e13 off
```

`hr next` visits live agents with pending items in priority order, skipping
exited agents. If multiple clients share your pane, use `hr next --client NAME`
or `hr back --client NAME`. Use `--json` with `list`, `inbox` or `history`
for scripts. To launch a program whose name matches a command, use
`hr -- PROGRAM [ARG ...]`.

### Quiet hours and notification rules

```sh
hr dnd 45m
hr dnd
hr dnd off
hr policy workspace . input
hr policy agent t3 off
hr policy
hr policy agent t3 default
```

Durations accept seconds, minutes, hours or days, such as `30s`, `5m`, `1h`
or `1d`. Use `hr dnd on` for indefinite silence. Do not disturb silences new
toasts across this server. Items still arrive in the inbox. Snoozing hides
an agent's pending items temporarily and sends one reminder if the current
item is still pending when the timer expires. The normal toast settings apply.

Rules accept `all`, `input`, `off` or `default` to remove an override. An agent
rule takes precedence over its checkout rule. Workspace paths resolve to
the same checkout used by Workspaces. Neither rule overrides do not disturb
or a disabled tmux toast category.

Inbox state and settings are shared by clients on the same tmux server.
They survive a bridge restart. The bridge keeps recent history (normally
200 items) in a private file beside the tmux socket with the suffix
`.agent-panes-attention`. It includes checkout paths and short status messages
that may be sensitive. A new tmux server starts with separate state.

## Agents monitor

Choose a compact count, waiting-only panel or expanded list with all live
agents. You can also choose a corner, set the maximum dimensions or open
the panel automatically when an agent needs input.
See [monitor options and examples](docs/monitor.md).

On tmux 3.8 or newer, press **`prefix + W`** (uppercase) to toggle a live summary in the
lower-right corner. It stays open in that window, including over a zoomed
pane. The monitor shows waiting agents first and lists working agents below.
It updates from the same Core events as the Agents picker and grows or shrinks
to fit the visible rows.

With tmux mouse mode enabled, click an agent row to focus or reattach it.
`prefix + Alt-b` returns to the pane you were using. Use
`@agent-panes-monitor-key` to choose another binding.

![Agents monitor showing a waiting and a working agent over a zoomed editor](docs/screenshots/agents-monitor.png)

The monitor inherits Axolotl's panel, header, and text colors when available.
Waiting and working use yellow and cyan by default. To set your own state
accents, add these options to your tmux configuration and reopen the monitor.

```tmux
set -g @agent-panes-monitor-waiting-color '#c4b28a'
set -g @agent-panes-monitor-working-color '#8ba4b0'
```

The options accept hex colors, tmux color names such as `yellow`, and palette
indexes such as `colour116`.

## Workspaces integration

tmux-git-workspaces is a companion plugin that groups tmux windows by Git
repository and filters the status bar to the current workspace. Its picker
lets you jump to repositories, worktrees, windows, and splits.
[tmux-git-workspaces on GitHub](https://github.com/junousia/tmux-git-workspaces)

The plugin keeps one background bridge per tmux server. It follows Herdr Core
through JSON-RPC and focuses or creates panes through tmux control mode. The
bridge launches the agent and registers its view. Native `hc attach` runs in
the foreground and handles terminal input, output, and resizing.

With tmux-git-workspaces v0.12.0 or newer, press `prefix + w` to open
Workspaces. `Ctrl-O` opens Agents for the selected checkout and `Ctrl-L`
launches a new agent there. Counts and agent states update while Workspaces
is open with fzf 0.73 or newer.

With Workspaces v0.13.0 or newer, press Tab to see agents beside their
checkout's windows. Enter prefers an attachment in your current tmux
session and opens a window for a detached agent. The preview uses the same
pane selection. [Illustrated Workspaces guide](https://github.com/junousia/tmux-git-workspaces#agents-in-workspaces)

## Notifications and status

Four-second notifications include the checkout and agent. On tmux versions
with floating panes, a toast appears in the upper-right of the window while the
focused split keeps receiving keys. With tmux mouse mode enabled, click a toast
for a live agent to open its pane. `prefix Alt-b` returns to your previous split.
Clients already displaying the agent pane
skip its toast. Older versions and very small windows use a status message.

![Upper-right tmux toast with a click-to-open notification for a Kiro agent waiting for input](docs/screenshots/attention-toast.png)

Set `@agent-panes-toast-style` to `status` to always use the status line.
All categories default to on. Set any of these tmux options to `off`:

| Option | Messages |
| --- | --- |
| `@agent-panes-toasts` | All toasts |
| `@agent-panes-toast-forge` | Watched review and CI changes |
| `@agent-panes-toast-input` | Agent needs input |
| `@agent-panes-toast-turn` | Turn finished |
| `@agent-panes-toast-error` | Agent reported an error or exited with an error or signal |
| `@agent-panes-toast-exit` | Agent exited normally |

Include `#{@agent-panes-status}` in your tmux status format for a count such as
`2 need input`. The watcher rebuilds it from Core on connection and updates it
when agents block, resume, or exit, including while toasts are muted. The old
`#(/path/to/tmux-agent-panes/bin/tmux-agent-panes status)` format also works.

After a plugin upgrade, reload your tmux configuration. TPM does this at the
end of its update workflow. The plugin replaces the running bridge when its
code changes and reuses it on ordinary reloads. Active agent attachments stay
connected. To force a restart, for example after changing tmux's PATH, run
`tmux-agent-panes restart` inside tmux.

## Troubleshooting

The [troubleshooting guide](docs/troubleshooting.md) covers a stopped Core
registry writer, `hc` missing from tmux's PATH, exited agents, and missing
notifications. It also shows how to verify which plugin is loaded.

## Development

See the [extension checklist](docs/development.md), [architecture guide](docs/architecture.md) and [repository instructions](AGENTS.md).
Run the integration suite with `python3 -B -m unittest discover -s tests`. It starts
its own tmux server and Core session. Set `TEST_TMUX_WORKSPACES` to a
tmux-git-workspaces checkout to include the combined picker workflow.

## License

[MIT](LICENSE)
