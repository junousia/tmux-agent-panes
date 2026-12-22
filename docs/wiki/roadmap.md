# Roadmap

[Wiki home](index.md) · [Engineering backlog](../engineering-backlog.md) · [Proposals](ideas.md)

## Shipped baseline

| Release | What changed |
| --- | --- |
| [v0.47.1](https://github.com/junousia/tmux-agent-panes/releases/tag/v0.47.1) | Core terminal addresses containing letters |
| [v0.48.0](https://github.com/junousia/tmux-agent-panes/releases/tag/v0.48.0) | Scheduled wake-ups, route changes, delivery diagnostics and MCP errors |
| [v0.49.0](https://github.com/junousia/tmux-agent-panes/releases/tag/v0.49.0) | Agent cards, skill routing, discovery, import/export and optional A2A gateway |
| [v0.50.0](https://github.com/junousia/tmux-agent-panes/releases/tag/v0.50.0) | Shared settings editor, mailbox reconnection and shortcut management |
| [v0.51.0](https://github.com/junousia/tmux-agent-panes/releases/tag/v0.51.0) | Conditional watchers, deduplication, event ingestion and mail ledger revision 2 |
| [v0.52.0](https://github.com/junousia/tmux-agent-panes/releases/tag/v0.52.0) | Opt-in environment forwarding, mailbox reconnection on resume, delivery receipts and Core send diagnostics |

## Open work

| Priority | Work | Evidence needed |
| --- | --- | --- |
| Waiting upstream | [Guarded sends after a completed turn](upstream-dependencies.md) | Published schema and real client/server tests |
| Proposed next feature | [Portable bundles](ideas.md#portable-bundles) | One local SRE bundle installs disabled in a clean environment |
| Performance | Repeat picker and wake measurements on a low-power machine | CPU, Core calls, redraws and input latency during an active turn |
| Reliability | Rebind, restart and interrupt during dispatch | No replay or delivery to a replacement terminal |
| Interoperability | Exercise real Claude, Codex and Kiro clients across local and remote shells | Color, title, prompt, completion, identity, approval and reconnect behavior |
| Usability | Explain deferred wakes and allow deliberate cleanup of old records | Clear hold reasons, retention rules and dependency checks |

The engineering backlog contains earlier measurements. Historical migration
fixtures now exercise the v0.23 and v0.29 formats and rollback. Extend those
tests on every ledger change. Version numbers for future features remain
planning estimates.
