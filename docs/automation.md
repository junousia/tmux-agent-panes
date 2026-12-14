# Automation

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

Start with hr_capabilities. Tool names replace dots with underscores and
take a params object, e.g. hr_get with `{"params":{"address":"t1"}}`.
The default exposes listings, history, workflow snapshots and terminal
reads. These may contain sensitive text. Use only with trusted clients.
Each additional operation requires an explicit argument such as
`--allow task.run`. Enabling tick or workflow.step can indirectly launch
saved commands. Enabling start permits arbitrary program execution.
Avoid giving the client approval or policy controls.

## Agents dashboard

Open **prefix + A**, then **Ctrl-E**. The view covers the local ledger
across checkouts. Enter opens the command, directory and saved history.
Review the exact arguments before **Ctrl-Y** approves the displayed
occurrence. **Ctrl-P** pauses or resumes. **Esc** returns. **Ctrl-R**
reloads the list. Approval does not start a runner.

![Automation panel rendered from an isolated ledger](screenshots/schedules.png)
