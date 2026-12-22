"""Launch and attach an agent in the invoking tmux pane."""
import asyncio
import errno
import json
import os
from pathlib import Path
import shutil

from agent_panes import LAUNCHER
from agent_panes.agents import environment, profiles
from agent_panes.integrations.herdr.launch import direct
from agent_panes.integrations.herdr.core import attachment_name
from agent_panes.shared.ipc import view_request
from agent_panes.shared.process import output
from agent_panes.bridge.views import abandon_locally, detach_locally, register_locally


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


def core_executable():
    core = shutil.which("hc")
    if not core:
        raise FileNotFoundError(errno.ENOENT, "hc not found", "hc")
    return os.path.abspath(core)


def detach_view(pane, token):
    try:
        detached = view_request("detach-view", pane=pane, token=token)
    except (OSError, ValueError):
        detached = None
    if detached is None:
        detach_locally(pane, token)


def fail_view(pane, token):
    try:
        if view_request("fail-view", pane=pane, token=token):
            return
    except (OSError, ValueError):
        pass
    abandon_locally(pane, token)


def show_view(core, pane, view, hold=False):
    wrapper = str(Path(LAUNCHER).with_name("attach-agent"))
    try:
        os.execv(wrapper, [wrapper, LAUNCHER, core, pane, view["address"], view["token"],
                           "yes" if hold else "no"])
    except OSError:
        detach_view(pane, view["token"])
        raise


def attach(address, hold=False):
    pane = os.environ["TMUX_PANE"]
    core = core_executable()
    view = view_request("register-view", pane=pane, address=address)
    if view is None:
        terminal = json.loads(output(core, "get", address, "--json"))
        view = register_locally(pane, terminal["address"], attachment_name(terminal))
    show_view(core, pane, view, hold)


def run_alias(program, env_names=()):
    from agent_panes.agents import resume
    config = profiles.configuration()
    profile = profiles.parsed(config).get(program[0])
    forward = config.get("environment", {}).get("forward", ())
    if profile:
        return run_agent(profiles.command(profile, program[1:]), profile=profile,
                         env_names=env_names, forward=forward)
    selected = resume.choose(program)
    if selected:
        previous, state = selected
        if state == "live":
            if env_names:
                raise ValueError("Cannot change a running agent’s environment. Launch a new terminal.")
            resume.verify_live(previous)
            return attach(previous["address"])
        return run_agent(program, reconnect=previous, env_names=env_names, forward=forward)
    return run_agent(program, env_names=env_names, forward=forward)


def run_agent(program, hold=False, profile=None, reconnect=None, env_names=(), forward=None):
    if program[0] == "kiro":
        kiro = shutil.which("kiro-cli")
        if not kiro:
            raise ValueError("Install Kiro CLI and put kiro-cli on PATH to use hr kiro.")
        program = [kiro, "chat", *program[1:]]
    if Path(program[0]).name == "codex" and "--no-daemon" not in program:
        program.insert(1, "--no-daemon")
    name = Path(program[0]).name
    if forward is None:
        forward = profiles.configuration().get("environment", {}).get("forward", ())
    overrides = environment.resolve(forward, profile, env_names)
    core = core_executable()
    pane, cwd = os.environ["TMUX_PANE"], os.getcwd()
    argv = terminal_command(program)
    if profile or reconnect:
        from agent_panes.agents.profile_launch import prepare
        argv = prepare(profile or reconnect, argv, expected=reconnect)
        if profile:
            name = profile["name"]
    launch = dict(cwd=cwd, name=name, argv=argv, caller=os.environ.get("HC_TERMINAL_ID"))
    if overrides:
        launch["env"] = overrides
    view = view_request("launch", pane=pane, **launch)
    if view is None:
        if overrides:
            terminal = asyncio.run(direct(launch))
        else:
            terminal = json.loads(output(core, "run", "--bg", "--json", "--cwd", cwd,
                                         "--label", f"tmux-agent-panes-program={name}", "--", *argv))
        view = register_locally(pane, terminal["address"], name)
    show_view(core, pane, view, hold)
