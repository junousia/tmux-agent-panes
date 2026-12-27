"""Operator explanations for the last recorded wake observation."""
from agent_panes.shared.formatting import clean


def wake_reason(state, detail):
    reason = {
        "pending": "operator approval needed",
        "scheduled": "waiting for scheduled time",
        "submitted": "notice sent to terminal",
        "sending": "submission in progress",
        "uncertain": "check the terminal first · no automatic replay",
        "blocked": "check repository policy",
        "failed": "inspect hr wake history",
    }.get(state, "")
    if state == "queued":
        reason = {
            "waiting_blocked": "needs input · open the agent",
            "core_error": "Core could not verify the terminal",
            "waiting_done": "agent done, waiting for idle",
            "waiting": "waiting for idle",
            "busy": "terminal busy",
            "not_idle": "waiting for idle",
            "changed_agent": "agent changed · verify the recipient",
            "unavailable": "terminal unavailable",
            "wake_config_error": "check [wake] in agents.toml",
            "unverified_foreground": "cannot verify foreground program",
            "quiet": "quiet hours",
            "daily_limit": "daily wake limit reached",
        }.get(detail, detail or "awaiting dispatch")
    elif state == "cancelled":
        reason = {
            "target_exited": "recipient exited · mail retained",
            "stale_target": "original terminal no longer available",
            "read_or_completed": "already read or completed",
            "operator_cancelled": "cancelled by operator",
            "route_changed": "delivery settings changed",
            "binding_changed": "mailbox binding changed",
        }.get(detail, detail or "")
    elif detail:
        reason = " · ".join(filter(None, (reason, detail)))
    return clean(reason)
