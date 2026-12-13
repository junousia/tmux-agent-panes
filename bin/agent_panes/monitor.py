"""Keep a live agent summary in an empty, nonmodal tmux floating pane."""
import asyncio
import logging
from pathlib import Path

from .control import has_floating_panes
from .core import agent_name, blocked
from .formatting import axolotl_color_fields, clean, floating_palette, sgr_color, text_width


MONITOR = "@agent-panes-monitor"
FILTER = "#{" + MONITOR + "}"
STATE_COLORS = ("@agent-panes-monitor-waiting-color", "@agent-panes-monitor-working-color")
FIELDS = "|".join((
    "#{pane_id} #{window_id} #{pane_left} #{pane_top} #{pane_width} #{pane_height} "
    "#{window_width} #{window_height}",
    axolotl_color_fields("active", "accent", "muted", "surface"),
    # Keep arbitrary option values from spanning multiple fields.
    *(f"#{{?#{{m/r:^[#a-zA-Z0-9]+$,#{{{name}}}}},#{{{name}}},}}" for name in STATE_COLORS),
))
MAX_HEIGHT = 8


def geometry(window_width, window_height, height):
    width = min(40, window_width - 2)
    height = min(height, window_height - 2)
    return width, height, window_width - width - 1, window_height - height - 1


def supports_monitor(commands):
    return has_floating_panes(commands) and any(
        line.startswith("move-pane ") and "[-Y y-position]" in line for line in commands)


def clip(text, width):
    if width <= 0:
        return ""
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


def paint(text, *sgr):
    return "\x1b[" + ";".join(sgr) + "m" + text + "\x1b[0m"


def frame(terminals, ready, width, height, theme):
    active, accent, muted, surface, waiting_color, working_color = theme
    muted = "2" if muted and muted.lower() == surface.lower() else sgr_color(muted, "colour247")
    waiting_color = sgr_color(waiting_color, "yellow")
    working_color = sgr_color(working_color, "cyan")
    pad = " " if width >= 20 else ""
    content_width = width - 2 * len(pad)
    waiting, working = [], []
    if ready:
        waiting = sorted((t for t in terminals if blocked(t)),
                         key=lambda t: t.get("status_ms") or float("inf"))
        working = [t for t in terminals if (t.get("status") or {}).get("state") == "working"]
    title = "Agents"
    if ready:
        counts = f"{len(waiting)} waiting · {len(working)} working"
        if text_width(counts) + len(title) + 2 > content_width:
            counts = f"{len(waiting)} wait · {len(working)} work"
        gap = content_width - len(title) - text_width(counts)
        title = title + " " * gap + counts if gap >= 2 else counts
    title = pad + clip(title, content_width)
    lines = [paint(title + " " * (width - text_width(title)), "1",
                   sgr_color(accent, "colour109"), sgr_color(active, "colour237", background=True))]
    items = ([(t, "● waiting", waiting_color) for t in waiting]
             + [(t, "○ working", working_color) for t in working])
    shown = items[:height - 1]
    hidden = len(items) - len(shown)
    if hidden and len(shown) > 1:
        shown.pop()
        hidden += 1
    for terminal, state, color in shown:
        prefix = f"{state:<9}  "
        name = clip(clean(agent_name(terminal)), content_width - len(prefix))
        checkout = clean(Path(terminal.get("cwd") or "").name)
        details = ""
        remaining = content_width - len(prefix) - text_width(name)
        if checkout and remaining >= 5:
            details = paint(clip(" · " + checkout, remaining), muted)
        if not name:
            prefix = clip(state, content_width)
        lines.append(pad + paint(prefix, color) + paint(name, "1") + details)
    if len(lines) < height:
        note = None
        if hidden:
            note = f"+{hidden} more"
        elif not ready:
            note = "Core reconnecting…"
        elif not items:
            note = "No agents waiting or working"
        if note:
            lines.append(pad + paint(clip(note, content_width), muted))
    return lines, tuple(terminal["address"] for terminal, _, _ in shown)


def frame_update(previous, lines):
    """Clear on first paint or resize. Batch changed rows into one pane write."""
    if previous is None or len(previous) != len(lines):
        return "\x1b[H\x1b[2J" + "\r\n".join(lines)
    return "".join(f"\x1b[{row};1H\x1b[2K{line}"
                   for row, line in enumerate(lines, 1) if line != previous[row - 1])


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
                width, height, x, y = geometry(columns, rows, 4)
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
            position, *theme = line.split("|")
            pane, window, *dimensions = position.split()
            left, top, old_width, old_height, columns, rows = map(int, dimensions)
            width, height, _, _ = geometry(columns, rows, MAX_HEIGHT)
            if width < 4 or height < 3:
                continue  # Wait for the next layout change in a tiny window.
            lines, addresses = frame(core.terminals.values(), core.ready, width - 2, height - 2, theme)
            width, height, x, y = geometry(columns, rows, len(lines) + 2)
            try:
                resized = (old_width, old_height) != (width - 2, height - 2)
                if resized:
                    await self.tmux.command("resize-pane", "-t", pane, "-x", width, "-y", height)
                if (left, top) != (x + 1, y + 1):
                    await self.tmux.command("move-pane", "-t", pane, "-X", x, "-Y", y)
                previous = self.frames.get(pane)
                reuse = previous and not resized and previous[0] == window
                update = frame_update(previous[1] if reuse else None, lines)
                if update:
                    await self.tmux.write_pane(pane, update)
                # Identical labels can still represent different click targets.
                active[pane] = window, lines, addresses
            except (OSError, ValueError, asyncio.TimeoutError):
                logging.getLogger(__name__).debug("Unable to update Agents monitor", exc_info=True)
        self.frames = active
        self.visible = bool(panes)
