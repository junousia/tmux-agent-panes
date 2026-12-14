"""Team-scoped API and CLI, sharing the verified mailbox transaction."""
import os
import json

METHODS = {
    "mission.create": (("title", "nodes"), ("team", "limit")),
    "mission.list": ((), ("team",)),
    "mission.get": (("mission_id",), ("team",)),
    "mission.step": (("mission_id",), ("team",)),
    "mission.cancel": (("mission_id",), ("team",)),
    "mission.accept": (("mission_id",), ("team",)),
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
            if key not in ("text", "nodes"):
                sub.add_argument(key)
        for key in optional:
            sub.add_argument("--" + key, type=int if key in ("expected", "revision", "limit") else str)
    if group == "mission":
        run = methods.add_parser("run", help="Advance until review, cancellation or failure")
        run.add_argument("mission_id")
        run.add_argument("--team")
    args = vars(cmd.parse_args(argv[1:]))
    method = group + "." + args.pop("action")
    if method == "mission.create":
        args["nodes"] = json.loads(stdin())
    if method == "artifact.put":
        args["text"] = stdin()
    args["method"] = method
    return args


def scope(terminal):
    from agent_panes.automation.guard import root_for
    path = os.path.realpath(terminal["cwd"] if terminal else os.getcwd())
    return root_for(path), path


def operate(db, me, method, params, location):
    from agent_panes.communication import artifacts
    from agent_panes.communication import mailbox
    user = mailbox.identity(db, me)
    team = params.get("team", user["team"])
    mailbox.permit(me == mailbox.OPERATOR or team == user["team"])
    group, action = method.split(".")
    if group == "mission":
        from agent_panes.automation import missions
        return missions.operate(db, user, team, location, action, params)
    return artifacts.operate(db, user, team, location, action, params)
