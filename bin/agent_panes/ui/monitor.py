"""Keep a live agent summary in an empty, nonmodal tmux floating pane."""
import asyncio
from dataclasses import dataclass
import logging
from pathlib import Path

from agent_panes.integrations.tmux.control import has_floating_panes
from agent_panes.integrations.herdr.core import agent_name, blocked
from agent_panes.shared.formatting import axolotl_color_fields, clean, floating_palette, sgr_color, text_width


from agent_panes.integrations.tmux.mouse import MONITOR
FILTER = "#{" + MONITOR + "}"
STATE_COLORS = ("@agent-panes-monitor-waiting-color", "@agent-panes-monitor-working-color")
FIELDS = "|".join((
    "#{pane_id} #{window_id} #{pane_left} #{pane_top} #{pane_width} #{pane_height} "
    "#{window_width} #{window_height} " + FILTER,
    axolotl_color_fields("active", "accent", "muted", "surface"),
    # Keep arbitrary option values from spanning multiple fields.
    *(f"#{{?#{{m/r:^[#a-zA-Z0-9]+$,#{{{name}}}}},#{{{name}}},}}" for name in STATE_COLORS),
))
MODES = ("standard", "compact", "expanded", "attention")
POSITIONS = ("top-left", "top-right", "bottom-left", "bottom-right")
SETTINGS = "|".join(
    f"#{{?#{{m/r:^[a-zA-Z0-9-]+$,#{{{name}}}}},#{{{name}}},}}"
    for name in (f"{MONITOR}-mode", f"{MONITOR}-position", f"{MONITOR}-width",
                 f"{MONITOR}-height", f"{MONITOR}-auto")
)
CLIENT_FIELDS = "#{client_control_mode} #{window_id} #{pane_id} #{window_width} #{window_height}"


@dataclass(frozen=True)
class MonitorSettings:
    mode: str = "standard"
    position: str = "bottom-right"
    width: int = 40
    height: int = 8
    auto: bool = False

    @classmethod
    def parse(cls, values):
        mode, position, width, height, auto = values.split("|")
        defaults = cls()

        def dimension(value, minimum, default):
            try:
                number = int(value)
            except ValueError:
                return default
            return number if number >= minimum else default

        return cls(mode if mode in MODES else defaults.mode,
                   position if position in POSITIONS else defaults.position,
                   dimension(width, 20, defaults.width),
                   dimension(height, 3, 12 if mode == "expanded" else defaults.height), auto == "on")

    def geometry(self, columns, rows, height):
        width = min(self.width, columns - 2)
        height = min(height, self.height, rows - 2)
        vertical, horizontal = self.position.split("-")
        x = columns - width - 1 if horizontal == "right" else 1
        y = rows - height - 1 if vertical == "bottom" else 1
        return width, height, x, y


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


