"""Read-only agent card. Keep Git and mailbox reads off the paint path."""
import asyncio
import sqlite3

from agent_panes.agents import directory
from agent_panes.shared.errors import Failure
from agent_panes.shared.formatting import clean
from agent_panes.ui.components.text import sgr, wrap
from agent_panes.ui.panels.action_panel import Panel
from agent_panes.ui.panels.profile_editor import ROLE_HINTS


async def load_cards(events, terms):
    try:
        cards = await asyncio.get_running_loop().run_in_executor(None, directory.for_dashboard, terms)
    except (ValueError, OSError, Failure, sqlite3.Error) as exc:
        events.put_nowait(("cards", asyncio.current_task(), {}, "Cards unavailable · " + clean(str(exc))))
        return
    events.put_nowait(("cards", asyncio.current_task(), cards))


def inspect(term):
    entry = directory.for_dashboard([term], detail=True).get((term["address"], term.get("created_ms")))
    root = term.get("checkout") or term.get("cwd")
    return dict(entry=entry, branch=directory.branch(root) if root else "")


class CardPanel(Panel):
    def __init__(self, term, events):
        self.events = events
        self.term = term
        self.index = self.offset = 0
        self.count = self.rows = 1
        self.lines = []
        self.options = []
        self.notice = ""
        self.data = {}
        self.request()

    def request(self):
        self.task = asyncio.create_task(self.fetch())

    async def fetch(self):
        try:
            data = await asyncio.get_running_loop().run_in_executor(None, inspect, self.term)
        except (ValueError, OSError, Failure, sqlite3.Error) as exc:
            data = dict(error=clean(str(exc)))
        self.events.put_nowait((self, asyncio.current_task(), data))

    def loaded(self, task, data):
        if task is self.task:
            self.task = None
            self.data = data
            self.notice = data.get("error", "")

    def handle(self, key):
        if key in ("\x1b", "\x03", "q"):
            if self.task:
                self.task.cancel()
            return "back"
        if key == "\x12" and not self.task:
            self.request()
        self.activate(key, pan=False)

    def draw(self, screen, width, height, color, accent, highlight, reset):
        self.rows = max(1, height - 4)
        self.lines = []

        def add(text, style=""):
            self.lines.extend(sgr(line, style, color) for line in wrap(clean(text), width))

        term = self.term
        status = term.get("status") or {}
        entry = self.data.get("entry")
        title = term["address"]
        subtitle = "Loading…" if self.task else "No mailbox bound · Ctrl-B to connect this terminal"
        if entry:
            card = entry["card"]
            title = f'{card["name"]}   ·   {entry["alias"]}   v{card["version"]}'
            subtitle = f'{entry["team"]} / {entry["role"]}   ·   {term["address"]}   ·   {entry["unread"]} unread'
            add(ROLE_HINTS.get(entry["role"], ""), "1;33")
            add(card["description"])
            add("")
        add("WORKSPACE", "1;" + accent)
        add("  ·  ".join(filter(None, (term.get("checkout") or term.get("cwd"), self.data.get("branch")))))
        add("  ·  ".join(filter(None, (status.get("app"), status.get("state"), term.get("display_name")))), "1;33")
        if entry:
            add("")
            add("SKILLS", "1;" + accent)
            for skill in card["skills"]:
                add(skill["name"] + "  ·  " + skill["id"] + "  /  " + ", ".join(skill["tags"]), "1;33")
                add(skill["description"])
            if not card["skills"]:
                add("None declared", "2")
            add("")
            add("ACTIVE ASSIGNMENTS", "1;" + accent)
            for task in entry["assignments"]:
                add(f'{task["mission"]} / {task["node"]}  ·  {task["text"]}')
            if not entry["assignments"]:
                add("None recorded", "2")
        add("")
        add("REPORTED ACTIVITY", "1;" + accent)
        add(status.get("msg") or status.get("title") or term.get("title") or "No activity reported")
        footer = "Ctrl-B Mailbox   ↑↓ Scroll   Ctrl-R Reload   Esc Back"
        if entry and not self.task:
            footer = "Ctrl-F Mail   " + footer if width >= 68 else "Ctrl-F Mail · Ctrl-B Mailbox · Ctrl-R Reload · Esc Back"
        self.paint(screen, width, height, color, accent, reset, "Agent card  /  " + clean(title),
                   subtitle, self.detail_page(self.lines), "Declared skills describe expertise only.",
                   footer)
