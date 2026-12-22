"""Build the same Core request for bridge and standalone foreground launches."""
from agent_panes.integrations.herdr.rpc import CoreRPC


def params(args):
    request = dict(argv=args["argv"], cwd=args["cwd"], labels={"tmux-agent-panes-program": args["name"]})
    if args.get("caller"):
        request["caller"] = args["caller"]
    if args.get("env"):
        request["env"] = args["env"]
    return request


async def direct(args):
    rpc = CoreRPC()
    try:
        return await rpc.call("terminal.run", params(args), reply_timeout=30)
    finally:
        await rpc.close()
