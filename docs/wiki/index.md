# tmux-agent-panes project wiki

Start here when returning to the project. This wiki records decisions, open
questions and evidence that should survive a change of agent or machine.
For installation and everyday commands, use the [README](../../README.md).
For the installed CLI's exact interface, run `hr --llms` and `hr capabilities`.

## Where to pick up

| Question | Page |
| --- | --- |
| Can we wake an agent after it reports `done`? | [Current upstream status](upstream-status.md) and [integration checklist](upstream-dependencies.md) |
| What should we simplify before adding features? | [Cohesion audit and acceptance plan](cohesion.md) |
| What shipped and what remains proposed? | [Roadmap](roadmap.md) |
| How could a team share an observability pipeline? | [Bundle proposal](ideas.md) |
| Why do Core, tmux and the bridge have separate jobs? | [Design decisions](decisions.md) |
| What should I check when delivery or the UI fails? | [Known issues](known-issues.md) |
| What have we actually reproduced? | [Testing findings](testing-findings.md) |
| How do I add an operation or change the ledger? | [Development](../development.md) and [architecture](../architecture.md) |

## Working example

A useful way to understand the project is to trace a single alert.
[Configure an SRE profile](../profiles.md#interactive-settings), launch it
in tmux and inspect its card with **Prefix + A → Ctrl-K**. Configure a
[watcher](../watchers.md) and preview the check. A new qualifying event
creates a mailbox request. An optional [wake policy](../messaging.md#optional-wake-ups)
can prompt an idle recipient to read it. An explicit result closes the
request. The terminal reporting `done` alone closes no mailbox work.

## Maintaining the wiki

Update the relevant page with a change's rationale, evidence and next step.
Link to the owning guide for commands. Mark proposals clearly and move
shipped work to the roadmap with its release link. Use relative links,
sanitized examples and disposable sessions for screenshots. Keep machine
paths, private messages, credentials and raw diagnostic logs out of Git.
The [status page](upstream-status.md) is generated. Edit its tracker and
tests when adding upstream dependencies.
