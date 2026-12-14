"""Per-server attention state, timed reminders and local RPC."""
import asyncio
import json
import logging
import os
from pathlib import Path
import tempfile
import time

from agent_panes.integrations.herdr.core import agent_name, blocked
from agent_panes.shared.ipc import core_route
from agent_panes.forge.logs import JobStore
from agent_panes.attention.investigations import Investigations
from agent_panes.attention.inbox import Inbox, INPUT, PRIORITY
from agent_panes.attention.policies import Policies
from agent_panes.bridge.subscriptions import InboxFeed


class Attention:
    def __init__(self, bridge):
        self.bridge = bridge
        self.inbox = Inbox()
        self.jobs = JobStore()
        self.investigations = Investigations(bridge, self.jobs)
        self.feed = InboxFeed(bridge)
        self.policies = Policies()
        self.path = None
        self.server = None
        self.timer = None
        self.audit = []
        self.auto_attempts = []

    def load(self, socket, identity):
        self.path = Path(socket + ".agent-panes-attention")
        self.server = identity
        try:
            if self.path.is_symlink() or self.path.stat().st_uid != os.getuid():
                return
            data = json.loads(self.path.read_text())
            if data["server"] != identity or data["version"] != 1:
                return
            required = {"id", "address", "name", "cwd", "message", "current", "closed", "state", "time_ms"}
            if not isinstance(data["items"], list) or not all(
                    isinstance(item, dict) and required <= item.keys() and item["kind"] in PRIORITY
                    for item in data["items"]):
                return
            if not isinstance(data["snoozed"], dict) or not all(
                    isinstance(until, (int, float)) for until in data["snoozed"].values()):
                return
            self.policies = Policies(dnd_until=data["dnd_until"], rules=data["policies"])
            aliases = data.get("aliases", {})
            if not isinstance(aliases, dict):
                aliases = {}
            for address, name in aliases.items():
                self.bridge.names.set(address, name)
            self.audit = data.get("audit", [])[-100:]
            self.auto_attempts = data.get("auto_attempts", [])[-3:]
            self.inbox.items = data["items"]
            self.inbox.snoozed = data["snoozed"]
        except (OSError, KeyError, TypeError, ValueError):
            return  # First start or an incomplete handoff.

    def close(self, socket):
        if self.timer:
            self.timer.cancel()
        # A bridge handoff keeps the tmux socket. A normal server exit removes it.
        if self.path is not None and not Path(socket).exists():
            try:
                self.path.unlink()
            except OSError:
                pass

    def save(self):
        self.feed.invalidate()
        if self.path is None:
            return
        data = dict(aliases=self.bridge.names.aliases if self.bridge else {},
                    audit=self.audit, auto_attempts=self.auto_attempts,
                    server=self.server, version=1, items=self.inbox.items, snoozed=self.inbox.snoozed,
                    dnd_until=self.policies.dnd_until, policies=self.policies.rules)
        try:
            with tempfile.TemporaryDirectory(dir=self.path.parent) as temp:
                pending = Path(temp) / "inbox"
                pending.touch(mode=0o600)
                pending.write_text(json.dumps(data))
                pending.replace(self.path)
            return True
        except OSError:
            logging.getLogger(__name__).warning("Could not save Agent Panes inbox", exc_info=True)
            return False

    def observe(self, event, notice):
        kind = event.get("type")
        if "terminals" not in event and kind not in (
                "created", "restarted", "removed", "finished", "status", "turn"):
            return
        before = self.inbox.revision
        item = self.inbox.observe(event, self.bridge.core.terminals, notice)
        if self.inbox.revision != before or "terminals" in event:
            self.save()
        if "terminals" in event:
            self.schedule()
        if item and notice:
            self.bridge.enqueue(*notice, item["id"])
        elif item and kind == "status" and item["kind"] in (*INPUT, "error"):
            terminal = self.bridge.core.terminals[item["address"]]
            category = "error" if item["kind"] == "error" else "input"
            message = "reported an error" if category == "error" else "needs input"
            self.bridge.enqueue(terminal, category, message, item["id"])

    async def forge_events(self, root, address, events):
        bridge = self.bridge
        matches = []
        if bridge.core.ready:
            candidates = [dict(t) for t in bridge.core.terminals.values()
                          if not address or t["address"] == address]
            decorated = await asyncio.get_running_loop().run_in_executor(
                None, bridge.checkouts.decorate, candidates)
            matches = [t for t in decorated if t["checkout"] == root
                       and bridge.core.terminals.get(t["address"], {}).get("cwd") == t["cwd"]]
        terminal = matches[0] if len(matches) == 1 else {"address": "", "name": "Review"}
        terminal = dict(terminal, cwd=root)
        for event in events:
            item = self.inbox.add_forge(terminal, event)
            self.jobs.remember(item, event.source)
            bridge.enqueue(terminal, "forge", item["message"], item["id"])
        self.save()

    def schedule(self):
        if self.timer:
            self.timer.cancel()
        if self.inbox.snoozed:
            delay = min(self.inbox.snoozed.values()) - time.time()
            self.timer = asyncio.get_running_loop().call_later(max(0, delay), self.wake)

    def wake(self):
        for address, until in list(self.inbox.snoozed.items()):
            if until > time.time():
                continue
            del self.inbox.snoozed[address]
            item = self.inbox.current(address)
            terminal = self.bridge.core.terminals.get(address)
            if item and terminal and item["state"] == "pending":
                kind = item["kind"]
                category = "input" if kind in INPUT else "turn" if kind == "completion" else "error"
                self.bridge.enqueue(terminal, category, "snooze ended", item["id"])
        self.save()
        self.schedule()

    async def allows(self, terminal, category, item_id):
        address = terminal["address"]
        checkout = terminal.get("cwd") or "/"
        if self.policies.rules["workspace"]:
            checkout = await asyncio.get_running_loop().run_in_executor(
                None, self.bridge.checkouts.resolve, checkout)
        item = self.inbox.find(item_id)
        return (item["state"] == "pending" and self.inbox.snoozed.get(address, 0) <= time.time()
                and self.policies.allows(address, checkout, category))

    async def request(self, data):
        if data.get("version") != 1:
            raise ValueError("Unsupported attention API version")
        action = data["action"]
        if action == "trigger-reminder":
            term = self.bridge.core.terminals.get(data["address"])
            item = self.inbox.current(data["address"])
            if (data.get("route") != core_route() or not term or not blocked(term)
                    or term.get("created_ms") != data["created_ms"] or not item
                    or item["kind"] not in INPUT or item["state"] != "pending"):
                return False
            self.bridge.enqueue(term, "input", "still needs input", item["id"])
            return True
        if action in ("threads", "destinations", "prepare", "confirm"):
            return await self.investigations.request(self.inbox.find(data["id"]), data)
        if action == "jobs":
            return await self.jobs.inspect(self.inbox.find(data["id"]), data.get("job_id"))
        if action in ("ack", "dismiss", "snooze"):
            item = self.inbox.act(action, data["id"], data.get("seconds", 0))
            self.schedule()
            await self.bridge.notifications.dismiss_item(item["id"])
        elif action == "dnd":
            self.policies.set_dnd(data["seconds"])
        elif action == "policy":
            scope, mode = data["scope"], data["mode"]
            key = await asyncio.get_running_loop().run_in_executor(
                None, self.policies.target, scope, data["target"])
            self.policies.set_rule(scope, key, mode, canonical=True)
        elif action not in ("inbox", "history", "settings"):
            raise ValueError("Unknown attention action")
        if action not in ("inbox", "history", "settings"):
            self.save()
        until = self.policies.dnd_until
        if until != -1 and until <= time.time():
            until = 0
        items = self.inbox.rows(self.bridge.core.terminals, history=action == "history") if action in (
            "inbox", "history") else []
        for item in items:
            if item["live"]:
                item["name"] = agent_name(self.bridge.core.terminals[item["address"]])
        return dict(version=1, items=items, policies=self.policies.rules, dnd_until=until)
