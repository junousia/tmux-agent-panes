"""Branch-pinned forge transitions with bounded comment ID sampling."""
import asyncio
import json
from urllib.parse import quote

from agent_panes.forge.discovery import ReviewKey
from agent_panes.forge.events import Changes
from agent_panes.forge.logs import download
from agent_panes.forge.service import Forge
from agent_panes.forge.watch import CheckoutChanged, interval, summary


async def comment_ids(key, number):
    if key.provider == "github":
        path = f"repos/{key.project}/pulls/{number}/comments?sort=created&direction=desc&per_page=50"
        tool = "gh"
    else:
        project = quote(key.project, safe="")
        path = f"projects/{project}/merge_requests/{number}/notes?sort=desc&order_by=created_at&per_page=50"
        tool = "glab"
    raw = await asyncio.wait_for(download(tool, key.host, path, document=True), timeout=12)
    rows = json.loads(raw)
    if not isinstance(rows, list) or not all(isinstance(row, dict) and type(row.get("id")) is int for row in rows):
        raise ValueError("Invalid comment response.")
    return {row["id"] for row in rows[:50] if not row.get("system")}


class Monitor:
    def __init__(self, rules, emit):
        self.rules = rules
        self.emit = emit
        self.key = ReviewKey(**rules[0]["source"])
        self.changes = Changes()
        self.comments = {}

    def send(self, event, context):
        for rule in self.rules:
            if rule["event"] == event:
                self.emit(rule, context)

    async def observe(self, result):
        reviews = result["reviews"]
        previous = self.changes.open_numbers
        for event in self.changes.observe(result, self.rules[0]["remote"]):
            number = event.source.number
            if event.kind == "review" and previous is not None and number not in previous:
                self.send("review.opened", dict(number=number))
            if event.kind == "ci" and event.source.failed:
                ci = next(row["ci"] for row in reviews if row["number"] == number)
                self.send("ci.failed", dict(number=number, revision=ci.get("revision")))
        if not any(r["event"] == "review.comment" for r in self.rules):
            return
        live = {row["number"] for row in reviews[:3]}
        for number in self.comments.keys() - live:
            del self.comments[number]
        for number in sorted(live):
            seen = await comment_ids(self.key, number)
            # A deletion can pull older comments into the bounded page.
            old = self.comments.get(number)
            if old is not None:
                for ident in sorted(i for i in seen if i > old):
                    self.send("review.comment", dict(number=number, comment_id=ident))
            self.comments[number] = max(old or 0, max(seen, default=0))


async def follow(rules, emit, report, active):
    source = rules[0]
    monitor = Monitor(rules, emit)
    forge = Forge()
    failures, rows = 0, []
    ready = False
    while True:
        monitor.rules = [r for r in monitor.rules if active(r)]
        if not monitor.rules:
            return
        try:
            need_ci = any(r["event"] == "ci.failed" for r in monitor.rules)
            result = await forge.lookup(source["cwd"], source["remote"], source["gitlab_host"],
                                        refresh=True, ci=need_ci, expected=monitor.key)
            await monitor.observe(result)
            if not ready:
                report(state="forge_ready", trigger_ids=[r["trigger_id"] for r in monitor.rules])
                ready = True
            rows = summary(result)
            failures = 0
        except CheckoutChanged:
            report(state="checkout_changed", trigger_ids=[r["trigger_id"] for r in rules])
            return
        except (ValueError, OSError, asyncio.TimeoutError):
            failures = min(failures + 1, 6)
            report(state="lookup_failed", trigger_ids=[r["trigger_id"] for r in rules])
        await asyncio.sleep(interval(rows, failures))
