# Event-driven automation

Use `hr trigger` in an operator shell outside Core. A trigger observes one
source and performs one action. Definitions persist in the same local
ledger as [saved tasks](headless.md#persistent-tasks). Use the same Core
session, socket variables and XDG environment throughout.

## First rule

```sh
hr agent list
hr trigger add agent.blocked --address t1 --after 300
hr trigger list
hr trigger serve --dry-run
```

Wait for `core_ready`. The preview runner prints matching events without
sending requests, starting tasks, writing history or consuming limits.
Stop it with Ctrl-C and use `hr trigger serve` to enable delivery. Serve
runs in the foreground and prints one JSON envelope per line. No service
starts during installation. One runner can own a ledger at a time.

```sh
hr trigger history
hr trigger remove "$trigger_id"
```

Restart serve after adding rules. Removal prevents new reservations.
A dispatch already reserved may still finish. Stop the runner to end
subscriptions immediately. Removing a rule does not stop a running task,
delete a message or revoke a wake already queued.

## Events

| Event | Match |
| --- | --- |
| agent.blocked | Continuous blocked status for --after seconds (default 300). The timer resets on resume or disconnect. |
| agent.done | Core reports turn completion. This can happen many times in one terminal. |
| agent.exited | Core reports process exit with code zero. |
| review.opened | A new same-project GitHub PR or GitLab MR appears on the pinned branch. |
| review.comment | New GitHub inline comment or non-system GitLab MR note. |
| ci.failed | Observed transition to failing checks, including a newly opened review with failing CI. |

Agent rules bind the terminal address and creation timestamp at registration.
A replacement terminal needs a new rule. A blocked agent in the initial
snapshot starts a fresh delay. The runner does not reconstruct missed
turns, process exits or historical forge events. Turn completion and exit
codes do not prove the work meets the request.

## Actions

Without an action, events appear in runner output and history. When run
inside tmux, a report-only blocked rule also queues a reminder for the
existing pending Inbox item on the matching bridge. Acknowledgment,
snooze, focus and notification policies still apply. The runner works
without tmux for all other operations.

To launch a saved command after a successful exit, use its task ID.
The command and working directory stay exactly as saved. Events cannot
supply arguments. Check `hr task status` for current process state.

```sh
id=$(hr task create -- /bin/sh -c 'make test' | jq -er .result.task_id)
hr trigger add agent.exited --address t1 --task-id "$id"
```

For forge events, choose a task or a named [mailbox](messaging.md).
For example, after binding a reviewer in the same Core session, run
these from the checkout being reviewed.

```sh
hr trigger add review.opened --to reviewer
hr trigger add ci.failed --to reviewer --daily 4
hr trigger add review.comment --to reviewer
hr trigger serve
```

![Runner output rendered from a private checkout with simulated GitHub responses](screenshots/triggers.png)

Requests are sent as operator with a fixed instruction, source identity
and numeric review or comment references. CI requests include a revision
when available. Provider titles, bodies and logs stay out of automatic
mail. A changed binding blocks delivery. Review the recipient's
[wake settings](messaging.md#optional-wake-ups) first. A trusted operator
route can wake the model and incur cost. Agent events cannot send mail.
The operator can also inspect requests via **prefix + A → Ctrl-F**.

## Scope and limits

- Forge rules default to the current checkout and origin. Use --cwd,
  --remote and --gitlab-host to override them. The runner pins provider,
  host, project and branch. A changed checkout stops its watch. Check the
  source again before restarting. No credentials are stored by the plugin.
- This runner shares a provider poll across rules for the same checkout,
  source and remote. It operates independently of any interactive forge
  watch. Expect 30–120 seconds between polls and backoff on errors. A
  second interactive watch can cause additional API calls.
- The first successful sample establishes the baseline. CI and comment
  inspection cover the first three open reviews. Comment detection samples
  the newest 50 IDs per review. Edits and bursts beyond that window may
  be missed. Failures deduplicate per rule, review and revision.
- Each rule defaults to eight dispatches per UTC day. Set --daily from
  1 to 1000. Task runs also honor overlap checks and repository budgets.
  History shows the latest 200 attempts. The reference is a task run or
  message ID. Busy, limited and rejected events are consumed.
- Reservations precede side effects. An interruption can leave an uncertain
  entry. Inspect the mailbox or task history before intervening. No
  automatic retry occurs. The in-memory dispatch queue holds 256 events.
  Overflow is reported to stdout. This is a local observer, not a durable
  provider webhook service.

The JSON API exposes trigger.add, trigger.list, trigger.history and
trigger.remove. Discover parameter names with `hr capabilities`. Serve
is CLI-only. Trigger administration is excluded from MCP.
