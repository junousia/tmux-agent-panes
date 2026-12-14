"""Agent picker entry points and tmux pane navigation."""
import asyncio
import os
import subprocess as sp

from agent_panes import LAUNCHER
from agent_panes.integrations.workspaces.checkouts import checkout_id, in_checkout
from agent_panes.integrations.tmux.control import tmux
from agent_panes.shared.process import output
from agent_panes.integrations.herdr.core import blocked, core_terminals
from agent_panes.shared.ipc import bridge_request
from agent_panes.integrations.tmux.panes import TARGET, local_origin, local_views, preferred_view
from agent_panes.ui.picker import choose, supports_live_picker


def live():
    snapshot = bridge_request("snapshot")
    return snapshot["terminals"] if snapshot and snapshot["ready"] else core_terminals()


def navigate(action, client, client_pid, source, cwd=None):
    if action == "monitor":
        if not bridge_request("toggle-monitor", client=client, pid=client_pid):
            raise ValueError("The Agent Panes bridge is unavailable")
        return
    if cwd:
        cwd = checkout_id(cwd)
    previous = "@agent-panes-return-" + client_pid
    if action == "back":
        if bridge_request("back", client=client, pid=client_pid, source=source):
            return
        history = output("tmux", "show-option", "-gqv", previous).split()
        while history:
            target = history.pop()
            if target.rsplit(".", 1)[-1] != source and sp.run(["tmux", "switch-client", "-c", client, "-t", target],
                                           stderr=sp.DEVNULL).returncode == 0:
                break
        tmux("set-option", "-g", previous, " ".join(history))
        return
    attention = action.endswith("attention")
    terms = [] if action == "agents" else [term for term in live() if in_checkout(term, cwd)]
    if attention:
        terms = [t for t in terms if blocked(t)]
    if action == "agents" or (action == "attention" and len(terms) > 1):
        title = " Attention " if attention else " Agents "
        tmux("display-popup", "-c", client, "-EE", "-w", "85%", "-h", "70%",
             "-b", "rounded", "-T", title,
             LAUNCHER, "pick-" + action, client, client_pid, source)
        return
    native = False
    if action in ("pick-agents", "pick-attention") and output("tmux", "show-option", "-gqv", "@agent-panes-ui") != "fzf":
        try:
            native = (bridge_request("capabilities") or {}).get("dashboard_api") == 1
        except (OSError, ValueError):
            pass
    track = (action.startswith("pick-")
             and output("tmux", "show-option", "-gqv", "@agent-panes-picker-live") != "off"
             and (native or supports_live_picker()))
    if not terms and not track:
        message = "No agents need input" if attention else "No live local Core terminals"
        tmux("display-message", "-c", client, message)
        return
    if action == "attention":
        term = terms[0]
    else:
        if native:
            from agent_panes.ui.dashboard.agents import choose_native
            selected = asyncio.run(choose_native(terms, client, cwd, track, attention))
        else:
            selected = choose(terms, attention, track, client, cwd)
        if not selected or not selected[0]:
            return
        if selected[1] == "worktrees":
            picker = output("tmux", "show-option", "-gqv", "@workspaces-picker")
            if not picker or not os.access(picker, os.X_OK):
                raise ValueError("Reload tmux-git-workspaces to browse worktrees.")
            env = dict(os.environ, WORKSPACES_SESSION=local_origin(client).session,
                       WORKSPACES_CLIENT=client, WORKSPACES_CLIENT_PID=str(client_pid),
                       WORKSPACES_SOURCE=source)
            sp.run([picker, "--worktrees", selected[0]], env=env, check=True)
            return
        address, split = selected
        if bridge_request("focus", client=client, pid=client_pid, source=source,
                          address=address, attention=attention, split=split):
            return
        if split:
            raise ValueError("Agent Panes bridge is unavailable")
        term = next((t for t in live() if t["address"] == address), None)
        if term is None or (attention and not blocked(term)):
            message = "Agent is no longer waiting" if term else "Agent has exited"
            tmux("display-message", "-c", client, message)
            return
    address = term["address"]
    if action == "attention" and bridge_request("focus", client=client, pid=client_pid, source=source,
                                                address=address, attention=True):
        return
    origin = local_origin(client)
    preferred = preferred_view(local_views(), address, origin)
    if preferred:
        target = preferred.target
    else:
        cwd = term["cwd"] if os.path.isdir(term["cwd"]) else os.path.expanduser("~")
        target = output("tmux", "new-window", "-dP", "-F", TARGET, "-t", origin.session + ":",
                        "-c", cwd, "-n", address, LAUNCHER, "attach-view", address)
    if target != origin.target:
        tmux("switch-client", "-c", client, "-t", target)
        history = output("tmux", "show-option", "-gqv", previous).split()
        tmux("set-option", "-g", previous, " ".join(history[-31:] + [origin.target]))
