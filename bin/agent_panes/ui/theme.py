"""Semantic colors and Axolotl selection styles shared by native views."""
from agent_panes.shared.formatting import sgr_color


def palette(active, accent):
    highlight = sgr_color(active, "colour237", background=True) + ";38;5;255"
    return highlight, sgr_color(accent, "cyan")


# The order keeps waiting requests and failures visible ahead of routine work.
STATUS = {
    "blocked": ("●", "Waiting", "1;33"),
    "error": ("!", "Error", "1;31"),
    "working": ("◉", "Working", "36"),
    "done": ("✓", "Done", "32"),
    "idle": ("○", "Idle", "2"),
    "live": ("·", "Live", ""),
}

KIND_COLORS = {
    "ci": "1;33", "review": "1;36", "approval": "32",
    "permission": "1;33", "question": "1;36", "input": "1;33",
    "completion": "32", "error": "1;31", "exit": "2",
}

MESSAGE_STYLES = {"done": "32", "open": "1;33", "failed": "31", "declined": "31", "request": "36",
          "result": "1;32", "broadcast": "35", "reply": "36"}


ALERT = {"blocked", "review", "approval", "uncertain", "pending", "open"}
ERROR = {"error", "failed", "rejected", "limited", "declined", "blocked_by_policy"}
GOOD = {"done", "passed", "accepted", "submitted", "requested", "idle"}


def operation_style(state):
    if state in ALERT:
        return "1;33"
    if state in ERROR:
        return "31"
    return "32" if state in GOOD else ""
