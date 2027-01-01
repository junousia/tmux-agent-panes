"""One JSON envelope per headless invocation, including command errors."""
import argparse
import asyncio
import json
import sys

from agent_panes.api.headless import execute
from agent_panes.shared.errors import Failure, error_body, require


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Failure("invalid_request", message)


SYSTEM_COMMANDS = {
    "health": "Inspect runner locks, ledger sizes and queue counts",
    "ops": "Inspect recorded operations across teams",
    "capabilities": "Describe the local API without starting Core",
}


def terminal_command(argv):
    """Keep earlier hr agent aliases working with one help page per command."""
    args = argv[1:] if argv[0] == "agent" else argv
    if args and args[0] in SYSTEM_COMMANDS:
        name = args[0]
        command = Parser(prog="hr " + name, description=SYSTEM_COMMANDS[name])
        command.set_defaults(method=name)
        command.add_argument("--json", action="store_true", help="JSON is already the default")
        if name == "health":
            command.add_argument("--verify", action="store_true", help="Run SQLite quick_check")
        return command.parse_args(args[1:])
    return parser().parse_args(args)


def parser():
    command = Parser(prog="hr agent", description="Direct local Core API. Prints JSON without requiring tmux.")
    methods = command.add_subparsers(dest="method", required=True)
    for name, help_text in (
        ("list", "List live local terminals"),
        ("start", "Start in Core, detached. Use -- before PROGRAM to pass program flags"),
        ("get", "Inspect a terminal and obtain its creation timestamp"),
        ("send", "Submit stdin to a specific idle agent, optionally waiting for that turn"),
        ("read", "Read the terminal screen and optional scrollback"),
        ("wait", "Wait for a status change, exit or timeout check-in"),
    ):
        sub = methods.add_parser(name, help=help_text)
        sub.add_argument("--json", action="store_true", help="JSON is already the default")
        if name == "start":
            sub.add_argument("--background", action="store_true", help="Already the default")
            sub.add_argument("--cwd", help="Working directory, default current directory")
            sub.add_argument("argv", nargs="+", metavar="PROGRAM")
        if name in ("get", "send", "read", "wait"):
            sub.add_argument("address")
        if name == "send":
            sub.add_argument("--created-ms", type=int, required=True, help="From get or list")
            sub.add_argument("--wait", action="store_true")
        if name in ("send", "wait"):
            sub.add_argument("--timeout", type=int, help="Core wait in seconds, default 60")
        if name == "read":
            sub.add_argument("--lines", type=int, help="History above screen, 0 to 1000")
    from agent_panes.cli import card_cli
    card_cli.register(methods)
    for action in ("find", "card", "delegate"):
        sub = methods.add_parser(action, help="Local agent directory · " + action)
        sub.set_defaults(method="agent." + action)
        sub.add_argument("--json", action="store_true")
        if action == "card":
            sub.add_argument("name")
            continue
        sub.add_argument("--workspace")
        sub.add_argument("--team")
        sub.add_argument("--idle", action="store_true")
        if action == "find":
            sub.add_argument("--skill")
            sub.add_argument("--capability")
        else:
            sub.add_argument("skill")
            sub.add_argument("text")
            sub.add_argument("--name")
            sub.add_argument("--parent")
    return command


def task_parser():
    command = Parser(prog="hr task", description="Persistent local Core tasks. Prints JSON.")
    methods = command.add_subparsers(dest="method", required=True)
    for name, description in (
        ("create", "Save a command without starting it"),
        ("list", "Show saved tasks"),
        ("run", "Launch once, detached"),
        ("status", "Refresh the latest run against Core"),
        ("history", "List recorded runs, newest first"),
        ("resolve", "Release an uncertain run after manual review"),
    ):
        sub = methods.add_parser(name, help=description)
        sub.add_argument("--json", action="store_true")
        if name == "create":
            sub.add_argument("--cwd")
            sub.add_argument("argv", nargs="+", metavar="PROGRAM")
        elif name != "list":
            sub.add_argument("task_id")
        if name == "run":
            sub.add_argument("--key", help="Reuse a previous run for this task and key")
        if name == "resolve":
            sub.add_argument("run_id")
    return command


