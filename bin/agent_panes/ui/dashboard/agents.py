"""Keyboard, mouse and bridge coordination for the native Agents dashboard."""
import asyncio
import os
import time

from agent_panes.integrations.workspaces.checkouts import in_checkout
from agent_panes.integrations.herdr.core import agent_name, blocked
from agent_panes.ui.dashboard.actions import ACTIONS, AGENT, HELP, SERVER, group, matches
from agent_panes.ui.dashboard.dashboard_layout import GROUP_MODES, layout
from agent_panes.ui.components.text import fit, sgr
from agent_panes.ui.dashboard.dashboard_preview import Preview, preview_key
from agent_panes.ui.components.screen import MOUSE, Screen, clipped
from agent_panes.ui.theme import palette
from agent_panes.shared.formatting import axolotl_color_fields, clean, picker_color, short_path
from agent_panes.forge.panel import ForgePanel
from agent_panes.ui.panels.task_panel import TaskPanel
from agent_panes.ui.panels.automation_panel import AutomationPanel
from agent_panes.ui.panels.message_panel import MessagePanel
from agent_panes.ui.dashboard import navigation
from agent_panes.ui.panels.card_panel import CardPanel, load_cards
from agent_panes.ui.panels.operations_panel import OperationsPanel
from agent_panes.shared.ipc import bridge_request, socket_path
from agent_panes.shared.process import output
from agent_panes.bridge.subscriptions import picker_snapshots


