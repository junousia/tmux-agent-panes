"""Shell commands for the bridge's live agent list and attention inbox."""
import argparse
from datetime import datetime
import json
import os
import re

from agent_panes.integrations.herdr.core import agent_name
from agent_panes.shared.formatting import clean
from agent_panes.shared import ipc
from agent_panes.forge import cli as forge
from agent_panes.integrations.tmux.panes import ADDRESS
from agent_panes.shared.process import output


def duration(value):
    if value == "off":
        return 0
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    match = re.fullmatch(r"([0-9]{1,9})([smhd])", value)
    if not match or int(match[1]) == 0:
        raise argparse.ArgumentTypeError("Use a positive duration such as 30s, 5m, 1h or 1d, or use off.")
    result = int(match[1]) * units[match[2]]
    if result > 365 * units["d"]:
        raise argparse.ArgumentTypeError("Use a duration of at most 365 days.")
    return result


def do_not_disturb(value):
    return -1 if value == "on" else duration(value)


def parser():
    command = argparse.ArgumentParser(
        prog="hr", usage="hr [--env NAME] PROGRAM [ARG ...]  |  hr COMMAND [--help]",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="""Start in your current tmux pane
  hr claude          Launch a program or named profile
  Ctrl-Backslash     Return to your shell and leave the agent running
  Prefix + A         Enter to return, Ctrl-S for a split, Ctrl-O for actions
  Prefix + Alt-a     Jump to an agent that needs input. Alt-b after prefix returns.

Set up and check
  hr setup           Profiles, mailboxes, keys, notifications and appearance
  hr doctor          Check tmux, Core, the bridge and optional runners

Work together
  hr inbox           Attention for you in tmux
  hr message inbox   Mail for the calling agent or operator
  hr agent find      Discover teammates by skill or workspace
  hr wake list       Check delivery permissions""",
        epilog="""Advanced commands
  Delegation           agent, message, wake, profile
  Automation           task, schedule, workflow, watcher, trigger, guard
  Health               health (queues and ledgers), ops (recorded activity)
  Integration          api, capabilities, mcp, --llms, --version

Run hr COMMAND --help for details. Use hr -- PROGRAM to bypass aliases.
Repeat --env NAME for non-secret exports. Core stores values on disk.""",
    )
    commands = command.add_subparsers(dest="action", required=True, title="Attention and navigation",
                                      metavar="COMMAND")
    forge.register(commands)
    jobs = commands.add_parser("jobs", help="Inspect CI jobs captured for an Inbox item")
    jobs.add_argument("id", metavar="ITEM_ID")
    jobs.add_argument("--log", type=int, metavar="JOB_ID", help="Show the bounded log tail for one job")
    jobs.add_argument("--json", action="store_true")
    for name, description in (
        ("list", "Show live agents in this tmux server"),
        ("inbox", "Show pending attention items"),
        ("history", "Show recent attention history"),
    ):
        sub = commands.add_parser(name, help=description)
        sub.add_argument("--json", action="store_true", help="Print structured output")
    for name, description in (
        ("next", "Focus the next agent in the inbox"),
        ("back", "Return to the previous pane"),
    ):
        sub = commands.add_parser(name, help=description)
        sub.add_argument("--client", metavar="NAME", help="Select a client viewing this pane")
    name = commands.add_parser("name", help="Set or clear an agent's display name")
    name.add_argument("address", metavar="ADDRESS")
    name.add_argument("name", nargs="?", metavar="NAME")
    commands.add_parser("ack", help="Acknowledge an item").add_argument("id", metavar="ID")
    commands.add_parser("dismiss", help="Dismiss an item").add_argument("id", metavar="ID")
    snooze = commands.add_parser("snooze", help="Snooze or unsnooze an item")
    snooze.add_argument("id", metavar="ID")
    snooze.add_argument("seconds", metavar="DURATION", type=duration)
    dnd = commands.add_parser("dnd", help="Show or change do-not-disturb settings")
    dnd.add_argument("seconds", nargs="?", metavar="on|off|DURATION", type=do_not_disturb)
    policy = commands.add_parser("policy", help="Show or change notification policies")
    policy.add_argument("scope", nargs="?", choices=("agent", "workspace"))
    policy.add_argument("target", nargs="?", metavar="ADDRESS|PATH")
    policy.add_argument("mode", nargs="?", choices=("all", "input", "off", "default"))
    return command


def timestamp(seconds):
    return datetime.fromtimestamp(seconds).astimezone().isoformat(sep=" ", timespec="seconds")


def show_items(result, as_json, history):
    if as_json:
        print(json.dumps(result, ensure_ascii=False))
        return
    if not result["items"]:
        print("No attention history." if history else "No pending attention.")
    for item in result["items"]:
        row = (item["id"], item["address"], item["kind"], item["name"],
               item["message"], item["cwd"])
        if history:
            row = (timestamp(item["time_ms"] / 1000), item["state"], *row)
        print("\t".join(clean(str(value or "")) for value in row))


