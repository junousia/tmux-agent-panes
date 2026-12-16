# Proposals and deferred ideas

[Wiki home](index.md) · [Roadmap](roadmap.md)

## Portable bundles

**Proposed, unimplemented.** A team should be able to share a reviewed
observability pipeline through a Git repository. The recipient chooses
their own provider, credentials, workspaces and activation policy.
Today `hr agent export` covers public card metadata only. There is no
`hr bundle` command.

```text
sre-observability/
  bundle.toml
  agents/incident-investigator.toml
  agents/kubernetes-specialist.toml
  watchers/production-alerts.toml
  scripts/check-alerts.py
  prompts/investigate-incident.md
  workflows/incident-response.toml
  README.md
```

Use a versioned manifest and symbolic names for tasks, skills, prompts
and dependencies. Resolve names into local IDs at install time. Reuse
the existing profile, watcher, mailbox, workflow and mission engines.
Namespace resources so two packages can both define a reviewer.

| Share after review | Resolve locally | Exclude from exports |
| --- | --- | --- |
| Profiles, cards, prompts, scripts, checks and skill definitions | Provider, repository paths, interpreter, endpoint and secret references | Credentials, environment dumps and machine-specific command arguments |
| Workflow graphs, mission templates and proposed wake policies | Team assignments, permissions, budgets, trusted senders and activation | Live bindings, mailbox contents, task runs, deduplication state and approvals |

### Proposed sequence

These are discussion milestones. No versions are reserved.

1. **0.52** — Specify the manifest. Validate a local directory and show
   the plan without executing scripts. Install disabled.
2. **0.53** — Namespace resources and resolve typed variables with local
   overrides. Detect collisions and missing executables.
3. **0.54** — Resolve workflow references, mission templates and
   provider-specific agent instructions.
4. **0.55** — Support pinned Git revisions, private GitLab and GitHub,
   reproducible updates and rollback. Keep credentials with local tooling.
5. **0.56** — Add the settings UI, review changes to executable files and
   permissions, and require explicit activation.
6. **0.57** — Export sanitized definitions and add authoring checks.
7. **0.58** — Publish reviewed examples for SRE, CI and code review.
   Consider a separate examples repository once the format is stable.

### First acceptance scenario

Install the same bundle into two disposable environments with different
providers. Show the planned changes, map an endpoint and credential
reference, and verify install runs no code. After approval, dry-run a
fixture. An empty batch sends nothing. A new qualifying alert creates one
request. Repeating it after restart sends nothing. Exercise escalation,
resolution, rollback and removal without losing unrelated configuration.
Keep a read-only investigation prompt and require separate authorization
for production changes.

## Other automation ideas

Use the [watcher contract](../watchers.md) for deployment failures,
certificate expiration, dependency changes and cost anomalies. Keep
conditions deterministic and emit only relevant fields. An authenticated
external receiver can feed `hr watcher ingest`. A native public webhook
listener and remote bundle registry remain separate design questions.

Consider richer A2A interactions only after deciding how to persist task
IDs, handle cancellation and scope remote access. The current gateway
keeps tasks in memory and suppresses automatic wakes.
