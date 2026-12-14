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
