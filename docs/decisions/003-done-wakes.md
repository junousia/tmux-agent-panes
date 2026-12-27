# 003 · Limit unguarded delivery to generated wake notices

Core 0.1.23 lacks an atomic send condition for completed turns. Operators
can explicitly accept the remaining race for mailbox wakes. Keep this
policy in communication.wake_notice. Public send parameters, MCP and
shared idle eligibility must never grant the exception.

Both delivery paths use api.terminal for terminal summaries, the local
lock and ambiguous RPC outcomes. This avoids importing headless from a
registered handler or adding an unsafe public send flag. Retire the
unguarded path after the [upstream checks](../wiki/upstream-dependencies.md)
pass. Keep the consent boundary when changing delivery conditions.
