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
for field names. Enable individual MCP tools with --allow message.inbox
and --allow message.send. Launch the MCP server inside the bound terminal
and preserve its Core environment. Without that context it acts as operator.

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
