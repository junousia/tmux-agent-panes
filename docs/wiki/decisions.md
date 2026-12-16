# Design decisions

[Wiki home](index.md) · [Architecture](../architecture.md) · [Package boundaries](../decisions/001-package-boundaries.md)

## Keep tmux in charge of the workspace

The original goal was to keep existing panes, navigation, copy mode,
key bindings and Axolotl styling while gaining Core's process tracking.
The agent plugin and [tmux-git-workspaces](https://github.com/junousia/tmux-git-workspaces)
can be installed independently. Workspaces groups windows by checkout
and lets the user navigate repositories and worktrees. It consumes the
bridge's workspace feed. Treat linked worktrees and nested repositories
as distinct checkouts.

```mermaid
flowchart LR
  Shell["hr in a tmux pane"] --> Bridge["Python bridge"]
  Bridge <-->|"tmux control mode"| Tmux["tmux server"]
  Bridge <-->|"RPC and events"| Core["Herdr Core"]
  Shell --> Attach["hc attach"]
  Attach <-->|"terminal I/O"| Core
  Core --> Agent["Agent process"]
  Workspaces["Workspaces picker"] --> Bridge
  Watcher["Optional watcher"] --> Mail["Local mail ledger"]
  Mail --> Wake["Optional wake runner"]
  Wake -->|"guarded notice"| Core
```

- **Foreground launch.** `hr codex` uses the current pane. Use
  [split and window controls](../../README.md#quick-start) to request a
  separate view. Closing an attachment can leave the Core terminal alive.
- **Bridge.** One long-running coordinator per tmux server handles events,
  focus and view registration. Interactive I/O passes through native
  `hc attach`. Keep Python out of the per-keystroke data path. Revisit
  a compiled component when profiling identifies a bottleneck.
- **Presentation.** Preserve terminal colors and clip previews to available
  cells. Keep the picker responsive during output bursts. The 3.8
  [monitor](../monitor.md) and [corner notifications](../../README.md#notifications-and-status)
  preserve focus. Older tmux versions use status messages for toasts.
  Keep theme ownership with the user's tmux configuration.

## Keep agent coordination explicit

- A [profile](../profiles.md) describes how to start a local agent. A
  [card](../decisions/002-agent-cards.md) advertises skills. A mailbox
  associates a stable name with a terminal and its creation time.
  Membership, permissions and budgets control delivery.
- A [request](../messaging.md) can be acknowledged, delegated or answered.
  A wake sends a fixed instruction with its ID. Mail content remains
  untrusted. Human approval may still be required by the provider.
- [Missions](../teams.md) pin workers and artifact revisions. The
  supervisor advances the graph and an operator accepts the outcome.
  [MCP](../automation.md#mcp) tools require explicit access for mailbox
  operations. The optional loopback A2A gateway covers text tasks only.
- [Schedules](../automation.md) run saved commands. [Triggers](../triggers.md)
  respond to Core and forge events. [Watchers](../watchers.md) evaluate
  script results before contacting an agent. Keep these runners opt-in
  and independent of a tmux client.
