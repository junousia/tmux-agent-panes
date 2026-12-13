"""Shell interface for the read-only forge endpoint."""
import json
import os

from ..formatting import clean
from ..ipc import bridge_request


def register(commands):
    sub = commands.add_parser("forge", help="Find open PRs or MRs for a checkout")
    sub.add_argument("address", nargs="?", help="Core terminal address (default: current directory)")
    sub.add_argument("--remote", default="origin", help="Git remote to inspect")
    sub.add_argument("--gitlab-host", metavar="HOST", help="Allow this self-managed GitLab host")
    sub.add_argument("--refresh", action="store_true", help="Bypass the one-minute result cache")
    sub.add_argument("--json", action="store_true")


def show(args):
    try:
        result = bridge_request("forge", version=1, address=args.address,
                                cwd=None if args.address else os.getcwd(), remote=args.remote,
                                gitlab_host=args.gitlab_host, refresh=args.refresh)
    except ValueError as error:
        if str(error) == "Unknown Agent Panes request":
            raise ValueError("Reload the updated plugin to enable hr forge.") from error
        raise
    if not result or result.get("version") != 1:
        raise ValueError("No compatible bridge. Reload the plugin in tmux.")
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
        return
    prefix = "#" if result["provider"] == "github" else "!"
    heading = f"{result['host']}/{result['project']} · {result['branch']}"
    if args.address:
        heading = args.address + " · " + heading
    print(clean(heading) + (" · cached" if result["cached"] else ""))
    if not result["reviews"]:
        print("No open reviews found for this branch in this project.")
    for review in result["reviews"]:
        state = "draft" if review["draft"] else "open"
        print(f"{prefix}{review['number']}  {review['title']}  → {review['target']}  · {state}")
        print("  " + review["url"])
