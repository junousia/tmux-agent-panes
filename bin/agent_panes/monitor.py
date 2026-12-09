"""Keep a live agent summary in an empty, nonmodal tmux floating pane."""
import asyncio
import logging
from pathlib import Path

from .control import has_floating_panes
from .core import agent_name, blocked
from .formatting import clean, floating_palette, text_width


MONITOR = "@agent-panes-monitor"
FILTER = "#{" + MONITOR + "}"
FIELDS = ("#{pane_id} #{window_id} #{pane_left} #{pane_top} #{pane_width} #{pane_height} "
          "#{window_width} #{window_height}")


def geometry(window_width, window_height):
    width = min(40, window_width - 2)
    height = min(8, window_height - 2)
    return width, height, window_width - width - 1, window_height - height - 1


def supports_monitor(commands):
    return has_floating_panes(commands) and any(
        line.startswith("move-pane ") and "[-Y y-position]" in line for line in commands)


def clip(text, width):
    if text_width(text) <= width:
        return text
    result = []
    remaining = width - 1
    for char in text:
        remaining -= text_width(char)
        if remaining < 0:
            break
        result.append(char)
    return "".join(result) + "…"


def frame(terminals, ready, width, height):
    if not ready:
        return [clip(line, width) for line in ("Agents", "Core reconnecting…")][:height], ()
    waiting = sorted((t for t in terminals if blocked(t)),
                     key=lambda t: t.get("status_ms") or float("inf"))
    working = [t for t in terminals if (t.get("status") or {}).get("state") == "working"]
    lines = [f"Agents  {len(waiting)} waiting · {len(working)} working"]
    items = [(t, "waiting", "1;33") for t in waiting] + [(t, "working", "36") for t in working]
    shown = items[:height - 1]
    hidden = len(items) - len(shown)
    if hidden and len(shown) > 1:
        shown.pop()
        hidden += 1
    for terminal, state, color in shown:
        label = f"{state:<7} {agent_name(terminal)}"
        checkout = Path(terminal.get("cwd") or "").name
        if checkout:
            label += " · " + checkout
        lines.append(f"\x1b[{color}m{clip(clean(label), width)}\x1b[0m")
    if hidden and len(lines) < height:
        lines.append(clip(f"+{hidden} more", width))
    elif not items and height > 1:
        lines.append(clip("No agents need attention", width))
    lines[0] = f"\x1b[1m{clip(lines[0], width)}\x1b[0m"
    return lines, tuple(terminal["address"] for terminal, _, _ in shown)


class Monitors:
    def __init__(self, tmux):
        self.tmux = tmux
        self.dirty = asyncio.Event()
        self.lock = asyncio.Lock()
        self.frames = {}
        self.supported = None
        self.visible = True  # Discover panes left by a previous bridge.
        self.dirty.set()

    async def toggle(self, source):
        async with self.lock:
            if self.supported is None:
                self.supported = supports_monitor(await self.tmux.command("list-commands"))
            if not self.supported:
                raise ValueError("The Agents monitor requires tmux 3.8 floating panes")
            panes = await self.tmux.command("list-panes", "-t", source.target,
                                            "-f", FILTER, "-F", "#{pane_id}")
            if panes:
                for pane in panes:
                    await self.tmux.command("kill-pane", "-t", pane)
                    self.frames.pop(pane, None)
            else:
                size, = await self.tmux.command("display-message", "-p", "-t", source.target,
                                                "#{window_width} #{window_height}")
                columns, rows = map(int, size.split())
                if columns < 24 or rows < 8:
                    raise ValueError("The window is too small for the Agents monitor")
                width, height, x, y = geometry(columns, rows)
                style, border = await floating_palette(self.tmux, source.target)
                pane, = await self.tmux.command(
                    "new-pane", "-AdEP", "-t", source.target, "-F", "#{pane_id}", "-B", "single",
                    "-s", style, "-R", border, "-x", width, "-y", height, "-X", x, "-Y", y)
                await self.tmux.command("set-option", "-p", "-t", pane, MONITOR, "1")
                self.visible = True
            self.dirty.set()

    async def clicked_agent(self, window, pane, row):
        async with self.lock:
            current = self.frames.get(pane)
            if current:
                target_window, _, addresses = current
                if target_window == window and 1 <= row <= len(addresses):
                    return addresses[row - 1]
        return None

    async def run(self, core):
        while True:
            await self.dirty.wait()
            self.dirty.clear()
            if self.visible:
                async with self.lock:
                    await self.refresh(core)

    async def refresh(self, core):
        panes = await self.tmux.command("list-panes", "-a", "-f", FILTER, "-F", FIELDS)
        active = {}
        for line in dict.fromkeys(panes):
            pane, window, *dimensions = line.split()
            left, top, old_width, old_height, columns, rows = map(int, dimensions)
            width, height, x, y = geometry(columns, rows)
            if width < 4 or height < 3:
                continue  # Wait for the next layout change in a tiny window.
            try:
                if (old_width, old_height) != (width - 2, height - 2):
                    await self.tmux.command("resize-pane", "-t", pane, "-x", width, "-y", height)
                if (left, top) != (x + 1, y + 1):
                    await self.tmux.command("move-pane", "-t", pane, "-X", x, "-Y", y)
                lines, addresses = frame(core.terminals.values(), core.ready, width - 2, height - 2)
                body = "\r\n".join(lines)
                entry = window, body, addresses
                if self.frames.get(pane) != entry:
                    await self.tmux.write_pane(pane, "\x1b[H\x1b[2J" + body)
                active[pane] = entry
            except (OSError, ValueError, asyncio.TimeoutError):
                logging.getLogger(__name__).debug("Unable to update Agents monitor", exc_info=True)
        self.frames = active
        self.visible = bool(panes)
