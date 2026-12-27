"""Operator thread browser. Fetch snapshots only on explicit actions."""
import asyncio
from contextvars import copy_context
import json
import time

from agent_panes.ui.panels.action_panel import Panel
from agent_panes.ui.components.text import fit, pad, sgr
from agent_panes.shared.formatting import clean
from agent_panes.api.headless import execute
from agent_panes.api.mail_dispatch import card_mail
from agent_panes.automation.runner_health import services
from agent_panes.shared.errors import Failure
from agent_panes.ui.components.delivery import wake_reason
from agent_panes.ui.components.text import wrap

from agent_panes.ui.theme import MESSAGE_STYLES


def clock(ms):
    return time.strftime("%m-%d %H:%M", time.localtime(ms / 1000))


def decisions(items):
    closed = {r["parent_id"] for r in items if r["kind"] == "result"}
    return [r for r in items if r.get("wake_state") in ("pending", "queued", "scheduled")
            and r["message_id"] not in closed and r.get("read_ms") is None]


def details(items, active=None):
    closed = {r["parent_id"] for r in items if r["kind"] == "result"}
    for item in items:
        level = "  " * item["depth"]
        tag = item["kind"]
        if tag == "result":
            tag = item["data"]["status"]
        style = "selected" if item["message_id"] == active else tag
        yield style, (f"{level}{clock(item['sent_ms'])}  {item['sender']} → {item['recipient']}"
                      f"  ·  {tag}  ·  {item['message_id']}")
        if item.get("wake_state"):
            state = item["wake_state"]
            reason = wake_reason(state, item.get("wake_detail"))
            yield "open", level + "  Wake · " + state + (" · " + reason if reason else "")
        if item["kind"] == "request" and item["message_id"] not in closed:
            yield "open", level + "  Awaiting result from " + item["recipient"]
        if item["kind"] == "request" and item.get("read_ms") is not None:
            yield "open", level + "  Acknowledged · " + clock(item["read_ms"])
        for line in item["text"].splitlines():
            yield "", level + "  " + clean(line)
        if item["data"]:
            yield "data", level + "  " + json.dumps(item["data"], ensure_ascii=True)
        yield "", ""


