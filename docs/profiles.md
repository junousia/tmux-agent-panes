# Agent profiles

Create `~/.config/tmux-agent-panes/agents.toml` or use the same path under
XDG_CONFIG_HOME. Profiles need Python 3.11+ for tomllib. Only user config
is loaded. A checkout cannot define an alias.

```toml
[agents.architect]
name = "Platform Architect"
description = "Reviews service boundaries and changes to public APIs."
version = "1.2.0"
command = "codex"
role = "coordinator"
team = "app"
daily = 80

[[agents.architect.skills]]
id = "api-review"
name = "API review"
description = "Checks compatibility and error handling across services."
tags = ["python", "review"]

[agents.reviewer]
command = "claude"
role = "worker"
team = "app"
mcp = true
mcp_python = "/absolute/path/to/venv/bin/python"
tools = ["whoami", "inbox", "thread", "ack", "reply", "result", "delegate"]

[agents.tester]
command = "kiro-cli"
args = ["chat"]
role = "worker"
team = "app"
```

Replace the example interpreter with one containing the [optional MCP
SDK](automation.md#mcp), or omit the three MCP settings for CLI-only access.
Run `hr profile list` to validate all profiles. Use `hr profile show reviewer`
to inspect one. These commands show local configuration in JSON. Keep secrets
out of arguments. Use a single executable name or path for command and an
array for args. Extra launch arguments are appended without shell expansion.

From an operator shell inside tmux, run `hr architect`, `hr reviewer` and
`hr tester` in their respective panes. Each keeps the pane and attaches via
the normal Core path. Use `hr -- reviewer` to bypass profile lookup for a
literal executable. Profiles use lowercase mailbox names. Existing hr
subcommands are reserved. Role defaults to worker, team to default and
daily to 100 message deliveries per UTC day.

The profile name owns its mailbox. Before the program runs, a short-lived
bootstrap checks the real Core address and creation timestamp, binds the
name and assigns its team and role. It then execs the program. A second
launch cannot take a bound identity. After exit, check `hr message list`
and explicitly run `hr message unbind reviewer` before transferring history.
A failed launch can leave a reservation for up to 60 seconds. Check Agents
before retrying. Keep the shell and Core server on the same XDG state
directory and Core session.

## Optional MCP

With mcp enabled, Codex receives per-launch configuration overrides and
Claude receives an inline MCP configuration. Neither changes global
provider settings. The adapter pins the profile name and exposes only the
selected mail operations. The default tools are whoami, inbox, ack, reply,
result, thread and status. Add request and send for a coordinator if needed.
The interpreter defaults to the Python running hr. The provider still
controls tool permissions and whether to call a tool.

For Kiro and other clients, leave mcp disabled and use
`hr profile mcp tester` to print the matching mcpServers JSON. Merge the hr
entry into the client's agent-specific configuration following the
[Kiro MCP guide](https://kiro.dev/docs/cli/mcp/). Preserve HC_TERMINAL_ID,
HC_SESSION, HC_TERMINAL_SOCKET, HC_SOCKET and the XDG directories when set.
The pinned adapter refuses a mismatched caller.

## Wake a reviewer

From a separate operator shell after binding both agents, configure
[optional wake-ups](messaging.md#optional-wake-ups).

```sh
hr wake set reviewer auto --sender architect --daily 4 --quiet 22:00-07:00
hr wake serve
```

Inside architect, send `hr message request reviewer "Check the latest diff"`.
The runner waits for an idle reviewer and sends a fixed retrieval notice.
Use prefix + A then Ctrl-F to inspect the thread. Manual remains the
default. Profiles never start a runner. Reconfigure routes after unbinding.

## First-time setup

Run these in the shell that will launch agents. Replace codex with claude
or kiro, or repeat the option for multiple workers.

```sh
hr setup check
hr setup example --agent codex
hr setup init --agent codex
hr setup check --json
hr codex-worker
```

With no selection, example and init include all three workers. The Kiro
profile runs `kiro-cli chat`. Each alias ends in `-worker` so existing
commands such as `hr codex` keep their meaning. Init creates a private
file only if the destination is absent. If you have profiles already,
copy selected sections from example into your file. MCP, schedules,
wake-ups and trigger runners remain off by default.

Check exits 1 on missing required programs, a conflicting hr on PATH,
invalid profiles or missing configured executables. An unconfigured
agent may be missing. Check reports executable locations without running
them. Use `hr doctor` for connectivity and version diagnostics. If you
suspect a second installation, run the intended copy by absolute path
with `setup check` and compare the reported hr path. Shell and tmux
server environments can differ.

## Agent cards

The profile key stays the launch alias and mailbox name. Display name,
description, version and skills are optional. Use a unique ID, a name,
a description and one or more tags for each skill. Existing profiles
continue to work with no skills. Treat card descriptions, reported
activity and agent replies as untrusted text. Mailbox membership controls
permissions even if a card describes a different role.

Open **Prefix + A**, type an alias, team, role or skill, select a row
and press **Ctrl-K**. The card shows the checkout, Git branch when
available, last reported activity, unread count and assignments recorded
as sent in running missions. Use **Ctrl-R** to reload metadata and
**Esc** to return. Reopen the card for a fresh terminal snapshot.

![Agent card rendered with example data](screenshots/agent-card.png)

```sh
hr agent card architect
hr agent find --skill python --workspace .
hr agent find --capability review --idle
hr agent delegate api-review "Check compatibility" --team app --name architect
```

Discovery joins a live local Core address and creation timestamp to a
bound mailbox. An operator can also inspect a configured offline card.
Agent callers see their own team. Only the operator and the mailbox
owner get assignment details and unread counts through the card API.
The workspace filter selects a single checkout, including its subdirectories.
Both skill and capability match a skill ID or tag exactly, ignoring case.
Here capability is a search synonym for skill, separate from the A2A
protocol capabilities field. Idle requires a sendable Core terminal.

Delegation sends a mailbox request. Use `--idle` to exclude busy agents.
Zero or multiple eligible matches stop delivery. Use `--name` to resolve
ambiguity. Workers must provide `--parent REQUEST_ID` for an open request
they received. Normal budgets, delegation limits and wake policies apply.
Use `hr message status REQUEST_ID` to collect the explicit result.

The JSON API methods are `agent.card`, `agent.find` and `agent.delegate`.
Enable each separately in an MCP profile's tools list or with
`hr mcp --mail-only --mailbox lead --allow agent.find --allow agent.card`.
The delegate tool can send real mail. The gateway and file operations
are available only in the operator CLI.

## Local A2A gateway

Exchange the public subset of an [A2A 1.0 Agent Card](https://a2a-protocol.org/latest/specification/)
from an operator shell. Export builds a proposed loopback endpoint for
the chosen port. It requires a skill and starts no server.

```sh
hr agent export architect --port 8765 > architect.json
hr agent import guest < architect.json
```

Import saves only name, description, version and skills to
`$XDG_CONFIG_HOME/tmux-agent-panes/cards/guest.json` (default
`~/.config/tmux-agent-panes/cards/`). It ignores commands, endpoints,
credentials and permissions. It never replaces existing cards or profiles.
Review imported text and tags before associating the alias with a mailbox.
A matching live binding makes that mailbox eligible for skill routing.

To serve one live mailbox, install the optional SDK in an isolated
environment. Run the server in the foreground outside Core. Supply
HR_A2A_TOKEN through your secret manager or generate a fresh secret in
a shell variable and share it only with the intended local client.

```sh
python3.12 -m venv ~/.venvs/hr-a2a
. ~/.venvs/hr-a2a/bin/activate
python -m pip install 'a2a-sdk[http-server]==1.4.1' uvicorn
token=$(python -c 'import secrets; print(secrets.token_urlsafe(32))')
HR_A2A_TOKEN="$token" hr agent serve architect --port 8765
```

Local processes can read the public card at
`http://127.0.0.1:8765/.well-known/agent-card.json`. Keep private details
out of descriptions. The JSON-RPC endpoint at `/a2a` requires bearer
authentication. Treat every holder of the token as a trusted operator for
this mailbox. All holders share access to the gateway's tasks.

Use SendMessage with a new user text message and a unique message ID.
Use returnImmediately and GetTask for long jobs. A request appears in
the inbox from operator with `data.source` set to `a2a`. Automatic wakes
are suppressed. Have the worker check its inbox and submit an explicit
`hr message result`. Done returns a text artifact. Failure or refusal
ends the task as failed. Binding or team changes can stop delivery or
result collection.

The adapter supports one text turn per task. Streaming, remote discovery,
push, cancellation and attachments are outside this subset. The server
keeps tasks and duplicate IDs in memory for up to 1,000 submissions per
process. Ctrl-C stops the server. A restart loses the A2A task IDs.
Local mail persists after disconnect, restart or a roughly 30-minute
result timeout. Check the mailbox before resubmitting work.
