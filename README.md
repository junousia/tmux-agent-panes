# tmux-agent-panes

Run a coding agent interactively in the current tmux pane. Herdr Core owns
the terminal so you can leave the pane and reattach later. The plugin browses
local Core terminals across all sessions on the current tmux server.

![Agents popup showing a waiting Kiro agent, a working Codex agent, a completed Claude agent, and a terminal preview](docs/screenshots/agents.png)

## Install

Requires tmux 3.6+, [Herdr Core](https://github.com/herdrdev/herdr-core#install)
(`hc`), Python 3, Bash, and fzf on PATH. Tested with Herdr Core 0.1.20 and 0.1.21.

With [TPM](https://github.com/tmux-plugins/tpm), add this to your tmux configuration
and press `prefix + I`. Add `~/.tmux/plugins/tmux-agent-panes/bin` to your shell
PATH when using TPM's default plugin directory.

```tmux
set -g @plugin 'junousia/tmux-agent-panes'
```

For a manual install, clone the release and add its `bin` directory to your
shell PATH.

```sh
git clone --branch v0.9.0 https://github.com/junousia/tmux-agent-panes.git ~/.local/share/tmux-agent-panes
```

Add the following line to your tmux configuration and reload it.

```tmux
run-shell '~/.local/share/tmux-agent-panes/tmux-agent-panes.tmux'
```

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

Run `hr doctor` inside tmux to check the tool versions, bridge connection,
live picker setting, and refresh counters. Use `hr doctor --json` for scripts.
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

Set binding options before loading the plugin. Use `off` to skip a binding.
Only attachments made through this plugin register their pane. The original
launch directory identifies the checkout in the picker. With fzf 0.73 or newer,
the open picker follows Core events. Agents can appear, change state, move, or
exit while you search. It combines bursts of events and reloads at most twice
per second. Your query stays in place, and the cursor follows the
selected terminal as long as it still matches. An open attention picker can
empty and refill as agents resume or request input. Earlier fzf versions show
the latest snapshot each time you open the picker. Use
`set -g @agent-panes-picker-live off` for the same snapshot behavior on slower
machines. Waiting agents come first, oldest request first. The row
shows how long each agent has waited and includes the reason or message the
agent supplied. In the live picker, rapidly changing terminal titles settle
after a 750 ms quiet period for that agent. State changes such as a new request
for input bypass the title delay. Press **Ctrl-R** to refresh the selected agent's
preview at any time, including when live updates are disabled.

The live picker keeps one attached pane preview in its private temporary
directory while open. Changes to other agents and waiting times can reuse it.
Moving to another agent or pressing **Ctrl-R** fetches fresh output. The
preview file is removed when the popup closes normally.

In both pickers, yellow marks blocked agents, cyan marks working agents,
green marks done, and
red marks errors. Idle agents and programs without a status report (live) use
the default text color. The labels also work in
monochrome with `NO_COLOR=1` in the tmux environment.

The picker uses a rounded popup, a `Search ›` prompt,
and a terminal preview that moves below the list when space is tight. Ctrl-/
toggles the preview. An attached agent's preview preserves tmux pane colours
and clips long lines to the preview width. Detached agents use Core's
plain-text snapshot. The picker inherits the Axolotl palette when available.

A single waiting agent is a direct jump. The picker opens when several agents
need input. Back keeps up to 32 jumps per tmux client.

## Attention inbox

Press **prefix + Alt-i** to see pending requests, errors, completed turns and
exits across all sessions on this tmux server. Requests for input come first,
oldest first. The inbox uses the reason Core reports. An unspecified request
appears as **input**. The popup shows a snapshot so the selection stays put
as you read. Press **Ctrl-R** to refresh.

![Attention inbox with permission, question, error and completion rows](docs/screenshots/inbox.png)

| Key | Action |
| --- | --- |
| Enter | Open the agent if it is still running. Opening leaves the item pending. |
| Ctrl-A | Acknowledge the item and move it to history. |
| Ctrl-X | Dismiss the item. History records it as dismissed. |
| Ctrl-S | Snooze the agent for ten minutes. Press again in history to wake it early. |
| Ctrl-H | Switch between the inbox and recent history. |
| Ctrl-R | Reload the current view. |
| Esc | Close the popup. |

Acknowledging an item never answers a question or approves an action. A new
request gets a new ID. **Prefix + Alt-a**, the floating monitor and the
status count still show agents waiting for input, including acknowledged
and snoozed requests. Use **prefix + Alt-b** to return after opening an agent.

### Shell commands

Run these inside tmux. The first column of `hr inbox` is the item ID.
`hr list` shows Core addresses such as `t3`. Replace the sample IDs below
with your own.

```sh
hr list
hr inbox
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

See the [architecture guide](docs/architecture.md) and [repository instructions](AGENTS.md).
Run the integration suite with `python3 -B tests/test_attention.py`. It starts
its own tmux server and Core session. Set `TEST_TMUX_WORKSPACES` to a
tmux-git-workspaces checkout to include the combined picker workflow.

## License

[MIT](LICENSE)
