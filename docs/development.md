# Extending tmux-agent-panes

Read the [package decision](decisions/001-package-boundaries.md) and
[ownership guide](architecture.md#package-boundaries) before adding a feature.

Before adding a feature, identify the existing launch, monitoring,
coordination or automation workflow it improves. Describe how it reduces
steps, makes failure easier to diagnose or improves reliability. Reuse an
existing command or panel when possible. Keep specialized protocols out of
the default UI and preserve existing automation contracts.

## Add an operation

1. Put the operation beside its domain peers. Keep Core requests out of
   SQLite transactions. Preserve identity checks where state is written.
2. Declare required and optional fields in api/registry.py or its message
   and team schemas. Add the domain handler if needed. Validate inputs
   before executing side effects. Keep capabilities and errors stable.
3. Add CLI syntax in cli/headless_cli.py or the domain parser. Reserve
   a new top-level name in cli/routes.py. Check the literal hr -- escape.
4. MCP access requires an explicit decision. Leave new operations
   private by default. Review caller scope, tool exposure and profile
   permissions before enabling access. Test denied requests too.
5. For persistent changes follow the [ledger procedure](architecture.md#ledger-migrations).
   For panels reuse [terminal components](architecture.md#terminal-components).
6. Add tests, update user examples and document ownership changes.
   The API fixture records the v0.40 contract. Preserve old required
   fields and supported optional fields when adding methods.

## Verify a checkout

Run from the repository root with the plugin dependencies on PATH.

```sh
python3 -B -m unittest discover -s tests -k unit -k contract
TEST_TMUX_WORKSPACES=../tmux-workspaces python3 -B -m unittest discover -s tests
python3 -B tests/benchmark_wake.py
```

Unit and contract checks cover import direction, API compatibility,
MCP permissions, historical SQLite schemas and wake call counts.
Integration tests use private tmux and Core sessions. Use a Git checkout
with an initial commit for workspace tests. Run with both the minimum
supported tmux and a floating-pane capable build. Confirm which binary
is first on PATH using `tmux -V`.

Compare benchmark timings on the same host under similar load. The
automatic regression check budgets requests per simulated tick instead
of comparing noisy wall times. For interactive latency use the
[picker benchmark](architecture.md#checking-picker-refresh-costs).

## Ship agent documentation

Edit the relevant Markdown guide or the topic list in
`tools/build_reference.py`. Run `python3 -B tools/build_reference.py`
after updating the release version, before tagging. The generated index
links to the matching release. The full guide lives inside bin so copied
installations can serve individual topics without the source docs.
Check freshness with `python3 -B -m unittest discover -s tests -k test_reference`.
