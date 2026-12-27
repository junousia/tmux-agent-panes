"""Native operations browser with explicit refresh and grouped filtering."""
import asyncio
import json

from agent_panes.ui.panels.action_panel import Panel
from agent_panes.ui.components.text import fit, pad, sgr
from agent_panes.shared.formatting import clean
from agent_panes.shared.errors import Failure
from agent_panes.automation.operations import snapshot
from agent_panes.ui.components.delivery import wake_reason
from agent_panes.ui.components.text import wrap

from agent_panes.ui.theme import operation_style


LINKS = {
    "Agents": ("\x0b", "Ctrl-K card"),
    "Threads": ("\x06", "Ctrl-F thread"),
    "Wakes": ("\x06", "Ctrl-F delivery"),
    "Tasks": ("\x05", "Ctrl-E history"),
    "Schedules": ("\x05", "Ctrl-E schedule"),
}


def identity(row):
    if row["group"] == "Agents":
        return row["group"], row["id"], row["created_ms"], row["name"]
    return row["group"], row["id"]


def recorded(row):
    group = row["group"]
    hint = {
        "Agents": "Ctrl-K opens the live agent card · Ctrl-B there opens its mailbox",
        "Threads": "Ctrl-F to inspect requests and results",
        "Wakes": "Ctrl-F to review delivery · hr wake history",
        "Tasks": "Ctrl-E for run history",
        "Schedules": "Ctrl-E to approve or pause a schedule",
        "Workflows": "Inspect with hr workflow get " + str(row["id"]),
        "Triggers": "Inspect deliveries with hr trigger history",
        "Runners": row["detail"],
    }.get(group, "")
    if row["state"] == "uncertain":
        hint = "Delivery unknown. Check the target before retrying. No automatic replay."
    summary = [hint, ""]
    if group == "Wakes" and row["state"] in ("queued", "cancelled"):
        reason = wake_reason(row["state"], row["detail"])
        if reason and reason != row["detail"]:
            summary.insert(0, reason)
    return summary + [f"{k:14} {clean(json.dumps(v, ensure_ascii=False))}" for k, v in row.items()]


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

    def current(self):
        if self.options:
            return self.options[self.saved if self.lines else self.index][1]

    def linked(self, key):
        row = self.current()
        if row and LINKS.get(row["group"], (None,))[0] == key:
            return row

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
        previous = self.current()
        inspect = bool(self.lines)
        self.items = data.get("rows", [])
        self.groups = ["All"] + sorted({r["group"] for r in self.items})
        if self.group not in self.groups:
            self.group = "All"
        self.select()
        if previous and not self.notice:
            for i, (_, row) in enumerate(self.options):
                if identity(row) == identity(previous):
                    self.index = i
                    if inspect:
                        self.inspect()
                    break
            else:
                self.notice = "Previous item unavailable. Check the selection."

    def inspect(self):
        self.saved = self.index
        self.lines = recorded(self.current())
        self.count = len(self.lines)
        self.index = 0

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
            self.inspect()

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
                detail = row["detail"]
                if row["group"] == "Wakes" and state in ("queued", "cancelled"):
                    detail = wake_reason(state, detail)
                if row["group"] == "Runners" and row["state"] == "stopped":
                    detail = f"hr {row['name']} serve"
                label += pad(clean(row["name"]), 30) + clean(detail)
                body.append(sgr(fit(label, width), highlight if self.index == i else style, color))
            if not body and not self.task:
                body = ["No recorded operations"]
        hint = "Loading…" if self.task else "Recorded state · All teams and checkouts · Refresh on demand"
        row = self.current()
        if row and not self.task and row["group"] in LINKS:
            footer = LINKS[row["group"]][1] + " · " + footer
        self.paint(screen, width, height, color, accent, reset, head, sub, body, hint, footer)