def show_agents(as_json):
    snapshot = ipc.bridge_request("snapshot")
    if not snapshot or not snapshot["ready"]:
        raise ValueError("The Agent Panes bridge is unavailable or Core is reconnecting.")
    agents = [{"address": term["address"], "name": agent_name(term), "cwd": term["cwd"],
               "state": (term.get("status") or {}).get("state") or "live",
               "attached": bool(term.get("attached"))}
              for term in snapshot["terminals"]]
    if as_json:
        print(json.dumps(agents, ensure_ascii=False))
        return
    if not agents:
        print("No live agents.")
    for row in agents:
        print("\t".join(clean(row[key]) for key in ("address", "state", "name", "cwd")))


def invoking_client(name=None):
    pane = os.environ.get("TMUX_PANE")
    if not pane:
        raise ValueError("Run this command from a tmux pane.")
    rows = output("tmux", "list-clients", "-F",
                  "#{client_control_mode} #{client_pid} #{pane_id} #{client_name}")
    clients = []
    for row in rows.splitlines():
        control, pid, active_pane, client = row.split(" ", 3)
        if control == "0" and active_pane == pane and (name is None or client == name):
            clients.append((client, pid))
    if not clients:
        raise ValueError("No matching interactive tmux client is viewing this pane.")
    if len(clients) != 1:
        names = ", ".join(clean(client) for client, _ in clients)
        raise ValueError(f"Multiple clients are viewing this pane ({names}). Use --client NAME.")
    client, pid = clients[0]
    return {"client": client, "pid": pid, "source": pane}


def next_item(items, current):
    pending = {}
    for item in items:
        if item["live"] and item["state"] == "pending":
            pending.setdefault(item["address"], item)
    addresses = list(pending)
    if not addresses:
        return None
    index = (addresses.index(current) + 1) % len(addresses) if current in pending else 0
    return pending[addresses[index]]


def navigate(action, name):
    origin = invoking_client(name)
    if action == "back":
        if not ipc.bridge_request("back", **origin):
            raise ValueError("The Agent Panes bridge is unavailable.")
        return
    result = ipc.attention("inbox")
    address = output("tmux", "display-message", "-p", "-t", origin["source"], ADDRESS)
    item = next_item(result["items"], address)
    if item is None:
        print("No pending attention for live agents.")
        return
    if not ipc.bridge_request("focus", **origin, address=item["address"], item_id=item["id"]):
        raise ValueError("The Agent Panes bridge is unavailable.")


def show_settings(action, result):
    if action == "dnd":
        until = result["dnd_until"]
        if until == -1:
            print("Do not disturb is on.")
        elif until:
            print(f"Do not disturb is on until {timestamp(until)}.")
        else:
            print("Do not disturb is off.")
        return
    policies = result["policies"]
    if not any(policies.values()):
        print("Using default notification policies.")
    for scope in ("agent", "workspace"):
        for target, mode in sorted(policies[scope].items()):
            print("\t".join((scope, clean(target), clean(mode))))


def main(argv):
    command = parser()
    args = command.parse_args(argv)
    action = args.action
    if not os.environ.get("TMUX"):
        raise ValueError("Run this command inside tmux.")
    if action == "jobs":
        result = ipc.attention("jobs", id=args.id, job_id=args.log)
        if args.json:
            print(json.dumps(result, ensure_ascii=False))
        elif args.log is not None:
            print("\n".join(result["lines"]))
        else:
            for job in result["jobs"]:
                print(f"{job.get('id', '-')}\t{job['state']}\t{job['name']}")
    elif action == "forge":
        forge.show(args)
    elif action == "list":
        show_agents(args.json)
    elif action in ("inbox", "history"):
        show_items(ipc.attention(action), args.json, action == "history")
    elif action in ("next", "back"):
        navigate(action, args.client)
    elif action == "name":
        result = ipc.bridge_request("name", address=args.address, name=args.name)
        if not result:
            raise ValueError("The Agent Panes bridge is unavailable.")
        print(f"Display name {'cleared' if args.name is None else 'set'} for {args.address}.")
    elif action in ("ack", "dismiss"):
        ipc.attention(action, id=args.id)
    elif action == "snooze":
        ipc.attention(action, id=args.id, seconds=args.seconds)
    elif action == "dnd":
        result = ipc.attention("settings") if args.seconds is None else ipc.attention(action, seconds=args.seconds)
        show_settings(action, result)
    elif action == "policy":
        if args.scope is None:
            result = ipc.attention("settings")
        elif args.target is None or args.mode is None:
            command.error("Use hr policy agent ADDRESS MODE or hr policy workspace PATH MODE.")
        else:
            target = os.path.abspath(args.target) if args.scope == "workspace" else args.target
            result = ipc.attention(action, scope=args.scope, target=target, mode=args.mode)
        show_settings(action, result)