def schedule_parser():
    command = Parser(prog="hr schedule", description="Recurring local tasks. Run tick or serve to execute.")
    methods = command.add_subparsers(dest="method", required=True)
    for name in ("create", "list", "pause", "resume", "remove", "approve", "tick", "serve"):
        sub = methods.add_parser(name)
        sub.add_argument("--json", action="store_true")
        if name == "create":
            sub.add_argument("task_id")
            sub.add_argument("--every", type=int, help="Interval in seconds")
            sub.add_argument("--daily", help="HH:MM")
            sub.add_argument("--zone", help="IANA time zone, default UTC")
            sub.add_argument("--missed", choices=("skip", "once"))
            sub.add_argument("--approval", action="store_true")
        elif name in ("tick", "serve"):
            sub.add_argument("--limit", type=int, default=2)
        elif name != "list":
            sub.add_argument("schedule_id")
            if name == "approve":
                sub.add_argument("next_ms", type=int)
    return command


def stdin():
    require(not sys.stdin.isatty(), "Pipe a request or prompt to stdin.")
    data = sys.stdin.buffer.read(262145)
    require(len(data) <= 262144, "Input exceeds 256 KiB.")
    return data.decode("utf-8")


def parse(argv):
    if argv[0] == "api":
        require(len(argv) == 1, "Use hr api with a version 1 JSON request on stdin.")
        data = json.loads(stdin())
        require(isinstance(data, dict) and type(data.get("version")) is int and data["version"] == 1
                and "method" in data and data.keys() <= {"version", "method", "params"},
                "Expected version 1, method and optional params.")
        from agent_panes.api.registry import METHODS
        require(isinstance(data["method"], str) and data["method"] in METHODS,
                "Unknown method. Run hr capabilities.")
        return data["method"], data.get("params", {})
    if argv[0] in ("artifact", "mission"):
        raise Failure("invalid_request", "Retired command. See docs/teams.md for the read-only export.")
    if argv[0] == "watcher":
        cmd = Parser(prog="hr watcher", description="Conditional checks configured in watchers.toml")
        methods = cmd.add_subparsers(dest="action", required=True)
        for action in ("list", "history", "run", "ingest", "tick", "serve", "pause", "resume", "retarget"):
            sub = methods.add_parser(action)
            if action not in ("list", "tick", "serve"):
                sub.add_argument("name")
            if action in ("run", "ingest"):
                sub.add_argument("--dry-run", action="store_true")
            if action == "retarget":
                sub.add_argument("address")
                sub.add_argument("--created-ms", type=int, required=True)
        args = vars(cmd.parse_args(argv[1:]))
        if args["action"] == "ingest":
            body = json.loads(stdin())
            require(isinstance(body, dict) and "events" in body, "Expected an events array.")
            args["events"] = body["events"]
        args["method"] = "watcher." + args.pop("action")
    elif argv[0] == "trigger":
        from agent_panes.automation.trigger_rules import EVENTS
        cmd = Parser(prog="hr trigger", description="Operator rules for Core and forge events")
        methods = cmd.add_subparsers(dest="method", required=True)
        methods.add_parser("list")
        methods.add_parser("history")
        methods.add_parser("remove").add_argument("trigger_id")
        methods.add_parser("serve").add_argument("--dry-run", action="store_true")
        add = methods.add_parser("add")
        add.add_argument("event", choices=EVENTS)
        add.add_argument("--address", help="Live Core terminal for agent events")
        add.add_argument("--after", type=int, help="Seconds continuously blocked, default 300")
        add.add_argument("--cwd", help="Forge checkout, default current directory")
        add.add_argument("--remote")
        add.add_argument("--gitlab-host")
        add.add_argument("--daily", type=int, help="Daily dispatch limit, default 8")
        action = add.add_mutually_exclusive_group()
        action.add_argument("--to", help="Bound mailbox for a forge request")
        action.add_argument("--task-id", help="Existing saved task to launch")
        args = vars(cmd.parse_args(argv[1:]))
        args["method"] = "trigger." + args["method"]
    elif argv[0] == "wake":
        cmd = Parser(prog="hr wake", description="Operator controls for request notifications")
        methods = cmd.add_subparsers(dest="method", required=True)
        for name in ("set", "list", "history", "approve", "cancel", "tick", "serve"):
            sub = methods.add_parser(name)
            if name == "set":
                sub.add_argument("name")
                sub.add_argument("mode", choices=("manual", "approval", "auto"))
                sub.add_argument("--sender")
                sub.add_argument("--allow-results", action="store_true", help="Allow one requested wake per final result")
                sub.add_argument("--daily", type=int)
                sub.add_argument("--quiet")
            elif name in ("approve", "cancel"):
                sub.add_argument("message_id")
                if name == "approve":
                    sub.add_argument("--not-before", help="ISO 8601 time with UTC offset")
        args = vars(cmd.parse_args(argv[1:]))
        args["method"] = "wake." + args["method"]
    elif argv[0] == "message":
        from agent_panes.api.message_api import parse as parse_message
        args = parse_message(Parser, argv[1:])
    elif argv[0] == "guard":
        cmd = Parser(prog="hr guard", description="Repository controls for saved task launches")
        methods = cmd.add_subparsers(dest="method", required=True)
        methods.add_parser("list")
        reset = methods.add_parser("reset", help="Remove this repository rule and restore unlimited allowance")
        reset.add_argument("cwd")
        audit = methods.add_parser("audit")
        audit.add_argument("--cwd")
        audit.add_argument("--limit", type=int)
        rule = methods.add_parser("set")
        rule.add_argument("cwd")
        rule.add_argument("mode", choices=("allow", "deny"))
        rule.add_argument("--daily", type=int)
        args = vars(cmd.parse_args(argv[1:]))
        args["method"] = "guard." + args["method"]
    elif argv[0] == "workflow":
        cmd = Parser(prog="hr workflow")
        methods = cmd.add_subparsers(dest="method", required=True)
        for name in ("create", "list", "get", "step", "run"):
            sub = methods.add_parser(name)
            if name == "create":
                sub.add_argument("--limit", type=int)
            elif name != "list":
                sub.add_argument("workflow_id")
        args = vars(cmd.parse_args(argv[1:]))
        if args["method"] == "create":
            args["nodes"] = json.loads(stdin())
        args["method"] = "workflow." + args["method"]
    elif argv[0] == "schedule":
        args = vars(schedule_parser().parse_args(argv[1:]))
        args["method"] = "schedule." + args["method"]
    elif argv[0] == "task":
        args = vars(task_parser().parse_args(argv[1:]))
        args["method"] = "task." + args["method"]
    else:
        args = vars(terminal_command(argv))
    method = args.pop("method")
    args.pop("json", None)
    args.pop("background", None)
    if method == "send":
        text = stdin()
        args["text"] = text[:-1] if text.endswith("\n") else text
    return method, {k: v for k, v in args.items() if v is not None}


