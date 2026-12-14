"""Team-scoped API and CLI, sharing the verified mailbox transaction."""
import os

METHODS = {
    "artifact.put": (("name", "text"), ("team", "kind", "expected")),
    "artifact.get": (("name",), ("team", "revision")),
    "artifact.history": (("name",), ("team",)),
    "artifact.list": ((), ("team",)),
}


def parse(parser, argv, stdin):
    group = argv[0]
    cmd = parser(prog="hr " + group)
    methods = cmd.add_subparsers(dest="action", required=True)
    for method, (required, optional) in METHODS.items():
        prefix, action = method.split(".")
        if prefix != group:
            continue
        sub = methods.add_parser(action)
        for key in required:
            if key != "text":
                sub.add_argument(key)
        for key in optional:
            sub.add_argument("--" + key, type=int if key in ("expected", "revision") else str)
    args = vars(cmd.parse_args(argv[1:]))
    method = group + "." + args.pop("action")
    if method == "artifact.put":
        args["text"] = stdin()
    args["method"] = method
    return args


def scope(terminal):
    from .guard import root_for
    path = os.path.realpath(terminal["cwd"] if terminal else os.getcwd())
    return root_for(path), path


def operate(db, me, method, params, location):
    from . import artifacts, mailbox
    user = mailbox.identity(db, me)
    team = params.get("team", user["team"])
    mailbox.permit(me == mailbox.OPERATOR or team == user["team"])
    group, action = method.split(".")
    return artifacts.operate(db, user, team, location, action, params)
