# Known issues and operating limits

[Wiki home](index.md) · [Troubleshooting](../troubleshooting.md) · [Test evidence](testing-findings.md)

## A completed turn can leave a wake waiting

Run `hr agent get ADDRESS`, `hr message status REQUEST_ID` and
`hr wake history` as appropriate. A request can be durable while
delivery is pending. A terminal in `done` is ineligible for automatic
input by default. [Opting into unguarded notices](../messaging.md#optional-wakes-after-done)
accepts a race with shell input or a draft. See the [upstream checklist](upstream-dependencies.md).

**For an existing session**, resume it in tmux and ask the bound agent to
run `hr message inbox --unread`. Have it acknowledge the item or file
a result after reviewing it. Reading alone leaves it unread. Recheck
the original request before resending. A queued wake for a completed
or acknowledged request should be cancelled on the next tick.

**For unattended work**, consider a dedicated noninteractive worker
that checks a durable inbox on startup and exits when finished. This
requires an adapter with identity, retry and cost controls. Ordinary
scheduled scripts run in fresh Core terminals with no mailbox binding.
A watcher can filter and queue work today, but queueing alone cannot
restart an interactive turn. For the same-session path, evaluate a
reviewed, pinned build containing the upstream change and a matching
plugin patch in a disposable environment. A Core change alone leaves
the plugin's default idle checks in place.

Do not force a status report to `idle` at turn end. A late report can
overwrite a newer blocked or working state. Reading the state and typing
in two steps also leaves a race. A [field report on #154](https://github.com/herdrdev/herdr-core/issues/154#issuecomment-7424627814)
describes both problems.

## Fast diagnosis

| Symptom | First check | Next step |
| --- | --- | --- |
| Agents popup exits immediately | Run `hr doctor` in the affected server. Compare shell and tmux PATH. | Follow the [PATH and bridge recovery guide](../troubleshooting.md). |
| No notification | Check toast categories, quiet mode, visibility and tmux version. | Test in another pane. A toast and a mailbox wake have separate rules. |
| Mail exists but nothing wakes | Check message kind, route, trusted sender, runner, budget and eligibility. | Only requests can queue a wake. Configure the route before sending. |
| Terminal appears idle during a dialog | Inspect the actual prompt and current Core status. | Keep human approval in control. Record provider/version and reproduction before changing policy. |
| Mailbox points to an old process | Compare address and creation timestamp. | Use **hr setup → Mailboxes**. Review history transfer and restore required wake routes. |
| Watcher rejects a replacement agent | Review `hr agent card NAME` and the watcher history. | Confirm the new recipient explicitly. Rebinding a mailbox does not repin a watcher. |
| Core reports that the registry writer stopped | Check storage and server health. | Use the [Core recovery procedure](../troubleshooting.md) before retrying. Check for an existing launch first. |
| Older client rejects the mailbox ledger | Compare versions across plugin copies and runners. | Upgrade together and [migrate explicitly](../messaging.md#upgrading-an-existing-mailbox). Result wakes require revision 3. v0.51.0 and v0.52.0 only support up to revision 2. Avoid manually lowering the revision. |

## Deferred investigations

- Explain why a wake remains queued without requiring a live tick.
  A tick can actually deliver work. Use read-only history first.
- Design retention and explicit cleanup for tasks, missions, artifacts
  and old mailbox names. Preserve audit history and referenced records.
- Decide how to replace a declined prerequisite while preserving mission
  history. Review the current graph before launching replacement work.

## Resume opens a different Core terminal

Provider resume arguments restore conversation context. Mailbox access
belongs to a pinned Core terminal. The v0.52.0 [resume chooser](../messaging.md#reopening-a-conversation)
offers a verified live attachment or an explicit transfer for an exited
terminal. The chooser cannot identify which transcript the provider will
open. Detached live terminals preserve their wake configuration.

## Shell exports differ inside an agent

Core starts programs from its own environment. The v0.52.0
[launch overrides](../profiles.md#forwarding-shell-variables) forward
only configured exports. Global names are optional, while profile and
CLI names must be present. No gateway is forwarded automatically. A private
0.1.23 probe found RPC overrides in `terminals.json`. Use a credential
provider for secrets. A running terminal keeps its original environment.
