# Testing findings

[Wiki home](index.md) · [Open issues](known-issues.md) · [Verification guide](../development.md)

These notes summarize observations from isolated tests and supervised
sessions. They exclude personal identifiers, live mailbox contents,
private checkout names and raw terminal captures.

## Evidence by area

| Area | Evidence | Remaining uncertainty |
| --- | --- | --- |
| Delivery | A supervised Claude Code session accepted an initial wake and remained in `done` after the turn. A later wake waited. | Repeat across provider versions after the [Core gate](upstream-dependencies.md) changes. |
| Prompt safety | A provider could report idle while waiting for a human. An agent could also ask for human confirmation after a valid wake. | State and prompt readiness can diverge. Test dialogs and unsent drafts. |
| Identity | Replacing a terminal invalidates address and creation-time matches. Profile transfer requires confirmation. | A program can restart inside an unchanged terminal. |
| Scheduling | Delayed wakes stayed pending until their deadline and required a running dispatcher. | Include restarts, quiet-hour boundaries and unattended clients in follow-ups. |
| A2A | An isolated SDK client sent a request, polled and retrieved a text result. An unauthenticated request was rejected. | Single-turn text subset only. Restart loses gateway task IDs. |
| Settings | Private tmux clients exercised profile editing, binding a Kiro test terminal, shortcut conflicts and reload. | Exercise real clients on remote shells and low-power hardware. |
| Watchers | A headless test runner observed an empty batch, one alert and a repeat. One fixed-ID wake reached a test terminal. Failed checks and duplicate alerts produced no additional request. | Validate actual observability feeds, label stability and false positives locally. |
| Mail migration | The test suite checks revision 1 to 2, transaction rollback and old-reader refusal. | Back up before upgrading clients that share a ledger. |

## How to reproduce safely

Use disposable HOME and XDG directories, a private Core session and
a separate tmux socket. The integration harness provisions these for
its terminal tests. Run from the checkout.

```sh
python3 -B -m unittest discover -s tests -k test_watchers -k test_wake
python3 -B -m unittest discover -s tests -k test_settings -k test_cards
python3 -B -m unittest discover -s tests -k test_migrations
python3 -B tests/benchmark_wake.py
```

Record the plugin, Core, tmux, provider and Python versions, test method,
expected outcome and actual observations. Separate simulated results from
real-provider evidence. The [benchmark baseline](../engineering-backlog.md)
covers queue bookkeeping. It cannot establish interactive latency on
a different machine. Compare the picker open and closed, with and without
live preview, before changing refresh policy.
