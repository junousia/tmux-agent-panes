"""Route clicks on Agent Panes overlays and preserve existing mouse bindings."""
import re
import subprocess as sp

from agent_panes.integrations.tmux.control import has_floating_panes, tmux
from agent_panes.ui.monitor import MONITOR
from agent_panes.shared.process import output

TOAST_AGENT = "@agent-panes-toast-agent"
# list-keys escapes command separators. Preserve anything inside a quoted argument.
SERIALIZED = re.compile(r'''"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'| \\; ''')


def bind_overlay_clicks():
    if not has_floating_panes(output("tmux", "list-commands").splitlines()):
        return
    for key in ("MouseDown1Pane", "MouseDown1Border"):
        bind_overlay_click(key, TOAST_AGENT, "open-toast")
        # Border coordinates do not identify a row in the monitor.
        row = "#{mouse_y}" if key == "MouseDown1Pane" else "-1"
        bind_overlay_click(key, MONITOR, "open-monitor", row)


def bind_overlay_click(key, option, action, extra=""):
    predicate = f"#{{{option}}}"
    suffix = " " + extra if extra else ""
    click = ("run-shell -b '#{q:@agent-panes-launcher} " + action
             + " #{q:client_name} #{client_pid} #{mouse_pane}" + suffix + "'")
    original = sp.run(["tmux", "list-keys", "-T", "root", "-F", "#{key_command}", key],
                      text=True, capture_output=True).stdout.rstrip("\n")
    if predicate in original:
        return
    fallback = SERIALIZED.sub(lambda match: " ; " if match[0] == r" \; " else match[0], original)
    args = ["bind-key", "-T", "root", key, "if-shell", "-F", "-t", "=", predicate, click]
    if fallback:
        args.append(fallback)
    tmux(*args)
