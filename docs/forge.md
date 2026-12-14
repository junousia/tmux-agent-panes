# GitHub and GitLab roadmap

The goal is to show whether work is progressing toward merge while keeping
tmux responsive. Core owns agent sessions. Git identifies the checkout and
branch. The provider reports review and CI state. An agent finishing a turn
and a pipeline passing are separate events.

## Planned milestones

| Target | Scope | Acceptance check |
| --- | --- | --- |
| 0.14 | Read-only discovery via `hr forge`, explicit host selection, authentication errors and a shared cache | Verify GitHub and GitLab responses, worktrees, forks, missing tools and concurrent requests. Check a real self-managed GitLab account before claiming live compatibility. |
| 0.15 | CI results, shared background refresh and display in Agents and Workspaces | A slow provider never delays rendering. Several agents sharing a branch trigger one lookup. Show stale results and back off on rate limits. |
| 0.16 | Review, approval and pipeline changes in Inbox and toasts | Deduplicate by provider, project, review and event. Reconnects do not replay history. Respect quiet settings. |
| 0.17.0 | Inbox actions and CI job inspection | Fetch log tails on demand and keep them local. |
| 0.17.1 | Delegate to an existing agent after confirmation | Show the context and destination before sending anything to an agent. Treat review content and job logs as untrusted data. |
| 0.17.2 | Inspect review threads | Preview comments as untrusted text. |
| 0.17.3 | Start an investigation in a new agent or worktree | Confirm the destination and scope. |
| 0.18 | Opt-in CI investigations for an existing idle agent | Require explicit scope, rate limits, audit history and a stop control. No automatic approvals or merges by default. |
| 0.19 | Git & CI controls in Agents | Inspect cached results and manage watches, dry runs and automation with explicit confirmation. |

Version 0.17.3 includes all three investigation steps together. Version 0.18 adds time-limited CI automation.
We verified public GitHub and GitLab.com lookups through the bridge. Private
and self-managed GitLab installations remain unverified.

## Try the current implementation

Update the plugin to v0.19.0 or later and reload tmux configuration.
Use `hr doctor` to check that your shell and bridge use the same build. Use Git and the appropriate provider CLI
on the bridge's PATH. Authenticate with `gh auth login` or `glab auth login`
for the intended host. The plugin does not store tokens.

```sh
hr forge                              # current directory, origin
hr forge t3                           # live terminal's Core-reported directory
hr forge t3 --remote upstream --json
hr forge --gitlab-host gitlab.example.org
hr forge --refresh
```

![Demo GitLab merge request and cached result in an isolated tmux session](screenshots/forge.png)

With a cold cache, the command sends the project path and current branch to
the selected host. GitHub.com and GitLab.com are recognized automatically.
For self-managed GitLab, explicitly supply the trusted hostname on each
request. It must match the Git remote. HTTPS and SSH remotes are supported.
Custom HTTPS ports, SSH aliases, separate push destinations and detached
HEADs are outside the first milestone. Use `hr -- forge` for an unrelated
executable named forge.

Only open same-project reviews are considered, including drafts. A remote
identifies the project to query. A branch match is evidence of shared
checkout context, not authorship. Several agents can share a branch, and
more than one review can target different base branches. All matching rows
from the first page (up to 100 candidates) are returned. Fork-based reviews
are deliberately excluded until source and target remotes can be resolved
separately. An empty result does not indicate a successful pipeline.

## Checks and watches

`hr forge --ci` fetches checks once for up to three matching reviews. Add
an address to target a live agent. GitHub combines check runs and commit
statuses. GitLab uses the head pipeline status, so a failed optional job
can appear under a passing pipeline. Up to 100 jobs per review are shown.
Provider permissions and pagination can limit results. A passing result
does not establish merge readiness.

Use `hr forge --watch` instead of `--ci` to start watching from a checkout.
For a trusted self-managed host, run
`hr forge t3 --gitlab-host gitlab.example.org --watch`. The bridge pins the
checkout, remote project and branch. All agents in that checkout share the
badge, which stays visible in Workspaces even after the agent exits.
Use `hr forge --watches` to list watched paths. Run `hr forge --unwatch`
from a watched checkout to stop. Watches are local to the tmux server and
are cleared by a bridge restart. A branch or project change stops the watch
at the next check, so a previous badge may remain briefly after switching.

