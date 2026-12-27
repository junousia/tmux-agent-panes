"""Searchable Agents actions. Keep filtering separate from terminal search."""
VIEW = (("Enter", "Open", "\r"), ("Ctrl-S", "Split", "\x13"), ("Ctrl-/", "Preview", "\x1f"),
        ("Ctrl-L", "Follow", "\x0c"), ("Ctrl-Y", "Preview up", "\x19"), ("Ctrl-V", "Preview down", "\x16"))
AGENT = (("Ctrl-K", "Agent card", "\x0b"), ("Ctrl-N", "Rename", "\x0e"),
         ("Ctrl-T", "Tasks", "\x14"), ("Ctrl-G", "Git & CI", "\x07"))
SERVER = (("Ctrl-F", "Conversations", "\x06"), ("Ctrl-E", "Automation", "\x05"),
          ("Ctrl-P", "Operations", "\x10"), ("Ctrl-B", "Settings", "\x02"),
          ("Tab", "Group", "\t"), ("Ctrl-R", "Refresh", "\x12"))
ACTIONS = VIEW + AGENT + SERVER


HELP = {
    "\r": "Focus the pane or reattach this terminal",
    "\x13": "Open the same terminal in a split to the right",
    "\x1f": "Show or hide the terminal preview",
    "\x0c": "Toggle live preview updates",
    "\x19": "Scroll the preview up one page",
    "\x16": "Scroll the preview down one page",
    "\x0b": "Inspect skills and assignments or bind a mailbox",
    "\x0e": "Change the agent display name",
    "\x14": "Compose a task or review drafts and delivery history",
    "\x07": "Review pull requests, merge requests and CI jobs",
    "\x17": "Browse Git worktrees for this checkout",
    "\x06": "Read messages, approve wakes and check results",
    "\x05": "Inspect schedules, watchers, triggers, workflows and runners",
    "\x10": "Check agent activity, deliveries and runner status",
    "\x02": "Configure profiles, mailboxes, permissions, wake-ups and shortcuts",
    "\t": "Cycle agent grouping",
    "\x12": "Refresh agents and reload cards",
}


def matches(actions, query, selected):
    words = query.casefold().split()
    for action in actions:
        shortcut, name, key = action
        if not selected and action not in SERVER:
            continue
        description = f"{name} {shortcut} {HELP[key]}".casefold()
        if all(word in description for word in words):
            yield action


def group(action):
    if action in VIEW:
        return "View"
    return "Tools" if action in SERVER else "Agent"
