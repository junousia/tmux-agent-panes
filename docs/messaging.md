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
In **prefix + A → Ctrl-F**, open the thread and use **Ctrl-Y** to queue
the root wake or **Ctrl-X** to cancel it. The CLI works for child requests too.

![Operator approval rendered from a demo ledger](screenshots/wake-review.png)

```sh
hr wake history
hr message inspect "$message_id"
hr wake approve "$message_id"
hr wake cancel "$message_id"
hr wake set claude auto --sender codex --daily 4
hr wake set claude manual
```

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
hour, budget, identity and idle checks still apply. Stopping the runner
does not discard the schedule. Upgrade all runners before scheduling.

### Delivery rules

Auto queues only new requests from the named sender. Other requests
require approval. Automatic routes cannot form cycles. Notes, replies,
broadcasts and results never wake a model. Changing mode or trusted sender cancels
outstanding decisions for that recipient and reports the count. Reapplying
the same route or editing quiet hours and limits preserves decisions.
Wake history shows the latest hold or cancellation reason in detail.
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
or unable to act despite reporting idle. A terminal reporting done stays
ineligible. Check the thread for actual results. An interrupted or unconfirmed
submission becomes uncertain and is never automatically replayed.
Wake controls are available through hr api but excluded from MCP.
