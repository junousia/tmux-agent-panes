# Cohesion · product and architecture audit

[Wiki](index.md) · [Roadmap](roadmap.md) · [Engineering checks](../engineering-backlog.md)

## Simplification review

**v0.55.0.** Prioritize launching, observing, coordinating
and automating terminal agents. Apply the [extension checklist](../development.md)
before adding a new workflow. The original audit below records earlier versions.

- Agents, Attention and the inbox share the native terminal UI. Remove
  `@agent-panes-ui` from dotfiles. Existing values are ignored. Close old
  pickers before upgrading and reload the plugin. An incompatible bridge
  needs a restart. Workspaces still calls `preview-agent` and uses its own fzf.
- Keep `picker-live` (list subscription) distinct from `preview-live`
  (periodic terminal capture). Both have a visible effect on slower hosts.
  Keep status-line notifications for tmux without floating panes.
- Ctrl-O offers seven destinations plus Worktrees when available. Navigation
  stays on direct keys. Delegate sends prompts, Conversations tracks replies,
  and Automation runs saved commands. Ctrl-B exposes selected-agent settings.
  No mailbox, wake or runner policy changes.
- Start at `hr doctor` for system health. Ctrl-P opens the Health overview.
  `hr health`, `hr ops` and `hr capabilities` have one canonical help page
  each. Earlier `hr agent` spellings remain accepted. Keep `hr list` for
  tmux and `hr agent list` for headless Core access.
