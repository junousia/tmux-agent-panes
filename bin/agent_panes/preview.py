"""Render an agent screen without taking over its terminal."""
import json
import subprocess as sp

from .control import ADDRESS
from .core import agent_name
from .formatting import picker_color, short_path, styled
from .process import output


def attached_screen(address, color):
    fields = "#{pane_id} #{pane_dead} " + ADDRESS
    for line in output("tmux", "list-panes", "-a", "-F", fields).splitlines():
        pane, dead, terminal = line.split(" ", 2)
        if dead != "0" or terminal != address:
            continue
        # Undo tmux's soft wraps before fzf clips lines to the preview width.
        flags = "-peJ" if color else "-pJ"
        try:
            return output("tmux", "capture-pane", flags, "-t", pane)
        except sp.CalledProcessError:
            continue  # The pane can close while the preview is opening.
    return None


def preview_agent(address):
    terminal = json.loads(output("hc", "get", address, "--json"))
    color = picker_color()
    cwd = short_path(terminal["cwd"])
    print(styled(f"{agent_name(terminal)} · {cwd}", "1;36", color))
    print("\n" + styled("Terminal", "1", color), flush=True)
    screen = attached_screen(address, color)
    if screen is None:
        return sp.call(["hc", "read", address, "--lines", "0"])
    print(screen)
    return 0