class Dashboard:
    def __init__(self, screen, terms, client, cwd, path, group, follow, active, accent, attention=False):
        self.screen = screen
        self.actions = ACTIONS
        self.panel = None
        self.parents = []
        self.color = picker_color()
        self.highlight, self.accent = palette(active, accent)
        self.preview = Preview(path, client, self.color, screen.events)
        self.attention = attention
        self.cwd = cwd
        self.cards = {}
        self.card_task = None
        self.card_keys = set()
        self.terms = terms
        self.group = group if group in GROUP_MODES else "status"
        self.follow = follow
        self.show_preview = True
        self.selected = self.last_key = self.edit = self.menu = None
        self.query = self.notice = ""
        self.lines = []
        self.scroll = None
        self.last_click = (None, 0)
        self.ready = True

    def draw(self, reset=False):
        width, height = os.get_terminal_size()
        width = max(1, width - 1)
        if self.panel:
            return self.panel.draw(self.screen, width, height, self.color, self.accent, self.highlight, reset)
        body = max(1, height - 3)
        side = self.show_preview and width >= 88
        below = self.show_preview and not side and body >= 7
        left = int(width * .55) if side else width
        rows = body // 2 if below else body
        self.left = left
        self.rows = rows
        lines, self.targets, self.order = layout(self.terms, self.group, self.query, self.selected,
                                                 rows, left, int(time.time() * 1000), self.color, self.highlight)
        if self.selected not in self.order:
            self.selected = self.order[0] if self.order else None
        term = next((t for t in self.terms if t["address"] == self.selected), None)
        key = preview_key(term) if term and (side or below) else None
        if key != self.last_key:
            self.last_key = key
            self.lines = []
            self.scroll = None
            self.preview.select(self.selected if key else None, self.follow)
        query = "Search › " + self.query if self.edit is None else "Rename › " + self.edit
        label = f"{len(self.order)}/{len(self.terms)}  ·  Group by {self.group}"
        if self.cwd:
            label += "  ·  " + clean(short_path(self.cwd))
        if not self.ready:
            label = "Core reconnecting…"
        if self.follow:
            label += "  ·  Following"
        footer = "Enter open · Ctrl-S split · Ctrl-O actions"
        if width >= 60:
            footer = "Enter open · Ctrl-S split · Ctrl-T delegate · Ctrl-O actions"
        if width >= 82:
            footer = "Enter open · Ctrl-S split · Ctrl-T delegate · Ctrl-F conversations · Ctrl-O actions"
        if not term:
            footer = "Ctrl-U clear search · Ctrl-O actions" if self.query else "Launch with hr claude or hr codex · Ctrl-O actions"
        footer = self.notice or footer
        if self.edit is not None:
            footer = self.notice or "Enter save · Empty name restores default · Esc cancel"
        if self.menu is not None:
            query = "Find action › " + self.action_query
            current = self.filtered[self.menu] if self.filtered else None
            label = HELP[current[2]] if current else "No matching actions · Ctrl-U clears the filter"
            self.menu_start = max(0, self.menu - rows + 1)
            lines = []
            section = ""
            for i, action in enumerate(self.filtered[self.menu_start:self.menu_start + rows], self.menu_start):
                previous, section = section, group(action)
                title = section if section != previous else ""
                shortcut, name, _ = action
                row = f"{'▌' if i == self.menu else ' '} {title:6}  {name:16} {shortcut}"
                lines.append(sgr(fit(row, left), self.highlight if i == self.menu else "", self.color))
            footer = "Type to filter · ↑ ↓ select · Enter run · Esc cancel"
        regions = [(0, 0, width, [sgr(fit(query + "▏", width), "1;33", self.color),
                                  sgr(fit(label, width), "2", self.color)]),
                   (0, 2, left, (lines + [""] * rows)[:rows]),
                   (0, height - 1, width, [sgr(fit(footer, width), self.accent, self.color)])]
        self.page = 0
        if side or below:
            x, y = (left, 2) if side else (0, 2 + rows)
            cols, high = width - x, height - y - 1
            heading = "Terminal"
            if term:
                heading += " · " + clean(agent_name(term)) + " · " + clean(term["address"])
                if term.get("title"):
                    heading += " · " + clean(term["title"])
            self.page = max(1, high - 1)
            self.bottom = max(0, len(self.lines) - self.page)
            start = self.bottom if self.scroll is None else min(self.bottom, self.scroll)
            if self.bottom:
                heading = f"{start + 1}–{min(len(self.lines), start + self.page)}/{len(self.lines)} · " + heading
            content = [sgr(fit(heading, cols - 2), "1;" + self.accent, self.color)]
            content.extend(clipped(line, cols - 2, self.color)
                           for line in self.lines[start:start + high - 1])
            border = sgr("│ " if side else "  ", "2", self.color)
            regions.append((x, y, cols, [border + line for line in (content + [""] * high)[:high]]))
        self.screen.paint(regions, reset)

    def scroll_preview(self, step):
        if not self.page:
            return
        start = self.bottom if self.scroll is None else min(self.bottom, self.scroll)
        target = max(0, start + step)
        self.scroll = target if target < self.bottom else None

    def mouse(self, match):
        button, x, y = map(int, match.groups()[:3])
        if match[4] == "m" or self.edit is not None:
            return
        row = y - 3
        if button in (64, 65):
            if x > self.left or row >= self.rows:
                self.scroll_preview(-3 if button == 64 else 3)
                return
            return "\033[A" if button == 64 else "\033[B"
        if x > self.left or row < 0:
            return
        if self.menu is not None:
            if row < self.rows and row + self.menu_start < len(self.filtered):
                self.menu = row + self.menu_start
                return "\r"
            return
        if row >= len(self.targets) or not self.targets[row]:
            return
        self.selected = self.targets[row]
        if button == 2:
            return "\x0f"
        address, when = self.last_click
        self.last_click = self.selected, time.monotonic()
        if address == self.selected and time.monotonic() - when < .4:
            return "\r"

    def selection_pin(self):
        return next(((t["address"], t.get("created_ms")) for t in self.terms
                     if t["address"] == self.selected), None)

    def filter_actions(self):
        self.menu = 0
        self.filtered = list(matches(self.actions, self.action_query, self.menu_agent))

    def handle(self, key):
        self.notice = ""
        if key in ("\x03", "\x04"):
            return False
        if self.panel:
            child = navigation.related(self.panel, key)
            if child:
                self.parents.append(self.panel)
                self.panel = child
                self.screen.cells.clear()
            elif self.panel.handle(key) == "back":
                self.screen.cells.clear()
                if self.parents:
                    self.panel = navigation.resume(self.parents.pop())
                else:
                    self.panel = None
                    self.refresh()
            return
        mouse = MOUSE.fullmatch(key)
        if mouse:
            key = self.mouse(mouse)
            if not key:
                return
        if self.menu is not None:
            if key in ("\033[A", "\033[B"):
                if self.filtered:
                    self.menu = (self.menu + (1 if key.endswith("B") else -1)) % len(self.filtered)
                return
            if key in ("\033", "\x0f"):
                self.menu = None
                return
            if key in ("\x7f", "\b", "\x15") or (len(key) == 1 and key.isprintable()):
                if key == "\x15":
                    self.action_query = ""
                elif key in ("\x7f", "\b"):
                    self.action_query = self.action_query[:-1]
                else:
                    self.action_query += key
                self.filter_actions()
                return
            if key == "\r":
                if not self.filtered:
                    return
                key = self.filtered[self.menu][2]
            self.menu = None
            if self.selection_pin() != self.menu_agent:
                self.notice = "Selection changed. Reopen actions."
                return
        if self.edit is not None:
            if key == "\033":
                self.edit = None
            elif key == "\r":
                try:
                    if not bridge_request("name", address=self.edit_address, name=self.edit.strip() or None):
                        raise ValueError("Bridge unavailable")
                    self.edit = None
                    self.refresh()
                except (ValueError, OSError) as exc:
                    self.notice = clean(str(exc))
            elif key in ("\x7f", "\b"):
                self.edit = self.edit[:-1]
            elif key == "\x15":
                self.edit = ""
            elif key.isprintable():
                self.edit += key
        elif key == "\033":
            return False
        elif key in ("\r", "\x13") and self.selected:
            return self.selected, key == "\x13"
        elif key in ("\033[A", "\033[B", "\033[5~", "\033[6~") and self.order:
            step = 1 if key.endswith(("A", "B")) else max(1, self.rows - 2)
            offset = step if key.endswith(("B", "6~")) else -step
            index = min(len(self.order) - 1, max(0, self.order.index(self.selected) + offset))
            self.selected = self.order[index]
        elif key in ("\x19", "\x16"):
            self.scroll_preview(-self.page if key == "\x19" else self.page)
        elif key == "\t":
            self.group = GROUP_MODES[(GROUP_MODES.index(self.group) + 1) % len(GROUP_MODES)]
        elif key == "\x0f":
            self.menu_agent = self.selection_pin()
            self.action_query = ""
            self.filter_actions()
        elif key == "\x02":
            if os.environ.get("HC_TERMINAL_ID"):
                self.notice = "Open settings from an operator shell."
                return
            from agent_panes.cli.setup import inspect
            from agent_panes.ui.panels.settings_panel import Settings
            term = next((t for t in self.terms if t["address"] == self.selected), None)
            self.panel = Settings(self.screen.events, inspect, term)
            self.preview.select(None, False)
            self.screen.cells.clear()
        elif key == "\x10":
            self.panel = OperationsPanel(self.screen.events, lambda: self.terms)
            self.preview.select(None, False)
            self.screen.cells.clear()
        elif key in ("\x05", "\x06"):
            panel = AutomationPanel if key == "\x05" else MessagePanel
            self.panel = panel(self.screen.events)
            self.preview.select(None, False)
            self.screen.cells.clear()
        elif key == "\x17" and self.selected:
            if self.actions is ACTIONS:
                self.notice = "Worktrees requires tmux-git-workspaces v0.15.0 or later."
                return
            term = next(t for t in self.terms if t["address"] == self.selected)
            return term.get("checkout") or term["cwd"], "worktrees"
        elif key in ("\x07", "\x14", "\x0b") and self.selected:
            term = next(t for t in self.terms if t["address"] == self.selected)
            if key == "\x14" and ("checkout" not in term or term.get("created_ms") is None):
                self.notice = "Delegate needs a bridge snapshot. Check hr doctor and reopen Agents."
                return
            panel = {"\x14": TaskPanel, "\x07": ForgePanel, "\x0b": CardPanel}[key]
            self.panel = panel(term, self.screen.events)
            self.preview.select(None, False)
            self.screen.cells.clear()
        elif key == "\x0e" and self.selected:
            self.edit_address = self.selected
            self.edit = next(t.get("display_name", "") for t in self.terms if t["address"] == self.selected)
        elif key == "\x1f":
            self.show_preview = not self.show_preview
            self.screen.cells.clear()
        elif key == "\x0c":
            self.follow = not self.follow
            self.show_preview = True
            self.last_key = None
            self.screen.cells.clear()
        elif key == "\x12":
            self.refresh()
        elif key in ("\x7f", "\b"):
            self.query = self.query[:-1]
        elif key == "\x15":
            self.query = ""
        elif key.isprintable() and len(key) == 1:
            self.query += key

    def update(self, snapshot):
        self.ready = snapshot["ready"]
        self.terms = [t for t in snapshot["terminals"] if in_checkout(t, self.cwd)
                      and (not self.attention or blocked(t))]

        self.decorate()
        if self.card_task and self.keys_for_cards() != self.card_keys:
            self.reload_cards()

    def keys_for_cards(self):
        return {(t["address"], t.get("created_ms")) for t in self.terms}

    def decorate(self):
        for term in self.terms:
            term["card_entry"] = self.cards.get((term["address"], term.get("created_ms")))

    def reload_cards(self):
        if self.card_task:
            self.card_task.cancel()
        self.card_keys = self.keys_for_cards()
        self.card_task = asyncio.create_task(load_cards(self.screen.events, tuple(self.terms)))

    def refresh(self):
        try:
            snapshot = bridge_request("snapshot")
            if snapshot:
                previous = self.card_task
                self.update(snapshot)
                if self.card_task is previous:
                    self.reload_cards()
        except (OSError, ValueError):
            self.notice = "Bridge reconnecting…"
        self.last_key = None

    async def run(self, path, live):
        async def watch():
            async for snapshot in picker_snapshots(path):
                self.screen.events.put_nowait(("snapshot", snapshot))

        self.reload_cards()
        worker = asyncio.create_task(watch()) if live else None
        try:
            self.draw(True)
            while True:
                try:
                    event = await asyncio.wait_for(self.screen.events.get(), 15)
                except asyncio.TimeoutError:
                    event = "tick"
                if isinstance(event, tuple):
                    if event[0] == "snapshot":
                        self.update(event[1])
                    elif event[0] == "cards" and event[1] is self.card_task:
                        self.cards = event[2]
                        if len(event) > 3:
                            self.notice = event[3]
                        self.decorate()
                    elif event[0] is self.panel and self.panel:
                        self.panel.loaded(*event[1:])
                    elif event[0] == "preview" and event[1] == self.preview.serial:
                        self.lines = event[2]
                elif event not in ("tick", "resize"):
                    result = self.handle(event)
                    if result is not None:
                        return result or None
                self.draw(event == "resize")
        finally:
            if self.panel and self.panel.task:
                self.panel.task.cancel()
            self.preview.select(None, False)
            if self.card_task:
                self.card_task.cancel()
            if worker:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)


async def choose_native(terms, client, cwd, live, attention=False):
    path = socket_path()
    options = output("tmux", "display-message", "-p", "-c", client,
                     "#{@agent-panes-group}|#{@agent-panes-preview-live}|" + axolotl_color_fields("active", "accent"))
    group, follow, active, accent = options.split("|")
    with Screen() as screen:
        app = Dashboard(screen, terms, client, cwd, path, group, live and follow == "on", active, accent, attention)
        if output("tmux", "show-option", "-gqv", "@workspaces-picker"):
            app.actions = AGENT + (("Ctrl-W", "Worktrees", "\x17"),) + SERVER
        return await app.run(path, live)
