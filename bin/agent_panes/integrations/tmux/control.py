"""Persistent tmux control-mode client and synchronous tmux commands."""
import asyncio
import json
import os
import subprocess as sp

from agent_panes import LINE_LIMIT
from agent_panes.shared.process import stop_process


def tmux(*args):
    sp.run(["tmux", *args], check=True, stderr=sp.PIPE, text=True)


def quote(arg):
    # tmux control mode parses tmux commands, including $ expansion in quotes.
    return json.dumps(str(arg), ensure_ascii=False).replace("$", r"\$")


class Control:
    def __init__(self, process, socket):
        self.process = process
        self.socket = socket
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
                                      "%session-window-changed ", "%client-session-changed ",
                                      "%client-detached ", "%sessions-changed", "%pane-")):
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

    async def write_pane(self, pane, content):
        # -I reads from this client's stdin rather than the control-mode command stream.
        process = await asyncio.create_subprocess_exec(
            "tmux", "-S", self.socket, "display-message", "-I", "-t", pane,
            stdin=sp.PIPE, stdout=sp.DEVNULL, stderr=sp.PIPE)
        try:
            _, stderr = await asyncio.wait_for(process.communicate(content.encode()), 3)
        finally:
            await stop_process(process)
        if process.returncode:
            raise ValueError(stderr.decode(errors="replace").strip())


def has_floating_panes(commands):
    return any(line.startswith("new-pane ") and "[-X x-position]" in line for line in commands)


async def connect(tmux_socket):
    # Avoid inheriting the calling pane as an enclosing tmux session on reload.
    env = {key: value for key, value in os.environ.items() if key not in ("TMUX", "TMUX_PANE")}
    process = await asyncio.create_subprocess_exec(
        "tmux", "-S", tmux_socket, "-C", "attach-session", "-f", "no-output,ignore-size",
        stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL, limit=LINE_LIMIT, env=env)
    control = Control(process, tmux_socket)
    try:
        await control.pending
        return control
    except BaseException:
        await stop_process(process)
        await control.reader
        raise