Running jobs refresh every 30 seconds. Empty branches refresh every minute
and other results every two minutes. Failed lookups mark cached results
stale and retry after one minute, doubling to a maximum of 15 minutes.
This is generic error backoff, including for rate limits. The CLI does not
expose provider-specific retry headers. Two checkout refreshes can run
concurrently. Display updates carry a compact badge through the existing
snapshot and workspace feed only when the badge changes. Job names and
logs are excluded from these feeds.

## Alerts

Only watched checkouts produce alerts. Use `hr forge --ci` for a one-time
read or `hr forge t3 --watch --refresh` to check a watch immediately.
The first successful lookup establishes a baseline. Each later poll compares
the current open review numbers and the checks for up to three reviews.
A newly observed open PR or MR is reported as opened. A review disappearing
from the open list cannot establish whether it was merged or closed.

- **CI** reports transitions into failure, a different failing GitHub head
  commit or GitLab pipeline, and recovery after failure. Intermediate states
  between polls may be missed.
- **Review** reports changes such as requested changes and required reviews.
  **Approval** reports approvals and changes in approval count. GitHub uses
  the overall decision and latest reviews. GitLab uses detailed merge status
  and the approvals endpoint when accessible. A zero-approval rule alone
  never counts as a human approval. Individual comments are outside this scope.
- A later CI alert resolves a prior pending CI alert for that review.
  Review and approval alerts similarly supersede each other. History keeps
  the old items. Agent permission requests remain independent.
- An explicit agent address takes precedence. If that agent exits, alerts
  remain checkout-only. Without an explicit address the bridge links an
  alert only when one live agent matches the checkout. Checkout-only alerts
  can be acknowledged or dismissed. Use workspace notification rules to
  mute them. Linked alerts honor agent snoozes and visibility rules too.

The popup supports `kind:ci`, `kind:review` and `kind:approval`. Shell
clients can read `ref` and `url` from `hr inbox --json` and `hr history --json`.
These review links and labels are stored in the same private per-server
history as other notifications. No comment bodies or job logs are stored.
No action in the Inbox approves a review or modifies the remote.

## Data flow

1. The CLI sends a version 1 `forge` request with a terminal address or an
   absolute directory. An address always takes precedence over a supplied
   directory. The bridge validates the address against the local Core state.
2. `forge/discovery.py` resolves the remote and symbolic branch locally.
   Its key contains only provider, hostname, project and branch. Raw remote
   URLs can contain credentials and never belong in results or diagnostics.
3. `forge/service.py` shares a lock per key and a bounded in-memory cache
   across clients on one bridge. CI and plain lookups use separate keys. Successful responses, including empty
   results, are reusable for 60 seconds. Errors are not cached. A network
   lookup rechecks the branch and remote before returning. The request
   deadline is 20 seconds, with a seven-second timeout per command.
4. `forge/providers.py` builds GET requests and validates source identity.
   The response contains `version`, `address`, `provider`, `host`, `project`,
   `branch`, `cached` and `reviews`. Each review has `number`, `title`,
   `url`, `target` and `draft`. JSON schema versions are independent of
   release tags.

There are no provider calls during startup, dashboard drawing or normal
Core event processing. The bridge does not post comments, trigger
jobs or modify reviews. Manual investigations require confirmation. CI automation requires separate opt-in.

## Job inspection

Use `hr jobs ITEM_ID` to list the jobs captured when the watch emitted
the alert. Use `hr jobs ITEM_ID --log JOB_ID` to request a GitHub Actions
log or GitLab trace. Both accept `--json`. External checks may lack a job ID.
The provider can also deny access or expire a log.

The provider CLI may transfer the full log. The bridge keeps a rolling
64 KiB buffer and returns up to 200 lines of 2,000 characters each.
It strips terminal controls and masks common credentials. Review the
output before sharing it. Logs stay out of Inbox history and agent input.
Shell output can remain in terminal scrollback.

