"""Resolve skills from one Core snapshot, then authorize against current bindings."""
import os
import sqlite3

from agent_panes.agents import directory
from agent_panes.communication import mailbox
from agent_panes.integrations.workspaces.checkouts import checkout_id
from agent_panes.shared.errors import Failure, require
from agent_panes.storage.task_store import ledger


async def prepare(execute):
    try:
        definitions = directory.definitions()
    except (ValueError, OSError) as exc:
        raise Failure("invalid_request", f"Check local agent configuration. {exc}") from exc
    return definitions, directory.snapshot(await execute("list", {}))


def resolve_nodes(db, me, p, source):
    team = p.get("team", mailbox.identity(db, me)["team"])
    rows = list(directory.entries(db, *source, me, team))
    nodes = p["nodes"].copy()
    for key, node in nodes.items():
        if isinstance(node, dict) and "skill" in node:
            filters = {"skill": node["skill"]}
            if "to" in node:
                filters["name"] = node["to"]
            match = directory.select(rows, me, filters)
            nodes[key] = dict(node, to=match["alias"])
            del nodes[key]["skill"]
    return dict(p, nodes=nodes)


async def dispatch(action, p, execute):
    mailbox.validate(p)
    if "workspace" in p:
        path = p["workspace"]
        require(isinstance(path, str) and os.path.isdir(path), "Choose a workspace directory.")
        p = dict(p, workspace=checkout_id(path))
    definitions, live = await prepare(execute)
    caller = os.environ.get("HC_TERMINAL_ID")
    terminal = next((t for t in live.values() if t["address"] == caller), None)
    mailbox.permit(not caller or terminal is not None, "Caller terminal is no longer live.")
    try:
        with ledger(mailbox=True, readonly=action != "delegate") as store, store.db as db:
            db.execute("BEGIN IMMEDIATE" if action == "delegate" else "BEGIN")
            me = mailbox.actor(db, terminal)
            mailbox.permit(mailbox.EXPECTED.get() in (None, me))
            rows = directory.entries(db, definitions, live, me, p.get("team"))
            if action == "delegate":
                match = directory.select(rows, me, p)
                request = dict(to=match["alias"], text=p["text"], data={"skill": p["skill"]})
                if "parent" in p:
                    request["message_id"] = p["parent"]
                mailbox.validate(request)
                return mailbox.operate(db, me, "delegate" if "parent" in p else "request", request)
            result = directory.filter_entries(rows, p)
            if action == "card":
                if not result:
                    if me == mailbox.OPERATOR and p["name"] in definitions:
                        return dict(alias=p["name"], card=definitions[p["name"]], state="offline")
                    raise Failure("not_found", "No visible agent with this alias.")
                if me in (mailbox.OPERATOR, p["name"]):
                    result[0] = directory.details(db, result[0])
    except sqlite3.Error as exc:
        raise Failure("unavailable", "Mailbox storage unavailable.") from exc
    branches = {root: directory.branch(root) for root in {r["workspace"] for r in result}}
    for row in result:
        row["branch"] = branches[row["workspace"]]
    return result[0] if action == "card" else result
