"""Explicit, bridge-local checkout watches. No network activity from renderers."""
import asyncio
from uuid import uuid4
from weakref import WeakValueDictionary

from .discovery import ReviewKey
from .events import Changes


class CheckoutChanged(ValueError):
    pass


def identity(result):
    return ReviewKey(*(result[k] for k in ("provider", "host", "project", "branch")))


def summary(result):
    prefix = "#" if result["provider"] == "github" else "!"
    return [{"ref": prefix + str(row["number"]), "state": row["ci"]["state"]}
            for row in result["reviews"] if "ci" in row]


def interval(rows, failures):
    if failures:
        return min(900, 60 * 2 ** min(failures - 1, 4))
    if any(row["state"] == "running" for row in rows):
        return 30
    return 120 if rows else 60


def badge(rows, stale=False):
    label = " · ".join(f"{r['ref']} {r['state']}" for r in rows) or "No open review"
    state = next((name for name in ("failed", "unavailable", "running", "canceled", "manual", "passed")
                  if any(row["state"] == name for row in rows)), "none")
    return {"label": ("stale · " if stale else "") + label, "state": state, "stale": stale}


class Watches:
    def __init__(self, lookup, publish, notify=None):
        self.notify = notify
        self.baselines = WeakValueDictionary()
        self.lookup = lookup
        self.publish = publish
        self.tasks = {}
        self.bindings = {}
        self.snapshots = {}
        self.on_poll = None
        self.values = {}
        self.slots = asyncio.Semaphore(2)

    async def stop(self, root):
        task = self.tasks.get(root)
        if task:
            self.bindings.pop(root, None)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if self.tasks.get(root) is task:
                self.tasks.pop(root)
                self.snapshots.pop(root, None)
                self.bindings.pop(root, None)
                self.values.pop(root, None)
                await self.publish()
            return True
        return False

    async def close(self):
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def update(self, root, value):
        if self.values.get(root) != value:
            self.values[root] = value
            await self.publish()

    async def observe(self, root, address, changes, result, remote):
        events = changes.observe(result, remote)
        if events and self.notify:
            await self.notify(root, address, events)
        return events

    async def start(self, root, remote, host, result, address=None):
        previous = self.tasks.get(root)
        if previous:
            previous.cancel()
        rows = summary(result)
        key = identity(result)
        changes = self.baselines.setdefault(key, Changes())
        self.bindings[root] = (address, key)
        self.snapshots[root] = (uuid4().hex, result)
        self.tasks[root] = asyncio.create_task(self.follow(root, remote, host, key, rows, changes, address))
        await self.observe(root, address, changes, result, remote)
        await self.update(root, badge(rows))

    async def follow(self, root, remote, host, key, rows, changes, address):
        failures = 0
        try:
            while True:
                await asyncio.sleep(interval(rows, failures))
                try:
                    async with self.slots:
                        result = await self.lookup(root, remote, host, refresh=True, ci=True, expected=key)
                    token, _ = self.snapshots[root]
                    self.snapshots[root] = (token, result)
                    events = await self.observe(root, address, changes, result, remote)
                    if events and self.on_poll:
                        self.on_poll(asyncio.current_task(), events)
                    fresh = summary(result)
                    if any(row["state"] == "unavailable" for row in fresh):
                        raise ValueError("Checks unavailable")
                    rows = fresh
                    failures = 0
                except CheckoutChanged:
                    return
                except (OSError, ValueError):
                    failures += 1
                await self.update(root, badge(rows, bool(failures)))
        finally:
            if self.tasks.get(root) is asyncio.current_task():
                self.tasks.pop(root)
                self.snapshots.pop(root, None)
                self.bindings.pop(root, None)
                self.values.pop(root, None)
                await self.publish()
