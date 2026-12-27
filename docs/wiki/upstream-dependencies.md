# Upstream dependencies

[Wiki home](index.md) · [Generated Core status](upstream-status.md) · [Check history](https://github.com/junousia/tmux-agent-panes/actions/workflows/upstream.yml)

## Guarded follow-ups after a turn

**Default policy** — Require verified idle for automatic input. The sole
exception is the operator's explicit [unguarded wake setting](../messaging.md#optional-wakes-after-done)
for generated notices. Keep tracking guarded support so we can retire
the two-call race. Never use force.

Claude Code can remain in `done` after finishing a turn. In that case the
user may see a prompt while `hr agent get` reports `can_send: false`.
A saved request can be available in the inbox while its wake stays queued.
A completed model turn, an exited process and an explicit mailbox result
are three different events.

[Issue #154](https://github.com/herdrdev/herdr-core/issues/154) tracks the
missing condition. [PR #164](https://github.com/herdrdev/herdr-core/pull/164)
closed without merging. [PR #401](https://github.com/herdrdev/herdr-core/pull/401)
is the replacement to watch. A merge can precede a published build.
Check the [tagged schema](upstream-status.md) and the actual server in use.

### When upstream changes

1. If a PR closes unmerged, look for a replacement linked from #154.
   Add its number to `TRACKED` in [the checker](../../tools/check_upstream.py).
   Keep the old row so future readers can follow the decision.
2. If merged, record the merge and wait for a stable tag containing the
   RPC change. Check `hc --version`, `hc schema` and the connected server's
   behavior in a private Core session. A newer CLI can talk to an older server.
3. Reproduce a completed Claude turn. Verify a guarded send succeeds only
   for the exact observed state and fails without typing after the state
   changes, the application exits, or a terminal is replaced. Check what
   happens to a draft and a permission prompt. Review #608, #526, #656
   and #208 on the status page. Address plus creation time identifies a
   terminal, but a different program can run inside that same terminal.
4. Decide whether to opt in per provider or profile. Keep older and
   unknown Core versions idle-only. Define the accepted status and the
   matching RPC precondition together. Changing only `eligible()` leaves
   callers sending `if: idle`. Never retry an uncertain submission blindly.
5. Check every consumer below. Verify a second wake after a completed
   turn, stale binding rejection, quiet hours, budgets, no duplicate
   submission and identical behavior through CLI and MCP. Preserve the
   meaning of an explicit `--idle` filter.
6. Record tested versions and evidence in [testing findings](testing-findings.md).
   Update the support matrix, guides and offline reference. Close the local
   review issue when the follow-up is resolved or explicitly deferred.

| Consumer under [bin/agent_panes](../../bin/agent_panes) | Check |
| --- | --- |
| `integrations/herdr/core.py`, `api/headless.py` | Eligibility, reported capability and guarded RPC send |
| `bridge/outbox.py`, `attention/investigations.py` | Selection, final target validation and dispatch |
| `communication/wake.py` | Waiting versus submission, stale targets and request IDs |
| `agents/directory.py`, `automation/watchers/delivery.py` | Idle filters, unique skill routing and named mailbox behavior |
| `forge/controls.py`, `forge/automation.py` | Automatic review follow-ups and guard races |

## Automated checks

[The workflow](../../.github/workflows/upstream.yml) runs daily at 06:17 UTC
and supports manual runs from Actions on main. It reads public GitHub
metadata and the OpenRPC file at the commit behind the highest stable
`vX.Y.Z` tag. The generated page changes only when facts change. A tag
change alone updates the wiki quietly. Changes to a tracked issue, PR
state, accepted guard or send parameter also open or update a review
issue in this repository for the owner. No upstream comments, agent
messages, installations or production sends are involved.

With authenticated GitHub CLI access, run `python3 tools/check_upstream.py --check`
from the repository root. Exit 0 means current, 1 means different and
2 indicates a failed check. Omit `--check` to regenerate the page. A failed
fetch or unknown schema leaves the previous snapshot intact. Inspect the
last successful Actions run before relying on it. New comments and
untracked replacement PRs require manual review.

## Local integration decision

Keep official guarded delivery as the target. The experimental Claude and Kiro
adapters were shelved before release. Background job lifecycle and
provider-specific hooks add failure modes and may trigger billable turns.
No provider-specific listeners are required. The [resume chooser](../messaging.md#reopening-a-conversation)
remains independent of delivery.

Inspired by [hc-tui](https://github.com/followcat/hc-tui), the v0.52.0
[diagnostic probe](../troubleshooting.md#server-send-guards)
checks the connected server. Compare its guards with the tagged snapshot.
Inspired by [Entwurf](https://github.com/junghan0611/entwurf/blob/main/DELIVERY.md),
[request receipts](../messaging.md#delivery-receipts) track only observable
events. No notification state serves as evidence of completion.
