"""Nonmodal tmux toasts and the status-message fallback."""
import asyncio
from pathlib import Path
import sys
import textwrap
import time

from agent_panes import LAUNCHER
from agent_panes.integrations.tmux.control import has_floating_panes
from agent_panes.integrations.herdr.core import agent_name
from agent_panes.shared.formatting import clean, floating_palette, text_width
from agent_panes.integrations.tmux.mouse import TOAST_AGENT

TOAST_OPTIONS = ("toasts", "toast-input", "toast-turn", "toast-exit", "toast-error", "toast-style", "toast-forge")


def render_toast(width, label, message):
    # The border consumes two columns and lines. Leave a margin in the body,
    # and avoid a trailing newline that would scroll the first line away.
    width = int(width) - 4
    lines = [textwrap.shorten(line, width=max(1, width - (text_width(line) - len(line))),
                              placeholder="…") for line in (label, message)]
    sys.stdout.write("\n".join(" " + line for line in lines))
    sys.stdout.flush()
    time.sleep(4)


class Notifications:
    def __init__(self, tmux):
        self.tmux = tmux
        self.floating = None
        self.toasts = {}
        self.items = {}

    async def show(self, terminal, category, message, panes, item_id=None):
        fields = "|".join(f"#{{@agent-panes-{name}}}" for name in TOAST_OPTIONS)
        settings = await self.tmux.command("display-message", "-p", fields)
        options = dict(zip(TOAST_OPTIONS, settings[0].split("|"))) if settings else {}
        if "off" in (options.get("toasts"), options.get("toast-" + category)):
            return
        corner = options.get("toast-style") != "status" and await self.supports_floating()
        address = terminal["address"]
        visible = {view.location.window for view in panes if address and view.address == address
                   and not view.dead and (not view.zoomed or view.active)}
        clients = await self.tmux.command(
            "list-clients", "-F",
            "#{client_control_mode} #{window_id} #{pane_id} #{window_width} #{window_height} #{mouse} #{client_name}")
        checkout = Path(terminal.get("cwd") or "/").name
        label = clean(f"{checkout} · {agent_name(terminal)}")[:100]
        shown = set()
        for row in clients:
            control, window, pane, width, height, mouse, client = row.split(" ", 6)
            if control != "0" or window in visible:
                continue
            if corner and int(width) >= 26 and int(height) >= 7:
                if window in shown:
                    continue
                try:
                    clickable = address if category in ("input", "turn", "forge") else None
                    if clickable and mouse == "1":
                        message_text = f"{message} · Click to open"
                    else:
                        message_text = message
                    await self.corner(window, pane, int(width), label, message_text, clickable)
                    self.items[item_id] = self.items.get(item_id, set()) | {self.toasts[window]}
                    shown.add(window)
                    continue
                except ValueError:
                    pass  # The window may have disappeared.
            try:
                await self.tmux.command("display-message", "-l", "-c", client, "-d", "4000", f"{label} {message}")
            except ValueError:
                pass  # The client may have detached.

    async def supports_floating(self):
        if self.floating is None:
            commands = await self.tmux.command("list-commands")
            self.floating = has_floating_panes(commands)
        return self.floating

    async def corner(self, window, pane, window_width, label, message, address):
        previous = self.toasts.get(window)
        if previous:
            try:
                await self.tmux.command("kill-pane", "-t", previous)
            except ValueError:
                pass  # Its timer already expired.
        width = min(window_width - 3, 48, max(26, text_width(label) + 4, text_width(message) + 4))
        style, border = await floating_palette(self.tmux, pane)
        target, = await self.tmux.command(
            "new-pane", "-AdP", "-t", pane, "-F", "#{pane_id}", "-B", "single",
            "-x", width, "-y", 4, "-X", window_width - width - 1, "-Y", 1, "-s", style, "-R", border,
            LAUNCHER, "render-toast", width, label, clean(message))
        await self.tmux.command("set-option", "-p", "-t", target, "@agent-panes-toast", "1")
        await self.tmux.command("set-option", "-p", "-t", target, "remain-on-exit", "off")
        if address:
            await self.tmux.command("set-option", "-p", "-t", target, TOAST_AGENT, address)
        self.toasts[window] = target
        asyncio.get_running_loop().call_later(5, self.forget, window, target)

    async def clicked_agent(self, pane):
        try:
            values = await self.tmux.command("show-option", "-pqv", "-t", pane, TOAST_AGENT)
        except ValueError:
            return None  # The toast expired as it was clicked.
        return values[0] if values else None

    async def dismiss(self, pane):
        try:
            await self.tmux.command("kill-pane", "-t", pane)
        except ValueError:
            pass  # The timer may have already closed it.

    async def dismiss_item(self, item_id):
        for pane in self.items.pop(item_id, ()):
            if pane in self.toasts.values():
                await self.dismiss(pane)

    def forget(self, window, target):
        for item_id, panes in list(self.items.items()):
            panes.discard(target)
            if not panes:
                del self.items[item_id]
        if self.toasts.get(window) == target:
            del self.toasts[window]