def main(argv):
    if argv[0] == "mcp":
        from agent_panes.api.mcp_server import main as serve_mcp
        return serve_mcp(argv[1:])
    if argv in (["api", "-h"], ["api", "--help"]):
        print('Pipe a JSON object to hr api, e.g. {"version":1,"method":"list","params":{}}')
        print("Run hr capabilities to discover methods and parameters.")
        return 0
    try:
        method, params = parse(argv)
        if method in ("export", "import") and argv[0] == "agent":
            from agent_panes.cli import card_cli
            result = card_cli.run(method, params, stdin)
            if result is None:
                return 0
            print(json.dumps(dict(version=1, ok=True, result=result)))
            return 0
        if method.endswith(".serve"):
            from agent_panes.automation.runners import serve
            try:
                asyncio.run(serve(method.split(".")[0], params))
            except KeyboardInterrupt:
                pass
            return 0
        if method == "workflow.run":
            import time
            while True:
                try:
                    result = asyncio.run(execute("workflow.step", params))
                except KeyboardInterrupt:
                    return 130
                if result["state"] not in ("pending", "running"):
                    break
                try:
                    time.sleep(1)
                except KeyboardInterrupt:
                    return 130
        else:
            result = asyncio.run(execute(method, params))
    except Failure as error:
        body = error_body(error)
    except (ValueError, RecursionError):
        body = dict(kind="invalid_request", message="Expected valid UTF-8 input and well-formed JSON.")
    except OSError:
        body = dict(kind="unavailable", message="Local I/O failed. Check Core before retrying.")
    else:
        print(json.dumps(dict(version=1, ok=True, result=result)))
        return 0
    print(json.dumps(dict(version=1, ok=False, error=body)))
    return 2 if body["kind"] == "invalid_request" else 1
