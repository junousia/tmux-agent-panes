"""Launch and attach an agent in the invoking tmux pane."""
import json
import os
from pathlib import Path
import shutil
import subprocess as sp

from .control import tmux
from .process import output
from .core import program_label


def terminal_command(program):
    # Core keeps its server's environment. Apply this pane's color settings
    # inside the new terminal, including removal of inherited color overrides.
    variables = ("TERM", "COLORTERM", "NO_COLOR", "FORCE_COLOR", "CLICOLOR", "CLICOLOR_FORCE")
    if Path(program[0]).name == "kiro-cli":
        variables += ("KIRO_NO_PROGRAM_STATUS",)
    command = ["env"]
    for variable in variables:
        command.extend(["-u", variable])
    for variable in variables:
        if variable in os.environ:
            command.append(f"{variable}={os.environ[variable]}")
    return [*command, *program]


def attach(address, name=None):
    pane = os.environ["TMUX_PANE"]
    if name is None:
        terminal = json.loads(output("hc", "get", address, "--json"))
        name = (program_label(terminal)
                or terminal.get("name") or (terminal.get("status") or {}).get("app")
                or (terminal.get("foreground") or {}).get("name") or address)
    tmux("set-option", "-p", "-t", pane, "@agent-panes-program", name)
    tmux("set-option", "-p", "-t", pane, "@agent-panes-terminal", address)
    try:
        return sp.call(["hc", "attach", address])
    finally:
        tmux("set-option", "-pu", "-t", pane, "@agent-panes-terminal")
        tmux("set-option", "-pu", "-t", pane, "@agent-panes-program")


def run_agent(program):
    if program[0] == "kiro":
        kiro = shutil.which("kiro-cli")
        if not kiro:
            raise ValueError("Install Kiro CLI and put kiro-cli on PATH to use hr kiro.")
        program = [kiro, "chat", *program[1:]]
    if Path(program[0]).name == "codex" and "--no-daemon" not in program:
        program.insert(1, "--no-daemon")
    name = Path(program[0]).name
    term = json.loads(output("hc", "run", "--bg", "--json", "--cwd", os.getcwd(),
                             "--label", f"tmux-agent-panes-program={name}",
                             "--", *terminal_command(program)))
    return attach(term["address"], name)
