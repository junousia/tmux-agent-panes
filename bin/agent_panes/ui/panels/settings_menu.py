"""Small stack of editable menus shared by setup and the Agents dashboard."""
import asyncio
import sqlite3
import subprocess
from dataclasses import dataclass

from agent_panes.shared.errors import Failure
from agent_panes.shared.formatting import clean
from agent_panes.ui.components.text import fit, pad, sgr
from agent_panes.ui.panels.action_panel import Panel

ERRORS = (OSError, ValueError, Failure, sqlite3.Error, subprocess.SubprocessError)


@dataclass
class Page:
    title: str
    hint: str
    items: object
    index: int = 0


class Menu(Panel):
    def __init__(self, events):
        self.events = events
        self.stack = []
        self.task = self.editor = None
        self.options = self.lines = []
        self.rows = 1
        self.notice = ""

    def push(self, title, hint, items, index=0):
        self.stack.append(Page(title, hint, items, index))
        self.index = index

    def pop(self):
        self.stack.pop()
        self.index = self.stack[-1].index

    def ask(self, title, value, accept):
        self.editor = title, accept
        self.buffer = str(value)

    def choose(self, title, choices, current, accept, descriptions=None):
        def select(item):
            self.pop()
            accept(item)
        self.push(title, "Enter to select", lambda: [
            (str(c), ("● " if c == current else "") + (descriptions or {}).get(c, ""), lambda c=c: select(c)) for c in choices
        ], choices.index(current) if current in choices else 0)

    def confirm(self, title, hint, action):
        self.push(title, hint, lambda: [("Cancel", "", self.pop), ("Confirm", "", action)])

    def request(self, work, done):
        async def run():
            try:
                result = await work
            except ERRORS as error:
                result = error
            self.events.put_nowait((self, asyncio.current_task(), result))
        self.done = done
        self.task = asyncio.create_task(run())

    def loaded(self, task, data):
        if self.task is task:
            self.task = None
            try:
                if isinstance(data, Exception):
                    raise data
                self.done(data)
            except ERRORS as error:
                self.notice = clean(str(error))

    def save_action(self):
        return next((act for label, _, act in self.options if label.startswith("+ Save")), None)

    def handle(self, key):
        if self.task:
            return
        self.notice = ""
        try:
            if self.editor:
                if key == "\033":
                    self.editor = None
                elif key == "\r":
                    self.editor[1](self.buffer.strip())
                    self.editor = None
                elif key == "\x15":
                    self.buffer = ""
                elif key in ("\x7f", "\b"):
                    self.buffer = self.buffer[:-1]
                elif len(key) == 1 and key.isprintable():
                    self.buffer += key
                return
            if key == "\033":
                if len(self.stack) == 1:
                    return "back"
                self.pop()
                return
            if key == "\x13" and self.save_action():
                self.save_action()()
                return
            if key in ("j", "k"):
                key = "\033[B" if key == "j" else "\033[A"
            activate = self.activate(key, pan=False)
            self.stack[-1].index = self.index
            if activate:
                self.options[self.index][2]()
        except ERRORS as error:
            self.notice = clean(str(error))

    def draw(self, screen, width, height, color, accent, highlight, reset):
        page = self.stack[-1]
        self.options = page.items()
        self.rows = max(1, height - 4)
        self.index = min(self.index, max(0, len(self.options) - 1))
        body = []
        column = min(31, max(10, width // 3))
        for i, (name, value, _) in self.visible_options():
            selected = i == self.index
            left = ("▌ " if selected else "  ") + pad(clean(name), column) + "  "
            right = clean(str(value))
            if selected:
                body.append(sgr(pad(left + right, width), highlight, color))
            else:
                style = "1;" + accent if name.startswith("+") else "1"
                value_style = "32" if right in ("on", "✓") else "2"
                body.append(sgr(fit(left, width), style, color) +
                            sgr(fit(right, max(0, width - column - 4)), value_style, color))
        subtitle = page.hint
        footer = "↑↓ Move   Enter Select   " + ("Ctrl-S Save   " if self.save_action() else "") + "Esc Back"
        hint = "Working…" if self.task else f"{self.index+1} / {len(self.options)}"
        if not self.options and not self.task:
            hint, footer = "", "Esc Back"
        if self.editor:
            label = self.editor[0] + " › "
            hint = label + clean(self.buffer)[-max(1, width-len(label)-2):] + "▏"
            footer = "Enter Accept   Ctrl-U Clear   Esc Cancel"
        self.paint(screen, width, height, color, accent, reset, "Settings  /  " + clean(page.title),
                   clean(subtitle), body, hint, footer)
