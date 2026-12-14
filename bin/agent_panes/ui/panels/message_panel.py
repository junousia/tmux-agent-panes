"""Operator thread browser. Fetch snapshots only on explicit actions."""
import asyncio
import json
import time

from agent_panes.ui.panels.action_panel import Panel
from agent_panes.ui.dashboard.dashboard_layout import fit, pad, sgr
from agent_panes.shared.formatting import clean
from agent_panes.api.headless import Failure, execute
from agent_panes.ui.panels.task_panel import wrap

STYLES = {"done": "32", "open": "1;33", "failed": "31", "declined": "31", "request": "36",
          "result": "1;32", "broadcast": "35", "reply": "36"}


def clock(ms):
    return time.strftime("%m-%d %H:%M", time.localtime(ms / 1000))


def details(items):
    for item in items:
        level = "  " * item["depth"]
        tag = item["kind"]
        if tag == "result":
            tag = item["data"]["status"]
        yield tag, (f"{level}{clock(item['sent_ms'])}  {item['sender']} → {item['recipient']}"
                    f"  ·  {tag}  ·  {item['message_id']}")
        if item.get("wake_state"):
            yield "open", level + "  Wake · " + item["wake_state"]
        for line in item["text"].splitlines():
            yield "", level + "  " + clean(line)
        if item["data"]:
            yield "data", level + "  " + json.dumps(item["data"], ensure_ascii=True)
        yield "", ""


class MessagePanel(Panel):
    def __init__(self, events):
        self.events = events
        self.options = []
        self.rows = 1
        self.index = self.offset = self.start = 0
        self.lines = []
        self.notice = ""
        self.selected = self.pending = None
        self.request()

    def request(self):
        self.task = asyncio.create_task(self.fetch(self.selected))

    async def fetch(self, mid, decision=None):
        try:
            if decision:
                await execute("wake." + decision, dict(message_id=mid))
            if mid:
                data = await execute("message.inspect", dict(message_id=mid))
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
        self.pending = None
        if isinstance(data, str):
            self.notice = data
            return
        if self.selected:
            if data and data[0].get("wake_state") == "pending":
                self.pending = data[0]["message_id"]
            self.lines = list(details(data)) or [("", "Thread unavailable")]
            self.index = 0
        else:
            previous = self.options[self.index][0] if self.options else None
            self.options = [(row["message_id"], row) for row in data]
            self.index = next((i for i, (mid, _) in enumerate(self.options) if mid == previous), 0)

    def handle(self, key):
        if key == "\033":
            if self.task:
                self.task.cancel()
            if not self.selected:
                return "back"
            self.selected = self.pending = None
            self.lines = []
            self.index = self.saved
            self.request()
        elif self.task:
            return
        elif key == "\x12":
            self.request()
        elif self.pending and key in ("\x19", "\x18"):
            action = "approve" if key == "\x19" else "cancel"
            self.task = asyncio.create_task(self.fetch(self.pending, action))
        elif self.activate(key, pan=False):
            self.saved = self.index
            self.selected = self.options[self.index][0]
            self.request()

    def draw(self, screen, width, height, color, accent, highlight, reset):
        self.rows = max(1, height - 4)
        head = "Conversations  /  Agent mail"
        footer = "Enter thread · ↑ ↓ navigate · Ctrl-R refresh · Esc back"
        sub = "  Updated      State      #    Participants              Subject"
        body = []
        if self.lines:
            sub = "Thread  " + self.selected
            footer = "↑ ↓ scroll · PgUp PgDn · Ctrl-R refresh · Esc threads"
            if self.pending:
                footer = "Ctrl-Y approve root wake · Ctrl-X cancel wake · Ctrl-R refresh · Esc back"
            lines = [(style, part) for style, text in self.lines for part in wrap(text, width)]
            self.count = len(lines)
            self.index = min(self.index, max(0, self.count - self.rows))
            body = [sgr(text, STYLES.get(style, "2" if style == "data" else ""), color)
                    for style, text in lines[self.index:self.index + self.rows]]
        else:
            self.start = max(0, self.index - self.rows + 1)
            for i, (_, r) in enumerate(self.options[self.start:self.start + self.rows], self.start):
                pair = pad(r["sender"] + " → " + r["recipient"], 25)
                state = r["state"]
                label = (("▌ " if i == self.index else "  ") + clock(r["updated"]) +
                         f"  {state:9} {r['entries']:<4} {pair} {clean(r['text'])}")
                style = highlight if i == self.index else STYLES.get(state, "")
                body.append(sgr(fit(label, width), style, color))
            if not body and not self.task:
                body = ["No conversations yet · hr message --help"]
        hint = "Loading…" if self.task else "Operator view · Latest 100 threads · Reading leaves acknowledgments unchanged"
        self.paint(screen, width, height, color, accent, reset, head, sub, body, hint, footer)
