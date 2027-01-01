"""User-owned agent profiles. Never load configuration from a checkout."""
import json
import os
from pathlib import Path
import re
import sys

from agent_panes import LAUNCHER
from agent_panes.agents import cards, environment

from agent_panes.cli.routes import RESERVED

DEFAULT_TOOLS = ("whoami", "inbox", "ack", "reply", "result", "thread", "status")
TOOLS = ("agent.find", "agent.card", "agent.delegate", "whoami", "list", "inbox", "sent", "ack",
         "send", "request", "reply", "result", "thread", "status", "delegate", "forward", "broadcast")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def valid_name(value):
    return isinstance(value, str) and re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", value)


def config_path():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "tmux-agent-panes/agents.toml"


def parse(name, fields):
    check(valid_name(name) and name not in RESERVED, f"Invalid or reserved agent name {name}.")
    check(isinstance(fields, dict) and fields.keys() <= {
        "command", "args", "env", "role", "team", "daily", "mcp", "mcp_python", "tools", "name", "description", "version", "skills",
    }, f"Unknown fields in profile {name}.")
    environment.validate(fields.get("env", []))
    public = cards.metadata(fields, name)
    launch = {k: v for k, v in fields.items() if k not in public}
    p = dict({"name": name, "card": public, "args": [], "team": "default", "role": "worker", "daily": 100,
              "mcp": False, "mcp_python": sys.executable,
              "tools": list(DEFAULT_TOOLS)}, **launch)
    command = p.get("command")
    check(isinstance(command, str) and command.strip() and "\0" not in command, f"Invalid command for {name}.")
    check(isinstance(p["args"], list) and all(isinstance(a, str) and "\0" not in a for a in p["args"]),
          "Expected an array of arguments.")
    check(valid_name(p["team"]) and p["role"] in ("worker", "coordinator", "observer"), "Invalid team or role.")
    check(type(p["daily"]) is int and 1 <= p["daily"] <= 10000, "Invalid delivery budget.")
    check(type(p["mcp"]) is bool and isinstance(p["mcp_python"], str) and os.path.isabs(p["mcp_python"])
          and "\0" not in p["mcp_python"], "Expected boolean mcp and absolute mcp_python.")
    tools = p["tools"]
    check(isinstance(tools, list) and tools, "Expected mail tool names.")
    check(all(isinstance(t, str) and (t in TOOLS or t.startswith(("mission.", "artifact."))) for t in tools),
          "Expected mail tool names.")
    if p["mcp"]:
        check(Path(command).name in ("codex", "claude"), "Use hr profile mcp NAME for other MCP clients.")
    return p


def document(raw):
    if raw is None:
        return {}
    try:
        import tomllib
    except ImportError:
        raise ValueError("Agent profiles require Python 3.11 or newer.") from None
    data = tomllib.loads(raw.decode())
    check(data.keys() <= {"agents", "environment", "wake"} and isinstance(data.get("agents", {}), dict),
          "Expected [environment], [wake] or [agents.NAME] sections.")
    wake = data.get("wake", {})
    check(isinstance(wake, dict) and wake.keys() <= {"allow_unguarded_done"}
          and type(wake.get("allow_unguarded_done", False)) is bool,
          "Expected [wake] with boolean allow_unguarded_done.")
    env = data.get("environment", {})
    check(isinstance(env, dict) and env.keys() <= {"forward"}, "Expected [environment] with forward only.")
    environment.validate(env.get("forward", []))
    return data


def configuration():
    path = config_path()
    return document(path.read_bytes() if path.is_file() else None)


def parsed(data):
    return {name: parse(name, fields) for name, fields in data.get("agents", {}).items()}


def load():
    return parsed(configuration())


def server(p):
    args = [LAUNCHER, "headless", "mcp", "--mail-only", "--mailbox", p["name"]]
    # Old entries remain editable, but must never grant a default or unrelated tool.
    tools = [tool for tool in p["tools"] if tool in TOOLS]
    check(tools, "Replace retired mission and artifact tools in agents.toml before starting MCP.")
    for tool in tools:
        args.extend(["--allow", tool if "." in tool else "message." + tool])
    return {"command": p["mcp_python"], "args": args}


def command(p, extra):
    program = p["command"]
    base = Path(program).name
    argv = [program]
    if p["mcp"]:
        check(os.access(p["mcp_python"], os.X_OK), "Check the profile's MCP Python path.")
        config = server(p)
        if base == "codex":
            config["env_vars"] = ["HC_SESSION", "HC_TERMINAL_ID", "HC_TERMINAL_SOCKET", "HC_SOCKET",
                                  "HC_SCOPE", "XDG_STATE_HOME", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME"]
            for key, value in config.items():
                argv.extend(["-c", f"mcp_servers.hr.{key}=" + json.dumps(value, ensure_ascii=False)])
        elif base == "claude":
            return [program, *p["args"], *extra, "--mcp-config", json.dumps({"mcpServers": {"hr": config}})]
    return [*argv, *p["args"], *extra]


def main(args):
    import argparse
    parser = argparse.ArgumentParser(prog="hr profile", description=str(config_path()))
    parser.add_argument("action", choices=("list", "show", "mcp"), nargs="?", default="list")
    parser.add_argument("name", nargs="?")
    opts = parser.parse_args(args)
    profiles = load()
    if opts.action == "list":
        result = [dict(name=name, command=p["command"], team=p["team"], role=p["role"], mcp=p["mcp"])
                  for name, p in profiles.items()]
    else:
        check(opts.name in profiles, "Unknown profile. Check hr profile list.")
        p = profiles[opts.name]
        result = p if opts.action == "show" else {"mcpServers": {"hr": server(p)}}
    print(json.dumps(result, indent=2))
