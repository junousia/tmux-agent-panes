"""Checkout-scoped drafts and explicitly confirmed Core deliveries."""
import asyncio
from collections import OrderedDict
from dataclasses import dataclass
import time
from uuid import uuid4

from agent_panes.integrations.workspaces.checkouts import checkout_id
from agent_panes.integrations.herdr.core import agent_name, eligible
from agent_panes.shared.formatting import clean
from agent_panes.integrations.herdr.rpc import CoreRPC


@dataclass(frozen=True)
class Recipient:
    address: str
    created: int
    cwd: str
    app: str

    @classmethod
    def read(cls, term):
        if not eligible(term):
            raise ValueError("Agent is no longer idle.")
        return cls(term["address"], term["created_ms"], term["cwd"], term["status"]["app"])


class Outbox:
    def __init__(self, bridge):
        self.bridge = bridge
        self.drafts = {}
        self.plans = OrderedDict()
        self.busy = set()
        self.history = []

    def current(self, address):
        core = self.bridge.core
        if not core.ready or self.bridge.stopping.is_set() or address not in core.terminals:
            raise ValueError("Agent unavailable. Reopen Delegate.")
        return core.terminals[address]

    def snapshot(self, root):
        return dict(version=1, drafts=[d for d in self.drafts.values() if d["root"] == root],
                    history=[r for r in reversed(self.history) if r["root"] == root])

    async def request(self, data):
        if data.get("version") != 1:
            raise ValueError("Unsupported task API version.")
        action, root = data["action"], data["root"]
        origin = self.current(data["address"])
        if (origin.get("created_ms") != data["created_ms"] or not root or
                self.bridge.checkouts.resolve(origin["cwd"]) != root):
            raise ValueError("Agent or checkout changed. Reopen Delegate.")
        if action == "list":
            return self.snapshot(root)
        if action == "save":
            text = data["text"]
            if not isinstance(text, str) or not text.strip() or not text.isprintable() or len(text) > 2000:
                raise ValueError("Enter a single line of up to 2,000 printable characters.")
            previous = data.get("replace")
            if previous is not None:
                if self.drafts.get(previous, {}).get("root") != root:
                    raise ValueError("Draft changed. Esc to cancel, then Ctrl-R to refresh.")
                del self.drafts[previous]
            elif len(self.drafts) >= 64:
                raise ValueError("Outbox full. Send or discard an existing draft.")
            ident = uuid4().hex
            self.drafts[ident] = dict(id=ident, root=root, text=text, origin=origin["address"])
            return dict(self.snapshot(root), saved=ident)

        draft = self.drafts.get(data["id"])
        if not draft or draft["root"] != root:
            raise ValueError("Draft no longer available. Refresh Delegate.")
        if action == "discard":
            del self.drafts[draft["id"]]
            return self.snapshot(root)
        if action == "targets":
            terms = [dict(t) for t in self.bridge.core.terminals.values() if eligible(t)]
            rows = await asyncio.get_running_loop().run_in_executor(None, self.bridge.checkouts.decorate, terms)
            return dict(targets=[dict(address=t["address"], created=t["created_ms"], name=clean(agent_name(t)))
                                 for t in rows if t["checkout"] == root and t["address"] not in self.busy])
        if action == "prepare":
            choices = data["targets"]
            if not 1 <= len(choices) <= 3 or len({c["address"] for c in choices}) != len(choices):
                raise ValueError("Choose one to three distinct recipients.")
            recipients, labels = [], []
            for choice in choices:
                term = self.current(choice["address"])
                target = Recipient.read(term)
                if (target.created != choice["created"] or target.address in self.busy or
                        self.bridge.checkouts.resolve(target.cwd) != root):
                    raise ValueError("Recipient changed. Choose again.")
                recipients.append(target)
                labels.append(f"{target.address} · {clean(agent_name(term))} · {clean(target.cwd)}")
            token = uuid4().hex
            self.plans[token] = (draft["id"], recipients, time.monotonic() + 120)
            if len(self.plans) > 64:
                self.plans.popitem(last=False)
            return dict(token=token, labels=labels, text=draft["text"])
        if action != "send":
            raise ValueError("Unknown task action.")
        plan = self.plans.pop(data["token"], None)
        if not plan or plan[0] != draft["id"] or plan[2] <= time.monotonic():
            raise ValueError("Preview expired. Choose recipients again.")
        targets = plan[1]
        for target in targets:
            self.check(target)
        if len(self.busy) + len(targets) > 3 or any(t.address in self.busy for t in targets):
            raise ValueError("Delivery in progress. Preview again later.")
        # Consume before yielding so two clients cannot send the same draft twice.
        del self.drafts[draft["id"]]
        self.busy.update(t.address for t in targets)
        receipt = dict(root=root, origin=draft["origin"], time=time.time(),
                       results={t.address: "sending" for t in targets})
        self.history.append(receipt)
        del self.history[:-50]
        try:
            await asyncio.gather(*(self.deliver(t, draft, receipt) for t in targets))
        finally:
            self.busy.difference_update(t.address for t in targets)
        return dict(self.snapshot(root), receipt=receipt)

    def check(self, target):
        if Recipient.read(self.current(target.address)) != target:
            raise ValueError("Recipient changed. Choose again.")

    async def deliver(self, target, draft, receipt):
        # Independent connections keep slow recipients out of the bridge RPC queue.
        rpc = CoreRPC()
        attempted = False

        def guard():
            nonlocal attempted
            self.check(target)
            attempted = True

        result = receipt["results"]
        try:
            term = await rpc.call("terminal.get", {"terminal": target.address})
            if Recipient.read(term) != target:
                raise ValueError("Recipient changed.")
            root = await asyncio.get_running_loop().run_in_executor(None, checkout_id, target.cwd)
            if root != draft["root"]:
                raise ValueError("Checkout changed.")
            await rpc.call("terminal.send", {"terminal": target.address, "text": draft["text"],
                                             "if": "idle"}, before_write=guard)
            result[target.address] = "submitted"
        except (OSError, KeyError, ValueError, asyncio.TimeoutError):
            result[target.address] = "unconfirmed" if attempted else "skipped"
        finally:
            await rpc.close()
