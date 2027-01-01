"""Searchable destinations in Agents. Navigation keys stay on the dashboard."""
AGENT = (("Ctrl-T", "Delegate", "\x14"), ("Ctrl-G", "Repository", "\x07"),
         ("Ctrl-K", "Agent card", "\x0b"))
SERVER = (("Ctrl-F", "Conversations", "\x06"), ("Ctrl-E", "Automation", "\x05"),
          ("Ctrl-P", "Health", "\x10"), ("Ctrl-B", "Settings", "\x02"))
ACTIONS = AGENT + SERVER

HELP = {
    "\x14": "Send tasks to idle agents or review drafts and delivery history",
    "\x07": "Git & CI · Review pull requests, merge requests and CI jobs",
    "\x0b": "Inspect skills and workspace or bind a mailbox",
    "\x17": "Browse Git worktrees for this checkout",
    "\x06": "Read messages, approve wakes and check results",
    "\x05": "Inspect schedules, saved tasks, watchers, triggers and workflows",
    "\x10": "Check operations, deliveries and runner status",
    "\x02": "Configure profiles, mailboxes, permissions, wake-ups and shortcuts",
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
    return "System" if action in SERVER else "Agent"
