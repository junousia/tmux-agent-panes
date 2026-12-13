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
    modes = sub.add_mutually_exclusive_group()
    for mode, help_text in (("ci", "Include checks and jobs once"),
                            ("watches", "List watched checkouts and cached CI status"),
                            ("watch", "Follow this checkout on the current tmux server"),
                            ("unwatch", "Stop following this checkout")):
        modes.add_argument("--" + mode, dest="mode", action="store_const", const=mode, help=help_text)
    sub.add_argument("--json", action="store_true")


def show(args):
    try:
        if args.mode and (bridge_request("capabilities") or {}).get("forge_ci") != 1:
            raise ValueError("Reload the updated plugin to enable CI monitoring.")
        result = bridge_request("forge", version=1, address=args.address, mode=args.mode,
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
    if args.mode == "watches":
        if not result["watches"]:
            print("No watched checkouts.")
        for path, badge in result["watches"].items():
            print(f"{clean(path)}  {badge['label']}")
        return
    if args.mode == "unwatch":
        print("Stopped watching this checkout." if result["stopped"] else "Checkout was not watched.")
        return
    prefix = "#" if result["provider"] == "github" else "!"
    heading = f"{result['host']}/{result['project']} · {result['branch']}"
    if args.mode == "watch":
        heading += " · watching"
    if args.address:
        heading = args.address + " · " + heading
    print(clean(heading) + (" · cached" if result["cached"] else ""))
    if not result["reviews"]:
        print("No open reviews found for this branch in this project.")
    for review in result["reviews"]:
        state = "draft" if review["draft"] else "open"
        print(f"{prefix}{review['number']}  {review['title']}  → {review['target']}  · {state}")
        print("  " + review["url"])
        verdict = review.get("review") or {}
        if verdict.get("decision"):
            count = verdict.get("approvals")
            tally = f" · {count} approval{'s' if count != 1 else ''}" if count is not None else ""
            print(f"  Review · {verdict['decision']}{tally}")
        ci = review.get("ci")
        if ci:
            print("  CI · " + ci["state"])
            for job in ci["jobs"]:
                print(f"    {job['state']:<10} {job['name']}")
            if ci.get("jobs_unavailable"):
                print("    Job details unavailable")
