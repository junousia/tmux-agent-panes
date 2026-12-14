"""Attention episodes are independent of terminal lifetime and toast delivery."""
import time
from uuid import uuid4

from agent_panes.integrations.herdr.core import agent_name
from agent_panes.shared.formatting import clean


INPUT = ("permission", "question", "input")
PRIORITY = {"ci": 1, "review": 1, "approval": 2, "permission": 0, "question": 0, "input": 0, "error": 1, "completion": 2, "exit": 3}
HISTORY_LIMIT = 200


def reason(terminal):
    status = terminal.get("status") or {}
    kind = status.get("kind")
    if kind in ("permission", "approval", "confirm"):
        return "permission"
    if kind in ("question", "ask", "prompt"):
        return "question"
    return "input"


class Inbox:
    def __init__(self):
        self.items = []
        self.snoozed = {}
        self.revision = 0

    def current(self, address):
        return next((i for i in reversed(self.items)
                     if i["address"] == address and i["current"]), None)

    def retire(self, address, *, closed=False):
        item = self.current(address)
        if item:
            self.revision += 1
            item["current"] = False
            if item["state"] == "pending" and item["kind"] in (*INPUT, "completion"):
                item["state"] = "resolved"
        if closed:
            self.revision += 1
            self.snoozed.pop(address, None)
            for entry in self.items:
                if entry["address"] == address:
                    entry["closed"] = True

    def add(self, terminal, kind, message, *, closed=False):
        address = terminal["address"]
        self.retire(address, closed=closed)
        status = terminal.get("status") or {}
        detail = status.get("msg") if not closed else None
        if kind in INPUT:
            detail = message
        now = int(time.time() * 1000)
        item = dict(id=uuid4().hex[:12], address=address, name=clean(agent_name(terminal))[:100],
                    cwd=terminal.get("cwd") or "", kind=kind, message=clean(detail or message)[:240],
                    time_ms=(terminal.get("status_ms") if kind in INPUT else None) or now,
                    state="pending", current=not closed, closed=closed)
        return self.record(item)

    def add_forge(self, terminal, event):
        # A review event must never retire a live permission prompt.
        address = terminal["address"]
        for previous in reversed(self.items):
            if (previous.get("url") == event.url and previous["state"] == "pending"
                    and (previous["kind"] == "ci") == (event.kind == "ci")):
                previous["state"] = "resolved"
        return self.record(dict(id=uuid4().hex[:12], address=address, name=clean(agent_name(terminal))[:100],
                                cwd=terminal["cwd"], kind=event.kind, message=clean(event.message)[:240],
                                ref=event.ref, url=event.url, time_ms=int(time.time() * 1000),
                                state="pending", current=False, closed=not address))

    def record(self, item):
        self.revision += 1
        self.items.append(item)
        if len(self.items) > HISTORY_LIMIT:
            # Never evict an active request just because other agents are busy.
            for index, old in enumerate(self.items[:-1]):
                if not old["current"]:
                    self.items.pop(index)
                    break
        return item

    def reconcile(self, terminals):
        """Recover waiting agents without replaying notifications on reconnect."""
        for address in {i["address"] for i in self.items if not i["closed"]} - terminals.keys():
            self.retire(address, closed=True)
        for terminal in terminals.values():
            self.sync_status(terminal)

    def sync_status(self, terminal):
        address = terminal["address"]
        status = terminal.get("status") or {}
        state = status.get("state")
        previous = self.current(address)
        if state == "blocked":
            kind = reason(terminal)
            fallback = {"permission": "Approval requested", "question": "Waiting for your answer"}
            message = clean(status.get("msg") or fallback.get(kind) or status.get("kind") or "needs input")[:240]
            if previous and previous["kind"] == kind and previous["message"] == message:
                return
            return self.add(terminal, kind, message)
        if state in ("done", "error"):
            kind = "completion" if state == "done" else "error"
            if not previous or previous["kind"] != kind:
                return self.add(terminal, kind, "finished a turn" if state == "done" else "reported an error")
        elif previous and (previous["kind"] in INPUT or state == "working"):
            self.retire(address)

    def observe(self, event, terminals, notice):
        if "terminals" in event:
            self.reconcile(terminals)
            return
        address = event.get("terminal")
        kind = event.get("type")
        if kind in ("created", "restarted", "removed"):
            self.retire(address, closed=True)
        if kind in ("created", "restarted", "status"):
            return self.sync_status(terminals[address])
        if notice:
            terminal, category, message = notice
            if category == "turn":
                previous = self.current(address)
                if previous and previous["kind"] in (*INPUT, "completion", "error"):
                    return
                return self.add(terminal, "completion", message)
            return self.add(terminal, category, message, closed=True)
        if kind == "turn" and (event.get("data") or {}).get("state") == "working":
            self.retire(address)

    def find(self, item_id):
        item = next((i for i in self.items if i["id"] == item_id), None)
        if not item:
            raise ValueError("This inbox item has expired. Refresh the inbox.")
        return item

    def act(self, action, item_id, seconds=0):
        item = self.find(item_id)
        address = item["address"]
        if action == "snooze":
            if not address:
                raise ValueError("No agent linked to this checkout. Use a workspace policy to mute it.")
            if item["closed"]:
                raise ValueError("This agent has exited.")
            if not isinstance(seconds, int) or not 0 <= seconds <= 31536000:
                raise ValueError("Choose a snooze duration of up to one year.")
            if seconds == 0:
                self.snoozed.pop(address, None)
            elif item["state"] != "pending":
                raise ValueError("Only a pending live item can be snoozed.")
            else:
                self.snoozed[address] = time.time() + seconds
        elif action == "dismiss":
            item["state"] = "dismissed"
        elif action == "ack" and item["state"] == "pending":
            item["state"] = "acknowledged"
        else:
            raise ValueError("This item is no longer pending.")
        return item

    def rows(self, terminals, history=False):
        rows = []
        for item in reversed(self.items):
            address = item["address"]
            state = item["state"]
            until = self.snoozed.get(address, 0)
            if state == "pending" and until > time.time():
                state = "snoozed"
            if history or state == "pending":
                rows.append(dict(item, state=state, live=address in terminals and not item["closed"],
                                 snoozed_until=until))
        if not history:
            rows.sort(key=lambda i: (PRIORITY[i["kind"]], i["time_ms"]))
        return rows
