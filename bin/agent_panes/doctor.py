"""Read-only diagnostics for the local Agent Panes installation."""
import json
import os
import shutil
import subprocess as sp

from .ipc import bridge_request
from .process import output


DIAGNOSTIC_FIELDS = (
    "ready", "terminals", "attached", "subscribers", "frames",
    "preview_requests", "title_events", "title_updates", "uptime_seconds",
)


def command_version(command):
    executable = shutil.which(command)
    if not executable:
        return None
    try:
        args = ("-V",) if command == "tmux" else ("--version",)
        return output(executable, *args).splitlines()[0]
    except (OSError, sp.CalledProcessError, IndexError):
        return "unavailable"


def collect():
    """Gather a stable, JSON-serializable snapshot without changing state."""
    report = {
        "version": 1,
        "tools": {
            name: command_version(name) for name in ("tmux", "hc", "fzf")
        },
        "inside_tmux": bool(os.environ.get("TMUX")),
        "picker_live": None,
        "bridge": None,
    }
    if report["inside_tmux"] and report["tools"]["tmux"]:
        try:
            value = output("tmux", "show-option", "-gqv", "@agent-panes-picker-live")
            report["picker_live"] = value != "off"
        except (OSError, sp.CalledProcessError):
            report["picker_live"] = None
        try:
            diagnostics = bridge_request("diagnostics")
        except (OSError, ValueError, sp.CalledProcessError):
            diagnostics = None
        if isinstance(diagnostics, dict) and diagnostics.get("version") == 1:
            report["bridge"] = {key: diagnostics.get(key) for key in DIAGNOSTIC_FIELDS}
            report["bridge"]["available"] = True
        else:
            report["bridge"] = {"available": False}
    return report


def render(report):
    lines = ["Agent Panes diagnostics"]
    for name, value in report["tools"].items():
        if value and value.startswith(name + " "):
            value = value[len(name) + 1:]
        lines.append(f"{name}: {value or 'not found in PATH'}")
    lines.append(f"tmux session: {'yes' if report['inside_tmux'] else 'no'}")
    if not report["inside_tmux"]:
        lines.append("Run hr doctor inside tmux to inspect the bridge and picker settings.")
    else:
        live = report["picker_live"]
        lines.append("live picker: " + ("on" if live else "off" if live is False else "unknown"))
        bridge = report["bridge"]
        if not bridge or not bridge["available"]:
            lines.append("bridge: unavailable or too old for diagnostics")
        else:
            state = "ready" if bridge["ready"] else "starting"
            lines.append(f"bridge: {state}    uptime: {bridge['uptime_seconds']}s")
            lines.append(f"terminals: {bridge['terminals']}    attached: {bridge['attached']}")
            lines.append(f"subscribers: {bridge['subscribers']}    picker snapshots: {bridge['frames']}")
            lines.append(f"preview requests: {bridge['preview_requests']}")
            lines.append(f"title events: {bridge['title_events']}    title updates: {bridge['title_updates']}")
    return "\n".join(lines)


def main(json_output=False):
    report = collect()
    print(json.dumps(report, sort_keys=True) if json_output else render(report))
