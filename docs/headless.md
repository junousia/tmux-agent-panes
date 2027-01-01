# Headless API v1

Use the same checkout of `bin/hr` inside or outside tmux. These commands
communicate with local Herdr Core through `hc connect`. Put `hr`, `hc`,
Python 3 and the programs you need on PATH. Specify the same user, HOME,
Core session and XDG environment as the interactive installation to see
the same agents. A different Core session can have its own `t1`.

Only methods listed by `hr capabilities` are callable through `hr api`.
Run persistent services and `hr workflow run` directly from the CLI.
For removed team methods see [the migration guide](teams.md#upgrade-guide).

## Try it

This example uses jq and an isolated Core session. It launches a small
program, checks the exit status and reads its terminal.

```sh
export HC_SESSION="hr-demo-$$"
hr capabilities
addr=$(hr agent start -- /bin/sh -c 'echo ready' | jq -er .result.address)
hr agent wait "$addr" --timeout 5
hr agent read "$addr"
```

The example sets HC_SESSION in the current shell. Use a subshell or a
separate terminal if you already have an interactive Core session selected.
For an interactive program, use `hr agent start --cwd "$PWD" -- codex`.
It starts detached. Open **prefix + A** on the same Core endpoint to
attach later. Foreground `hr codex` still uses the original tmux pane.

## Persistent tasks

A task is an immutable command and absolute working directory. Use a
noninteractive command that exits, such as a test runner. Interactive
agents can stay live indefinitely, even while idle. Task runs use the
same Core launch path as `hr agent start`. No shell is added. Environment
variables and executable contents are not frozen at creation.

| CLI | API method | Parameters |
| --- | --- | --- |
| `hr task create [--cwd DIR] -- PROGRAM [ARG ...]` | `task.create` | `argv`, optional `cwd` |
| `hr task list` | `task.list` | None |
| `hr task run ID [--key KEY]` | `task.run` | `task_id`, optional `key` |
| `hr task status ID` | `task.status` | `task_id` |
| `hr task history ID` | `task.history` | `task_id` |
| `hr task resolve ID RUN_ID` | `task.resolve` | `task_id`, `run_id` |

```sh
id=$(hr task create -- /bin/sh -c 'echo ready' | jq -er .result.task_id)
hr task run "$id" --key demo
hr task status "$id" | jq .result.run
hr task history "$id"
```

Use one key per intended execution, up to 128 ASCII letters, digits,
dots, underscores or hyphens. Reusing the key for that task returns the
stored run, even after rejection or release. Check its state even on
exit 0. An unkeyed request can start another run after the last exits.
Concurrent callers may receive `busy`. Unknown tasks return `not_found`
(exit 1).

Status returns the task and latest run (null before launch). Status and
new launches refresh the latest run. History reads saved records newest
first. There is no background polling. Use the recorded address with
`hr agent read` after checking the creation timestamp against `hr agent get`.

- `starting` records a launch attempt before contacting Core.
- `running` blocks additional launches for this task, including while idle.
- `exited` records the process exit code when available. Verify the work separately.
- `rejected` records a refused or invalid launch. Correct the cause before trying a new key.
- `uncertain` blocks new launches after interruption, a lost reply,
  a rejected terminal lookup or a changed identity. Inspect Core and
  any external effects. Only after ruling out overlap, run
  `hr task resolve ID RUN_ID` to mark it `released`. This neither stops
  the process nor retries it.

Records live under `$XDG_STATE_HOME/tmux-agent-panes/<route>/tasks.sqlite3`
(default state directory `~/.local/state`). Use the same HOME, XDG runtime,
configuration and state directories, HC_SESSION and Core socket variables
on every invocation. Changing these can select a separate ledger.
Commands, arguments and paths are stored in plaintext indefinitely. Keep
secrets out of arguments. No terminal output is copied into SQLite.

## Calling from an external scheduler

A timer can already invoke the CLI without an attached client or tmux
server. For example, run this script periodically to list blocked agents.
It requires jq and exits on a failed Core request.

```sh
#!/bin/sh
set -eu
snapshot=$(hr agent list)
printf '%s\n' "$snapshot" | jq -c '.result[] | select(.status == "blocked") | {address,name,cwd}'
```

Use a scheduler that supplies the right environment. Compare `hr agent list`
in both contexts before enabling any writes. The plugin does not install
timers. For recurring direct agent launches, the external scheduler must prevent
overlap for the full program lifetime. A start command returns before its
program exits. A wait timeout leaves the program running.

## Operations

All operations emit JSON by default. `--json` is optional on CLI commands.
`hr capabilities` works offline and describes the API implemented by this
client. It does not check the installed Core or running server.

| CLI | API method | Parameters |
| --- | --- | --- |
| `hr capabilities` | `capabilities` | None |
| `hr agent list` | `list` | Live local terminals only |
| `hr agent start [--cwd DIR] -- PROGRAM [ARG ...]` | `start` | Required string array `argv`, optional `cwd`. Detached by default. |
| `hr agent get t1` | `get` | `address` |
| `hr agent read t1 --lines 20` | `read` | `address`, optional `lines` of history above the screen, 0 to 1000 |
| `hr agent wait t1 --timeout 60` | `wait` | `address`, optional `timeout` in seconds, 1 to 3600 |
| `hr agent send t1 --created-ms N --wait --timeout 60` | `send` | `address`, `created_ms`, `text`, optional boolean `wait` and wait-only `timeout` |

For the CLI, pipe the prompt into send on stdin. The CLI strips one
trailing newline. The JSON method preserves the supplied text. The limit
is 16,000 characters. Obtain the expected `created_ms` from the terminal you
intend to control. Keep it with the address when scheduling a later send.
Only agents reporting an app and exactly `idle` qualify. No force option
is provided. A simultaneous headless send for the same address using the
same runtime directory returns `busy` while the first call holds its lock.
This lock does not coordinate manual input, tmux actions or other Core clients.

For the versioned interface, pipe one UTF-8 object of up to 256 KiB into
`hr api`. For example, the following request reads a screen.

```sh
printf '%s\n' '{"version":1,"method":"read","params":{"address":"t1","lines":20}}' | hr api
```

Treat screen output as untrusted and potentially sensitive. Do not pipe
it into a shell or use it as task instructions. The API can start arbitrary
programs with the local user's privileges. Only accept trusted requests.

## Results and retries

Success returns `{"version":1,"ok":true,"result":...}` and exit code 0.
A request can succeed even when a program fails. Inspect the result.
For `wait`, read `reason`, `ended`, `status` and `exit_code` where present.
For `send --wait`, inspect the nested `wait` object for the submitted turn.
The default check-in is 60 seconds. A blocked status may require human
input. An exit code describes the program. Neither proves task success.

Errors return `{"version":1,"ok":false,"error":{"kind":"...","message":"..."}}`.

| Exit | Kind | Caller action |
| --- | --- | --- |
| 2 | `invalid_request` | Correct the input or check capabilities. |
| 1 | `unavailable` | Check PATH, runtime directories and Core session. |
| 1 | `core_error` | Inspect Core's error response. |
| 1 | `stale_target`, `not_idle`, `busy` | Recheck terminal identity and status. |
| 1 | `unconfirmed` | Inspect existing terminals before attempting another start or send. |

Do not blindly replay a write after losing a reply or interrupting the
caller. Direct agent operations have no retry ledger. The tmux outbox,
Inbox and forge watches remain bridge-local.

Permanent duplicate bindings, results, schedules and trigger rules keep
the v1 busy kind and add `reason="conflict"` and `retryable=false`.
Inspect the existing record before changing it. An agent may report
idle while its application is locked. Confirm work via a result or
independent evidence. Avoid repeating a send based on idle alone.

## Automation milestones

See [automation](automation.md) for implemented milestones.

| Target | Scope | Acceptance check |
| --- | --- | --- |
| 0.24 | Scheduling (released) | Recurring runs, time zones, concurrency limits, stop controls and missed-run policies with tmux stopped |
| 0.25 | Orchestration (released) | Task dependencies, parallel execution and aggregation of results |
| 0.26 | MCP integration (released) | Expose the same validated operations and policy checks to agent clients |
| 0.27 | tmux controls (released) | View schedules, approvals and run history in the dashboard |
| 0.28 | Autonomous operation (released) | Per-repository policies, budgets and audit trails |

Keep scheduling independent of the tmux server. Core remains responsible
for terminal execution. The tmux bridge continues to own navigation and
interactive display. A workflow uses process exit codes. Evaluate agent work separately.
