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
Core title events update the bridge's current terminal state. For picker
snapshots, a title must remain unchanged for 750 ms before it is exposed, so
rapid progress-title churn does not repeatedly rebuild the list. Status and
attention changes bypass this delay. Title events do not advance the workspace
feed cursor, so Workspaces does not wake for title-only updates.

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

The launching client resolves [named environment overrides](profiles.md#forwarding-shell-variables)
before profile reservation. The shared agents.toml parser separates
optional global exports from required profile and CLI names. It reads
variable names only. The client resolves values at launch time without
provider-specific defaults. The bridge advertises `launch_env` and passes
the override map to `terminal.run.env`. An older or incompatible bridge
is bypassed before launch. Direct launches with overrides use the same
RPC request builder over a short-lived `hc connect`. The client never
replays an ambiguous launch. The new values stay out of program arguments
and tmux options. Core can persist them as restart environment.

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
- `subscriptions.py` combines bursts of Core revisions into at most two frames
  per second per open picker. `live_picker.py` compares rendered rows before asking fzf to
  reload. Ctrl-R explicitly refreshes the selected preview, including when
  automatic live updates are disabled. The title quiet period is tracked per
  terminal. Status changes keep the normal picker pacing.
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
  Core state or the tmux layout changes. At a fixed size, a single pane
  write replaces just the rows that changed. Initial paints and resizes
  redraw the whole panel. Click targets update even when the displayed
  labels are identical. The pane option
  `@agent-panes-monitor` lets the bridge recover an existing panel after a
  restart and lets Workspaces omit it from navigation.

The [Core API schema and event guide](https://github.com/herdrdev/herdr-core/blob/master/schema/README.md)
describes the wire protocol. Use `hc schema` to inspect the installed version.

## Local interfaces and extension points

The plugin socket is a Unix socket in a private temporary directory. Its
path is published in `@agent-panes-bridge`. Each connection accepts one newline-delimited JSON request. Most commands
return a single response. A subscription returns a stream of responses. Responses contain `result`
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
| `subscribe-picker` | Stream versioned live snapshots for Agents and Attention. |
| `subscribe-inbox` | Signal initial connection and changes to shared attention state. |
| `attention` | Read inbox and history, manage individual items and set notification rules. |
| `forge` | [On-demand review discovery](forge.md) for a checkout or agent. Advertised by `forge_api` version 1. |
| `diagnostics` | Return versioned, process-local counters and Core readiness for `hr doctor`. |
| `workspace-feed` | Read or long-poll the versioned checkout-scoped agent projection. |
| `workspace-launch` | Open a tmux pane in the selected checkout and start the regular foreground launch flow in it. |
| `launch` | Start a Core terminal and register its initial view. |
| `register-view`, `detach-view`, `fail-view` | Register a view or clear a matching attachment or pending launch. |
| `name` | Set or clear a server-local display name for a live Core address. |
| `resolve-view` | Find the preferred attached pane and Core metadata for a preview. |
| `focus`, `back`, `open-toast` | Navigate between tmux views for one client. |
| `toggle-monitor`, `open-monitor` | Toggle the window's monitor or route an agent-row click through `focus`. |

Add new Core actions at the bridge boundary and leave interactive I/O with
`hc attach`. Agents and Attention share the snapshot protocol.

## Checkout CI watches

`forge_ci` version 1 adds optional `ci`, `watch`, `watches` and `unwatch`
modes to the existing forge request. The bridge owns a cancellable task per
watched checkout. It rechecks the branch and project before each provider
request cycle. Changes use `advance_revision` so they never change agent
attention or toast state. Agents read a terminal's optional `forge` badge.
The version 1 workspace feed carries a separate optional `forge` map keyed
by checkout path, including checkouts without live terminals. Consumers
use the label, state and stale flag. See [CI watches](forge.md#checks-and-watches).

### Review transitions

`forge/reviews.py` normalizes provider decisions. `forge/events.py` compares
observations by review number within a provider, host, project and branch.
A shared baseline lives as long as its watches. A failed or partial lookup
cannot clear a known approval count. The initial result is silent, including
when a watch is recreated after a bridge restart.

`Attention.forge_events` links events to an explicit agent or a unique
checkout match. `Inbox.add_forge` stores non-current records with review
references, independent of the current Core episode. Checkout-only records
use an empty address and cannot be focused. Toast delivery uses the normal
policy path with category `forge`. Neither the UI nor the toast renderer
queries a provider.

## Diagnostic versions

The `version` in diagnostics identifies the JSON schema. The separate
`plugin_version` field identifies the release from the local package or
running bridge. The bridge reports the build ID captured at startup.
Doctor compares it with the local launcher path and Python sources using
the same hash as bridge handoff. For older bridges, doctor tries the build
from capabilities. A missing build yields `null` for `bridge.build_matches`.
The Inbox stream has separate subscriber and wakeup counts so existing
picker metrics retain their meaning.

## Agents dashboard

When the bridge advertises `dashboard_api` version 1, navigation opens the
native dashboard for Agents, including checkout-scoped requests. Older
bridges and `@agent-panes-ui fzf` select the classic picker. Attention uses
the same dashboard when several agents need input. It applies the blocked
predicate to every snapshot, including manual refreshes. The bridge checks
the waiting state again on focus. Search filters only affect local rendering
and never create a new subscription or a Core query.

- `ui/dashboard/agents.py` combines input and subscription events. Selection follows
  the Core address across group changes, filtering and snapshot updates.
- `dashboard_layout.py` computes groups and visible rows. Repository grouping
  uses the Git common directory so linked worktrees can appear together.
  Workspace filtering still uses individual checkout IDs.
- `ui/components/screen.py` owns the tty, mouse reporting and incremental redraw.
  It clips preview lines and limits escape sequences to color and styling.
- `dashboard_preview.py` waits 75 ms after selection before resolving the view.
  It captures the attached pane or reads the detached terminal from Core.
  Results carry a selection serial so stale captures cannot overwrite a new
  preview. The preview stays in memory. Optional follow mode samples only
  the selection and backs off from one to eight seconds on unchanged output.

The bridge stores names alongside server-local attention state and drops
them when terminals exit. Names affect display only. All actions keep using
Core addresses. The [floating monitor](monitor.md) consumes bridge state
independently of the popup and needs no preview capture.

## Workspace integration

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

## Attention and notification policies

`core.py` applies Core events before the bridge calls `Attention.observe`.
Only local accepted events enter the inbox. The bridge records the item
before scheduling toast delivery. Visible panes, muted categories and
do-not-disturb settings can suppress delivery while preserving the record.
The existing blocked count, Alt-a navigation, monitor and workspace feed
continue to reflect actual Core state.

- `inbox.py` assigns a unique ID to each request, completion, error or exit.
  Repeated matching blocked reports retain their ID. A changed reason or
  message starts a new request. Resuming resolves a pending input request
  or completion. Acknowledgment and dismissal apply only to the selected ID.
  History retains the latest 200 records, allowing extra space for current
  requests. Exited rows cannot focus a replacement agent at the same address.
- `attention/service.py` owns the local API, server-scoped handoff and a single
  timer for the next snooze deadline. Snooze covers the live agent address.
  At expiry, only a pending current item can trigger a reminder. Snapshot
  recovery reconciles Core state without replaying old notifications.
- `policies.py` evaluates do not disturb, then agent overrides, then canonical
  checkout rules. The delivery path uses the bridge's checkout index.
  The existing tmux category and visibility settings still apply.
- `inbox_ui.py` and `attention_cli.py` use the same `ipc.attention` client.
  Both clients use the existing client-qualified focus and Back path.
- With `inbox_stream` version 1, `inbox_dashboard.py` subscribes to
  `subscribe-inbox`. The bridge sends a wakeup on connection and when shared
  attention state changes. Each subscriber has one event that coalesces
  writes during the half-second pacing interval. The popup fetches the
  current view on wakeup, so queued notifications cannot replace History
  with old Inbox data. Idle age updates only redraw local rows.
- `inbox_layout.py` maps rows to item IDs. The native and classic pickers
  share action dispatch. Keep item IDs distinct from terminal addresses
  when focusing or changing an item.

The bridge advertises `attention_api: 1`. Send `method=attention`, `version=1`
and an `action`. Responses include `version`, `items`, `policies` and
`dnd_until` (Unix seconds, 0 for off and -1 for indefinite).

| Action | Fields |
| --- | --- |
| `inbox`, `history`, `settings` | No arguments. Only the first two return item rows. |
| `ack`, `dismiss` | `id` from an inbox or history row |
| `snooze` | `id`, `seconds` (0 clears) |
| `dnd` | `seconds` (0 clears, -1 enables indefinitely) |
| `policy` | `scope` (agent or workspace), `target` (address or absolute path), `mode` (all, input, off or default) |

The bridge atomically replaces a mode-0600 file beside the tmux socket
with suffix `.agent-panes-attention`. It validates the tmux server identity
before loading a previous bridge's history, snoozes and policies. History
includes up to 240 characters of a reported status message per item and
never captures terminal screens. The bridge attempts cleanup when the
tmux socket disappears. An abrupt shutdown can leave a private file behind.

## Live picker subscriptions

The bridge advertises `picker_api: 1` in `capabilities`. A client opens a
dedicated connection and sends `{"method":"subscribe-picker","version":1}`.
Each newline-delimited frame contains `version` and a complete snapshot in
`result`. The first snapshot establishes the baseline. Reconnects start from
a new baseline, so a client never has to replay missed events or compare
revision numbers across bridge generations.

- `subscriptions.py` waits on bridge revisions and sends at most two frames
  per second per subscriber. It reads the newest state after pacing and
  bounds writes with a timeout. Client EOF cancels idle waits. Existing
  one-shot requests and the Workspaces cursor keep their own contracts.
- `live_picker.py` runs in the popup's existing Python process. It passes
  snapshots to the row renderer, updates waiting ages locally every 15 seconds
  when needed, and atomically replaces the rows file only on a visible change.
  A private FIFO wakes the fzf load binding. The shell reads a newline and
  returns a fixed reload action. Agent output stays in the data file.
- `picker.py` owns row layout, filtering and compatibility. An older bridge
  uses the previous long-poll helper. An older fzf or disabled live mode
  uses a snapshot. The preview command remains independent of the feed.
- `preview_cache.py` gives each live row a hidden key based on the terminal
  identity, title, status, attachment and Core snapshot generation. The key
  excludes formatted age and the global revision. On asynchronous list
  reloads the fzf shell reads the key and content from one file descriptor.
  A match skips Python startup, view resolution and pane capture. A fresh
  capture uses the shared view policy and atomically replaces the file.
  Selection changes bypass reuse and Ctrl-R explicitly clears the file.
  Detached Core reads stream directly, without writing a preview file.
  Keep the cache inside the private popup directory. Terminal contents may
  be sensitive and must stay out of shared state, logs and diagnostics.

Keep new consumers independent of fzf. Reuse the snapshot stream for the
same state, or define a separate versioned projection when a consumer needs
different fields or wakeup rules. Keep terminal content out of diagnostics.

## Checking picker refresh costs

Run the isolated regression with fzf 0.73 or newer.

```sh
python3 -B tests/integration/test_attention.py AttentionTest.test_live_picker_debounces_four_seconds_of_title_churn_and_keeps_blocked_updates
```

The probe changes its title 160 times over four seconds. The test counts
preview captures in the tmux command log, checks that the final title appears,
then checks that a permission request still updates the picker.

In a separate two-agent comparison, the picker previewed one agent while the
other emitted that burst. Version 0.7.4 captured the selected pane six times
during the burst and once more afterward. With per-terminal title settling,
the same run produced zero captures during the burst and one afterward.
That comparison preceded preview reuse. With the cache enabled, a second
test kept the first agent selected while another agent alternated between
blocked and working four times. The preview request count stayed at one
until Ctrl-R raised it to two.
These counts measure redundant work. CPU usage and input latency depend on
the host and workload.

### Linux CPU and memory comparison

From a Git checkout with the baseline commit available, run
`python3 -B tests/benchmark_picker.py --baseline 0a0f096`. The current test
harness runs the same probe against both versions in separate private
tmux and Core sessions. The six-second window includes four seconds of
title changes and two seconds for the picker to settle.

| One local run with tmux 3.8, fzf 0.74.5 and hc 0.1.21 | v0.7.4 | v0.8.0 |
| --- | ---: | ---: |
| CPU seconds | 2.12 | 0.20 |
| Peak sampled combined RSS | 143.8 MiB | 116.1 MiB |

CPU time comes from the bridge, picker and fzf processes including children
they reaped during the window. RSS sums the resident sizes of concurrent
plugin Python processes and fzf at roughly 50 ms intervals. It can count
shared pages multiple times and miss brief peaks. Neither metric covers
the whole tmux server, Core or agent runtime. These are workload-specific
measurements and can vary with hardware and host load.

## Inbox actions and job inspection

The native action panel pins the selected Inbox ID across refreshes.
The private attention RPC accepts a `jobs` request with an item ID and
optional numeric job ID. The bridge checks the item and resolves the
provider, project and job from the last 200 in-memory alert snapshots.
Only a matching job ID triggers a provider request. Restarting clears
snapshots. History contains neither log content nor job lists.

The bridge allows two simultaneous downloads with a 15-second deadline
including queue time. Leaving the view closes the client connection,
cancelling the request. The panel ignores late responses.

## Confirmed investigations

The version 1 attention endpoint also accepts `threads`, `destinations`,
`prepare` and `confirm`. The bridge binds each source to its original
remote, host, project, branch and review number. Read requests can be
cancelled on disconnect. Thread contents go to the viewer. Only numeric
comment IDs remain in bridge memory for up to 200 alerts.

`investigations.py` constructs the prompt from validated metadata. Preparation
checks the captured job or comment ID, the checkout and the destination.
It returns a single-use token and a preview. The bridge keeps at most 64
plans, valid for two minutes. Confirmation consumes the token before any
await and checks the destination and HEAD again. Never accept arbitrary
prompt text, paths or executable arguments from the panel.

For an existing agent verify the Core address, creation timestamp, app
presence, checkout and idle status. Use `terminal.send` with `if=idle`.
Never force input or answer a blocked dialog. New sessions use
`terminal.run` with an argument vector, optionally after a detached Git
worktree is created. The ordinary Agents picker owns attachment. The
bridge finishes confirmed work even on client disconnect. Never replay a
send, launch or worktree creation after an ambiguous reply.

## Optional CI automation

The private version 1 `automation` endpoint accepts `dry-run-ci`, `auto-ci`,
`automation` and `stop-auto`. A bridge owns at most one one-hour rule.
It pins a specific agent-addressed watch task, Core address, creation
timestamp, application and directory. Watch startup and manual refresh
cannot dispatch. The existing background poll passes transitions to
`forge/automation.py` after Inbox delivery. A single worker handles a
failure without blocking the poll or queueing later jobs.

Before delivery, resolve the checkout, remote and branch again, compare
provider SHA with HEAD and check Core status via `terminal.get`. The
serialized RPC writer checks the rule again under its lock, records the
attempt and sends with `if=idle`. A failed audit write disarms the rule.
A lost reply consumes the attempt. Never automatically retry. The bridge
keeps the most recent 100 decisions and three attempt timestamps and job
identities with the per-server Inbox. Active rules never survive restart.
No watch, policy change, notification or recovery should implicitly arm one.

## Git controls in Agents

The native Agents dashboard and checkout-scoped Agents from Workspaces
both use `forge/panel.py`. Inbox and Git controls share `action_panel.py`
for drawing, viewport movement, mouse selection and keyboard navigation.
Keep each feature's available actions, confirmation logic and task ownership
in its own panel. The dashboard suspends the terminal preview, keeps its
existing agent subscription and ignores responses for a closed panel.

The version 1 `forge-controls` bridge endpoint takes a Core address, creation
time, cwd and checkout. Status returns cached watch results and server-wide
automation history. Only explicit actions change state. Mutations check
the bridge generation, checkout, watch token and rule expiry from the
displayed snapshot. Validate the selected agent again after a slow lookup.
Each watch owns its latest provider result in memory until replacement or
stop. The compact badges in periodic dashboard and Workspaces feeds remain
unchanged. Never fetch reviews from a draw callback.

## Task outbox

`task_panel.py` opens from native Agents, including the scoped picker.
`outbox.py` handles version 1 `tasks` requests over the private bridge
socket. A checkout is the sharing scope, independent of display names.
Use `list`, `save` and `discard` for drafts. Replacing a draft consumes its
ID, invalidating other clients' previews. `targets` lists idle recipients
and `prepare` binds a draft to up to three terminal identities. A two-minute
preview token is single-use. The bridge retains at most 64 previews.

Only `send` submits input. Before the first await, consume the token and
draft and reserve the recipients. Recheck the terminal address, creation
time, application, working directory, checkout and idle status. Cap the
server at three simultaneous task deliveries using separate short-lived
Core RPC connections. Use `terminal.send` with `if=idle` and no force.
Each recipient has an independent outcome. Never replay a delivery on
disconnect or interpret submission as task completion.

The dashboard pauses previews while composing. Keep task bodies out of
receipts, files, shell arguments and dashboard subscription frames. The
outbox is intentionally in-memory. No background dispatcher, transcript
capture or agent-to-agent forwarding is enabled.

## Worktree browser handoff

The native Agents menu offers Worktrees when the companion plugin
advertises `@workspaces-picker`. After restoring the terminal, navigation
passes the selected checkout as a separate argument to the companion
launcher with `--worktrees` and the invoking client's session and pane
context. Workspaces owns Git operations and window selection. It uses
the existing version 1 agent feed for checkout membership. No extra
poller or agent process is needed.

## Headless operations

`hr agent`, `hr capabilities` and `hr api` bypass the bridge. The CLI parses
input in `headless_cli.py`. The transport-independent implementation in
`headless.py` validates an allowlist of version 1 operations and owns a
short-lived CoreRPC connection per request. Keep capabilities offline.
The headless path must not require tmux environment variables or a pane.

Core owns process lifetime. The existing bridge observes the same local
terminals through its normal subscription. Headless send checks creation
time, uses the shared eligibility predicate and requests Core's idle
guard. Advisory locks only cover concurrent headless sends in the same
runtime directory. Wait deadlines allow time for Core to return a check-in.
Preserve ambiguous write outcomes and never automatically replay them.
See [API contract](headless.md) for the public envelope and exit codes.

## Persistent execution

The headless task methods delegate to `tasks.py`. Keep execution policy
there and SQLite persistence in `task_store.py`. This ledger is separate
from the bridge outbox. Its route uses the environment portion of
`core_route()` so upgrading hc leaves tasks accessible.

Hold a per-task advisory file lock across reconciliation and launch.
Commit a starting record before RPC and commit the identity afterwards.
Never hold a database transaction while contacting Core. A starting row
seen under a newly acquired lock indicates an interrupted launch. Preserve
uncertainty until explicit review. Check address and creation time before
accepting exit information. Future schedulers should use a stable occurrence
key and inspect recorded states on retries. Only the caller can evaluate
the actual work.

## Scheduling

schedule.py owns recurrence and a SQLite cursor per task. Each tick holds
the scheduler lock, uses a stable schedule ID and occurrence timestamp as
the task key and advances only after dispatch. The foreground runner is
independent of tmux. Keep scheduler actions outside bridge subscriptions.

workflow.py persists DAG snapshots and drives independent tasks concurrently
through the same task API. Each task uses the workflow ID as a stable
key. Refresh by run identity even if a newer manual run exists. Keep
process exit criteria distinct from evaluating agent-produced work.

The optional MCP adapter registers a scoped subset of the same headless
methods. Keep its discovery scoped and its SDK imports lazy.

AutomationPanel reads the ledger on demand through the headless interface.
Approval pins both schedule ID and occurrence. Avoid polling on redraw.

## Repository launch controls

guard.py checks the canonical repository and counts reservations in the
same SQLite BEGIN IMMEDIATE transaction that records the launch intent.
Commit before RPC. Store transitions with their audit entries. All saved
task execution paths converge on tasks.apply_action. Keep the scope
explicit when adding other launch paths. Raw Core access is outside this
policy. The audit and budgets belong to one local route.

## Agent mail

message_api.py declares the headless methods. api/mail_dispatch.py verifies the
calling Core identity before acquiring a SQLite transaction. Bindings
pair addresses with creation timestamps. A name owns history across
explicit transfers. The mailbox ledger uses the Core session and explicit
socket under XDG state. Ignore the child-only terminal socket so parents
and children share mail. Never execute or paste message text implicitly.

conversations.py owns request trees and explicit result handoff. teams.py
enforces permissions and delivery budgets inside the same transaction as
message insertion. Keep direct mail visibility scoped by participant.

MessagePanel uses operator-only overview and inspect operations. It refreshes
on demand and never acknowledges on view. MCP pins the expected mailbox
using a request-local context variable. Check the pin inside the same
transaction as the mailbox operation. Keep mail tools opt-in.

## Request wake-ups

A scheduled wake stores its UTC deadline in the detail field until a tick
promotes it to queued. Only automatic or explicitly approved decisions can
be scheduled. Keep authority changes and cancellation under the wake lock.
Budget and quiet-hour changes preserve outstanding decisions.

Passive reads use SQLite read-only mode for existing ledgers and an empty
in-memory schema for missing storage. Keep identity checks in the read
transaction. Only the operator's `hr setup upgrade-mail` migrates existing
mail storage. Writers and runners must decline outdated schemas.
Settings compare the original route and mailbox under the wake lock
before changing policy. Count revoked subscriptions separately from notices.

Mail revision 3 adds wake_routes.allow_results (off by default) and
result_wakes. A request or delegation can reserve a single return notice
for the original address and creation time with operator consent. The
final result transaction consumes this reservation and queues a wake
keyed by result ID. The notice refers to the parent request for status
lookup. This avoids a reverse automatic route. Route changes and binding
transfers invalidate consent. Both paths share the same budgets and locks.
wake.py
serializes dispatch and binding changes using a ledger lock. Commit the
sending state before reserving repository budget or writing to Core.
Interrupted writes are uncertain. Keep RPC outside SQLite transactions
and use the shared identity and idle guard. Never interpolate request
content into notices. The private wake_notice module handles the optional
unguarded done path. It shares api.terminal snapshots, send exclusion
and uncertain-write handling with public sends. Under the lock it rechecks
the terminal pin, app, direct foreground PID and executable, turn, cwd
and done state. It accepts only a generated ID and a snapshot. Core can
still change between read and write. The optional runner is independent of tmux.

## Foreground profiles

Only hr's alias path resolves user TOML. Literal launches, bridge actions
and arbitrary task argv stay separate. profile_launch.py stores a random
one-use authorization in the mailbox ledger before launch. The child
checks its Core identity and consumes the authorization with binding and
team assignment in one transaction. It then replaces itself with the
original terminal command. Keep Python out of the steady-state attachment.
Profile MCP servers restrict discovery to explicitly listed mail operations.
See [engineering backlog](engineering-backlog.md) for further verification.

## Event triggers

The standalone trigger runner owns a single Core subscription and groups
forge rules by checkout, remote and ReviewKey. Keep subscription callbacks
short. CoreEvents uses cancellable timers for continuous blocked episodes.
The bounded queue feeds one consumer. A stale blocked episode cannot
dispatch after a newer episode takes its place.

trigger_delivery.py commits a unique delivery identity before any action.
Keep requests pinned to the mailbox binding and use task.run with a stable
key for launches. Never splice provider or terminal text into commands.
trigger_forge.py reuses Forge and Changes, maintaining a per-review high
water mark for comment IDs. The only optional tmux side effect is a
reminder on an existing, still-pending blocked Inbox item. Renderer updates
do not initiate polling. See [trigger operations](triggers.md).

## Shared team data

team_api.py routes repository-scoped operations through the same verified
mailbox transaction. Resolve Git identity before starting the transaction.
artifacts.py checks the last revision and inserts immutable text in that
transaction. Only explicitly enabled tools can access team data over MCP.

missions.py stores a topologically sorted assignment graph. Each step
collects explicit result IDs and commits outgoing mail, wake intents
and node state together. Keep the supervisor binding pinned and the
human acceptance step separate. Missions use existing mailboxes and
never create or kill terminals.

operations.py samples local and mailbox data separately with short read
transactions. The native Ctrl-P panel adds the picker's terminal snapshot,
runs database work outside the event loop and never polls on redraw.

runners.py handles interrupt and termination signals for all foreground
runners. Use per-service advisory locks, independent of the short tick
locks. runner_health.py checks those locks without sending RPC. A multi-
recipient wake tick takes one lazy live-terminal snapshot. For a missing
address, it uses the same individual lookup as a single-recipient tick.
A failed lookup leaves the notice queued. Preserve the final
per-recipient state and creation-time verification inside send.

## Team operations and setup

The mailbox transaction supplies identity and team membership for
team_api. Artifacts keep versioned text in that transaction. Missions
advance through explicit supervisor steps using mailbox requests and
results. Review stays with the operator. See [Teams](teams.md).
Operations reads snapshots on demand. Runner ownership is checked with
local locks. The bridge does not start runners or advance missions.

Setup uses the same user config path and profile parser as launch.
It publishes completed templates with a no-clobber hard link in the
configuration directory. Checks resolve executables without executing
agent commands or contacting Core.

## Package boundaries

The deployable tree stays under `bin/` so a copied installation works
without pip. Python modules under `agent_panes` use explicit package
imports. CLI and API adapters coordinate agents, attention, communication
and automation. Bridge services own tmux session state. Integrations
contain the Herdr, tmux and workspace protocols. Forge retains its
provider package. Terminal views live under ui. Storage owns local
ledgers. Shared errors and formatting are independent of entry points.

The loader hashes relative paths and contents recursively, including
nested providers, before deciding whether to reuse the current bridge.

### Public command routing

`cli/routes.py` selects the CLI adapter and reserves profile names.
`api/registry.py` publishes field schemas and resolves domain handlers
after validation. MCP reads the same schema and uses separate explicit
read and opt-in sets. New methods default to no MCP exposure. Human
acceptance, runner controls and operator snapshots stay private.

### Bridge ownership

`bridge/server.py` constructs shared state and owns worker teardown.
`events.py` applies Core updates and clears stale state on disconnect.
`requests.py` owns the lifecycle of each IPC request, including long
polls and subscriptions. `navigation.py` serializes focus changes per
bridge. Pane registration remains in `views.py`. Keep the Core event
stream independent of request and response traffic.

### Ledger migrations

`storage/task_store.py` opens the route-specific database, runs migrations
and returns a task repository with lock and audit helpers. Mail and
automation have separate revision sequences. SQLite user_version stays
at 1 for compatibility with the earlier additive format. The first
migration fills missing optional tables on existing installations.
Read-only opens of a current ledger skip the migration write lock.

Append immutable statement tuples to `storage/migrations.py` for additive
changes. Each upgrade rechecks the revision under BEGIN IMMEDIATE and
commits data and revision together. Never call executescript inside the
transaction. An incompatible schema must also bump user_version to
prevent older clients from writing. Test downgrade refusal and recovery
with the historic SQL fixtures before shipping.

### Terminal components

`ui/components` provides the screen driver, sanitized ANSI clipping,
Unicode width, wrapping and padding. Native dashboards get selection
and accent colors from `ui/theme.py`. Use `Panel.visible_options` for
list navigation and `Panel.detail_page` for scrollable content. The
shared panel owns header, hint and keyboard footer placement. Inbox
actions are shared by native and fallback pickers.

## Agent directory and gateway

The [agent card decision](decisions/002-agent-cards.md) describes the
trust boundary. `agents/directory.py` joins profile metadata with a Core
snapshot and mailbox bindings. `api/card_api.py` resolves skill requests
inside the caller's mailbox transaction. The picker reads its existing
bridge snapshot and loads card metadata outside the redraw loop.

Only `hr agent serve` loads the optional SDK. `agents/gateway.py` owns the
loopback transport and in-memory task state. `agents/gateway_mail.py`
checks the pinned recipient and delivers pull-only requests through the
local ledger. No gateway process starts with the bridge.

## Interactive settings

The dashboard and operator CLI share the settings panel, terminal controls
and validation. Files under settings own optimistic, serialized writes.
Profile edits verify the whole TOML document before replacing it. The
tmux loader reads saved overrides once at startup. The editor checks
prefix key ownership before changing shortcuts. No polling loop watches
configuration.

Mailbox actions resolve the Core terminal before acquiring the wake lock,
then compare the displayed identity in the write transaction. Confirmed
relaunch carries the previous binding in the one-use launch reservation.
The new terminal claims it atomically, including wake cleanup. A failed
reservation or a rejected transfer keeps the previous binding.

For interactive provider resumes, agents/resume.py joins one Core
terminal.list snapshot including finished terminals to the local ledger
by address and creation time. Provider and directory filter suggestions
only. A live selection rechecks the binding and terminal before attaching.
A finished selection reuses profile authorization after operator confirmation.
The provider owns the conversation picker. No transcript is inspected.

## Conditional watchers

`automation/watchers/config.py` reads trusted operator configuration.
The foreground runner uses the existing runner lock and tick loop.
Per-watcher locks serialize checks, ingestion and control changes.
Reserve the next due time before launching. Script checks run under
the operator with repository guard accounting outside Core. The script
returns data only and cannot select a recipient through its output.

`delivery.py` plans from durable fingerprints, looks up Core only for
potential mail, then recalculates in a single mail write transaction.
That transaction pins named recipients, authorizes delivery and commits
the event changes, mail, optional wake and audit record together.
Revision 2 of the mail ledger keeps this atomic across restarts. A check
interrupted before delivery consumes its scheduled slot. A source must
repeat outstanding alerts to retry. No script runs on the bridge or
dashboard paint path.

## Runtime capability discovery and receipts

Only an explicit doctor diagnostics request asks a ready bridge to probe
Core. A separate bounded RPC connection inspects hello and, if advertised,
rpc.discover. The probe shares the terminal.send contract parser with the
upstream tracker. It retains no server identity or terminal data. Ordinary
diagnostics and event subscriptions do no extra RPC work. Discovery has
no authority to relax send guards.

Request receipts use the existing participant-scoped message.status
transaction and one indexed wake lookup. Submission uses the timestamp
of the terminal submitted state. Acknowledgment and result times come
from the actual request and result rows. No new ledger writes or polling.
