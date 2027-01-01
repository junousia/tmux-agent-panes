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
| [v0.53.0](https://github.com/junousia/tmux-agent-panes/releases/tag/v0.53.0) | Connected settings and automation, per-request approvals, opt-in result and completed-turn wakes, explicit mailbox upgrades |
| [v0.54.0](https://github.com/junousia/tmux-agent-panes/releases/tag/v0.54.0) | Searchable actions, agent-specific conversations, direct navigation from Operations and clearer wake status |
| [v0.55.0](https://github.com/junousia/tmux-agent-panes/releases/tag/v0.55.0) | Native views, shorter action menu and retirement of the HTTP gateway, missions and standalone artifacts |

## Simplification · v0.55.0

The [scope review](cohesion.md#simplification-review) covers native-only
views, the shorter action list, diagnostics, configuration retirement and
[retirement of the gateway, missions and artifacts](../teams.md#upgrade-guide). See the [interactive guide](../interactive.md)
for all shortcuts and the [benchmark](testing-findings.md#native-dashboard-comparison)
for the isolated comparison with v0.54.0.

## Next focus · Cohesion

The [product audit](cohesion.md) proposes 1.0 as a quality target.
v0.53.0 fixes passive mailbox upgrades and loss of result consent in Settings.
The [local integration pass](cohesion.md#local-integration-pass) connects
agent settings, request approvals and runner diagnostics. First-time use
and low-power measurements remain open.
Mailboxes on revision 1 or 2 require an [explicit upgrade](../messaging.md#upgrading-an-existing-mailbox) before writes.

## Open work

| Priority | Work | Evidence needed |
| --- | --- | --- |
| Waiting upstream | [Guarded sends after a completed turn](upstream-dependencies.md) | Published schema and real client/server tests |
| Deferred proposal | [Portable bundles](ideas.md#portable-bundles) | One local SRE bundle installs disabled in a clean environment |
| Performance | Repeat picker and wake measurements on a low-power machine | CPU, Core calls, redraws and input latency during an active turn |
| Reliability | Rebind, restart and interrupt during dispatch | No replay or delivery to a replacement terminal |
| Interoperability | Exercise real Claude, Codex and Kiro clients across local and remote shells | Color, title, prompt, completion, identity, approval and reconnect behavior |
| Usability | Explain deferred wakes and allow deliberate cleanup of old records | Clear hold reasons, retention rules and dependency checks |

The engineering backlog contains earlier measurements. Historical migration
fixtures now exercise the v0.23 and v0.29 formats and rollback. Extend those
tests on every ledger change. Version numbers for future features remain
planning estimates.
