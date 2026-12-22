"""Public hr commands and the profile alias namespace."""

HEADLESS = frozenset("agent health ops mission artifact watcher trigger wake message task guard mcp workflow schedule api capabilities".split())
ATTENTION = frozenset("jobs forge list next back inbox history ack dismiss snooze dnd policy name".split())
DIRECT = frozenset(("setup", "profile", "doctor"))
RESERVED = HEADLESS | ATTENTION | DIRECT | {"operator"}


def launch_options(args):
    names = []
    while args and (args[0] == "--env" or args[0].startswith("--env=")):
        if args[0] == "--env":
            if len(args) < 2:
                raise ValueError("Usage: hr --env NAME PROGRAM [ARG ...]")
            names.append(args[1])
            args = args[2:]
        else:
            names.append(args[0].split("=", 1)[1])
            args = args[1:]
    routed = route(args)
    if names and routed[0] not in ("run", "run-alias"):
        raise ValueError("--env applies to program and profile launches only.")
    return routed, names


def route(args):
    if not args or args == ["--"]:
        import sys
        print("Usage: hr PROGRAM [ARG ...] | hr --help | hr doctor [--json]", file=sys.stderr)
        raise SystemExit(2)
    first = args[0]
    if first in HEADLESS:
        return ["headless", *args]
    if first in DIRECT or first in ("--version", "--llms"):
        return args
    if first in ATTENTION or first in ("-h", "--help"):
        return ["hr", *args]
    if first == "--":
        return ["run", *args[1:]]
    return ["run-alias", *args]