## Investigations

In the native Inbox or History, **Ctrl-O** opens the actions for a watch
alert. Review inspection fetches the first 50 GitHub inline comments or
GitLab discussions on demand. GitHub replies are grouped by root ID within
that page. General PR conversation and later pages are outside this view.
GitLab system notes are skipped. A thread preview includes up to 20 notes
and 5,000 characters, with the same per-note line and redaction limits as
job logs. Responses above 2 MiB are rejected. Treat all text as untrusted.

From a log or thread press **Ctrl-D**. Choose a destination with **Enter**.
The preview shows the local branch and current HEAD, which may have moved
since CI ran. **Ctrl-Y** sends the displayed prompt once. **Esc** backs out.
The prompt names the project, review and job or comment ID. Agents need
their own provider access to investigate. The agent retains its normal permissions.

Existing destinations must report an app and exactly `idle` in Core in the
watched checkout. A completed agent reporting `done` is ineligible. Starting
a new agent uses `codex`, `claude` or `kiro-cli chat` from PATH. Open it in
Agents to handle any login or trust prompts. Check Agents before retrying
an interrupted request. Acknowledgment and investigation are independent.

Separate worktrees are siblings named `<checkout>-investigate-<suffix>`.
They start at the confirmed local commit with detached HEAD. Save wanted
changes on a branch. Worktrees remain after exit or a failed launch.
Inspect them with `git worktree list` and remove an unused clean checkout
with `git worktree remove PATH` from the original repository.

## CI automation

The [native Git & CI panel](../README.md#git--ci-in-agents) provides the
same rule controls. Press **Ctrl-G** in Agents. Status and history are
snapshots. Press **Ctrl-R** to read the latest bridge state without
contacting the provider. A changed agent, watch or server rule invalidates
an open confirmation. Check the current scope before confirming again.

1. Start an agent-addressed watch with `hr forge t3 --watch`. Specify the
   Git remote and any self-managed host here. An unaddressed watch cannot
   authorize an agent.
2. While Core reports the agent as idle, run `hr forge t3 --dry-run-ci`.
   Inspect future decisions with `hr forge --automation`. A dry run performs
   eligibility checks and sends nothing. Stop it with `hr forge --stop-auto`.
3. If you want unattended delivery, run `hr forge t3 --auto-ci`. This is
   authorization for one hour across the open reviews of that watched
   branch. One rule can be active per tmux server. Use a trusted project
   and agent. The prompt requests read-only behavior. The agent still
   has its normal tools, permissions and costs.

Only future background CI failure transitions qualify. There is no initial
replay or additional polling. The bridge selects the first failed job with
a provider ID and compares the PR head or GitLab pipeline SHA with local
HEAD. Missing metadata, a different checkout or commit, a busy or blocked
agent and concurrent investigations cause skips. Skips are never queued.
The plugin sends IDs and a fixed investigation request. It never automatically
approves prompts, starts agents, posts replies, retries CI or merges reviews.

Attempts are at least ten minutes apart, at most three per rolling hour per
server. A job ID in the same project can be attempted once an hour. An
unconfirmed send counts. Check Agents before acting manually. Dry runs
respect prior attempts without consuming budget. Use `hr forge --automation`
for the latest ten decisions or add `--json` for up to 100. The history
and limits survive a bridge restart on the same tmux server.

**Stop with `hr forge --stop-auto`**. This leaves monitoring active and
cannot recall input already submitted. Replacing the watch (including
`--watch --refresh`), unwatching, losing the agent, disconnecting from
Core or restarting the bridge ends authorization. Quiet settings control
alerts independently of automation.

## References

The independent Python implementation uses the
[GitHub pull requests API](https://docs.github.com/en/rest/pulls/pulls#list-pull-requests)
and [GitLab merge requests API](https://docs.gitlab.com/api/merge_requests/).
The community [GitHub Tools](https://github.com/JJLiebig/herdr-plugins/tree/main/github-tools)
and [GitLab panel](https://github.com/rem-aster/herdr-gitlab) demonstrate
related workflows in Herdr. The tmux plugin does not load either project.
