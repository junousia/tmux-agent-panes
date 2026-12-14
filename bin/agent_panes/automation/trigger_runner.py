"""Isolated foreground event runner. No renderer or tmux dependency."""
import asyncio
import json
import os
import subprocess
from itertools import groupby

from agent_panes.integrations.herdr.core import TerminalState, blocked, subscribe
from agent_panes.shared.errors import Failure, require
from agent_panes.forge.discovery import discover, ReviewKey
from agent_panes.forge.service import run as forge_run
from agent_panes.shared.ipc import core_route, panel_request
from agent_panes.automation.trigger_delivery import request_review, reserve


def report(**data):
    print(json.dumps(dict(version=1, ok=True, result=data)), flush=True)


async def fire(db, rule, context, dry_run, execute):
    info = dict(trigger_id=rule["trigger_id"], event=rule["event"], context=context)
    if not db.execute("SELECT 1 FROM triggers WHERE id=?", (rule["trigger_id"],)).fetchone():
        return
    if dry_run:
        report(**info, state="preview")
        return
    token = reserve(db, rule, context)
    if not token:
        return
    key, state = token
    reference = None
    if state != "limited":
        try:
            if "source" in rule and ("task_id" in rule or "to" in rule):
                try:
                    current = await discover(forge_run, rule["cwd"], rule["remote"], rule["gitlab_host"])
                except (ValueError, asyncio.TimeoutError):
                    current = None
                if current != ReviewKey(**rule["source"]):
                    raise Failure("checkout_changed", "Check branch and remote.")
            if "task_id" in rule:
                run = await execute("task.run", dict(task_id=rule["task_id"], key="trigger." + key))
                state, reference = run["state"], run["run_id"]
            elif "to" in rule:
                reference = request_review(rule, context)
                state = "requested"
            elif rule["event"] == "agent.blocked" and os.environ.get("TMUX"):
                try:
                    sent = await panel_request("attention", action="trigger-reminder",
                                               route=core_route(), **context)
                    state = "reminder_queued" if sent else "reported"
                except (ValueError, OSError, subprocess.SubprocessError, asyncio.TimeoutError):
                    state = "reported"
            else:
                state = "reported"
        except Failure as err:
            state = err.kind
        with db:
            db.execute("UPDATE deliveries SET state=?,reference=? WHERE id=?", (state, reference, key))
    report(**info, state=state, reference=reference)


class CoreEvents:
    def __init__(self, rules, emit):
        self.rules = rules
        self.emit = emit
        self.core = TerminalState()
        self.timers = {}
        self.episodes = {}

    async def reset(self):
        for timer in self.timers.values():
            timer.cancel()
        self.timers.clear()
        self.episodes.clear()
        self.core.disconnect()

    async def observe(self, event):
        if "terminals" in event:
            await self.reset()
        changed, notice = self.core.apply(event)
        if not changed or event.get("type") == "title":
            return
        for rule in self.rules:
            address = rule["address"]
            if "terminals" not in event and address != event.get("terminal"):
                continue
            term = self.core.terminals.get(address)
            context = dict(address=address, created_ms=rule["created_ms"])
            if rule["event"] == "agent.blocked":
                rid = rule["trigger_id"]
                if not term or term["created_ms"] != rule["created_ms"] or not blocked(term):
                    self.episodes.pop(rid, None)
                    timer = self.timers.pop(rid, None)
                    if timer:
                        timer.cancel()
                elif rid not in self.timers:
                    context["blocked_ms"] = term.get("status_ms") or event["seq"]
                    self.episodes[rid] = context
                    self.timers[rid] = asyncio.get_running_loop().call_later(rule["after"], self.emit, rule, context)
            elif notice and notice[0]["created_ms"] == rule["created_ms"]:
                if rule["event"] == "agent.done" and notice[1] == "turn":
                    self.emit(rule, dict(context, seq=event["seq"]))
                elif rule["event"] == "agent.exited" and notice[1] == "exit" and (
                        event.get("data") or {}).get("exit_code") == 0:
                    self.emit(rule, context)


async def serve(db, rules, dry_run, execute):
    from agent_panes.automation.trigger_forge import follow
    require(rules, "Add at least one trigger before starting the runner.")
    queue = asyncio.Queue(maxsize=256)

    def emit(rule, context):
        if queue.full():
            report(trigger_id=rule["trigger_id"], state="overflow")
        else:
            queue.put_nowait((rule, context))

    async def consume():
        while True:
            rule, context = await queue.get()
            # A slow earlier dispatch may have outlasted the blocked episode.
            if rule["event"] == "agent.blocked" and core.episodes.get(rule["trigger_id"]) is not context:
                continue
            await fire(db, rule, context, dry_run, execute)

    core = CoreEvents([r for r in rules if "address" in r], emit)
    workers = [asyncio.create_task(consume())]
    if core.rules:
        async def observe(event):
            await core.observe(event)
            if "terminals" in event:
                report(state="core_ready")
        workers.append(asyncio.create_task(subscribe(observe, core.reset)))
    forge = [r for r in rules if "source" in r]

    def group(r):
        return r["cwd"], r["remote"], json.dumps(r["source"], sort_keys=True)

    def active(rule):
        return db.execute("SELECT 1 FROM triggers WHERE id=?", (rule["trigger_id"],)).fetchone()

    for _, batch in groupby(sorted(forge, key=group), group):
        workers.append(asyncio.create_task(follow(list(batch), emit, report, active)))
    report(state="started", rules=len(rules), dry_run=dry_run)
    try:
        await asyncio.gather(*workers)
    finally:
        for worker in workers:
            worker.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        await core.reset()
