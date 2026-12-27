"""Mailbox operations shared by CLI, capabilities and opt-in MCP tools."""
import json


METHODS = {
    "message.overview": ((), ("limit",)),
    "message.inspect": (("message_id",), ()),
    "message.team": (("name", "team", "role"), ("daily",)),
    "message.broadcast": (("text",), ("team",)),
    "message.delegate": (("message_id", "to", "text"), ("data", "wake_on_result")),
    "message.forward": (("message_id",), ()),
    "message.request": (("to", "text"), ("data", "wake_not_before", "wake_on_result")),
    "message.reply": (("message_id", "text"), ()),
    "message.result": (("message_id", "status", "text"), ("data",)),
    "message.status": (("message_id",), ()),
    "message.thread": (("message_id",), ()),
    "message.bind": (("name", "address"), ("created_ms",)),
    "message.unbind": (("name",), ()),
    "message.list": ((), ("bound",)),
    "message.whoami": ((), ()),
    "message.send": (("to", "text"), ()),
    "message.inbox": ((), ("unread", "limit")),
    "message.sent": ((), ("limit",)),
    "message.ack": (("message_id",), ()),
}


def parse(parser, argv):
    cmd = parser(prog="hr message", description="Persistent local agent mailboxes")
    methods = cmd.add_subparsers(dest="method", required=True)
    for method, (required, optional) in METHODS.items():
        sub = methods.add_parser(method.split(".")[1])
        for key in required:
            sub.add_argument(key)
        for key in optional:
            flag = "--" + key.replace("_", "-")
            if key == "data":
                sub.add_argument(flag, type=json.loads, help="JSON object")
            elif key == "wake_on_result":
                sub.add_argument(flag, action="store_true", help="Wake this mailbox once when the final result arrives")
            elif key == "wake_not_before":
                sub.add_argument(flag, help="Delay an automatic wake until ISO 8601 time with UTC offset")
            elif key == "team":
                sub.add_argument(flag)
            elif key in ("unread", "bound"):
                sub.add_argument(flag, action="store_true")
            else:
                sub.add_argument(flag, type=int)
    args = vars(cmd.parse_args(argv))
    args["method"] = "message." + args["method"]
    return args
