"""Native task composer and checkout outbox."""
import asyncio
import subprocess
import time

from agent_panes.ui.panels.action_panel import Panel
from agent_panes.ui.dashboard.dashboard_layout import fit, sgr
from agent_panes.shared.formatting import clean, text_width
from agent_panes.shared.ipc import panel_request


def wrap(text, width):
    line = ""
    size = 0
    for ch in text:
        cells = text_width(ch)
        if size + cells > width:
            yield line
            line, size = "", 0
        line += ch
        size += cells
    yield line


def receipt_lines(receipt):
    stamp = time.strftime("%m-%d %H:%M:%S", time.localtime(receipt["time"]))
    return [stamp + " · from " + receipt["origin"]] + [
        f"  {addr} · {state}" for addr, state in receipt["results"].items()]


class TaskPanel(Panel):
    def __init__(self, term, events):
        self.target = dict(address=term["address"], created_ms=term["created_ms"], root=term["checkout"])
        self.events = events
        self.options = []
        self.rows = 1
        self.state = dict(drafts=[], history=[])
        self.home()
        self.request("list")

    def page_to(self, page, lines=None):
        self.page = page
        self.index = self.offset = 0
        self.lines = lines or []
        self.notice = ""

    def home(self):
        self.page_to("Tasks")
        self.options = [("new", "＋ Compose task")]
        for draft in reversed(self.state["drafts"]):
            self.options.append((draft["id"], f"Draft · {draft['origin']} · {draft['text']}"))
        self.options.append(("history", f"Delivery history · {len(self.state['history'])}"))

    def request(self, action, **params):
        self.action = action
        self.task = asyncio.create_task(self.fetch(action, params))

    async def fetch(self, action, params):
        try:
            result = await panel_request("tasks", action=action, **self.target, **params)
        except (ValueError, OSError, subprocess.CalledProcessError, asyncio.TimeoutError) as error:
            result = {"error": clean(str(error)) or "Bridge timed out."}
        self.events.put_nowait((self, asyncio.current_task(), result))

    def loaded(self, task, result):
        if self.task is not task:
            return
        self.task = None
        if "error" in result:
            if self.action != "save":
                self.home()
            self.notice = result["error"]
            if self.action == "send":
                self.notice = "Check history before retrying · " + self.notice
            return
        if "targets" in result:
            if not result["targets"]:
                self.home()
                self.notice = "Draft saved · No idle agents in this checkout · Ctrl-R refresh"
                return
            self.page_to("Choose recipients")
            self.targets = result["targets"]
            self.targets.sort(key=lambda t: t["address"] != self.target["address"])
            self.selected = set()
            self.options = [(t["address"], t["address"] + " · " + t["name"]) for t in self.targets]
        elif "token" in result:
            self.token = result["token"]
            self.page_to("Confirm delivery", ["Recipients", *result["labels"], "", "Exact prompt", result["text"]])
        else:
            self.state = result
            self.home()
            if "saved" in result:
                self.index = 1
                self.notice = "Draft saved · Enter choose recipients · Ctrl-X discard"
            if "receipt" in result:
                self.page_to("Delivery receipt", receipt_lines(result["receipt"]))

    def handle(self, key):
        if self.task:
            return
        if key == "\033":
            if self.page == "Tasks":
                return "back"
            self.home()
        elif self.page == "Compose task":
            if key == "\r" and self.text.strip():
                if len(self.text) <= 2000:
                    self.request("save", text=self.text, replace=self.edit_id)
                else:
                    self.notice = "Too long. Shorten the draft to 2,000 characters."
            elif key in ("\x7f", "\b"):
                if self.cursor:
                    self.text = self.text[:self.cursor-1] + self.text[self.cursor:]
                    self.cursor -= 1
            elif key == "\033[3~":
                self.text = self.text[:self.cursor] + self.text[self.cursor+1:]
            elif key == "\033[D":
                self.cursor = max(0, self.cursor-1)
            elif key == "\033[C":
                self.cursor = min(len(self.text), self.cursor+1)
            elif key == "\x01":
                self.cursor = 0
            elif key == "\x05":
                self.cursor = len(self.text)
            elif key == "\x15":
                self.text = ""
                self.cursor = 0
            elif len(key) == 1 and key.isprintable() and len(self.text) < 2001:
                self.text = self.text[:self.cursor] + key + self.text[self.cursor:]
                self.cursor += 1
        elif key == "\x12":
            self.request("list")
        elif key == "\x19" and self.page == "Confirm delivery":
            self.request("send", id=self.ident, token=self.token)
        elif key == "\x19" and self.page == "Discard draft":
            self.request("discard", id=self.ident)
        elif key == " " and self.page == "Choose recipients":
            addr = self.options[self.index][0]
            if addr in self.selected:
                self.selected.remove(addr)
            elif len(self.selected) < 3:
                self.selected.add(addr)
        elif key == "\x05" and self.page == "Tasks" and 0 < self.index < len(self.options) - 1:
            self.edit_id = self.options[self.index][0]
            self.text = next(d["text"] for d in self.state["drafts"] if d["id"] == self.edit_id)
            self.cursor = len(self.text)
            self.page_to("Compose task", [""])
        elif key == "\x18" and self.page == "Tasks" and 0 < self.index < len(self.options) - 1:
            self.ident = self.options[self.index][0]
            self.page_to("Discard draft", [self.options[self.index][1]])
        elif self.activate(key, pan=False):
            action = self.options[self.index][0]
            if self.page == "Choose recipients":
                recipients = self.selected or {action}
                self.request("prepare", id=self.ident,
                             targets=[t for t in self.targets if t["address"] in recipients])
            elif action == "new":
                self.text = ""
                self.edit_id = None
                self.cursor = 0
                self.page_to("Compose task", [""])
            elif action == "history":
                self.page_to("Delivery history", [s for row in self.state["history"]
                                                   for s in receipt_lines(row)] or ["No deliveries yet."])
            else:
                self.ident = action
                self.request("targets", id=action)

    def draw(self, screen, width, height, color, accent, highlight, reset):
        self.rows = max(1, height - 4)
        head = self.page + " · " + self.target["address"]
        hint = "Shared checkout drafts · Cleared on bridge restart"
        footer = "Enter open · Ctrl-E edit · Ctrl-X discard · Ctrl-R refresh · Esc back"
        if self.lines:
            lines = [part for line in self.lines for part in wrap(line, width)]
            footer = "↑ ↓ scroll · Esc back"
            if self.page == "Compose task":
                before = self.text[:self.cursor] + "▏"
                lines = list(wrap(before + self.text[self.cursor:], width))
                self.index = max(0, len(list(wrap(before, width))) - self.rows)
                hint = f"{len(self.text)}/2000 · One line · Visible to other clients on this server"
                footer = "Enter save draft · Ctrl-U clear · Esc cancel"
            elif self.page in ("Confirm delivery", "Discard draft"):
                hint = ("One prompt per recipient · Same checkout · Preview expires in two minutes"
                        if self.page == "Confirm delivery" else "Discard this draft?")
                footer = "Ctrl-Y confirm · " + footer
            else:
                hint = "Submitted means Core accepted input · Check Agents for results"
            self.count = len(lines)
            self.index = min(self.index, max(0, self.count - self.rows))
            body = [sgr(fit(line, width), "1;" + accent if line in ("Exact prompt", "Recipients") else "", color)
                    for line in lines[self.index:self.index + self.rows]]
        else:
            if self.page == "Choose recipients":
                hint = "Same checkout · Idle agents only · Select up to three"
                footer = "Space toggle · Enter preview selected or highlighted · Esc back"
                self.options = [(t["address"], ("[x] " if t["address"] in self.selected else "[ ] ") +
                                 t["address"] + " · " + t["name"]) for t in self.targets]
            body = self.choices(width, color, highlight)
        if self.task:
            hint = "Submitting · Check history if interrupted" if self.action == "send" else "Loading…"
        self.paint(screen, width, height, color, accent, reset, head, clean(self.target["root"]), body, hint, footer)
