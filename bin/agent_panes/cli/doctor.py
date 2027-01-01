"""Read-only diagnostics for the local Agent Panes installation."""
import json
import os
import shutil
import subprocess as sp

from agent_panes import VERSION
from agent_panes.shared.ipc import bridge_request
from agent_panes.bridge.lifecycle import build_id
from agent_panes.shared.process import output


DIAGNOSTIC_FIELDS = (
    "core", "plugin_version", "inbox_subscribers", "inbox_wakeups",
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


def collect(*, compatibility=True):
    """Gather a stable, JSON-serializable snapshot without changing state."""
    report = {
        "version": 1,
        "plugin_version": VERSION,
        "tools": {
            name: command_version(name) for name in (("tmux", "hc", "fzf") if compatibility else ("tmux", "hc"))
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
            diagnostics = bridge_request("diagnostics", inspect_core=True)
        except (OSError, ValueError, sp.CalledProcessError):
            diagnostics = None
        if isinstance(diagnostics, dict) and diagnostics.get("version") == 1:
            report["bridge"] = {key: diagnostics.get(key) for key in DIAGNOSTIC_FIELDS}
            report["bridge"]["available"] = True
            running = diagnostics.get("build")
            report["bridge"]["build_matches"] = build_id() == running if running else None
        else:
            report["bridge"] = {"available": False}
    return report


def render(report):
    lines = ["Agent Panes diagnostics", f"installed: tmux-agent-panes v{report['plugin_version']}"]
    for name, value in report["tools"].items():
        if name == "fzf":  # Kept in diagnostics v1 for existing clients.
            continue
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
            lines.append("Run tmux-agent-panes restart inside tmux, then check hr doctor again.")
        else:
            state = "ready" if bridge["ready"] else "starting"
            lines.append(f"bridge: {state}    uptime: {bridge['uptime_seconds']}s")
            core = bridge.get("core") or {}
            guards = ", ".join(core.get("send_guards") or []) or "unknown"
            lines.append(f"Core server: {core.get('version') or 'unknown'}    send guards: {guards}")
            lines.append("Automatic sends require idle by default. Check [wake] for completed-turn exceptions.")
            version = bridge.get("plugin_version")
            match = bridge.get("build_matches")
            status = "matches installation" if match else "different build" if match is False else "unknown build"
            release = f"v{version}" if version else "version unknown"
            lines.append(f"running bridge: {release}    {status}")
            if match is False:
                lines.append("Reload the plugin or run tmux-agent-panes restart. Check for duplicate installations if this persists.")
            lines.append(f"terminals: {bridge['terminals']}    attached: {bridge['attached']}")
            lines.append(f"subscribers: {bridge['subscribers']}    picker snapshots: {bridge['frames']}")
            if bridge.get("inbox_subscribers") is not None:
                lines.append(f"inbox subscribers: {bridge['inbox_subscribers']}    inbox wakeups: {bridge['inbox_wakeups']}")
            lines.append(f"preview requests: {bridge['preview_requests']}")
            lines.append(f"title events: {bridge['title_events']}    title updates: {bridge['title_updates']}")
    return "\n".join(lines)


def runner_summary():
    """Only operator shells may inspect local runners and queue counts."""
    from agent_panes.automation.runner_health import collect as health
    from agent_panes.shared.errors import Failure

    try:
        report = health()
    except (OSError, Failure):
        return "Stored work unavailable. Run hr health from the operator shell."
    active = []
    uncertain = 0
    for ledger in (report["automation"], report["mail"]):
        active.extend(name for name, state in ledger["runners"].items() if state == "running")
        uncertain += sum(counts.get("uncertain", 0) for counts in ledger["counts"].values())
    lines = ["Optional runners active: " + (", ".join(active) or "none")]
    if uncertain:
        lines.append(f"{uncertain} uncertain operations. Inspect hr ops before retrying.")
    lines.append("Use hr health for queue counts and hr ops for recorded activity.")
    return "\n".join(lines)


def main(json_output=False):
    report = collect(compatibility=json_output)
    if json_output:
        print(json.dumps(report, sort_keys=True))
        return
    print(render(report))
    if not os.environ.get("HC_TERMINAL_ID"):
        print(runner_summary())
