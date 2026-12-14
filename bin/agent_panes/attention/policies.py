"""Notification policy precedence and validation."""
import math
import time
from pathlib import Path

from agent_panes.integrations.workspaces.checkouts import checkout_id


SCOPES = frozenset(("agent", "workspace"))
MODES = frozenset(("all", "input", "off", "default"))
CATEGORIES = frozenset(("input", "turn", "error", "exit", "forge"))


class Policies:
    """In-memory DND and notification rules for one tmux server.

    Callers own loading and saving the public state. DND takes precedence over
    rules, agent rules take precedence over checkout rules, and the default
    permits every supported category.
    """

    def __init__(self, *, dnd_until=0, rules=None, clock=time.time):
        self.clock = clock
        self.dnd_until = 0
        self.rules = {"agent": {}, "workspace": {}}
        if rules is not None:
            self._load_rules(rules)
        if dnd_until != 0:
            self.set_dnd(dnd_until, absolute=True)

    def set_dnd(self, seconds, *, absolute=False):
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
            raise ValueError("DND duration must be seconds")
        if not math.isfinite(seconds) or seconds < -1:
            raise ValueError("DND duration must be -1 or a non-negative number of seconds")
        if seconds == -1:
            self.dnd_until = -1
        elif seconds == 0:
            self.dnd_until = 0
        elif absolute:
            self.dnd_until = float(seconds)
        else:
            self.dnd_until = self.clock() + seconds
        return self.dnd_until

    def set_rule(self, scope, target, mode, *, canonical=False):
        if scope not in SCOPES:
            raise ValueError("Policy scope must be agent or workspace")
        if mode not in MODES:
            raise ValueError("Policy mode must be all, input, off, or default")
        key = target if canonical else self.target(scope, target)
        if mode == "default":
            self.rules[scope].pop(key, None)
        else:
            self.rules[scope][key] = mode
        return self.rules[scope].get(key)

    def allows(self, address, checkout, category):
        if category not in CATEGORIES:
            return False
        now = self.clock()
        if self.dnd_until == -1 or self.dnd_until > now:
            return False
        agent = self.rules["agent"].get(address)
        if agent is not None:
            return self._permits(agent, category)
        workspace = self.rules["workspace"].get(checkout)
        if workspace is not None:
            return self._permits(workspace, category)
        return True

    @staticmethod
    def _permits(mode, category):
        return mode == "all" or (mode == "input" and category == "input")

    @staticmethod
    def target(scope, target):
        if not isinstance(target, str) or not target.strip():
            raise ValueError("Policy target must be a non-empty string")
        target = target.strip()
        if any(ord(char) < 32 or ord(char) == 127 for char in target):
            raise ValueError("Policy target cannot contain control characters")
        if scope == "agent":
            if "/" in target:
                raise ValueError("Agent target must be a local Core address")
            return target
        try:
            return checkout_id(str(Path(target).expanduser()))
        except (OSError, RuntimeError) as error:
            raise ValueError(f"Unable to resolve workspace target: {error}") from error

    def _load_rules(self, rules):
        if not isinstance(rules, dict) or set(rules) - SCOPES:
            raise ValueError("Policy rules must contain agent and workspace scopes")
        for scope in SCOPES:
            values = rules.get(scope, {})
            if not isinstance(values, dict):
                raise ValueError(f"{scope} policy rules must be an object")
            for target, mode in values.items():
                self.set_rule(scope, target, mode)
