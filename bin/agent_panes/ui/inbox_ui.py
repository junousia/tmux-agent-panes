"""Attention inbox and history in a tmux popup."""
import asyncio

from agent_panes import LAUNCHER
from agent_panes.integrations.tmux.control import tmux
from agent_panes.ui.navigation import live_updates


def open_inbox(client, pid, source):
    tmux("display-popup", "-c", client, "-EE", "-w", "85%", "-h", "70%",
         "-b", "rounded", "-T", " Attention ",
         LAUNCHER, "pick-inbox", client, pid, source)


def pick_inbox(client, pid, source):
    from agent_panes.ui.dashboard.inbox_dashboard import run

    return asyncio.run(run(client, pid, source, live_updates()))
