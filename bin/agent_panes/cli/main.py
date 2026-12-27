"""Command-line entry points for the tmux plugin."""
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys

from agent_panes import VERSION
from agent_panes.cli.attention_cli import main as attention_cli
from agent_panes.integrations.workspaces.checkouts import WORKSPACE_API
from agent_panes.integrations.tmux.control import tmux
from agent_panes.shared.process import output
from agent_panes.integrations.herdr.core import agent_name, blocked
from agent_panes.shared.ipc import bridge_request
from agent_panes.agents.launch import attach, detach_view, fail_view, run_agent
from agent_panes.bridge.lifecycle import restart_bridge, watch
from agent_panes.integrations.tmux.mouse import bind_overlay_clicks
from agent_panes.ui.navigation import navigate
from agent_panes.attention.notifications import render_toast
from agent_panes.cli.doctor import main as doctor
from agent_panes.shared.formatting import clean
from agent_panes.shared.errors import Failure
from agent_panes.ui.picker import follow_picker
from agent_panes.ui.preview import preview_agent


def error_message(error):
    if isinstance(error, FileNotFoundError) and error.filename in ("fzf", "hc"):
        name = "Herdr Core (hc)" if error.filename == "hc" else "fzf"
        return f"Install {name} or add its bin directory to tmux's PATH."
    if isinstance(error, sp.CalledProcessError):
        command = " ".join(error.cmd[:2])
        detail = clean(error.stderr or "")
        return f"{command} failed (exit {error.returncode}). {detail}".rstrip()
    return clean(str(error))


def run_in_new_view(action, *args, opening=None):
    try:
        action(*args, hold=True)
    except (OSError, ValueError, Failure, sp.CalledProcessError) as error:
        print("Agent panes: " + error_message(error), file=sys.stderr, flush=True)
        if opening:
            fail_view(os.environ["TMUX_PANE"], opening)
    if sys.stdin.isatty():
        try:
            input("Press Enter to close this pane.")
        except (EOFError, KeyboardInterrupt):
            pass
    return 1


