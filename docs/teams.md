# Team coordination and health

Use [requests and results](messaging.md) to track delegated work.
Use [agent cards](profiles.md#agent-cards) to find a teammate by skill.
Share durable material through a project file at a specific Git commit.
Give the recipient the repository, commit and path in the request.
For commands with dependencies, use [workflows](automation.md#workflows).

## Upgrade guide

This update removes the local A2A HTTP server, supervised missions and the
versioned artifact store from the runtime. Check `hr capabilities` before
deploying a client. The remaining API methods use the same v1 envelope.

1. Before upgrading, finish or cancel any outstanding missions with the old
   client. Stop external timers advancing missions and stop any foreground
   gateway with Ctrl-C. Its transient task IDs expire when it stops.
   Check already delivered requests and pending wakes separately.
2. Replace `hr agent serve` HTTP callers with local CLI or JSON API clients.
   There is no HTTP transport. Card import and export exchange only metadata.
   Drop the export port argument. Review imported skills before binding.
3. Remove `mission.*` and `artifact.*` from MCP allow lists and profile tools.
   Run `hr setup check` to locate affected profiles. Saved files stay intact.
   A profile grants only its remaining tools. MCP startup with an empty
   effective allow list fails closed.
4. Replace mission dispatch with explicit mailbox requests, status checks and
   operator review. A request result records what the agent reported. Review
   the actual work before accepting it. No supervisor advances existing graphs.
5. Reload the tmux plugin. Live views and launches require the bridge
   capabilities introduced in v0.52. Check the build with `hr doctor`.
   [Older watchers](troubleshooting.md#checking-an-upgrade) may need a manual stop.

### Export existing records

The upgrade leaves old SQLite rows intact. From the repository checkout,
use an operator shell outside Core with the same Core route and XDG state
directory. The [export tool](../tools/export_team_history.py) ships in the
source tree. A bin-only install needs a checkout to run it.

```sh
python3 -B tools/export_team_history.py "$HOME/agent-team-history.jsonl"
```

Choose a new file in a private directory. The tool opens the ledger read-only
and creates a file with owner-only permissions. Each line contains a table
name and one record. Missions include their saved graph and results. Each
artifact revision includes its text, checksum and original scope. The export
spans all teams on this route. Keep it private and out of version control.
It excludes unrelated mailbox messages. No mail is sent and no work resumes.

## Operations

Press **prefix + A → Ctrl-P** for the Health overview. Tab filters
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

Esc returns to Health and refreshes the selected record. The filter
and detail view stay in place while the record is available. If a wake
has already been handled, Tab explicitly selects another actionable wake.
Opening a row never approves work, acknowledges mail or starts a runner.

![Operations showing a wake waiting for user input](screenshots/blocked-wake-operations.png)

`hr ops` (API method ops) reads recorded rows without starting Core. The
overview shows up to 100 records per source. It omits task arguments
and message text. It never runs tasks or acknowledges messages. Do not treat a recorded run state as live.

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
leaves Core agents running. Watch the Runners group in Health or
invoke the health API with optional boolean verify.