- Retire the HTTP listener, mission supervisor and artifact store. Preserve
  local cards, explicit delegation, mailbox history and the original schema.
  See [migration and export](../teams.md#upgrade-guide). These are
  intentional removals from the pre-1.0 API. The old CLI names stay reserved
  so stale scripts never fall through to a program launch.
- Require the v0.52 bridge capability set for live dashboards and view
  requests. Keep graceful build handoff. Drop legacy snapshot negotiation,
  process-tree guessing and the old picker long poll. Workspaces still
  uses its independent cursor. Preserve direct launches when the bridge is
  absent or the caller uses a different Core route.

### Automation review

Keep the four opt-in services. Schedules launch approved commands, triggers
consume Core and forge events, watchers filter observations, and wakes send
fixed notices. Their inputs and retry rules differ. Starting a combined
daemon would couple their lifetimes and grant unrelated capabilities.
Use one runner inventory for health and lock location. The shared lifecycle
now owns trigger locking as well as periodic workers. Keep operator checks
before opening the trigger ledger. JSON clients can invoke only advertised
methods. Long-running CLI loops stay outside the dispatcher.

Keep saved-command workflows for dependency ordering and explicit task
reservations. Human delegation uses a pinned mailbox request and result.
Neither needs a second supervisor. For durable shared documents send a
repository, commit and path. Keep historical export separate from runtime
permissions and data migrations.

## Original audit

**Recommendation, 26 December 2026.** Pause expansion until an operator
can launch, find, connect and recover agents without losing configuration
or guessing whether work happened. Keep the foreground tmux workflow.
Use 1.0 as a quality target. No release date or API stability commitment
is implied.

This review covers v0.52.0 plus the v0.53.0 completed-turn and
result wake changes. Both blockers below concern that working tree.
The observations come from isolated tmux, Core and SQLite runs and code
inspection. The navigation proposals still need first-time user testing.

## Two release blockers · fixed in v0.53.0

The reproductions below describe the pre-fix working tree. Passive views
now use read-only storage. Existing installations use an
[explicit operator upgrade](../messaging.md#upgrading-an-existing-mailbox).
Wake settings now show result consent, reject stale route edits and report
both cancellations. See the [regression tests](../../tests/integration/test_settings.py).

### 1. Looking at Agents can lock out older clients

**Reproduced.** Open a disposable revision 2 mailbox with no agents
running. Press Prefix + A. The revision changes to 3 before a mailbox
action. A client supporting only revision 2 now rejects the database.
This matters on machines where a long-running runner and an updated
plugin share state. The upgrade is additive, but rolling back the plugin
alone cannot restore compatibility.

[Agents](../../bin/agent_panes/ui/dashboard/agents.py) loads cards on
entry. [Directory lookup](../../bin/agent_panes/agents/directory.py)
opens the [ledger](../../bin/agent_panes/storage/task_store.py), which
migrates on open. The [card loader](../../bin/agent_panes/ui/panels/card_panel.py)
can also turn a storage error into what looks like an empty card list.

**Change first.** Give passive views a read-only storage path. Let the
terminal list work when cards are unavailable. Explain incompatible
storage in the affected view. Audit resume, diagnostics and runner startup
for the same side effect. Keep migrations centralized and surface the
shared-client impact before upgrading. No second database or dual writes.

**Pass when** opening Agents on a fresh install creates no mail database,
a revision 2 fixture stays usable by the old reader, and a deliberate
upgrade preserves mail and routes. Exercise a failed upgrade and rollback.
Keep the existing migration fixtures in [contract tests](../../tests/contract/test_migrations.py).

### 2. Saving unchanged settings can suppress the answer

**Reproduced.** Bind two disposable terminals as lead and worker.
Set lead to approval with `--allow-results`. From lead, request work from
worker with `--wake-on-result`. Verify `receipt.result_wake_state` is
`awaiting_result`. Open **hr setup → Wake-ups → lead**, press Ctrl-S
and confirm without editing. The editor reported zero cancelled notices.
The permission became false and the reservation disappeared. Worker
returned a valid result. It stayed in the mailbox and no wake was queued.

The [form](../../bin/agent_panes/ui/panels/mail_editor.py) reconstructs
four fields. [Route configuration](../../bin/agent_panes/communication/wake_policy.py)
treats omitted consent as false. Pending subscriptions are separate from
queued notices, so the cancellation count misses them.

**Change next.** Load the complete policy into the editor. Show result
permission and preserve it on unrelated edits. Check the original route
as well as the terminal identity when saving. Explain the effect of explicit
revocation on both outstanding requests and queued notices. Preserve the
CLI's explicit authorization boundary.

**Pass when** a CLI-created route survives a no-op save and a quiet-hours
edit with the subscription intact. A stale editor cannot overwrite another
operator's change. Explicit revocation prevents delivery and reports its
effect. Exercise both `hr setup` and the selected-agent settings path.

## Local integration pass

These changes are in v0.53.0. The table below records the original audit.

- The quick start, CLI help and action menu lead with pane navigation.
- Selected agent settings connect profiles, mailbox binding, permissions
  and wake routes. Role choices explain delegation limits.
- Conversations selects a single wake by message ID, including delegated
  requests. Approval queues a notice. Only a result closes the request.
- Automation connects schedules to triggers, workflows, watchers and runner
  status. Operations and Settings use the same runner inventory as Health.
- Resume explains the consequences of attaching and transferring before selection.

Isolated tmux checks cover launching, detaching and splitting the same
terminal at 80 and 120 columns, binding from Wake-ups at 80 columns and browsing
the runner inventory at 120 columns. A nested request test checks that
approving and cancelling the child leaves the parent pending. These checks
do not establish first-time discoverability or performance on the slower host.

## Follow-up in v0.54.0

Ctrl-O filters action names, shortcuts and explanations separately from
agent search. Ctrl-B on a card opens mailbox controls for the displayed
terminal. The editor checks the address and creation time again and offers
no alternative target if the terminal has gone away. Binding leaves manual
delivery in place. Observe whether a new user can find the delivery options
and explain what each choice does before enabling a runner.

Operations links directly to cards, conversations and scheduled work.
Esc refreshes the parent record by identity. Test with reordered rows,
a replaced schedule and a cancelled wake alongside a pending request.

Ctrl-F from a bound card filters conversations by participation before
the 100-thread limit. The card view reads the binding and messages in
one snapshot. It shows full delegation context and limits decisions to
wakes for the card’s mailbox. Keep the global operator view independent.

The recovery checks now include an exited requester and a blocked agent
in the same batch. The live list omits finished terminals. Confirm missing
addresses individually before cancelling a notice. A failed lookup keeps
mail queued. Conversations and Operations share the recorded explanation.

## Follow the work from the pane

| User goal | What works today | Friction and smallest change to test |
| --- | --- | --- |
| Start one agent | `hr claude` keeps the pane. Ctrl-Backslash detaches. | The README places the quick start after headless automation. Help opens with attention commands. Lead both with launch, detach, return and help. |
| Find and focus | Prefix + A, Enter, Ctrl-S and the Workspaces picker already share terminal identity. | Keep these gestures. Keep Ctrl-O for secondary actions. Put focus, split and preview first, then actions for the selection, then server-wide tools. |
| See what needs me | The monitor, toasts and attention inbox can point at the same blocked terminal. | Use “Needs input” for human attention. Label `hr inbox` as attention and `hr message inbox` as mail. Acknowledging one must never acknowledge the other. |
| Connect a teammate | A profile launches and binds a name. A plain launch can be bound later. | With two live unbound agents, Wake-ups said “No agents available”. Explain “No mailboxes connected” and return to the existing bind flow with the selection intact. |
| Delegate and get an answer | A named request can wake its requester after an explicit result. | Generated profiles default to worker, which can delegate an existing request but cannot originate a root request. Show the effective role and reason before sending. Skill routing and named requests offer different options. Explain that difference. |
| Understand a stalled conversation | Ctrl-F shows threads. Ctrl-P shows operations. The CLI exposes delivery details. | The thread only explains one hold reason and offers approval on the root. Show who acts next, the precise hold and the existing action for the relevant request or result. Keep text out of terminal notifications. |
| Run a recurring check | Watchers filter alerts before creating mail. Dry runs and separate runners already exist. | A saved check can be stopped. In the audit `hr health` reported the watcher runner while `hr ops` omitted it. Reuse one runner inventory and distinguish configured, running and last outcome. |
| Recover a session | Enter reattaches a live terminal. Provider resume can offer a mailbox transfer. | Explain what survives before choosing. Reattach keeps the running terminal. Provider resume restores provider history. Transfer moves mailbox access and clears routes. Never silently reauthorize delivery. |

## Reduce the number of decisions

The audited checkout has 32 named top-level command routes, 80 API
methods, 16 base Agents actions and 10 standalone settings categories.
These counts measure surface area, not difficulty. For example, an
existing agent can be connected from several menus, yet the empty
Wake-ups page suggests launching another one.

| Keep visible | Consolidate in existing views | Keep available on demand |
| --- | --- | --- |
| Launch, focus, split, detach, return, needs input | Profile, display name, card, mailbox and permissions under the selected agent, with separate meanings | Card exchange, MCP, A2A, raw API and machine reference |
| Requests, results and the next responsible party for connected agents | Conversations for individual work, Operations for cross-agent failures and runner state | Missions, artifacts, explicit acceptance and team administration |
| Workspace and branch context | GitHub and GitLab review, jobs, CI and logs under Git & CI | Forge policies, automatic investigations and event triggers |
| The current action and its consequence | Tasks, schedules, workflows, conditional watchers and repository limits under automation | Runner commands, detailed audit records, diagnostic counters and advanced configuration |

Keep existing shortcuts, command aliases, API v1 and independent plugin
installation. Do not remove capabilities based on menu size alone. Defer
new presets, another launch syntax, a supervision daemon, portable bundles
and another dashboard. Reconsider them only after a concrete journey
still fails with the existing controls.

## Architecture boundaries worth protecting

- **Terminal and view.** Core owns the process. Native attachment owns
  interactive I/O. The bridge coordinates tmux views. Keep Workspaces
  optional and preserve session-aware pane targeting. Avoid new polling.
- **Identity and authority.** Use the existing terminal address and
  creation time pin. A label, skill or provider conversation cannot grant
  mailbox access. Keep the [role checks](../../bin/agent_panes/communication/teams.py)
  and operator-only decisions in the domain layer.
- **Delivery and display.** Derive explanations from the same route,
  receipt, terminal and runner observations across CLI and panels. A
  submitted notice, an acknowledged request, a completed model turn and
  a final result are separate events. Preserve uncertainty across restart.
- **Lifetime.** Keep [runners](../../bin/agent_panes/automation/runners.py)
  independent from tmux. A bridge restart must neither start automation
  nor duplicate a billable turn. Reuse the runner checks in
  [health](../../bin/agent_panes/automation/runner_health.py) and
  [operations](../../bin/agent_panes/automation/operations.py).
- **Safety.** Keep unguarded completed-turn input explicitly opt-in.
  Foreground checks cannot close the race with a shell or draft.
  Continue the [upstream review](upstream-dependencies.md).

## Order of work and acceptance

1. **Protect existing state · verified locally.** Prefix + A left a fresh
   installation without a mail file. Viewing a card preserved a revision
   2 fixture byte for byte. Both settings entry points retained consent.
   Keep the regression tests as release checks.
2. **Make solo use obvious.** Reorder help, quick start and the action
   menu. At 80 and 120 columns, observe a new user launch an agent,
   detach, find it and open the same terminal in a split without a guide.
3. **Connect two agents.** Use existing settings and Conversations. Have
   an operator start with two plain agents, connect them, see why a wake
   is held, approve one request and verify a dependent three-round result.
   Repeat with a stopped runner, a blocked agent and an exited requester.
4. **Make recovery predictable.** Compare diagnostics, Operations and
   the affected screen for one stopped watcher and one interrupted send.
   Verify no replay or silent mailbox transfer. Repeat the
   [low-power measurements](../engineering-backlog.md) before adding live updates.

Record wrong turns, interventions, lost settings and incorrect conclusions
about completion. Test with fresh and existing profiles. Use disposable
state and separate tmux and Core servers. A passing integration suite
does not establish that a first-time user can find the right action.

**Baseline rerun.** Six isolated scenarios passed during this review, covering
foreground launch, same-terminal split, Workspaces launch and resume,
bridge restart with attachment retained, live attention inbox through
restart and three-round request/result delivery. The earlier
[mixed-client exercise](testing-findings.md) used preconfigured tools,
permissions and explicit instructions. It demonstrated transport, leaving
unaided setup to test.
