# Agent mailboxes

Use a normal shell outside Core to bind a stable lowercase name to a live
terminal. Check addresses with `hr agent list`. Pass --created-ms with the
observed stamp when automating a binding.

```sh
hr message bind codex t1
hr message bind claude t2
hr message list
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
from 1 to 500. Reading leaves messages unread until ack. Messages are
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
