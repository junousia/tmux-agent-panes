# 001 · Domain packages inside the plugin

Accepted in v0.46.

## Context

TPM, manual installs and the update test run the same bin tree.
A source move must preserve the shell launchers and bridge fingerprint.
Some earlier modules imported the entire dispatcher for a validation
helper. Four import cycles also relied on deferred imports.

## Decision

Keep the installable tree self-contained. Group code by domain and
import concrete modules by their package paths. Keep package initializers
light. Share failure types in shared.errors. Use the registry for API
routing and call application code through explicit function arguments
when a feature needs another operation.

Separate the mailbox transaction adapter from the mailbox domain.
Keep identity lookup with team membership, trigger delivery with its
reservation and inbox actions independent of the picker. Put terminal
components below dashboards. Keep the existing forge package intact.

## Consequences

The CLI, wire contracts and ledger paths are stable. Internal Python
import paths changed. External scripts should invoke hr instead of
importing implementation modules. A package change invalidates the
bridge fingerprint. Existing native Core attachments survive a reload.

The contract suite checks imports inside functions as well as file-level
imports and the registered lazy handlers. Register any new dynamic import
mechanism in the graph test. Storage, integrations and UI components
depend only on their own package and shared utilities. Shared utilities
cannot import feature code.
