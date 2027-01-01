# Troubleshooting Agent Panes

## Health checks

Start with `hr doctor` from an operator shell. It checks tmux, Core and the
bridge and summarizes optional runners and uncertain operations. An inactive
runner is normal unless you expect unattended work. Use `hr health` for queue
counts, `hr ops` for records and `hr setup check` for PATH and profile errors.
Scripts can keep using `hr doctor --json` for the version 1 bridge report.
Its legacy fzf field is informational.

## Checking an upgrade

Run `hr --version` in your shell and `hr doctor` inside the affected tmux
server. A matching build means the running bridge loaded the same plugin
code from the same installation. A different build can mean that the bridge
still has old code or that your shell and tmux use different plugin copies.

Reload your tmux configuration after upgrading. If the difference persists,
compare `command -v hr` with `tmux show-option -gqv @agent-panes-launcher`.
Follow any symlinks before comparing directories. Older bridges may report
an unknown release even when a build comparison is available.

## Diagnosing picker load

In the native Agents dashboard, check whether you enabled continuous preview
with Ctrl-L. Turn it off to refresh on selection and agent events only.
Ctrl-R forces a fresh preview. Remove any `@agent-panes-ui` override.
Agents, Attention and the inbox always use the native views. Only the
separate Workspaces plugin needs fzf for its picker.

Run `hr doctor` inside the affected tmux server. Open **prefix + A** in a
second client and run the command again while an agent works. You can also
compare counters before opening and after closing the picker in one client.

![Rendered tmux capture of hr doctor with the live Inbox open](screenshots/doctor.png)

- **Subscribers** counts open live Agents and Attention pickers. Closing a
  picker releases its subscription. Snapshot mode uses no subscription.
- **Picker snapshots** counts full updates sent to all subscribers. With a
  stable list, this should stay flat even while waiting times advance locally.
- **Inbox subscribers** counts open live Inbox and History popups separately.
  **Inbox wakeups** counts initial connections and change signals sent to
  those popups. Bursts can share a wakeup. An idle Inbox updates displayed
  ages locally without increasing this counter.
- **Previews** counts requests to resolve a selected terminal for preview.
  Selection changes, changes to the selected agent and Ctrl-R can increase
  it. Reusing the same preview during a list refresh leaves this count alone.
- **Title events** counts incoming title reports. **Title updates** counts
  titles published after settling. A fast spinner can produce many events
  and just one update.

Counters reset when the bridge restarts. Use a system monitor to measure CPU time separately.
If the picker still feels slow, try `tmux set-option -g @agent-panes-picker-live off`
and reopen it. Restore live updates with `tmux set-option -gu @agent-panes-picker-live`.
If the bridge is too old for diagnostics, reload the plugin after updating.

## Server send guards

