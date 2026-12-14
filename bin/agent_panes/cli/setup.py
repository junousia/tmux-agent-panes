"""Offline onboarding for user-owned profiles."""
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


def inspect():
    errors = []
    paths = {key: shutil.which(key) for key in ("hc", "tmux", "fzf", "bash", "git", "hr")}
    for key in ("hc", "tmux", "fzf", "bash"):
        if not paths[key]:
            errors.append(f"Add {key} to PATH and rerun hr setup check.")
    if paths["hr"] and Path(paths["hr"]).resolve() != Path(__file__).resolve().parents[2] / "hr":
        errors.append("PATH selects another hr. Put this installation's bin directory first.")
    try:
        configured = profiles.load()
    except (OSError, ValueError) as exc:
        errors.append(f"Fix {profiles.config_path()} ({exc}).")
        configured = {}
    commands = {}
    for name, profile in configured.items():
        commands[name] = shutil.which(profile["command"])
        if not commands[name]:
            errors.append(f"Check the command for {name} or add it to PATH.")
        if profile["mcp"] and not shutil.which(profile["mcp_python"]):
            errors.append(f"Check mcp_python for {name}.")
    return dict(version=VERSION, python=sys.version.split()[0], paths=paths,
                config=str(profiles.config_path()), profiles=commands,
                agents={k: shutil.which(v) for k, v in AGENTS.items()}, errors=errors)


def main(args):
    parser = argparse.ArgumentParser(prog="hr setup")
    parser.add_argument("action", choices=("check", "example", "init"), nargs="?", default="check")
    parser.add_argument("--agent", action="append", choices=AGENTS)
    parser.add_argument("--json", action="store_true")
    opts = parser.parse_args(args)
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
            parser.error(f"{path} already exists. Use hr setup example to merge manually.")
        except OSError as exc:
            parser.error(str(exc))
        print(f"Created {path}. Run hr setup check.")
        return 0
    if opts.agent:
        parser.error("--agent requires example or init")
    report = inspect()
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
