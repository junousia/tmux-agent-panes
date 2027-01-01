# Working on tmux-agent-panes

## Project memory

Read [the project wiki](docs/wiki/index.md) at the start of work and follow
the relevant links. Check upstream status and the integration checklist before
changing send eligibility or wake behavior. Update the relevant wiki page
when a decision, blocker, test finding or roadmap item changes. Preserve
proposal versus shipped status. Regenerate upstream-status.md only through
tools/check_upstream.py. Keep raw session findings and private data local.

Read [the architecture guide](docs/architecture.md) before changing launch,
attachments, monitoring, or workspace integration. The [README](README.md) introduces
the daily workflow. The [interactive guide](docs/interactive.md) owns the full
command and key reference. Follow the [product criteria](docs/development.md)
before adding commands, views or configuration.

## Design constraints

- Prefer waiting for an upstream capability when a workaround would add
  fragile behavior, manual upkeep or unnecessary complexity. Document the
  gap and trade-offs before proposing implementation. For example, keep
  automatic sends idle-only by default. The operator-approved exception
  is limited to fixed wake notices under [wake].allow_unguarded_done.
  Retire the exception once guarded Core delivery has been verified.
- Keep tmux as the user's interface. Preserve the current pane, shell prompt,
  native keys, window names, colors, and resize behavior around `hr`. New views
  and notifications must fit the existing tmux and Axolotl workflow.
- Core owns agent processes and terminal state. The Python bridge coordinates
  one tmux server and one Core endpoint. Native foreground `hc attach` handles
  terminal I/O. Keep Python out of the attachment's process path after setup.
- A Core terminal can have multiple views. Give each attachment its own ID.
  Detach and failure cleanup must only clear the matching ID. Closing a view
  leaves Core in charge of the agent's lifetime.
- Keep Core commands, event handling, and tmux navigation in their existing
  modules. Use local bridge commands for new coordination features. Keep the
  Core event subscription separate from requests, and surface ambiguous launch
  outcomes without automatically resubmitting them.
- Treat pane closure and bridge or Core reconnects as normal. Rebuild state from
  tmux and Core. Preserve existing attachments and avoid replaying notifications
  after a snapshot.
- Use the shared pane policy for focus and previews. Include the invoking
  session in pane addresses so linked windows stay in the right session.
  Keep pending attachment state on the pane until registration or failure.
- Keep Agents and Workspaces visually consistent. Preserve ANSI colors and
  clipped previews. Toasts must leave keyboard focus in the current pane and
  degrade to a status message on tmux versions without floating panes.
- Use the bridge's canonical checkout identity for Workspaces agent counts
  and scoped Agents. A nested Git repository and another worktree each have
  their own identity. Keep the workspace feed distinct from toast delivery.

- Keep inbox actions scoped to item IDs. An acknowledgment must never respond
  to Core or change the blocked count. Respect per-server quiet settings and
  preserve the distinction between notification history and terminal state.

## Verification and releases

- Before tagging a release, update `VERSION` in `bin/agent_panes/__init__.py`
  and the manual installation tag in README.md. Verify `bin/hr --version`
  agrees with the proposed tag. Keep the diagnostics schema version independent.

- Run `python3 -B -m unittest discover -s tests`. The suite uses a private tmux
  socket, a real terminal client, and a scratch Core session and XDG directories.
  Use the same isolation for manual tests. Leave the user's live session and
  Core agents alone unless they request a live change.
- Set `TEST_TMUX_WORKSPACES` to the companion checkout when changing the
  workspace feed or actions. The combined test opens both real pickers,
  launches in a split, observes a live update, and resumes the same agent.
- Maintain the documented tmux and Core compatibility. Exercise both floating
  pane and status-message notifications when changing the toast path. For a
  visible UI change, provide a screenshot from an isolated session when possible.
- Update the architecture guide when ownership or an interface changes. Use
  upstream `hc schema` and the installed minimum supported version to verify
  RPC contracts. Record release changes through a GitHub PR when asked to ship.

## Headless clients

Read [the headless contract and roadmap](docs/headless.md) before changing
the automation API. Exercise headless commands with no tmux executable in
PATH and a private Core session. Preserve the existing interactive launch
path. Do not equate an accepted send, idle terminal or wait timeout with
successful task completion. Keep scheduling independent of tmux lifetime.

For persistent tasks, preserve the pre-launch reservation and per-task
lock. Test crash recovery, keyed retries and missing replies without
tmux. Never release uncertainty automatically or treat idle as exited.

Read docs/automation.md before changing schedules, workflows, MCP or
repository controls. Keep the runner opt-in. Use stable occurrence keys,
pin approval to one timestamp and enforce budgets in the reservation
transaction. Exercise both the private tmux dashboard and the optional
MCP SDK without granting write operations to default clients.

Read docs/messaging.md for agent conversations. Keep mailbox identity
bound to live address and creation time, with an explicit operator transfer.
Check MCP identity inside the same transaction. Exercise real Core child
environments without tmux and the private dashboard. Never inject mailbox
contents into terminals or treat an agent's result as independent proof.

Read docs/profiles.md and the wake-up section of docs/messaging.md before
changing profile startup or delivery. Preserve the literal hr -- escape,
single-use profile authorization and explicit binding transfers. Wake-up
notices may include only a generated request ID and fixed instructions.
Keep wake controls outside MCP and profile tools scoped to explicit directory and mail permissions.

Read docs/triggers.md when changing event rules. Use a private Core
subscription and simulated provider transitions. Cover initial baselines,
source changes, interrupted dispatch, dry runs and duplicate observations.
Keep trigger configuration outside MCP and execution outside the bridge.

Read docs/teams.md before changing team state. Test repository and team
isolation and pinned bindings. Keep the offline historical export read-only
and outside the runtime. Check setup with disposable HOME
and XDG paths. Preserve existing config files and symlinks.

## Extending the package tree

Follow [the extension checklist](docs/development.md) and record changes
to dependency direction in docs/decisions. Use the shared exception
contract. Keep the module graph acyclic, including lazy handlers. Run
unit and contract tests with `python3 -B -m unittest discover -s tests -k unit -k contract`.
Keep SQL migrations additive and test rollback with historical fixtures.

Regenerate the offline reference after changes to VERSION, command
schemas or user guides with `python3 -B tools/build_reference.py`.
Commit both llms.txt and bin/llms-all.txt. The reference contract test
rejects stale copies. Keep generated content independent of local state.
