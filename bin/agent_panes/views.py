"""Register attachment identities in the tmux pane that displays them."""
import asyncio
import re
import subprocess as sp
from uuid import uuid4

from . import LAUNCHER
from .control import tmux
from .panes import OPENING, TARGET

TOKEN = "@agent-panes-view"
PROGRAM = "@agent-panes-program"
TERMINAL = "@agent-panes-terminal"


def validate(pane, token=None):
    if not re.fullmatch(r"%[0-9]+", pane):
        raise ValueError("A tmux pane is required")
    if token is not None and not re.fullmatch(r"[a-f0-9]{32}", token):
        raise ValueError("Invalid attachment ID")


def registration(pane, address, name, token):
    commands = [("set-option", "-p", "-t", pane, option, value)
                for option, value in ((TOKEN, token), (PROGRAM, name), (TERMINAL, address))]
    commands.append(("set-option", "-pu", "-t", pane, OPENING))
    return commands


def cleanup(pane, token):
    condition = f"#{{==:#{{{TOKEN}}},{token}}}"
    command = " ; ".join(f"set-option -pu -t {pane} {option}"
                         for option in (TERMINAL, PROGRAM, TOKEN, OPENING))
    return ("if-shell", "-F", "-t", pane, condition, command)


def clear_opening(pane, token):
    condition = f"#{{m:*:{token},#{{{OPENING}}}}}"
    return ("if-shell", "-F", "-t", pane, condition, f"set-option -pu -t {pane} {OPENING}")


def register_locally(pane, address, name):
    validate(pane)
    token = uuid4().hex
    commands = [arg for args in registration(pane, address, name, token) for arg in (*args, ";")]
    tmux(*commands[:-1])
    return {"address": address, "token": token}


def detach_locally(pane, token):
    validate(pane, token)
    # A missing pane is already clean. The format guard and cleanup run on the server.
    sp.run(["tmux", *cleanup(pane, token)], stderr=sp.DEVNULL)


def abandon_locally(pane, token):
    validate(pane, token)
    sp.run(["tmux", *clear_opening(pane, token)], stderr=sp.DEVNULL)


class ViewRegistry:
    def __init__(self, control):
        self.tmux = control
        self.lock = asyncio.Lock()

    async def open(self, create, cwd, address):
        attempt = uuid4().hex
        # A launcher can request registration as soon as tmux starts the pane.
        async with self.lock:
            target, = await self.tmux.command(*create, "-F", TARGET, "-c", cwd,
                                              LAUNCHER, "attach-view", address, attempt)
            pane = target.rsplit(".", 1)[-1]
            await self.tmux.command("set-option", "-p", "-t", pane, OPENING, f"{address}:{attempt}")
        return target

    async def register(self, pane, address, name):
        validate(pane)
        token = uuid4().hex
        async with self.lock:
            for args in registration(pane, address, name, token):
                await self.tmux.command(*args)
        return {"address": address, "token": token}

    async def detach(self, pane, token):
        return await self.clear(pane, token, cleanup)

    async def abandon(self, pane, token):
        return await self.clear(pane, token, clear_opening)

    async def clear(self, pane, token, command):
        validate(pane, token)
        async with self.lock:
            try:
                await self.tmux.command(*command(pane, token))
            except ValueError:
                pass  # tmux can destroy the pane while detaching.
        return True  # A newer view or a closed pane also completes this request.
