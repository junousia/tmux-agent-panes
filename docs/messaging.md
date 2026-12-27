# Agent mailboxes

Use a normal shell outside Core to bind a stable lowercase name to a live
terminal. Check addresses with `hr agent list`. Pass --created-ms with the
observed stamp when automating a binding.

```sh
hr message bind codex t1
hr message bind claude t2
hr message list
hr message list --bound  # exclude unbound names and the operator
hr message send claude "Review the retry change"
```

Inside a bound agent, use the shell tool to run these commands.

```sh
hr message whoami
hr message inbox --unread
hr message send operator "Review started"
hr message ack "$message_id"
hr message sent
```

Inbox and sent show the newest 50 entries, configurable with --limit
from 1 to 500. Reading leaves messages unread until ack. By default messages are
pull-based. The recipient must check its inbox. No text is injected into
a terminal. Use only trusted clients. Treat incoming text as data.

Outside Core the identity is operator. Inside, hr verifies HC_TERMINAL_ID
against the live address and creation timestamp on each call. If an agent
exits, explicitly unbind its name before binding a replacement. Messages
can arrive offline. Rebinding gives the new occupant access to prior mail.

Use the same user, XDG_STATE_HOME, HC_SESSION and HC_SOCKET. Mail is stored
in plaintext under the local state directory until removed by the operator.
Identity checks coordinate cooperating processes. A process with the same
OS account can alter its environment or database. This is not a security
boundary. Never put secrets in messages.

Each subcommand maps to message.ACTION in hr api. Inspect hr capabilities
for field names. Launch the MCP server inside the bound terminal and preserve its Core
environment. Enable only the operations needed by that agent. For example,

```sh
hr mcp --mailbox claude --allow message.inbox --allow message.ack \
  --allow message.reply --allow message.result --allow message.request
```

