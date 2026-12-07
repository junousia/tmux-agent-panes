"""Persistent tmux control-mode client and synchronous tmux commands."""
import asyncio
import json
import subprocess as sp

from . import LINE_LIMIT
from .process import stop_process


ADDRESS = "#{?@agent-panes-terminal,#{@agent-panes-terminal},#{@herdr-terminal}}"
PANES = "#{pane_id} #{window_id} #{window_zoomed_flag} #{pane_active} #{pane_dead} " + ADDRESS


def tmux(*args):
    sp.run(["tmux", *args], check=True, stderr=sp.PIPE, text=True)


def quote(arg):
    # tmux control mode parses tmux commands, including $ expansion in quotes.
    return json.dumps(str(arg), ensure_ascii=False).replace("$", r"\$")


class Control:
    def __init__(self, process):
        self.process = process
        self.lock = asyncio.Lock()
        self.pending = asyncio.get_running_loop().create_future()
        self.pane_events = asyncio.Event()
        self.reader = asyncio.create_task(self.read())

    async def read(self):
        lines = None
        try:
            async for data in self.process.stdout:
                line = data.decode(errors="replace").rstrip("\n")
                if line.startswith("%begin "):
                    lines = []
                elif line.startswith(("%end ", "%error ")):
                    if self.pending and not self.pending.done():
                        if line.startswith("%error "):
                            self.pending.set_exception(ValueError("\n".join(lines or []) or "tmux command failed"))
                        else:
                            self.pending.set_result(lines or [])
                    lines = None
                elif lines is not None:
                    lines.append(line)
                elif line.startswith(("%layout-change ", "%window-", "%unlinked-window-",
                                      "%session-window-changed ", "%pane-")):
                    self.pane_events.set()
        finally:
            if self.pending and not self.pending.done():
                self.pending.set_exception(ConnectionError("tmux control mode disconnected"))

    async def command(self, *args):
        async with self.lock:
            if self.reader.done():
                raise ConnectionError("tmux control mode disconnected")
            self.pending = asyncio.get_running_loop().create_future()
            self.process.stdin.write((" ".join(map(quote, args)) + "\n").encode())
            await self.process.stdin.drain()
            return await self.pending


def has_floating_panes(commands):
    return any(line.startswith("new-pane ") and "[-X x-position]" in line for line in commands)


async def connect(tmux_socket):
    process = await asyncio.create_subprocess_exec(
        "tmux", "-S", tmux_socket, "-C", "attach-session", "-f", "no-output,ignore-size",
        stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL, limit=LINE_LIMIT)
    control = Control(process)
    try:
        await control.pending
        return control
    except BaseException:
        await stop_process(process)
        await control.reader
        raise
