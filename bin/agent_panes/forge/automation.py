"""One expiring CI rule per bridge, bound to the exact watch and Core session."""
import asyncio
from dataclasses import dataclass
import time

from agent_panes.integrations.herdr.core import eligible
from agent_panes.attention.investigations import prompt


@dataclass
class Rule:
    watch: asyncio.Task
    root: str
    address: str
    created: int
    cwd: str
    app: str
    mode: str
    scope: str
    expires: float

    def matches(self, terminal):
        return (eligible(terminal) and terminal["address"] == self.address
                and terminal["created_ms"] == self.created and terminal["cwd"] == self.cwd
                and terminal["status"]["app"] == self.app)


class Automation:
    def __init__(self, bridge):
        self.bridge = bridge
        self.state = bridge.attention
        self.rule = self.timer = self.worker = None

    def record(self, rule, decision):
        self.state.audit.append(dict(time=time.time(), scope=rule.scope, decision=decision))
        del self.state.audit[:-100]
        return self.state.save()

    def stop(self, reason="stopped"):
        if self.rule:
            rule, self.rule = self.rule, None
            self.timer.cancel()
            rule.watch.remove_done_callback(self.ended)
            self.record(rule, reason)

    def ended(self, task):
        if self.rule and self.rule.watch is task:
            self.stop("watch ended")

    async def close(self):
        self.stop("bridge stopped")
        if self.worker:
            await asyncio.gather(self.worker, return_exceptions=True)

    def request(self, data):
        if data.get("version") != 1:
            raise ValueError("Unsupported automation API version.")
        mode, address = data.get("mode"), data.get("address")
        if mode in ("automation", "stop-auto"):
            if address is not None:
                raise ValueError("This command applies to the whole tmux server. Omit the address.")
            if mode == "stop-auto":
                self.stop()
        elif mode in ("dry-run-ci", "auto-ci"):
            self.arm(mode, address)
        else:
            raise ValueError("Unknown automation mode.")
        rule = self.rule
        active = dict(mode=rule.mode, scope=rule.scope, expires=rule.expires) if rule else None
        return dict(version=1, rule=active, audit=self.state.audit)

    def arm(self, mode, address):
        if self.rule:
            raise ValueError("Run hr forge --stop-auto before arming another rule.")
        watches = self.bridge.forge.watches
        core = self.bridge.core
        term = core.terminals.get(address) if isinstance(address, str) else None
        if not core.ready or not term or not eligible(term):
            raise ValueError("Specify a live agent reporting idle, for example hr forge t3 --dry-run-ci.")
        matches = [(root, key) for root, (agent, key) in watches.bindings.items()
                   if agent == address and root in watches.tasks and not watches.tasks[root].done()]
        if len(matches) != 1:
            raise ValueError(f"Start an agent-specific watch first with hr forge {address} --watch.")
        root, key = matches[0]
        scope = f"{address} · {key.host}/{key.project} · {key.branch} · {root}"
        self.rule = Rule(watches.tasks[root], root, address, term["created_ms"], term["cwd"],
                         term["status"]["app"], mode, scope, time.time() + 3600)
        self.timer = asyncio.get_running_loop().call_later(3600, self.stop, "expired")
        self.rule.watch.add_done_callback(self.ended)
        self.record(self.rule, mode + " enabled")

    def poll(self, watch, events):
        rule = self.rule
        if not rule or rule.watch is not watch:
            return
        for event in events:
            src = event.source
            if event.kind != "ci" or not src or not src.failed:
                continue
            job = next((j["id"] for j in src.jobs if j["state"] == "failed" and j.get("id")), None)
            if not job or not src.sha:
                self.record(rule, event.ref + " skipped · missing failed job ID or commit")
            elif self.worker and not self.worker.done():
                self.record(rule, event.ref + " skipped · investigation in progress")
            else:
                self.worker = asyncio.create_task(self.investigate(rule, src, job))

    def check(self, rule):
        if (rule.root not in self.bridge.forge.watches.bindings or
                self.rule is not rule or rule.watch.done() or time.time() >= rule.expires or
                self.bridge.forge.watches.tasks.get(rule.root) is not rule.watch):
            raise ValueError("rule inactive")
        core = self.bridge.core
        if not core.ready or not rule.matches(core.terminals.get(rule.address, {})):
            raise ValueError("agent changed or not idle")

    async def investigate(self, rule, source, job):
        tag = f"review {source.number} · job {job}"
        attempted = False
        try:
            self.check(rule)
            now = time.time()
            attempts = self.state.auto_attempts
            identity = f"{source.host}/{source.project}/{job}"
            if any(a["job"] == identity and now - a["time"] < 3600 for a in attempts):
                self.record(rule, tag + " skipped · already attempted")
                return
            if attempts and (now - attempts[-1]["time"] < 600 or
                             len(attempts) >= 3 and now - attempts[-3]["time"] < 3600):
                self.record(rule, tag + " skipped · rate limit")
                return
            root = await self.bridge.forge.run("git", "-C", rule.cwd, "rev-parse", "--show-toplevel")
            revision = self.state.investigations.revision
            if root != rule.root or await revision({"cwd": root}, source) != source.sha:
                self.record(rule, tag + " skipped · checkout or commit mismatch")
                return
            rpc = self.bridge.rpc
            term = await rpc.call("terminal.get", {"terminal": rule.address})
            self.check(rule)
            if not rule.matches(term):
                raise ValueError("agent changed")
            if rule.mode == "dry-run-ci":
                self.record(rule, tag + " would send")
                return

            def reserve():
                nonlocal attempted
                self.check(rule)
                attempts.append(dict(time=time.time(), job=identity))
                del attempts[:-3]
                if self.record(rule, tag + " submitting") is False:
                    self.stop("cannot save audit")
                    raise ValueError("Audit unavailable")
                attempted = True

            text = prompt(source, f"CI job {job}")
            await rpc.call("terminal.send", {"terminal": rule.address, "text": text, "if": "idle"},
                           before_write=reserve)
            self.record(rule, tag + " sent")
        except (OSError, ValueError, asyncio.TimeoutError, KeyError, TypeError):
            self.record(rule, tag + (" send unconfirmed · check Agents" if attempted
                                     else " skipped · rule, checkout or idle agent unavailable"))