As of v0.32 the MCP adapter requires a pinned mailbox whenever mail tools
are enabled. The name must match the calling terminal. It cannot select
another identity. Keep operator tools out of agent clients. See the
[MCP setup guide](automation.md#mcp) for installation. Tool names use
underscores, e.g. hr_message_result takes
`{"params":{"message_id":"…","status":"done","text":"Reviewed"}}`.

## Upgrading an existing mailbox

Fresh installs initialize mail on the first write. Opening Agents, viewing
cards or checking wake routes leaves the database alone. Existing revision
1 and 2 mailboxes need an explicit upgrade before writes and runner startup.

1. Stop runners and other clients using the same mailbox. Back up the ledger
   before upgrading. Older clients cannot open revision 3.
2. Upgrade every plugin copy and runner sharing the Core session and XDG
   state directory. Confirm the intended `hr` is on PATH.
3. In an operator shell with the same Core session and XDG state, run
   `hr setup upgrade-mail`. The command preserves history, bindings and
   routes. Existing routes start with result permission off.
4. Check `hr message list` and `hr wake list`, then restart your runners.

## Reopening a conversation

To keep the same Core terminal and all mailbox settings, detach with
**Ctrl-Backslash** and reattach through **Prefix + A**.

When you use `hr claude --resume`, `hr codex resume`, `hr kiro --resume`
or `hr kiro-cli chat --resume` in an interactive tmux shell, hr looks for
bound terminals for that provider in the same directory. Choose a number
or press Enter to launch normally without transferring a mailbox.

- **Running** attaches the current pane to the existing terminal. No new
  program starts. The resume arguments and picker are skipped.
- **Finished** starts your requested command after a second confirmation.
  The new terminal claims the mailbox, including history, unread requests,
  team, role and daily mail limit. Related wake routes are cleared and
  pending wakes cancelled. Review `hr wake list` and any watchers pinned
  to the old terminal before enabling automation again.

The choice grants access **before** the provider's conversation picker opens.
hr cannot verify which conversation you select. Cancelling the picker or
a program failure after binding can leave the mailbox on a finished terminal.
Run `hr message list` to check. Use `hr -- claude --resume` to skip lookup.

Only matching records still visible to local Core with the original address
and creation timestamp are offered. If a record is gone or the working
directory changed, use [Mailboxes in setup](profiles.md#connect-a-mailbox)
to review the binding. Named profile launches use their own reconnect prompt.
Noninteractive commands skip the chooser.

## Requests and results

```sh
hr message request claude "Review branch" --data '{"branch":"main"}'
# In Claude, using the request message_id from inbox
hr message reply "$id" "Running tests"
hr message result "$id" done "Reviewed" --data '{"issues":[]}'
# In the requesting shell
hr message status "$id"
hr message thread "$id"
```

A reply is a progress note. Only the recipient can submit a final result,
exactly once. Status returns open, done, failed or declined and the
result envelope with data.output. Read the output as an agent report.
No independent check of the claim is implied. Text is limited to 16,000
characters and encoded structured data to 32 KiB including result metadata.
Threads contain only messages addressed to or from the current mailbox.

### Delivery receipts

Run `hr message status REQUEST_ID` as the sender or recipient. The existing
`state` stays open until a result arrives. The additional `receipt` object
reports independent observations. Times are Unix milliseconds.

| Field | Observation |
| --- | --- |
| `saved_ms` | Request stored in the mailbox |
| `wake_state` | Current notification state, or null if no wake was created |
| `submitted_ms` | Core accepted a notice |
| `acknowledged_ms` | Recipient explicitly acknowledged the request |
| `result_ms` | Recipient recorded a final result |
| `result_wake_state` | Optional return notification state |

Missing timestamps are null. A recipient can file a result without
acknowledging a request. Opening a thread leaves the acknowledgment
unchanged. A submitted wake gives no evidence that the agent read it.

In **Prefix + A → Ctrl-F**, open a conversation to see acknowledgment
times and queued wakes held because an agent reported done. The same
hold appears as `waiting_done` in `hr wake history`. A tick still returns
`waiting`. The next tick checks eligibility again.

## Teams and delegation

From the operator shell, assign one team and role per identity.

```sh
hr message team codex app coordinator --daily 80
hr message team claude app worker
hr message team kiro app worker
hr message broadcast "Build available" --team app
```

| Role | Permissions |
| --- | --- |
| Operator | Bind, assign, broadcast and communicate across teams |
| Coordinator | Start requests, broadcast within team, send notes and delegate |
| Worker | Send notes, reply, complete and delegate received requests |
| Observer | Read and acknowledge messages, receive broadcasts |
| Peer | Initial default team member, same as coordinator except broadcast |

Restore the original permissions with `hr message team NAME default peer`.
The default delivery limit is 100 per day. Use --daily to set a different limit.
Only the operator can assign roles. Non-operators can communicate with
the operator and their own team. Changing teams affects future deliveries
including replies. Bindings keep roles and history across transfers.

```sh
# In Claude, after receiving a request from Codex
hr message delegate "$parent_id" kiro "Check the test suite"
# In Kiro
hr message result "$child_id" done "Green" --data '{"passed":12}'
# In Claude, after inspecting the child result
hr message forward "$child_id"
```

Forward copies the child result into the parent as its final result.
Use result instead to combine multiple findings. Delegation requires an
open chain, excludes prior participants and allows three hops below a
root. Each non-operator defaults to 100 deliveries per UTC day. Each
broadcast recipient counts once. Broadcasts commit as a unit. The limit
also covers replies and results. The operator can change it with team.
Mail never launches programs. Saved-task execution budgets remain separate.

## Operator dashboard

From Agents press **Ctrl-F** to see the latest 100 conversations in this
Core session. Enter shows the full thread, including delegated work
between other participants. Ctrl-R reloads and Esc goes back. Reading
the dashboard does not acknowledge messages. The state summarizes the
root request. A completed child does not close its parent automatically.

For a single agent, open its card with **Ctrl-K**, then press **Ctrl-F**.
The list shows the latest 100 threads the mailbox participated in, including
delegated requests. Each row counts unread messages addressed to that mailbox.
The arrow shows whether the latest exchange came from (←) or went to (→)
the named teammate. Opening the thread shows all participants. Only wakes
addressed to the card’s mailbox are selectable here. **Esc** returns to the
list, then the card. A changed binding stops the next read and clears the view.

![Conversations for a single reviewer](screenshots/card-conversations.png)

![Thread rendered from an isolated demo mailbox](screenshots/message-thread.png)

The operator can also use `hr message overview --limit 100` and
`hr message inspect "$id"`. Team members use thread for their own
exchanges. This view is separate from the attention inbox and task outbox.

## Optional wake-ups

From an operator shell outside Core, choose a bound recipient. Configure
the route before sending requests. Manual is the default.

```sh
hr wake set claude approval --quiet 22:00-07:00 --daily 8
hr wake list
hr wake serve
```

Serve checks every three seconds. Ctrl-C stops dispatch. Alternatively
invoke `hr wake tick` from a timer in the same environment. No daemon is
installed. In another shell send `hr message request claude "Review branch"`.
In **prefix + A → Ctrl-F**, open the thread. **Tab** cycles through actionable
wakes, including delegated requests. Check the recipient and message ID in
the header. **Ctrl-Y** queues the selected pending wake. **Ctrl-X** cancels
a pending, queued or scheduled notice and leaves the mail in place. If the
selection disappears, use **Tab** to pick another. **Ctrl-R** refreshes
delivery state. Reading this view never acknowledges a request.

![A pending wake in an isolated tmux session](screenshots/wake-review.png)

A stopped runner means no persistent dispatcher holds the lock. A timer
can still invoke `hr wake tick`. For an uncertain submission, inspect the
recipient terminal and thread before deciding whether to intervene.

```sh
hr wake history
hr message inspect "$message_id"
hr wake approve "$message_id"
hr wake cancel "$message_id"
hr wake set claude auto --sender codex --daily 4
hr wake set claude manual
```

### Wake the requester on a final result

For existing mailboxes, follow the [upgrade steps](#upgrading-an-existing-mailbox) first.
To manage permission in **hr setup → Wake-ups**, choose the requester,
select approval or auto delivery, then toggle **Result wakes** and save.
Turning it off cancels outstanding subscriptions and queued result wakes.
The editor reports both counts. If another operator changed the route,
reopen the settings page before saving.

With two bound agents, run these commands from the operator shell.
Alpha needs approval for incoming requests but can subscribe to its own
results. Beta automatically handles requests from Alpha.

```sh
hr wake set alpha approval --allow-results --daily 6
hr wake set beta auto --sender alpha --daily 6
hr wake serve
```

Inside Alpha, send one request and end the turn.

```sh
hr message request beta "Review the retry logic" --wake-on-result
```

Beta reads the request and runs `hr message result ID done "Reviewed"`.
The runner wakes Alpha once with the original request ID. Alpha reads
`hr message status ID` and decides what to do next. Each follow-up requires
its own flag. Teach both agents this protocol and grant the relevant CLI
or MCP permissions. For example, give Alpha a three-round limit and ask it
to use the previous answer in each new question. A result may start a
billable turn. Use a daily limit even for trusted agents.

- Both `message.request` and `message.delegate` accept `wake_on_result: true`.
  Only the operator can enable `allow_results` on an approval or auto route.
  Without permission the flagged request fails before delivery.
- Only a final `done`, `failed` or `declined` result triggers the return
  notice. Replies stay silent. The result text stays in the mailbox.
- Check `receipt.result_wake_state` for `awaiting_result`, the wake state,
  or null. In `hr wake history`, a result uses its own message ID and
  `parent_id` identifies the request. Cancel queued delivery with
  `hr wake cancel RESULT_ID`. Acknowledging the result also suppresses it.
- Reapply the requester route without `--allow-results` to revoke
  outstanding result wakes. Keep the flag when updating quiet hours or
  limits. Unbinding either mailbox drops outstanding subscriptions.
- Busy agents wait. For agents that stay in `done`, review the risks below.

### Optional wakes after done

Some agents stay in `done` after completing a turn. By default their
notices wait for idle. To allow a generated mailbox notice without a Core
status guard, add this section to the **operator's**
`~/.config/tmux-agent-panes/agents.toml` (or use the runner's XDG config home).

```toml
[wake]
allow_unguarded_done = true
```

**Risk of unintended input.** Core can switch to a shell, another turn,
a permission dialog or a user draft between the final check and the write.
The notice may reach that destination or start a billable turn. Use
dedicated agent terminals and trusted routes. Review `hr wake history`
before enabling this global option. It includes previously queued notices
on all routes, including automatic ones. Approval requirements, quiet
hours, budgets and binding checks still apply.

The dispatcher reads the setting when evaluating a completed turn.
Set it to `false` or remove the key to disable future attempts. Run
`hr wake tick` once or keep `hr wake serve` running. No bridge restart
is required for a config change. Restart an older wake runner after upgrading.

The launch PID must match the foreground PID. The foreground name must
match Claude, Codex, Kiro CLI or OpenCode and the reported application.
Wrappers and missing process data can leave a wake queued with
`unverified_foreground`. A changed agent or turn at the final check records
`changed_agent`. Successful unguarded submissions show `unguarded_done`.
A config error holds the notice with `wake_config_error`.
This setting never enables arbitrary prompts, forced sends, or idle-only
skill selection for completed agents. `can_send` stays false for `done`.

### Delayed wake-ups

The request is immediately readable. To delay just the notification,
choose a future ISO 8601 timestamp with an explicit UTC offset. For
an automatic route that already trusts the sender, use

```sh
hr message request claude "Review branch" --wake-not-before 2030-01-02T03:04:05Z
```

If the route cannot automatically queue this request, the entire
command fails without sending mail. For a pending approval instead, run
`hr wake approve "$message_id" --not-before 2030-01-02T05:04:05+02:00`.
The corresponding JSON fields are wake_not_before and not_before.

Check `hr wake history` for the scheduled UTC deadline in detail.
Cancel with `hr wake cancel "$message_id"`. Keep `hr wake serve`
running or invoke tick periodically. Scheduled notices become eligible
on the first tick at or after their deadline. Normal permission, quiet
hour, budget, identity and eligibility checks still apply. Stopping the runner
does not discard the schedule. Upgrade all runners before scheduling.

### Delivery rules

Auto queues only new requests from the named sender. Other requests
require approval. Automatic routes cannot form cycles. Notes, replies,
and broadcasts never wake a model. Results require [explicit consent](#wake-the-requester-on-a-final-result). Changing mode or trusted sender cancels
outstanding decisions for that recipient and reports the count. Reapplying
the same route or editing quiet hours and limits preserves decisions.
Wake history shows the latest hold or cancellation reason in `detail`.
A blocked terminal records `waiting_blocked`. Open the agent and respond
to its prompt. The notice stays queued until the next eligible tick.
A confirmed exit cancels the notice with `target_exited` and leaves mail
intact. A different terminal at the same address records `stale_target`.
If Core cannot verify the terminal, the runner keeps the notice queued.
Unbinding removes routes for
the identity and its automatic recipients. Past mail is never replayed.

A tick considers the oldest queued request per mailbox. Local quiet hours
and UTC daily limits defer dispatch. Acknowledged or completed requests
are skipped. Busy agents stay queued. Wake attempts share the repository
guard budget of the runner and also have a per-mailbox cap (default 8).
A repository denial ends that wake. These limits count attempts, not cost.
Use the same Core and XDG environment for guard configuration and dispatch.

Core receives a fixed notice with the request ID and retrieval instructions.
It never receives the sender's text as terminal input. This can start a
billable turn. Only enable trusted routes. Submitted means Core accepted
input. An application may still be locked, awaiting human confirmation
or unable to act despite reporting idle. A terminal reporting done waits by
default. See [optional wakes after done](#optional-wakes-after-done). Check the thread for actual results. An interrupted or unconfirmed
submission becomes uncertain and is never automatically replayed.
Wake controls are available through hr api but excluded from MCP.
