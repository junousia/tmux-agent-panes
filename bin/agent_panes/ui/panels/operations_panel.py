"""Native operations browser with explicit refresh and grouped filtering."""
import asyncio
import json

from agent_panes.ui.panels.action_panel import Panel
from agent_panes.ui.dashboard.dashboard_layout import fit, pad, sgr
from agent_panes.shared.formatting import clean
from agent_panes.shared.errors import Failure
from agent_panes.automation.operations import snapshot
from agent_panes.ui.panels.task_panel import wrap

ALERT = {"blocked", "review", "approval", "uncertain", "pending", "open"}
ERROR = {"error", "failed", "rejected", "limited", "declined", "blocked_by_policy"}
GOOD = {"done", "passed", "accepted", "submitted", "requested", "idle"}


class OperationsPanel(Panel):
    def __init__(self, events, terms):
        self.events = events
        self.terms = terms
        self.options = self.lines = self.items = []
        self.rows = 1
        self.index = self.offset = self.start = 0
        self.notice = ""
        self.group = "All"
        self.request()

    def request(self):
        self.task = asyncio.create_task(self.fetch(list(self.terms())))

    async def fetch(self, terms):
        try:
            result = await asyncio.get_running_loop().run_in_executor(None, snapshot, terms)
        except (Failure, OSError, ValueError) as err:
            result = dict(error=clean(str(err)))
        self.events.put_nowait((self, asyncio.current_task(), result))

    def loaded(self, task, data):
        if self.task is not task:
            return
        self.task = None
        self.notice = data.get("error", "")
        self.items = data.get("rows", [])
        self.groups = ["All"] + sorted({r["group"] for r in self.items})
        if self.group not in self.groups:
            self.group = "All"
        self.select()

    def select(self):
        self.index = 0
        self.lines = []
        self.options = [(r["id"], r) for r in self.items if self.group in ("All", r["group"])]

    def handle(self, key):
        if key == "\033":
            if self.lines:
                self.lines = []
                self.index = self.saved
                return
            if self.task:
                self.task.cancel()
            return "back"
        if self.task:
            return
        if key == "\x12":
            self.request()
        elif key == "\t":
            self.group = self.groups[(self.groups.index(self.group) + 1) % len(self.groups)]
            self.select()
        elif self.activate(key, pan=False):
            self.saved = self.index
            row = self.options[self.index][1]
            self.lines = [f"{k:14} {clean(json.dumps(v, ensure_ascii=False))}" for k, v in row.items()]
            self.index = 0

    def draw(self, screen, width, height, color, accent, highlight, reset):
        self.rows = max(1, height - 4)
        head = f"Operations  /  {self.group}    {len(self.options)} items"
        sub = "  Group         State          Name                          Details"
        footer = "Tab filter · Enter inspect · Ctrl-R refresh · Esc back"
        body = []
        if self.lines:
            sub = "Recorded details"
            lines = [part for line in self.lines for part in wrap(line, width)]
            self.count = len(lines)
            self.index = min(self.index, max(0, self.count - self.rows))
            body = lines[self.index:self.index + self.rows]
            footer = "↑ ↓ scroll · Esc list"
        else:
            self.start = max(0, self.index - self.rows + 1)
            for i, (_, row) in enumerate(self.options[self.start:self.start + self.rows], self.start):
                state = row["state"]
                style = "1;33" if state in ALERT else "31" if state in ERROR else "32" if state in GOOD else ""
                label = ("▌ " if self.index == i else "  ") + pad(row["group"], 14) + pad(clean(state), 15)
                label += pad(clean(row["name"]), 30) + clean(row["detail"])
                body.append(sgr(fit(label, width), highlight if self.index == i else style, color))
            if not body and not self.task:
                body = ["No recorded operations"]
        hint = "Loading…" if self.task else "Recorded state · All teams and checkouts · Refresh on demand"
        self.paint(screen, width, height, color, accent, reset, head, sub, body, hint, footer)