def main(args):
    env_names = ()
    if args[:1] == ["public-cli"]:
        from agent_panes.cli.routes import launch_options
        args, env_names = launch_options(args[1:])
    if args[:1] == ["--llms"]:
        from agent_panes.cli.reference import main as reference
        return reference(args[1:])
    if args == ["--version"]:
        print(f"tmux-agent-panes v{VERSION}")
        return
    if args[:1] == ["setup"]:
        from agent_panes.cli.setup import main as setup
        return setup(args[1:])
    if args[:1] == ["profile"]:
        from agent_panes.agents.profiles import main as profiles
        return profiles(args[1:])
    if args[:1] == ["profile-exec"] and len(args) > 2:
        from agent_panes.agents.profile_launch import start
        return start(args[1], args[2:])
    if args[:1] == ["headless"]:
        from agent_panes.cli.headless_cli import main as headless
        return headless(args[1:])
    if args[:1] == ["hr"]:
        return attention_cli(args[1:])
    if args == ["doctor"]:
        return doctor()
    if args == ["doctor", "--json"]:
        return doctor(json_output=True)
    if args[:1] == ["doctor"]:
        sys.exit("Usage: hr doctor [--json]")
    if args == ["bind-overlay-clicks"]:
        from agent_panes.settings.tmux_options import install
        install()
        return bind_overlay_clicks()
    if len(args) == 4 and args[0] == "open-toast":
        client, pid, toast = args[1:]
        bridge_request("open-toast", client=client, pid=pid, toast=toast)
        return
    if len(args) == 5 and args[0] == "open-monitor":
        client, pid, pane, row = args[1:]
        bridge_request("open-monitor", client=client, pid=pid, pane=pane, row=row)
        return
    if len(args) == 4 and args[0] == "render-toast":
        return render_toast(*args[1:])
    # A running tmux server may predate the shell PATH entry for the Core installer.
    local_bin = Path.home() / ".local" / "bin"
    if not shutil.which("hc") and os.access(local_bin / "hc", os.X_OK):
        os.environ["PATH"] = os.pathsep.join([os.environ.get("PATH", os.defpath), str(local_bin)])
    if len(args) in (2, 3, 4) and args[0] == "preview-agent":
        return preview_agent(*args[1:])
    if args in (["follow-picker", "agents"], ["follow-picker", "attention"]):
        return follow_picker(args[1] == "attention")
    if args in (["watch"], ["watch", "--restart"], ["restart"]):
        tmux_socket = output("tmux", "display-message", "-p", "#{socket_path}")
        if args == ["restart"]:
            return restart_bridge(tmux_socket)
        return watch(tmux_socket, restart=args[1:] == ["--restart"])
    if args == ["workspace-agents"]:
        snapshot = bridge_request("snapshot")
        terms = snapshot["terminals"] if snapshot and snapshot["ready"] else []
        print(json.dumps([{"cwd": t["cwd"], "blocked": blocked(t), "name": agent_name(t)}
                          for t in terms]))
        return
    if args[:1] == ["workspace-feed"] and len(args) <= 2:
        feed = bridge_request("workspace-feed", cursor=args[1] if len(args) == 2 else None)
        print(json.dumps(feed if feed is not None else
                         {"version": WORKSPACE_API, "cursor": None, "state": "unavailable", "agents": []}))
        return
    if args == ["status"]:
        summary = output("tmux", "show-option", "-gqv", "@agent-panes-status")
        if summary:
            print(summary)
        return
    if not os.environ.get("TMUX"):
        sys.exit("Run tmux-agent-panes inside tmux.")
    if args[:1] == ["run-alias"] and len(args) > 1:
        from agent_panes.agents.launch import run_alias
        return run_alias(args[1:], env_names)
    if args[:1] == ["run"] and len(args) > 1:
        return run_agent(args[1:], env_names=env_names)
    if args[:1] == ["run-view"] and len(args) > 1:
        return run_in_new_view(run_agent, args[1:])
    if args[:1] == ["workspace-launch"] and len(args) > 5:
        client, pid, window, cwd, *program = args[1:]
        try:
            opened = bridge_request("workspace-launch", client=client, pid=pid, window=window,
                                    cwd=cwd, program=program)
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError("The bridge did not confirm the launch. Check Agents before trying again.") from error
        if not opened:
            raise ValueError("The Agent Panes bridge is unavailable.")
        return
    if args[:1] == ["workspace-focus"] and len(args) == 5:
        client, pid, source, address = args[1:]
        if not bridge_request("focus", client=client, pid=pid, source=source, address=address):
            raise ValueError("The Agent Panes bridge is unavailable.")
        return
    if len(args) == 3 and args[0] == "detach-view":
        return detach_view(*args[1:])
    if len(args) == 2 and args[0] == "attach":
        return attach(args[1])
    if len(args) in (2, 3) and args[0] == "attach-view":
        return run_in_new_view(attach, args[1], opening=args[2] if len(args) == 3 else None)
    actions = ("agents", "attention", "back", "monitor", "pick-agents", "pick-attention",
               "open-inbox", "pick-inbox")
    if (len(args) == 4 and args[0] in actions) or (len(args) == 5 and args[0] == "pick-agents"):
        try:
            if args[0] in ("open-inbox", "pick-inbox"):
                from agent_panes.ui.inbox_ui import open_inbox, pick_inbox

                action = open_inbox if args[0] == "open-inbox" else pick_inbox
                return action(*args[1:])
            return navigate(*args)
        except (OSError, ValueError, Failure, sp.CalledProcessError) as error:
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

    sys.exit("Usage: tmux-agent-panes run PROGRAM [ARG ...] | attach ADDRESS | status | restart | doctor [--json]")


def entrypoint():
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, Failure, sp.CalledProcessError) as error:
        sys.exit(error_message(error))
