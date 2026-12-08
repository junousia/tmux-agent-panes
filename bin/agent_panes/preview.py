"""Render an agent screen without taking over its terminal."""
import json
import subprocess as sp

from .core import agent_name
from .formatting import picker_color, short_path, styled
from .ipc import bridge_request
from .panes import local_origin, local_views, preferred_view
from .process import output


def preview_agent(address, client=""):
    try:
        view = bridge_request("resolve-view", address=address, client=client)
    except (OSError, ValueError):
        view = None
    if view is None:
        terminal = json.loads(output("hc", "get", address, "--json"))
        origin = local_origin(client) if client else None
        preferred = preferred_view(local_views(), address, origin)
        pane = preferred.pane if preferred else None
    else:
        terminal, pane = view["terminal"], view["pane"]
    color = picker_color()
    cwd = short_path(terminal["cwd"])
    print(styled(f"{agent_name(terminal)} · {cwd}", "1;36", color))
    print("\n" + styled("Terminal", "1", color), flush=True)
    if pane:
        # Undo tmux's soft wraps before fzf clips lines to the preview width.
        flags = "-peJ" if color else "-pJ"
        try:
            print(output("tmux", "capture-pane", flags, "-t", pane))
            return 0
        except sp.CalledProcessError:
            pass  # The pane can close while the preview is opening.
    return sp.call(["hc", "read", address, "--lines", "0"])
