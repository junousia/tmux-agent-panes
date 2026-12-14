# Engineering backlog

These are follow-up checks alongside the feature roadmap. Start with
the low-power machine and measure before tuning.

| Area | Next check | Acceptance evidence |
| --- | --- | --- |
| Performance | Benchmark idle and busy wake queues at 1, 10 and 50 agents, with the Agents popup open and closed | Report CPU, Core calls, redraw counts, median and p95 input latency. Verify idle ticks make no Core calls. |
| Architecture | Review shared runner lifecycle, lock ordering and route selection | Document lock acquisition order and reproduce recovery during simultaneous rebind, tick and restart. |
| Storage | Introduce explicit migration fixtures before incompatible schema changes | Upgrade a v0.23 ledger and v0.29 mailbox copy with interrupted runs. Preserve history and uncertain states. |
| Integration | Exercise real Codex, Claude and Kiro clients across local and remote shells | Check pinned MCP identity, delivery, quiet periods, exit and explicit transfer for each supported provider. |
| Recovery | Fault-inject interruption between reservation, Core submission and persistence | Demonstrate no automatic replay and a visible uncertain history entry. |

Local baseline for v0.34 development on this host was 0.69 ms median
and 0.86 ms p95 over 100 empty in-process wake ticks after one warm-up
using temporary XDG state. This excludes Python startup, tmux and Core RPC.

## v0.39 baseline

Run `python3 -B tests/benchmark_wake.py` from the checkout. This uses
a disposable state directory and a simulated busy Core. Over 30 ticks on
the development host, the measurements were

| Queued agents | Core calls per tick | Median ms | p95 ms |
| --- | --- | --- | --- |
| 0 | 0 | 0.65 | 0.84 |
| 1 | 1 | 0.77 | 1.00 |
| 10 | 1 | 1.03 | 1.17 |
| 50 | 1 | 2.27 | 2.59 |

This measures queue bookkeeping without network or process launch cost.
The dispatcher still verifies address, creation timestamp and idle state
for each actual submission. Repeat on a low-power host before drawing
conclusions about interactive latency.
