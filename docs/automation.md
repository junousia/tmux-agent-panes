# Automation

For event-based rules, see [trigger setup and limits](triggers.md).

For scripts that should contact an agent only on new events, see [Watchers](watchers.md).

## Recurring schedules

Use Python 3.9+ with system time zone data. Start with a trusted [saved task](headless.md#persistent-tasks).
All examples use the same local Core environment as task creation.

```sh
hr schedule create "$id" --daily 09:00 --zone Europe/Helsinki --missed once --approval
hr schedule list
hr schedule approve "$schedule_id" "$next_ms"
hr schedule tick --limit 2
hr schedule serve --limit 2
```

Choose one schedule per task. Replace daily and zone with `--every 3600`
for seconds from creation. Daily schedules skip nonexistent local times
and use the first occurrence of repeated times. Default zone is UTC.
Approval is optional and applies only to the exact next timestamp.

Run tick from an external timer or run serve in the foreground under a
supervisor. Serve checks once a second. Ctrl-C stops dispatch. No service is
installed. `hr schedule pause ID` clears approval. Resume starts a fresh
interval and remove deletes the schedule. Neither stops active processes.

After a full missed period, default skip advances to the next future
occurrence. Once coalesces missed runs into one attempt. Capacity defers
dispatch. A busy task or launch error consumes the occurrence. Check
last_result and task history. The limit covers active and uncertain
scheduled processes in this ledger. Manual launches are separate.
Use consistent limits across runners. A per-ledger lock serializes ticks.

Each command except serve is also an API method named schedule.ACTION.
See `hr capabilities` for field names. Times are Unix milliseconds.

## Workflows

Create a single execution graph by piping a JSON object mapping task IDs
to arrays of prerequisite IDs. Each task appears once. For example, run
two checks in parallel before a report.

```sh
graph=$(jq -n --arg a "$check1" --arg b "$check2" --arg c "$report" '{($a):[],($b):[],($c):[$a,$b]}')
wid=$(echo "$graph" | hr workflow create --limit 2 | jq -er .result.workflow_id)
hr workflow run "$wid"
hr workflow get "$wid"
```

Run drives the graph until passed, failed or uncertain. Interrupting the
caller leaves Core processes alive. Resume with the same workflow ID.
Use step for one pass, list for saved workflows, get for the last snapshot.
API methods are workflow.create (nodes, optional limit), workflow.step
and workflow.get (workflow_id), and workflow.list. Inspect result.state
and result.results. Exit zero unlocks dependents. Failed prerequisites
skip descendants. A busy task may defer progress indefinitely. Review
uncertain tasks before continuing. Limits apply per workflow.

## MCP

Install the optional SDK in a dedicated Python 3.10+ environment with
`pip install 'mcp>=1.12,<2'`. Give the client an absolute path to bin/hr
as its command, arguments `["mcp"]` and PATH with that environment first.
Use the same Core route and state directories as the interactive account.
Transport is local stdio. There is no network listener.
Run the same arguments with `hr mcp --check` in the server environment
to validate options and SDK availability and list enabled methods before
connecting a client. Actual identity and permissions are checked per call.

Start with hr_capabilities. Tool names replace dots with underscores and
take a params object, e.g. hr_get with `{"params":{"address":"t1"}}`.
The default exposes listings, history, workflow snapshots and terminal
reads. These may contain sensitive text. Use only with trusted clients.
Each additional operation requires an explicit argument such as
`--allow task.run`. Enabling tick or workflow.step can indirectly launch
saved commands. Enabling start permits arbitrary program execution.
Avoid giving the client approval or policy controls.

Failed MCP calls set isError. SDK 1.19 and later return the same JSON
error envelope in structuredContent and text. Older clients running
older servers can read the envelope in the tool error text. Capture
server stderr for setup failures before the stdio handshake. Mailbox
binding, unbinding, role changes, operator overview and inspection are
CLI/API operations outside the agent tool list.

## Agents dashboard

Open **prefix + A**, then **Ctrl-E**. The view covers the local ledger
across checkouts. Enter opens the command, directory and saved history.
Review the exact arguments before **Ctrl-Y** approves the displayed
occurrence. **Ctrl-P** pauses or resumes. **Esc** returns. **Ctrl-R**
reloads the list. Approval does not start a runner.

From the list, press **Tab** for Triggers, Workflows and Runners. Enter
opens a recorded item and its inspection command. **Ctrl-W** opens
[Watchers](watchers.md) for conditional checks and alert routing.
The runner section reports the same four service locks as `hr health`
and `hr ops`. A saved configuration can have a stopped runner. External
timers can still run individual checks.

![Runner status in an isolated tmux session](screenshots/automation-runners.png)

![Automation panel rendered from an isolated ledger](screenshots/schedules.png)

## Repository controls

```sh
hr guard set "$PWD" allow --daily 8
hr guard list
hr guard audit --cwd "$PWD" --limit 20
hr guard set "$PWD" deny
hr guard set "$PWD" allow
```

These rules cover saved task launches in this ledger, including workflows,
schedules and MCP calls. By default saved tasks are allowed without a limit.
Deny blocks new reservations. Allow without a daily value clears the cap.
Existing processes continue. Use Git on PATH for repository discovery.
Linked worktrees share the primary repository rule. Submodules have their
own rules. Outside Git the workspace marker or exact directory is used.

Use `hr guard reset "$PWD"` from an operator shell to remove the rule.
This restores unlimited allowance and retains the audit trail.

The daily budget counts saved task and wake attempts together for the
same repository and ledger since midnight UTC, including
failed and ambiguous reservations. Reusing an existing task key consumes
no additional slot. New policy changes count prior reservations recorded
since installing v0.28. A denial returns policy_denied or budget_exhausted
(exit 1). A blocked schedule consumes that occurrence. A blocked workflow
node is rejected. Review before creating a new workflow.

The audit shows policy changes, reservations, denials and observed run
state transitions. It stores IDs and keys locally. Treat it as operator
history, editable by the local account. Do not put secrets in keys.
Use task history for exit codes. API names are guard.set, guard.list
and guard.audit.

Rules scope by the saved working directory and Core route. They do not
sandbox programs, limit tokens or spending, govern direct agent start/send,
or restrict a local user who can change the ledger or launch commands.
For an MCP client with limited rights, avoid granting guard.set, task.create,
start or send. Only expose existing commands you trust.

## First unattended run

1. Save a noninteractive command with a reliable exit code. Check its
   arguments and working directory with hr task status.
2. Set a small daily budget. Create a schedule with --approval.
3. Review the exact occurrence from Agents or the CLI. Start one
   foreground runner with hr schedule serve --limit 1.
4. Inspect the audit, task status and output before changing the schedule.
   Pause the schedule or stop the runner to prevent further launches.
