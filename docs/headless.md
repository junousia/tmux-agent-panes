# Headless API v1

Use the same checkout of `bin/hr` inside or outside tmux. These commands
communicate with local Herdr Core through `hc connect`. Put `hr`, `hc`,
Python 3 and the programs you need on PATH. Specify the same user, HOME,
Core session and XDG environment as the interactive installation to see
the same agents. A different Core session can have its own `t1`.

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

## Calling from a scheduler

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
timers. For recurring launches, the external scheduler must prevent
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
caller. The API has no durable job IDs or retry ledger. The tmux outbox,
Inbox and forge watches remain bridge-local.

## Roadmap

The following targets are proposals after the v0.22 API release.

| Target | Scope | Acceptance check |
| --- | --- | --- |
| 0.23 | Persistent task engine | SQLite task IDs, run history, recovery after interruption and explicit treatment of uncertain outcomes |
| 0.24 | Scheduling | Recurring runs, time zones, concurrency limits, stop controls and missed-run policies with tmux stopped |
| 0.25 | Orchestration | Task dependencies, parallel execution and aggregation of results |
| 0.26 | MCP integration | Expose the same validated operations and policy checks to agent clients |
| 0.27 | tmux controls | View schedules, approvals and run history in the dashboard |
| 0.28 | Autonomous operation | Per-repository policies, budgets and audit trails |

Keep scheduling independent of the tmux server. Core remains responsible
for terminal execution. The tmux bridge continues to own navigation and
interactive display. Task completion needs its own contract before a
scheduler can rely on it.