class MessagePanel(Panel):
    def __init__(self, events, message_id=None, *, binding=None):
        self.binding = binding
        self.alias = binding[0] if binding else None
        self.events = events
        self.options = []
        self.rows = 1
        self.index = self.offset = self.start = 0
        self.lines = []
        self.notice = ""
        self.origin = self.selected = message_id
        self.active = None
        self.actions = []
        self.request()

    def request(self):
        self.task = asyncio.create_task(self.fetch(self.selected))

    async def fetch(self, mid, decision=None, target=None):
        try:
            if decision:
                await execute("wake." + decision, dict(message_id=target))
            if self.binding:
                data = await asyncio.get_running_loop().run_in_executor(
                    None, copy_context().run, card_mail, self.binding, mid)
                if mid:
                    data = data, services()["wake"]
            elif mid:
                data = await execute("message.inspect", dict(message_id=mid)), services()["wake"]
            else:
                data = await execute("message.overview", dict(limit=100))
        except (Failure, OSError) as exc:
            data = clean(str(exc))
        self.events.put_nowait((self, asyncio.current_task(), data))

    def loaded(self, task, data):
        if task is not self.task:
            return
        self.task = None
        self.notice = ""
        if isinstance(data, str):
            if self.binding:
                self.options = self.actions = self.lines = []
                self.active = self.selected = None
                self.index = 0
                self.notice = data
                return
            if not self.lines and not self.origin:
                self.selected = None
            self.active = None
            self.actions = []
            if self.lines:
                self.show_thread()
            self.notice = data
            return
        if self.selected:
            self.thread, self.runner = data
            self.actions = [r for r in decisions(self.thread)
                            if not self.alias or r["recipient"] == self.alias]
            if self.origin and not self.lines:
                self.active = self.origin
            elif self.active is None and not self.lines and self.actions:
                self.active = next((r["message_id"] for r in self.actions if r["wake_state"] == "pending"),
                                   self.actions[0]["message_id"])
            if not any(r["message_id"] == self.active for r in self.actions):
                self.active = None
            self.show_thread()
        else:
            previous = self.options[self.index][0] if self.options else None
            if self.binding:
                self.options = [(row["thread_id"], row) for row in data]
            else:
                self.options = [(row["message_id"], row) for row in data]
            self.index = next((i for i, (mid, _) in enumerate(self.options) if mid == previous), 0)

    def show_thread(self):
        focus = self.active or self.origin or (self.selected if self.binding else None)
        self.lines = list(details(self.thread, focus)) or [("", "Thread unavailable")]
        self.index = 0
        self.count = len(self.lines)
        self.reveal = bool(focus)

    def target(self):
        return next((r for r in self.actions if r["message_id"] == self.active), None)

    def handle(self, key):
        if key == "\033":
            if self.task:
                self.task.cancel()
            if self.origin or not self.selected:
                return "back"
            self.selected = self.active = None
            self.lines = []
            self.index = self.saved
            self.request()
        elif self.task:
            return
        elif key == "\x12":
            self.request()
        elif self.lines and self.actions and key == "\t":
            ids = [r["message_id"] for r in self.actions]
            self.active = ids[(ids.index(self.active) + 1) % len(ids)] if self.active else ids[0]
            self.show_thread()
        elif self.active and key in ("\x19", "\x18"):
            if key == "\x19" and self.target()["wake_state"] != "pending":
                return
            action = "approve" if key == "\x19" else "cancel"
            self.task = asyncio.create_task(self.fetch(self.selected, action, self.active))
        elif self.activate(key, pan=False):
            self.saved = self.index
            self.selected = self.options[self.index][1]["message_id"]
            self.request()

    def draw(self, screen, width, height, color, accent, highlight, reset):
        self.rows = max(1, height - 4)
        head = "Conversations  /  Agent mail"
        footer = "Enter thread · ↑ ↓ navigate · Ctrl-R refresh · Esc back"
        sub = "  Updated      State      #    Participants              Subject"
        if self.binding:
            head = "Agent card  /  " + self.alias + "  /  Conversations"
            peer_width = min(23, max(12, width // 4))
            sub = "  Updated      Unread   " + pad("Latest exchange", peer_width) + "  Message"
            footer = "Enter thread · ↑ ↓ navigate · Ctrl-R refresh · Esc card"
        body = []
        if self.lines:
            sub = "Thread  " + self.selected
            back = "Esc operations" if self.origin else "Esc threads"
            footer = "↑ ↓ scroll · PgUp PgDn · Ctrl-R refresh · " + back
            if self.actions:
                footer = ("Tab wake · Ctrl-R refresh · " if width >= 77 else "Tab wake · Ctrl-R · ") + back
                if self.active:
                    target = self.target()
                    sub = f"Thread · {target['wake_state']} → {target['recipient']} · {self.active}"
                    footer = "Ctrl-X cancel · " + footer
                    if target["wake_state"] == "pending":
                        footer = "Ctrl-Y approve · " + footer
            lines = [(style, part) for style, text in self.lines for part in wrap(text, width)]
            if self.reveal:
                self.index = next((i for i, (style, _) in enumerate(lines) if style == "selected"), 0)
                self.reveal = False
            body = [sgr(text, highlight if style == "selected" else
                        MESSAGE_STYLES.get(style, "2" if style == "data" else ""), color)
                    for style, text in self.detail_page(lines)]
        else:
            for i, (_, r) in self.visible_options():
                prefix = ("▌ " if i == self.index else "  ") + clock(r["updated"])
                if self.binding:
                    peer = "← " + r["sender"] if r["recipient"] == self.alias else "→ " + r["recipient"]
                    label = f"{prefix}  {r['unread']:<8} {pad(peer, peer_width)}  {clean(r['text'])}"
                    style = "1;33" if r["unread"] else ""
                else:
                    pair = pad(r["sender"] + " → " + r["recipient"], 25)
                    state = r["state"]
                    label = f"{prefix}  {state:9} {r['entries']:<4} {pair} {clean(r['text'])}"
                    style = MESSAGE_STYLES.get(state, "")
                if i == self.index:
                    style = highlight
                body.append(sgr(fit(label, width), style, color))
            if not body and not self.task and not self.notice:
                body = [f"No conversations for {self.alias}" if self.binding else "No conversations yet · hr message --help"]
        hint = "Loading…" if self.task else "Operator view · Latest 100 threads · Reading leaves acknowledgments unchanged"
        if self.binding and not self.task:
            hint = ("Full thread · Wake controls apply to " + self.alias if self.lines else
                    "Latest 100 matching threads · Viewing keeps mail unread")
        if self.lines and not self.task and self.actions:
            hint = {"stopped": "Wake runner stopped · hr wake serve for automatic dispatch",
                    "running": "Wake runner running · Approval queues one notice",
                    "unknown": "Wake runner unknown · check hr health"}[self.runner]
        if self.origin:
            head = "Operations  /  Conversations"
            if not self.lines:
                sub, footer = "Thread  " + self.origin, "Ctrl-R refresh · Esc operations"
                body = []
        self.paint(screen, width, height, color, accent, reset, head, sub, body, hint, footer)
