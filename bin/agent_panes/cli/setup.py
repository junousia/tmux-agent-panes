"""Interactive settings and offline checks for user-owned profiles."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

from agent_panes import VERSION
from agent_panes.agents import profiles

AGENTS = {"codex": "codex", "claude": "claude", "kiro": "kiro-cli"}


def example(names):
    sections = []
    for name in dict.fromkeys(names or AGENTS):
        section = f'[agents.{name}-worker]\ncommand = "{AGENTS[name]}"\n'
        if name == "kiro":
            section += 'args = ["chat"]\n'
        sections.append(section + 'team = "default"\nrole = "worker"\n')
    return "\n".join(sections)


def create(path, content):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8") as stream:
        stream.write(content)
        stream.flush()
        os.link(stream.name, path)


def inspect(*, compatibility=False):
    errors = []
    paths = {key: shutil.which(key) for key in ("hc", "tmux", "bash", "git", "hr")}
    if compatibility:
        paths["fzf"] = shutil.which("fzf")
    for key in ("hc", "tmux", "bash"):
        if not paths[key]:
            errors.append(f"Add {key} to PATH and rerun hr setup check.")
    if paths["hr"] and Path(paths["hr"]).resolve() != Path(__file__).resolve().parents[2] / "hr":
        errors.append("PATH selects another hr. Put this installation's bin directory first.")
    try:
        configured = profiles.load()
    except (OSError, ValueError) as exc:
        errors.append(f"Fix {profiles.config_path()} ({exc}).")
        configured = {}
    from agent_panes.settings import tmux_options
    try:
        tmux_options.saved(tmux_options.files.read(tmux_options.path()))
    except (OSError, ValueError) as exc:
        errors.append(f"Fix {tmux_options.path()} ({exc}).")
    from agent_panes.automation.watchers import config as watchers
    from agent_panes.shared.errors import Failure
    try:
        watchers.load()
    except (OSError, ValueError, Failure) as exc:
        errors.append(f"Fix {watchers.path()} ({exc}).")
    commands = {}
    for name, profile in configured.items():
        commands[name] = shutil.which(profile["command"])
        if any(t not in profiles.TOOLS for t in profile["tools"]):
            errors.append(f"Remove retired mission and artifact tools from profile {name} in agents.toml.")
        if not commands[name]:
            errors.append(f"Check the command for {name} or add it to PATH.")
        if profile["mcp"] and not shutil.which(profile["mcp_python"]):
            errors.append(f"Check mcp_python for {name}.")
    return dict(version=VERSION, python=sys.version.split()[0], paths=paths,
                config=str(profiles.config_path()), profiles=commands,
                agents={k: shutil.which(v) for k, v in AGENTS.items()}, errors=errors)


def main(args):
    parser = argparse.ArgumentParser(prog="hr setup", description="Open settings in a terminal or run an offline check.")
    parser.add_argument("action", choices=("check", "example", "init", "edit", "upgrade-mail"), nargs="?",
                        help="Use upgrade-mail only after backing up mail and upgrading all shared clients.")
    parser.add_argument("--agent", action="append", choices=AGENTS)
    parser.add_argument("--json", action="store_true")
    opts = parser.parse_args(args)
    if opts.action == "upgrade-mail":
        import sqlite3
        from agent_panes.shared.errors import Failure
        from agent_panes.storage.migrations import revision
        from agent_panes.storage.task_store import ledger, ledger_path
        if opts.agent or opts.json or os.environ.get("HC_TERMINAL_ID"):
            parser.error("Use hr setup upgrade-mail from an operator shell without flags.")
        if not ledger_path(True).exists():
            print("No mail ledger to upgrade.")
            return 0
        try:
            with ledger(mailbox=True, upgrade=True) as store:
                print(f"Mail ledger is at revision {revision(store.db, 'mail')}.")
        except (sqlite3.Error, Failure) as exc:
            parser.error(str(exc))
        return 0
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    if opts.action == "edit" or (not args and interactive):
        if not interactive or opts.json or opts.agent:
            parser.error("Use hr setup edit in an interactive terminal without additional flags.")
        if os.environ.get("HC_TERMINAL_ID"):
            parser.error("Run hr setup from an operator shell outside Core.")
        import asyncio
        from agent_panes.ui.panels.settings_panel import run
        return asyncio.run(run(inspect))
    if opts.action is None:
        opts.action = "check"
    if opts.action != "check":
        if opts.json:
            parser.error("--json requires check")
        content = example(opts.agent)
        if opts.action == "example":
            print(content, end="")
            return 0
        if sys.version_info < (3, 11):
            parser.error("Profiles require Python 3.11 or newer.")
        path = profiles.config_path()
        try:
            create(path, content)
        except FileExistsError:
            parser.error(f"{path} already exists. Use hr setup edit to add profiles.")
        except OSError as exc:
            parser.error(str(exc))
        print(f"Created {path}. Run hr setup check.")
        return 0
    if opts.agent:
        parser.error("--agent requires example or init")
    report = inspect(compatibility=opts.json)
    if opts.json:
        print(json.dumps(report))
    else:
        print(f"hr {VERSION} · Python {report['python']} · {report['config']}")
        for group in ("paths", "agents", "profiles"):
            for name, value in report[group].items():
                print(f"{group:10} {name:16} {value or 'missing'}")
        for error in report["errors"]:
            print(error)
        if not report["profiles"] and not report["errors"]:
            print("Optional profiles require Python 3.11+. Preview with hr setup example.")
    return int(bool(report["errors"]))
