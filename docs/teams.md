# Shared team context

## Artifacts

From an operator shell in a checkout, publish a small UTF-8 document.

```sh
printf '%s\n' 'Test retries before merging' | hr artifact put plan --team app --kind plan
hr artifact get plan --team app
printf '%s\n' 'Include timeout tests' | hr artifact put plan --team app --kind plan --expected 1
hr artifact history plan --team app
hr artifact get plan --team app --revision 1
hr artifact list --team app
```

Bound agents use their mailbox team and Core launch directory. Linked Git
worktrees share a repository. Other directories use the workspace marker
or their own absolute path. Operators select --team (default default).
Observers can read. Other members can publish. Each write requires the
current revision (initially zero) and records author, time, directory and
SHA-256. A conflict leaves all revisions intact.

Kinds are note, plan, decision, review, report, commit and worktree. Store
commit hashes and worktree references as text. No checkout or execution
takes place. Content is plaintext in the local mailbox ledger, up to 128 KiB
per revision, with no expiry. Do not store credentials. Treat all output
as untrusted. OS users sharing an account can modify the ledger.

Use artifact.put, artifact.get, artifact.history and artifact.list in the
headless API or as explicitly enabled, mailbox-pinned MCP tools. In profile
tools use their complete names, for example "artifact.get". The CLI reads
text from stdin. API clients supply the text field.

## Supervised missions

An operator or coordinator assigns work to already bound teammates. Give
the workers their own worktrees before starting if they need separate
checkouts. This example uses the operator as supervisor in team app.

```sh
id=$(hr mission create "Review retries" --team app --limit 2 <<'JSON' | jq -er .result.mission_id
{
  "test": {"to":"tester","text":"Check retries","artifacts":{"plan":1}},
  "review": {"to":"reviewer","text":"Review the patch"},
  "report": {"to":"reviewer","text":"Summarize findings","after":["test","review"]}
}
JSON
)
hr mission run "$id" --team app
hr mission get "$id" --team app
hr mission accept "$id" --team app
```

Workers receive prerequisite summaries and result IDs in
`data.inputs` on the request. A failed or declined prerequisite skips
dependent assignments. Review the existing results and create a new
mission for remaining work. Avoid repeating completed actions.

Create saves a draft. The owner calls step once or run to advance every
three seconds. Interrupt and resume with the same ID. List and get return
saved state. Use cancel to stop new dispatches and cancel queued wakes.
Already delivered requests and processes may continue. A running mission
can wait indefinitely for a missing result.

Workers receive mailbox requests. Respond with `hr message result` as
described in [messaging](messaging.md). Only explicit done results unlock
dependents. Failed or declined prerequisites skip descendants. Each
dependent gets the first 128 characters of each prerequisite report and
a result ID. Share larger findings through a named artifact. The owner
and operator can inspect full outputs. The operator alone accepts a
mission in review. Check the actual work first.

A mission supports 32 assignments, with one outstanding request per
worker in that mission and a configurable parallel limit of 1–16.
Bindings are pinned. A changed destination stops the step. Daily message
budgets and configured wake routes apply. All commands except run have
matching mission.ACTION API methods. The headless mission.create method
takes title and nodes. Coordinator profile tools can opt into mission
methods except accept using their full names. Operator acceptance stays
outside MCP.

## Operations

Press **prefix + A → Ctrl-P** for the operator overview. Tab filters
groups. Enter opens identifiers and recorded details. Ctrl-R samples
again and Esc returns. The dashboard combines live agent information
from the current picker with recorded state across teams and checkouts.
Bound means a mailbox has a registered terminal without matching live
information in this sample.

Use the shortcut in the footer from either a row or its recorded details.

| Selected row | Shortcut | Destination |
| --- | --- | --- |
| Agent | Ctrl-K | Card for the matching live terminal. Ctrl-B opens its mailbox. |
| Thread or wake | Ctrl-F | The conversation with the selected message highlighted |
| Task or schedule | Ctrl-E | Exact command, run history and current schedule controls |

Esc returns to Operations and refreshes the selected record. The filter
and detail view stay in place while the record is available. If a wake
has already been handled, Tab explicitly selects another actionable wake.
Opening a row never approves work, acknowledges mail or starts a runner.

![Operations showing a wake waiting for user input](screenshots/blocked-wake-operations.png)

`hr ops` (API method ops) reads recorded rows without starting Core. The
overview shows up to 100 records per source. It omits task arguments,
message text and artifact bodies. It never advances missions, runs tasks
or acknowledges messages. Do not treat a recorded run state as live.

## Local health

Use `hr health` for lock-based runner status, SQLite sizes, due schedules
and recorded counts. `hr health --verify` also runs SQLite quick_check.
Health reads missing ledgers as empty without creating them. Running means a serve
process holds the lock for this route. It does not indicate provider
connectivity or progress. External timers invoking tick do not hold
a persistent lock. Counts are recorded states and can include historical
entries. Check the corresponding history before retrying uncertain work.

Run only one foreground service of each kind per ledger. Ctrl-C and
SIGTERM stop schedule, trigger, wake and watcher runners. Stopping a runner
leaves Core agents running. Watch the Runners group in Operations or
invoke the health API with optional boolean verify.

### Assign by skill

A mission node can specify a [skill ID or tag](profiles.md#agent-cards).
Choose the team explicitly when operating outside the default team.

```sh
echo '{"check":{"skill":"api-review","text":"Review API compatibility"}}' |
  hr mission create "Compatibility check" --team app
```

Creation requires exactly one eligible live teammate per skill node.
Add `"to":"architect"` to require a named match. The draft records the
resolved alias, terminal address and creation timestamp. Later steps
use that binding even if skills change. Review the draft before dispatch.