def frame(terminals, ready, width, height, theme, mode="standard"):
    active, accent, muted, surface, waiting_color, working_color = theme
    muted = "2" if muted and muted.lower() == surface.lower() else sgr_color(muted, "colour247")
    waiting_color = sgr_color(waiting_color, "yellow")
    working_color = sgr_color(working_color, "cyan")
    pad = " " if width >= 20 else ""
    content_width = width - 2 * len(pad)
    waiting, working = [], []
    terminals = tuple(terminals) if ready else ()
    if terminals:
        waiting = sorted((t for t in terminals if blocked(t)),
                         key=lambda t: t.get("status_ms") or float("inf"))
        working = [t for t in terminals if (t.get("status") or {}).get("state") == "working"]
    title = "Agents"
    if ready:
        counts = f"{len(waiting)} waiting · {len(working)} working"
        if mode == "attention":
            counts = f"{len(waiting)} waiting"
        if text_width(counts) + len(title) + 2 > content_width:
            counts = f"{len(waiting)} wait"
            if mode != "attention":
                counts += f" · {len(working)} work"
        gap = content_width - len(title) - text_width(counts)
        title = title + " " * gap + counts if gap >= 2 else counts
    title = pad + clip(title, content_width)
    lines = [paint(title + " " * (width - text_width(title)), "1",
                   sgr_color(accent, "colour109"), sgr_color(active, "colour237", background=True))]
    items = [(t, "● waiting", waiting_color) for t in waiting]
    if mode in ("standard", "expanded"):
        items.extend((t, "○ working", working_color) for t in working)
    if mode == "expanded":
        for terminal in terminals:
            state = (terminal.get("status") or {}).get("state")
            if state not in ("blocked", "working"):
                label, color = {
                    "done": ("✓ done", "32"),
                    "error": ("! error", "31"),
                }.get(state, ("· idle" if state == "idle" else "· live", muted))
                items.append((terminal, label, color))
    if mode == "compact" and ready:
        return lines, ()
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
            note = {"attention": "No agents waiting", "expanded": "No live agents"}.get(
                mode, "No agents waiting or working")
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
        self.settings = MonitorSettings()
        self.blocking = False
        self.suppressed = set()
        self.dirty.set()

    async def has_support(self):
        if self.supported is None:
            self.supported = supports_monitor(await self.tmux.command("list-commands"))
        return self.supported

    async def read_settings(self):
        values, = await self.tmux.command("display-message", "-p", SETTINGS)
        self.settings = MonitorSettings.parse(values)

    async def open(self, target, columns, rows, marker):
        width, height, x, y = self.settings.geometry(columns, rows, 4)
        style, border = await floating_palette(self.tmux, target)
        pane, = await self.tmux.command(
            "new-pane", "-AdEP", "-t", target, "-F", "#{pane_id}", "-B", "single",
            "-s", style, "-R", border, "-x", width, "-y", height, "-X", x, "-Y", y)
        await self.tmux.command("set-option", "-p", "-t", pane, MONITOR, marker)
        self.visible = True

    async def toggle(self, source):
        async with self.lock:
            if not await self.has_support():
                raise ValueError("The Agents monitor requires tmux 3.8 floating panes")
            await self.read_settings()
            panes = await self.tmux.command("list-panes", "-t", source.target,
                                            "-f", FILTER, "-F", "#{pane_id}")
            if panes:
                for pane in panes:
                    await self.tmux.command("kill-pane", "-t", pane)
                    self.frames.pop(pane, None)
                if self.blocking:
                    self.suppressed.add(source.window)
            else:
                size, = await self.tmux.command("display-message", "-p", "-t", source.target,
                                                "#{window_width} #{window_height}")
                columns, rows = map(int, size.split())
                if columns < 24 or rows < 8:
                    raise ValueError("The window is too small for the Agents monitor")
                self.suppressed.discard(source.window)
                await self.open(source.target, columns, rows, "1")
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
            async with self.lock:
                try:
                    # Core can reconnect while tmux commands are in flight. Keep
                    # readiness and blocked state from the same revision.
                    ready = core.ready
                    blocking = ready and any(blocked(t) for t in core.terminals.values())
                    changed = self.blocking != blocking
                    self.blocking = blocking
                    if ready and not blocking:
                        self.suppressed.clear()
                    if self.visible or changed or (self.settings.auto and blocking):
                        await self.read_settings()
                        if self.visible or self.settings.auto:
                            await self.refresh(core, ready)
                except (OSError, ValueError, asyncio.TimeoutError):
                    logging.getLogger(__name__).debug("Unable to refresh Agents monitors", exc_info=True)

    async def auto_targets(self, ready):
        targets = {}
        if self.settings.auto and (self.blocking or not ready) and await self.has_support():
            for line in await self.tmux.command("list-clients", "-F", CLIENT_FIELDS):
                control, window, pane, columns, rows = line.split()
                if control == "0" and window not in self.suppressed and int(columns) >= 24 and int(rows) >= 8:
                    targets[window] = (pane, int(columns), int(rows))
        return targets

    async def refresh(self, core, ready):
        panes = await self.tmux.command("list-panes", "-a", "-f", FILTER, "-F", FIELDS)
        targets = await self.auto_targets(ready)
        active = {}
        visible = False
        for line in dict.fromkeys(panes):
            position, *theme = line.split("|")
            pane, window, *dimensions, marker = position.split()
            left, top, old_width, old_height, columns, rows = map(int, dimensions)
            try:
                if marker == "auto" and window not in targets:
                    await self.tmux.command("kill-pane", "-t", pane)
                    continue
                targets.pop(window, None)
                visible = True
                width, height, _, _ = self.settings.geometry(columns, rows, self.settings.height)
                if width < 4 or height < 3:
                    continue  # Wait for the next layout change in a tiny window.
                mode = "attention" if marker == "auto" else self.settings.mode
                lines, addresses = frame(core.terminals.values(), ready, width - 2, height - 2, theme, mode)
                width, height, x, y = self.settings.geometry(columns, rows, len(lines) + 2)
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
        self.visible = visible
        if not self.blocking:
            return
        for pane, columns, rows in targets.values():
            try:
                await self.open(pane, columns, rows, "auto")
                self.dirty.set()
            except (OSError, ValueError, asyncio.TimeoutError):
                logging.getLogger(__name__).debug("Unable to open automatic Agents monitor", exc_info=True)
