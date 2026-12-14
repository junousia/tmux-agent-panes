# Agent profiles

Create `~/.config/tmux-agent-panes/agents.toml` or use the same path under
XDG_CONFIG_HOME. Profiles need Python 3.11+ for tomllib. Only user config
is loaded. A checkout cannot define an alias.

```toml
[agents.architect]
command = "codex"
role = "coordinator"
team = "app"
daily = 80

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
