"""Native Inbox and History popup. Selection always follows an episode ID."""
import asyncio
import os
import subprocess
import time

from agent_panes.ui.dashboard.dashboard_layout import fit, sgr
from agent_panes.ui.dashboard.dashboard_screen import MOUSE, Screen
from agent_panes.shared.formatting import axolotl_color_fields, clean, picker_color, sgr_color
from agent_panes.ui.dashboard.inbox_layout import layout
from agent_panes.ui.inbox_actions import ActionPanel
from agent_panes.ui.inbox_ui import perform
from agent_panes.shared.ipc import attention, socket_path
from agent_panes.shared.process import output
from agent_panes.bridge.subscriptions import INBOX_STREAM, snapshots


KEYS = {"\x01": "ctrl-a", "\x18": "ctrl-x", "\x13": "ctrl-s", "\r": "enter"}


class InboxDashboard:
    def __init__(self, screen, client, pid, source):
        self.screen = screen
        self.origin = client, pid, source
        self.color = picker_color()
        active, accent = output("tmux", "display-message", "-p", "-c", client,
                                axolotl_color_fields("active", "accent")).split("|")
        self.highlight = sgr_color(active, "colour237", background=True) + ";38;5;255"
        self.accent = sgr_color(accent, "cyan")
        self.panel = None
        self.history = False
        self.query = self.notice = ""
        self.selected = None
        self.error = ""
        self.payload = {}
        self.last_click = None, 0

    async def refresh(self):
        try:
            self.payload = await asyncio.get_running_loop().run_in_executor(
                None, attention, "history" if self.history else "inbox")
            self.error = ""
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            self.payload = {}
            self.error = clean(str(error))

    def draw(self, reset=False):
        width, height = os.get_terminal_size()
        width = max(1, width - 1)
        if self.panel:
            return self.panel.draw(self.screen, width, height, self.color, self.accent, self.highlight, reset)
        self.rows = max(1, height - 4)
        now = int(time.time() * 1000)
        items = self.payload.get("items", [])
        lines, self.targets, self.order = layout(items, self.query, self.selected, self.rows,
                                                width, now, self.color, self.highlight)
        if self.selected not in self.order:
            self.selected = self.order[0] if self.order else None
        label = "History" if self.history else "Inbox"
        label += f"  ·  {len(self.order)}/{len(items)}"
        until = self.payload.get("dnd_until", 0)
        if until == -1 or until * 1000 > now:
            label += "  ·  Do not disturb"
        if not items and not self.error:
            label += "  ·  No history yet" if self.history else "  ·  You're all caught up"
        footer = "Ctrl-O actions · Ctrl-H " + ("inbox" if self.history else "history") + " · Ctrl-R refresh · Esc close"
        content = [sgr(fit("Search › " + self.query + "▏", width), "1;33", self.color),
                   sgr(fit(label, width), "1", self.color)]
        content.extend((lines + [""] * self.rows)[:self.rows])
        content.append(sgr(fit(self.error or self.notice or "Enter open · Ctrl-A ack · Ctrl-X dismiss · Ctrl-S snooze or wake",
                               width), self.accent, self.color))
        content.append(sgr(fit(footer, width), "2", self.color))
        self.screen.paint([(0, 0, width, content[:height])], reset)

    async def handle(self, key):
        self.notice = ""
        if key == "\x03" or (key == "\x04" and not self.panel):
            return True
        if self.panel:
            action = self.panel.handle(key)
            if action is None:
                return
            item = self.panel.item
            self.panel = None
            if action != "back":
                return await self.perform(action, item)
            return
        if key == "\x0f" and self.selected:
            item = next(i for i in self.payload["items"] if i["id"] == self.selected)
            self.panel = ActionPanel(item, self.screen.events)
            if not self.panel.options:
                self.panel = None
                self.notice = "No available actions."
            return
        mouse = MOUSE.fullmatch(key)
        if mouse:
            button, _, y = map(int, mouse.groups()[:3])
            if mouse[4] == "m":
                return
            if button in (64, 65):
                key = "\033[A" if button == 64 else "\033[B"
            elif button == 0 and 0 <= y - 3 < len(self.targets):
                self.selected = self.targets[y - 3]
                previous, when = self.last_click
                self.last_click = self.selected, time.monotonic()
                if previous != self.selected or time.monotonic() - when >= .4:
                    return
                key = "\r"
            else:
                return
        if key in ("\033", "\x03", "\x04"):
            return True
        if key in ("\x08", "\x12"):
            if key == "\x08":
                self.history = not self.history
                self.query = ""
            await self.refresh()
        elif key in KEYS and self.selected:
            item = next(i for i in self.payload["items"] if i["id"] == self.selected)
            return await self.perform(KEYS[key], item)
        elif key in ("\033[A", "\033[B", "\033[5~", "\033[6~") and self.order:
            step = self.rows if key.endswith("~") else 1
            index = self.order.index(self.selected) + (step if key.endswith(("B", "6~")) else -step)
            self.selected = self.order[max(0, min(len(self.order) - 1, index))]
        elif key == "\x7f":
            self.query = self.query[:-1]
        elif key == "\x15":
            self.query = ""
        elif len(key) == 1 and key.isprintable():
            self.query += key

    async def perform(self, action, item):
        result = await asyncio.get_running_loop().run_in_executor(None, perform, action, item, *self.origin)
        if result is None:
            return True
        self.notice = clean(result)
        await self.refresh()


async def run(client, pid, source, live):
    with Screen() as screen:
        app = InboxDashboard(screen, client, pid, source)

        async def watch():
            async for _ in snapshots(socket_path(), "subscribe-inbox", INBOX_STREAM):
                screen.events.put_nowait("refresh")

        worker = asyncio.create_task(watch()) if live else None
        try:
            await app.refresh()
            app.draw(True)
            while True:
                try:
                    event = await asyncio.wait_for(screen.events.get(), 15)
                except asyncio.TimeoutError:
                    event = "tick"
                if isinstance(event, tuple):
                    if app.panel is event[0]:
                        app.panel.loaded(*event[1:])
                elif event == "refresh":
                    await app.refresh()
                elif event not in ("tick", "resize") and await app.handle(event):
                    return
                app.draw(event == "resize")
        finally:
            if app.panel:
                app.panel.cancel()
            if worker:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)
