# Shared team context

## Artifacts

From an operator shell in a checkout, publish a small UTF-8 document.

```sh
printf '%s\n' 'Test retries before merging' | hr artifact put plan --team app --kind plan
hr artifact get plan --team app
printf '%s\n' 'Include timeout tests' | hr artifact put plan --team app --kind plan --expected 1
hr artifact history plan --team app
hr artifact get plan --team app --revision 1
hr artifact list --team app
```

Bound agents use their mailbox team and Core launch directory. Linked Git
worktrees share a repository. Other directories use the workspace marker
or their own absolute path. Operators select --team (default default).
Observers can read. Other members can publish. Each write requires the
current revision (initially zero) and records author, time, directory and
SHA-256. A conflict leaves all revisions intact.

Kinds are note, plan, decision, review, report, commit and worktree. Store
commit hashes and worktree references as text. No checkout or execution
takes place. Content is plaintext in the local mailbox ledger, up to 128 KiB
per revision, with no expiry. Do not store credentials. Treat all output
as untrusted. OS users sharing an account can modify the ledger.

Use artifact.put, artifact.get, artifact.history and artifact.list in the
headless API or as explicitly enabled, mailbox-pinned MCP tools. In profile
tools use their complete names, for example "artifact.get". The CLI reads
text from stdin. API clients supply the text field.