Inside tmux, `hr doctor` shows the installed hc client version and the
bridge's Core server version separately. `hr doctor --json` includes
`bridge.core` with methods, features, send parameters and guards from
the connected endpoint. A missing bridge, old server or failed discovery
can leave capabilities unknown. Extra guards do not change the default idle policy.
[Unguarded wake notices](messaging.md#optional-wakes-after-done) require explicit opt-in.

## Core says the registry writer stopped

`cannot save terminals: registry writer stopped` comes from Herdr Core
while it tries to persist a terminal record. A full disk was one known
trigger for a writer that stayed stopped on older Core versions. Core 0.1.22
fixed that case so saving can resume when space becomes available.
[Core changelog](https://github.com/herdrdev/herdr-core/blob/master/CHANGELOG.md#0122---2026-11-22)

1. In the affected pane, run `hc --version` and check for free space on the
   filesystem holding Core's state. For the default state directory under
   your home directory, run `df -h "$HOME"`. Check `XDG_STATE_HOME` if you
   configured a different location.
2. With space available, run `hc server restart`. This restarts Core while
   its running programs stay alive. Leave the tmux server running.
   [Core restart reference](https://github.com/herdrdev/herdr-core/blob/master/docs/commands.md#hc-server-restart)
3. Run `hc ls --all` before retrying. A launch can report a save failure
   after the program has already started. If the agent is present, open it
   from Agents with `prefix + A`. [Core changelog](https://github.com/herdrdev/herdr-core/blob/master/CHANGELOG.md#0122---2026-11-22)

Use your existing installation method to update Core, such as the Nix
configuration that puts `hc` in your profile.

## A closed Kiro chat needs to be resumed

Check `hc ls --all`. A live Core terminal can be reattached from Agents.
If Kiro printed `Session ended` and Core marks that terminal finished,
start Kiro again from the same checkout and resume the conversation.

```sh
hr kiro --resume
```

For a specific conversation, replace `SESSION_ID` in
`hr kiro --resume-id SESSION_ID` with the ID from Kiro's exit message.
To reopen the most recent conversation directly in the current pane
while troubleshooting Core, use `kiro-cli chat --resume`.
[Kiro session management](https://kiro.dev/docs/cli/chat/session-management/)

## The shell sees hc but tmux can't find it

Check the executable your shell resolves and the PATH tmux gives its jobs.
When the usual lookup fails, Agent Panes also tries `~/.local/bin/hc`.

```sh
command -v hc
tmux show-environment -g PATH
tmux show-environment PATH
```

From a pane with the correct shell PATH, update both tmux's global PATH and
the current session's PATH for new panes and popup jobs. Use the pair for
your shell.

```bash
# Bash or Zsh
tmux set-environment -g PATH "$(printenv PATH)"
tmux set-environment PATH "$(printenv PATH)"
```

```fish
# Fish
tmux set-environment -g PATH (string join : $PATH)
tmux set-environment PATH (string join : $PATH)
```

A bridge that is already running keeps its original environment. From inside
tmux, restart the bridge to pick up the updated PATH.

```sh
tmux-agent-panes restart
```

If the launcher is outside your shell's PATH and you installed via TPM, use
`~/.tmux/plugins/tmux-agent-panes/bin/tmux-agent-panes restart`.

If an older watcher cannot hand off through the shutdown protocol,
list the control-mode clients. Only detach a client you can identify.

```sh
tmux list-clients -f '#{client_control_mode}' -F '#{client_name} #{client_pid}'
```

Use `ps -o pid,ppid,args -p CLIENT_PID` to find each client's parent PID, then
`ps -o args= -p PARENT_PID` to identify the parent command. Detach the
control-mode client whose parent runs `tmux-agent-panes watch` with
`tmux detach-client -t CLIENT_NAME`. Reload your tmux configuration to
start the bridge again.

## An agent is waiting but no toast appears

1. Switch to a tmux window that does not contain the agent. The plugin
   skips toasts for clients already displaying that agent's pane.
2. Open Agents with `prefix + A` and look for the `blocked` state. If the
   agent is absent, check `hc ls` and `hc server status` in the affected
   environment. If Kiro appears but never reports a state, check that its
   program status is enabled. [Kiro terminal UI](https://kiro.dev/docs/cli/terminal-ui/#program-status-for-supporting-terminals)
3. If the state is present, check `@agent-panes-toasts` and
   `@agent-panes-toast-input` in your tmux configuration. Older tmux versions,
   small windows, and `@agent-panes-toast-style status` use the status line
   for notifications.

## tmux slows down while an agent is drawing

Frequent terminal title updates can make tmux recalculate an elaborate status
bar on each update. To test an already-attached agent, open the tmux command
prompt with `prefix + :` in that pane and run:

```tmux
set-option -p allow-set-title off
```

This setting takes effect immediately for that pane. Use
`set-option -pu allow-set-title` in the same prompt to restore inheritance.
New Agent Panes attachments manage this automatically unless
`@agent-panes-terminal-titles` is set to `on` or the pane has its own setting.

## The Agents popup refreshes too often

Press Ctrl-/ inside the popup to hide the preview. To open Agents and Attention
with a fresh snapshot and skip background reloads, run the following and
reopen the picker.

```sh
tmux set-option -g @agent-panes-picker-live off
```

Agents can still be searched and previewed in snapshot mode. Set the option
to `on` to restore live list updates.

## Check the active installation

```sh
command -v hr
command -v hc
tmux -V
hc --version
tmux show-option -gqv @agent-panes-launcher
```

`command -v hr` shows the command used by your shell. The final tmux option
shows the launcher registered for the running server's key bindings. If it
is empty, load the plugin from your tmux configuration. Picker and
attachment errors stay visible until Enter so you can read the failure.
