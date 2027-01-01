"""One cancellable terminal capture for the selected dashboard row."""
import asyncio
from functools import partial
import subprocess as sp

from agent_panes.ui.components.screen import SGR
from agent_panes.shared.ipc import request, socket_path
from agent_panes.shared.process import stop_process


def preview_key(terminal):
    # Exclude formatted waiting ages and other terminals' revisions.
    fields = ("address", "cwd", "name", "display_name", "agent", "labels", "status", "status_ms",
              "title", "attached", "created_ms", "turn_announced", "preview_epoch")
    # Snapshots replace complete rows, so nested values can be compared directly.
    return tuple(terminal.get(key) for key in fields)


async def capture(*cmd):
    process = await asyncio.create_subprocess_exec(*cmd, stdout=sp.PIPE, stderr=sp.DEVNULL)
    try:
        data, _ = await asyncio.wait_for(process.communicate(), 3)
    finally:
        await stop_process(process)
    if process.returncode:
        raise ValueError("Terminal is unavailable")
    lines = data.decode(errors="replace").rstrip("\n").split("\n")
    while lines and not SGR.sub("", lines[-1]).strip():
        lines.pop()
    return lines


class Preview:
    def __init__(self, path, client, color, events):
        self.path = path
        self.client = client
        self.color = color
        self.events = events
        self.task = None
        self.serial = 0

    def select(self, address, follow):
        self.serial += 1
        if self.task:
            self.task.cancel()
        if address:
            self.task = asyncio.create_task(self.run(address, follow, self.serial))

    async def run(self, address, follow, serial):
        loop = asyncio.get_running_loop()
        previous = None
        retried = False
        delay = 1
        await asyncio.sleep(.075)  # Skip intermediate selections while scrolling.
        while True:
            try:
                view = await loop.run_in_executor(None, partial(
                    request, self.path, "resolve-view", address=address, client=self.client))
                if not view:
                    raise ValueError("Agent is unavailable")
                if view["pane"]:
                    lines = await capture("tmux", "capture-pane", "-peJ" if self.color else "-pJ",
                                          "-t", view["pane"])
                else:
                    lines = await capture("hc", "read", address, "--lines", "0")
            except (OSError, ValueError, asyncio.TimeoutError):
                current = await loop.run_in_executor(None, socket_path)
                if current and current != self.path and not retried:
                    self.path = current
                    retried = True
                    continue
                lines = ["Preview unavailable · Ctrl-R retry"]
            retried = False
            if lines != previous:
                self.events.put_nowait(("preview", serial, lines))
                previous = lines
                delay = 1
            else:
                delay = min(delay * 2, 8)
            if not follow:
                return
            await asyncio.sleep(delay)
