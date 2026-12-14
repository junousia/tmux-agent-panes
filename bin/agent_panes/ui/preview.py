"""Render an agent screen without taking over its terminal."""
import json
import subprocess as sp

from agent_panes.integrations.herdr.core import agent_name
from agent_panes.shared.formatting import picker_color, short_path, styled
from agent_panes.shared.ipc import bridge_request
from agent_panes.integrations.tmux.panes import local_origin, local_views, preferred_view
from agent_panes.ui.preview_cache import save_preview
from agent_panes.shared.process import output


def preview_agent(address, client="", key=None):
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
    header = styled(f"{agent_name(terminal)} · {cwd}", "1;36", color)
    header += "\n\n" + styled("Terminal", "1", color) + "\n"
    if pane:
        # Undo tmux's soft wraps before fzf clips lines to the preview width.
        flags = "-peJ" if color else "-pJ"
        try:
            content = header + output("tmux", "capture-pane", flags, "-t", pane) + "\n"
            save_preview(key, content)
            print(content, end="")
            return 0
        except sp.CalledProcessError:
            pass  # The pane can close while the preview is opening.
    print(header, end="", flush=True)
    return sp.call(["hc", "read", address, "--lines", "0"])
