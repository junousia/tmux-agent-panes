"""Connect a single fzf popup to the bridge for its entire lifetime."""
import asyncio
import os
from pathlib import Path
import subprocess as sp

from agent_panes.integrations.herdr.core import blocked
from agent_panes.shared.process import stop_process
from agent_panes.bridge.subscriptions import picker_snapshots


class LiveRows:
    """Atomic row replacement with a private FIFO to wake fzf's load binding."""

    def __init__(self, directory, rows):
        self.path = Path(directory) / "rows"
        self.pipe = Path(directory) / "updates"
        self.previous = rows
        self.path.write_text(rows)
        os.mkfifo(self.pipe, 0o600)

    def update(self, rows, fd):
        if rows == self.previous:
            return
        pending = self.path.with_suffix(".new")
        pending.write_text(rows)
        pending.replace(self.path)
        self.previous = rows
        try:
            os.write(fd, b"\n")
        except BlockingIOError:
            # A queued wakeup already points at the newest complete file.
            pass


async def follow(path, render, rows, fd):
    # Recompute waiting ages locally. An idle picker with no blocked agents
    # sleeps until the bridge has something new to send.
    loop = asyncio.get_running_loop()
    timer = None

    def display(terminals):
        nonlocal timer
        rows.update(render(terminals), fd)
        if any(blocked(t) for t in terminals):
            timer = loop.call_later(15, display, terminals)

    try:
        async for snapshot in picker_snapshots(path):
            if timer:
                timer.cancel()
            display(snapshot["terminals"])
    finally:
        if timer:
            timer.cancel()


async def run_live(cmd, env, initial, directory, path, render):
    rows = LiveRows(directory, initial)
    env.update(AGENT_PANES_ROWS=str(rows.path), AGENT_PANES_UPDATES=str(rows.pipe))
    # A shell builtin waits for a newline. No Python helper or socket lookup
    # is started on each fzf load. Never interpolate agent content into actions.
    wake = """read -r _ < "$AGENT_PANES_UPDATES" && echo 'reload-sync(cat "$AGENT_PANES_ROWS")'"""
    cmd.extend(["--track", "--id-nth=1", "--bind", "load:bg-transform:" + wake])
    fd = os.open(rows.pipe, os.O_RDWR | os.O_NONBLOCK)
    try:
        with rows.path.open("rb") as source:
            process = await asyncio.create_subprocess_exec(*cmd, stdin=source, stdout=sp.PIPE, env=env)
        updates = asyncio.create_task(follow(path, render, rows, fd))
        try:
            stdout, _ = await process.communicate()
        finally:
            updates.cancel()
            await asyncio.gather(updates, return_exceptions=True)
            await stop_process(process)
    finally:
        os.close(fd)
    return sp.CompletedProcess(cmd, process.returncode, stdout.decode())
