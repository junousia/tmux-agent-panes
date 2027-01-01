# Testing findings

[Wiki home](index.md) · [Open issues](known-issues.md) · [Verification guide](../development.md)

These notes summarize observations from isolated tests and supervised
sessions. They exclude personal identifiers, live mailbox contents,
private checkout names and raw terminal captures.

## Evidence by area

| Area | Evidence | Remaining uncertainty |
| --- | --- | --- |
| Delivery | A supervised Claude Code session accepted an initial wake and remained in `done` after the turn. A later wake waited. | Repeat across provider versions after the [Core gate](upstream-dependencies.md) changes. |
| Opt-in done wake | Private Core 0.1.23 on Linux delivered one fixed notice to a stand-in reporting claude-code done. With default settings the same request waited. | The fixture verifies transport only. A real prompt or process can change before delivery. |
| Two real Claude Code clients | On private Core 0.1.23 both reached `done`. With unguarded wakes enabled, Alpha delegated an arithmetic request. `hr wake serve` woke Beta automatically and Beta recorded the correct result. A second approved request woke Alpha to retrieve it. All three wakes recorded `unguarded_done`. | Results alone did not wake Alpha. Both clients had explicit mail instructions and tool permissions. Other providers and the read-to-write race remain unverified. |
| Mixed-client round trip | With Core 0.1.23, Claude Code and OpenCode 2.5.1 completed three dependent requests (391, 480, 1920) after one operator approval. Seven unique wake submissions included three result wakes. | Claude used unguarded done. OpenCode ran standalone with MiniMax and reported idle. Both had specific tool permissions and instructions. |
| Prompt safety | A provider could report idle while waiting for a human. An agent could also ask for human confirmation after a valid wake. | State and prompt readiness can diverge. Test dialogs and unsent drafts. |
| Identity | Replacing a terminal invalidates address and creation-time matches. Profile transfer requires confirmation. | A program can restart inside an unchanged terminal. |
| Scheduling | Delayed wakes stayed pending until their deadline and required a running dispatcher. | Include restarts, quiet-hour boundaries and unattended clients in follow-ups. |
| A2A | An isolated SDK client sent a request, polled and retrieved a text result. An unauthenticated request was rejected. | Single-turn text subset only. Restart loses gateway task IDs. |
| Settings | Private tmux clients exercised profile editing, binding a Kiro test terminal, shortcut conflicts and reload. | Exercise real clients on remote shells and low-power hardware. |
| Watchers | A headless test runner observed an empty batch, one alert and a repeat. One fixed-ID wake reached a test terminal. Failed checks and duplicate alerts produced no additional request. | Validate actual observability feeds, label stability and false positives locally. |
| Mail migration | Tests cover passive reads, explicit upgrade, revisions 1 through 3, rollback and old-reader refusal. | Back up before upgrading clients that share a ledger. |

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

## Cohesion checks on Linux

Compared the working tree with v0.52.0 (`5cd154f`) on tmux 3.8, Core
0.1.23 and Python 3.14.4. The private tmux tests use a stand-in agent.
At 80 and 120 columns, detaching and opening a split retained the original
terminal ID. A separate test bound a mailbox from Wake-ups. The delegated
wake test approved and cancelled a child while its parent remained pending.

During one local six-second title burst, the picker benchmark measured
0.03 CPU seconds for each build. Peak sampled RSS was 85.1 MiB on the
baseline and 83.6 MiB on the working tree. Other tests ran concurrently.
The simulated wake benchmark with 50 busy agents used one lookup per
tick and took 2.85 ms at the median over 30 ticks. Repeat on the affected
machine before drawing conclusions about interactive latency.

```sh
python3 -B -m unittest discover -s tests -k test_cohesion -k test_select_delegated_wake
python3 -B tests/benchmark_picker.py --baseline 5cd154f
python3 -B tests/benchmark_wake.py
```

## Native dashboard comparison

Ran `python3 -B tests/benchmark_picker.py --baseline b13782e` twice with private
tmux 3.8 and Core 0.1.23 sessions. Both versions used the native dashboard.
The probe emits 160 terminal titles in four seconds.

| Build | Sample duration | CPU time | Peak sampled RSS |
| --- | ---: | ---: | ---: |
| v0.54.0 | 6.06 s | 0.06 s | 85.2 MiB |
| Initial simplification | 6.02 s | 0.06 s | 84.1 MiB |
| v0.54.0 repeat | 6.00 s | 0.06 s | 85.2 MiB |
| Final simplification | 6.02 s | 0.07 s | 83.8 MiB |

This short comparison only checks for an obvious regression. It cannot
establish an improvement or measure input latency on the slower host.
The combined Workspaces test exercises detached terminal preview and focus.
The native preview test checks that an obsolete fzf override creates no
on-disk preview and another agent's state change leaves the selection alone.

Before the feature removals, the full 311-test suite passed on tmux 3.8 with Python 3.14.4, both
optional SDKs and the companion Workspaces checkout. A separate set of
29 dashboard, attention and inbox checks passed on tmux 3.6 with fzf absent
from PATH. The Linux wake fixtures copy the interpreter under a provider name.
Use a system interpreter that can still locate its standard library when
copied. A relocated standalone Python 3.13 build failed to import encodings
before either fixture could bind a mailbox.

## Feature removal checks

The removal pass completed 308 tests with the companion Workspaces checkout,
tmux 3.8, Core 0.1.23 and the optional MCP SDK. Two additional handoff tests
passed in the subsequent 145-test unit and contract run. The old A2A SDK
checks were retired with the listener. Tests exercise stale commands,
historical export, restricted MCP profiles and trigger runner authorization.

On tmux 3.6, 31 focused dashboard, inbox and bridge checks passed without
fzf on PATH. Separate private upgrades from v0.52.0 and v0.54.0 kept the
pane token and terminal address, captured fresh output after handoff and
left one control client. The upgrade probe used a stand-in Kiro terminal.

A final six-second picker comparison sampled 0.04 CPU seconds and 85.3 MiB
peak RSS on v0.54.0 versus 0.06 CPU seconds and 83.7 MiB on the working
tree. At this scale the timing varies by a few clock ticks. No speedup
has been established.
