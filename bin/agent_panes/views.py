"""Register attachment identities in the tmux pane that displays them."""
import asyncio
import re
import subprocess as sp
from uuid import uuid4

from .control import tmux

TOKEN = "@agent-panes-view"
PROGRAM = "@agent-panes-program"
TERMINAL = "@agent-panes-terminal"


def validate(pane, token=None):
    if not re.fullmatch(r"%[0-9]+", pane):
        raise ValueError("A tmux pane is required")
    if token is not None and not re.fullmatch(r"[a-f0-9]{32}", token):
        raise ValueError("Invalid attachment ID")


def registration(pane, address, name, token):
    return [("set-option", "-p", "-t", pane, option, value)
            for option, value in ((TOKEN, token), (PROGRAM, name), (TERMINAL, address))]


def cleanup(pane, token):
    condition = f"#{{==:#{{{TOKEN}}},{token}}}"
    command = " ; ".join(f"set-option -pu -t {pane} {option}"
                         for option in (TERMINAL, PROGRAM, TOKEN))
    return ("if-shell", "-F", "-t", pane, condition, command)


def register_locally(pane, address, name):
    validate(pane)
    token = uuid4().hex
    commands = registration(pane, address, name, token)
    tmux(*commands[0], ";", *commands[1], ";", *commands[2])
    return {"address": address, "token": token}


def detach_locally(pane, token):
    validate(pane, token)
    # A missing pane is already clean. The format guard and cleanup run on the server.
    sp.run(["tmux", *cleanup(pane, token)], stderr=sp.DEVNULL)


class ViewRegistry:
    def __init__(self, control):
        self.tmux = control
        self.lock = asyncio.Lock()

    async def register(self, pane, address, name):
        validate(pane)
        token = uuid4().hex
        async with self.lock:
            for args in registration(pane, address, name, token):
                await self.tmux.command(*args)
        return {"address": address, "token": token}

    async def detach(self, pane, token):
        validate(pane, token)
        async with self.lock:
            try:
                await self.tmux.command(*cleanup(pane, token))
            except ValueError:
                pass  # tmux can destroy the pane while detaching.
        return True  # A newer view or a closed pane also completes this request.
