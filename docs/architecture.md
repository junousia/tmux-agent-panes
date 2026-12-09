# Architecture

Herdr Core keeps agents running and owns their terminal state. tmux owns
windows, panes, focus, and the user's shell. The bridge connects the two so
agents can be found and opened from tmux without switching to another UI.

```mermaid
flowchart LR
    Workspaces["Workspaces"] -->|"Checkout filter"| CLI["Short-lived plugin commands"]
    Workspaces <-->|"Live agent feed and launch"| CLI
    TMUX["tmux pane and bindings"] -->|"hr, Agents, Attention"| CLI
    CLI -->|"Local socket"| Bridge["One Python bridge per tmux server"]
    Bridge -->|"tmux control mode"| TMUX
    Bridge -->|"JSON-RPC requests"| Core["Herdr Core and agent terminals"]
    Core -->|"Separate event subscription"| Bridge
    CLI -->|"Replace process after setup"| Wrapper["Small shell wrapper"]
    Wrapper -->|"Start in the foreground"| HC["Native hc attach"]
    HC <-->|"Terminal I/O and resize"| Core
    TMUX <-->|"Pane TTY"| HC
```

## Launch and attachment

1. `hr codex` starts a short-lived client in the current pane. It prepares the
   program argv and launch directory and carries terminal color overrides into
   the Core terminal. Agent-specific launch options also live in this client.
2. The bridge checks that the target pane still exists, then calls
   `terminal.run` on Core. The agent starts in a Core-managed terminal.
   The bridge registers its address, display name, and a fresh attachment ID
   as pane options before replying to the launcher.
3. The client replaces itself with `bin/attach-agent`. The wrapper waits on
   native `hc attach` in the tmux pane and leaves the TTY connected directly
   to it. `hc` handles keys, color, focus, and resize. The bridge can restart
   independently of the foreground connection.
4. Ctrl-Backslash returns from `hc attach`. The wrapper submits a short-lived
   cleanup request. tmux clears the pane options only if the attachment ID
   still matches. Core continues to own the agent process. When an attachment
   opened from Agents fails, the wrapper leaves the error visible until Enter.

Agents can focus an existing pane, open a new window for a detached terminal,
or open another view in a split. New views register against the original Core
address. The pane metadata also drives automatic naming and attached previews.
View registration disables terminal-driven tmux pane titles while attached
when the pane inherits its setting. Matching view cleanup restores inheritance.
Core title changes still reach the picker, and repeated titles leave its
revision alone.

`panes.py` ranks views for both focus and preview. It prefers the invoking
session, then an attached view, and favors the current pane or window.
Session-qualified tmux targets preserve the intended destination even when
a window is linked into multiple sessions. The Back stack stores the same
qualified targets. The bridge records a pending attachment on the new pane
until the launcher registers or reports failure. A closed pane disappears
from the mapping. A replacement bridge can recover pending views from tmux.

When the bridge is absent or older, the launcher uses the direct `hc` commands
and registers the pane through tmux. A pane with different Core endpoint
settings also keeps its own direct CLI launch path. The bridge monitors the
Core endpoint it was started with. Once a launch request has been sent to a
compatible bridge, a missing reply is ambiguous. Check Agents before trying
again. If the pane closes after Core started the agent, open the agent from
Agents to attach it elsewhere.

## Events, actions, and recovery

- `control.py` opens one tmux control-mode client. Pane IDs and their options
  describe the views. On pane or window changes the bridge refreshes that
  mapping. Navigation and Back track the originating tmux client.
- `core.py` subscribes to `events.subscribe` through `hc connect` and builds
  a live terminal snapshot. It uses Core status and turn events for attention,
  completion, exit notifications, and picker ordering. A reconnect replaces
  the snapshot without replaying old toasts. The bridge publishes state and
  enqueues delivery separately so a stale tmux toast target can lose the
  toast while consumers still receive the transition.
- `picker.py` combines bursts of Core revisions into at most two row updates
  per second per open picker. It compares rendered rows before asking fzf to
  reload and lets fzf refresh the selected preview.
