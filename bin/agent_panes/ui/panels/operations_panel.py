"""Native operations browser with explicit refresh and grouped filtering."""
import asyncio
import json

from agent_panes.ui.panels.action_panel import Panel
from agent_panes.ui.components.text import fit, pad, sgr
from agent_panes.shared.formatting import clean
from agent_panes.shared.errors import Failure
from agent_panes.automation.operations import snapshot
from agent_panes.ui.components.text import wrap

from agent_panes.ui.theme import operation_style


def recorded(row):
    group = row["group"]
    hint = {
        "Agents": "Agents → Ctrl-K for card · Ctrl-B for settings",
        "Threads": "Agents → Ctrl-F to inspect requests and results",
        "Wakes": "Agents → Ctrl-F to review delivery · hr wake history",
        "Tasks": "Agents → Ctrl-E for run history",
        "Schedules": "Agents → Ctrl-E to approve or pause a schedule",
        "Workflows": "Inspect with hr workflow get " + str(row["id"]),
        "Triggers": "Inspect deliveries with hr trigger history",
        "Runners": row["detail"],
    }.get(group, "")
    if row["state"] == "uncertain":
        hint = "Delivery unknown. Check the target before retrying. No automatic replay."
    return [hint, ""] + [f"{k:14} {clean(json.dumps(v, ensure_ascii=False))}" for k, v in row.items()]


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
            self.lines = recorded(row)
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
            body = self.detail_page(lines)
            footer = "↑ ↓ scroll · Esc list"
        else:
            for i, (_, row) in self.visible_options():
                state = row["state"]
                style = operation_style(state)
                label = ("▌ " if self.index == i else "  ") + pad(row["group"], 14) + pad(clean(state), 15)
                label += pad(clean(row["name"]), 30) + clean(row["detail"])
                body.append(sgr(fit(label, width), highlight if self.index == i else style, color))
            if not body and not self.task:
                body = ["No recorded operations"]
        hint = "Loading…" if self.task else "Recorded state · All teams and checkouts · Refresh on demand"
        self.paint(screen, width, height, color, accent, reset, head, sub, body, hint, footer)
