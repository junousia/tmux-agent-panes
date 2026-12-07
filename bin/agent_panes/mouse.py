"""Route clicks on toast panes and preserve the existing mouse bindings."""
import re
import subprocess as sp

from .control import has_floating_panes, tmux
from .process import output

TOAST_AGENT = "@agent-panes-toast-agent"
# list-keys escapes command separators. Preserve anything inside a quoted argument.
SERIALIZED = re.compile(r'''"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'| \\; ''')


def bind_toast_clicks():
    if not has_floating_panes(output("tmux", "list-commands").splitlines()):
        return
    predicate = f"#{{{TOAST_AGENT}}}"
    click = ("run-shell -b '#{q:@agent-panes-launcher} open-toast "
             "#{q:client_name} #{client_pid} #{mouse_pane}'")
    for key in ("MouseDown1Pane", "MouseDown1Border"):
        original = sp.run(["tmux", "list-keys", "-T", "root", "-F", "#{key_command}", key],
                          text=True, capture_output=True).stdout.rstrip("\n")
        if predicate in original:
            continue
        fallback = SERIALIZED.sub(lambda match: " ; " if match[0] == r" \; " else match[0], original)
        args = ["bind-key", "-T", "root", key, "if-shell", "-F", "-t", "=", predicate, click]
        if fallback:
            args.append(fallback)
        tmux(*args)