- `rpc.py` uses a separate, lazily opened `hc connect` for serialized request
  and reply calls. The event connection carries only notifications after its
  initial snapshot. Keeping the two connections independent lets launch and
  lookup continue while the bridge listens for events.
- `views.py` records `@agent-panes-terminal`, `@agent-panes-program`, and
  `@agent-panes-view` on each pane, or `@agent-panes-opening` during startup.
  A replacement bridge reads tmux's view
  mappings. An exiting wrapper can perform the same guarded cleanup directly
  through tmux if the bridge is unavailable.
- `notifications.py` and `mouse.py` deliver alerts. They use a floating pane
  when supported and a status message as fallback. Clicking a live agent's
  toast goes through the same navigation path as Agents.
- `monitor.py` renders the current Core state into an empty floating tmux
  pane through `display-message -I`. An event wakes the renderer when
  Core state or the tmux layout changes. The pane option
  `@agent-panes-monitor` lets the bridge recover an existing panel after a
  restart and lets Workspaces omit it from navigation.

The [Core API schema and event guide](https://github.com/herdrdev/herdr-core/blob/master/schema/README.md)
describes the wire protocol. Use `hc schema` to inspect the installed version.

## Local interfaces and extension points

The plugin socket is a Unix socket in a private temporary directory. Its
path is published in `@agent-panes-bridge`. Each connection exchanges one
newline-delimited JSON request and response. Responses contain `result`
or `error`. The socket is an internal, same-user interface.

`lifecycle.py` compares the installed bridge fingerprint with the one reported
by the running bridge on plugin reload. It serializes startup and holds the
existing lifetime lock until the control client and Core connections are closed.
During replacement the retiring bridge closes its listener, wakes long polls,
and gives in-flight commands time to finish. The replacement inherits the tmux
job environment and reconstructs its state from Core and tmux.

| Commands | Responsibility |
| --- | --- |
| `capabilities`, `shutdown` | Read the running build and request a graceful handoff. |
| `snapshot`, `wait` | Read live Core state and revisions for Agents, Attention, and Workspaces. Snapshots also advertise the attachment API version. |
| `workspace-feed` | Read or long-poll the versioned checkout-scoped agent projection. |
| `workspace-launch` | Open a tmux pane in the selected checkout and start the regular foreground launch flow in it. |
| `launch` | Start a Core terminal and register its initial view. |
| `register-view`, `detach-view`, `fail-view` | Register a view or clear a matching attachment or pending launch. |
| `resolve-view` | Find the preferred attached pane and Core metadata for a preview. |
| `focus`, `back`, `open-toast` | Navigate between tmux views for one client. |
| `toggle-monitor`, `open-monitor` | Toggle the window's monitor or route an agent-row click through `focus`. |

Add new Core actions at the bridge boundary and leave interactive I/O with
`hc attach`. Agents and Attention share the picker and its previews.
Workspaces owns its repository catalog and status bar. For agent scoping,
`checkouts.py` resolves the launch directory to a canonical checkout path.
Git worktrees and nested repositories have separate checkout IDs. Named
non-Git workspaces use the nearest `.tmux-workspace` marker. The feed carries
the same IDs that Agents uses to filter its picker.

The version 1 feed provides `state` (`live`, `reconnecting`, or `unavailable`),
an opaque cursor, and agent summaries with address, checkout, name, status,
and attachment availability. The `view_actions` capability enables directly
selectable agent rows in Workspaces. Row IDs use Core addresses so fzf can
track the selection while status changes.
An empty live feed is a valid result. A cursor combines bridge generation
and revision, allowing a picker to resume after a bridge restart. A separate
`workspace-agents` CLI summary supports older Workspaces releases.

Workspaces passes the selected checkout and the preferred window in the
invoking session. The bridge uses a split when the window still belongs to
that checkout and falls back to a new window otherwise. The new pane uses the
same launch and native attachment flow as `hr`.

The monitored list currently uses live, local Core terminals. Remote Core
terminals would need endpoint-aware identity and explicit handling for
unavailable machines. PR creation and CI results would need their own event
source, such as a GitHub integration or an explicit agent hook. Core's terminal
status remains the source for waiting and turn-state notifications.
