"""Command-line entry points for the tmux plugin."""
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys

from . import bridge
from .control import tmux
from .process import output
from .core import agent_name, blocked
from .ipc import bridge_request
from .launch import attach, run_agent
from .mouse import bind_toast_clicks
from .navigation import navigate
from .notifications import render_toast
from .formatting import clean
from .picker import follow_picker
from .preview import preview_agent


def error_message(error):
    if isinstance(error, FileNotFoundError) and error.filename in ("fzf", "hc"):
        name = "Herdr Core (hc)" if error.filename == "hc" else "fzf"
        return f"Install {name} or add its bin directory to tmux's PATH."
    if isinstance(error, sp.CalledProcessError):
        command = " ".join(error.cmd[:2])
        detail = clean(error.stderr or "")
        return f"{command} failed (exit {error.returncode}). {detail}".rstrip()
    return clean(str(error))


def attach_view(address):
    try:
        result = attach(address)
        if result == 0:
            return 0
        print(f"Agent panes: hc attach exited with status {result}.", file=sys.stderr, flush=True)
    except (OSError, ValueError, sp.CalledProcessError) as error:
        print("Agent panes: " + error_message(error), file=sys.stderr, flush=True)
    if sys.stdin.isatty():
        try:
            input("Press Enter to close this pane.")
        except (EOFError, KeyboardInterrupt):
            pass
    return 1


def main(args):
    if args == ["bind-toast-clicks"]:
        return bind_toast_clicks()
    if len(args) == 4 and args[0] == "open-toast":
        client, pid, toast = args[1:]
        bridge_request("open-toast", client=client, pid=pid, toast=toast)
        return
    if len(args) == 4 and args[0] == "render-toast":
        return render_toast(*args[1:])
    # A running tmux server may predate the shell PATH entry for the Core installer.
    local_bin = Path.home() / ".local" / "bin"
    if not shutil.which("hc") and os.access(local_bin / "hc", os.X_OK):
        os.environ["PATH"] = os.pathsep.join([os.environ.get("PATH", os.defpath), str(local_bin)])
    if len(args) == 2 and args[0] == "preview-agent":
        return preview_agent(args[1])
    if args in (["follow-picker", "agents"], ["follow-picker", "attention"]):
        return follow_picker(args[1] == "attention")
    if args == ["watch"]:
        return bridge.run(output("tmux", "display-message", "-p", "#{socket_path}"))
    if args == ["workspace-agents"]:
        snapshot = bridge_request("snapshot")
        terms = snapshot["terminals"] if snapshot and snapshot["ready"] else []
        print(json.dumps([{"cwd": t["cwd"], "blocked": blocked(t), "name": agent_name(t)}
                          for t in terms]))
        return
    if args == ["status"]:
        summary = output("tmux", "show-option", "-gqv", "@agent-panes-status")
        if summary:
            print(summary)
        return
    if not os.environ.get("TMUX"):
        sys.exit("Run tmux-agent-panes inside tmux.")
    if args[:1] == ["run"] and len(args) > 1:
        return run_agent(args[1:])
    if len(args) == 2 and args[0] in ("attach", "attach-view"):
        return attach_view(args[1]) if args[0] == "attach-view" else attach(args[1])
    actions = ("agents", "attention", "back", "pick-agents", "pick-attention")
    if (len(args) == 4 and args[0] in actions) or (len(args) == 5 and args[0] == "pick-agents"):
        try:
            return navigate(*args)
        except (OSError, ValueError, sp.CalledProcessError) as error:
            message = "Agent panes: " + error_message(error)
            if args[0].startswith("pick-"):
                print(message, file=sys.stderr, flush=True)
                print("Press Enter to return to tmux.", file=sys.stderr, flush=True)
                try:
                    input()
                except (EOFError, KeyboardInterrupt):
                    pass
            else:
                tmux("display-message", "-c", args[1], "-d", "8000", "-l", message)
            return

    sys.exit("Usage: tmux-agent-panes run PROGRAM [ARG ...] | attach ADDRESS | status")


def entrypoint():
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, sp.CalledProcessError) as error:
        sys.exit(error_message(error))
