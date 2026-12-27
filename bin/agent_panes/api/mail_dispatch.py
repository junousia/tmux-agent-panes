"""Resolve Core identity before opening the mailbox transaction."""
from contextlib import nullcontext
import os
import sqlite3

from agent_panes.api import team_api
from agent_panes.communication.mailbox import EXPECTED, OPERATOR, actor, bind, identity, operate, permit, validate
from agent_panes.shared.errors import Failure
from agent_panes.storage.task_store import ledger


async def dispatch(action, p, execute):
    validate({k: v for k, v in p.items() if k != "text"} if action in team_api.METHODS else p)
    caller = os.environ.get("HC_TERMINAL_ID")
    if action in ("bind", "unbind"):
        permit(not caller, "Bind mailboxes from an operator shell outside Core.")
    address = p.get("address") or caller
    terminal = None
    if address:
        try:
            terminal = await execute("get", dict(address=address))
        except Failure as error:
            if caller and address == caller and error.kind == "core_error":
                raise Failure(error.kind, f"{error} Check HC_TERMINAL_ID and the Core session. "
                              "Ask the operator to verify the mailbox binding.") from error
            raise
        if terminal["state"] != "live" or terminal["address"] != address:
            raise Failure("stale_target", "Expected a live local terminal.")
    source = None
    if action == "mission.create" and isinstance(p["nodes"], dict) and any(
            isinstance(n, dict) and "skill" in n for n in p["nodes"].values()):
        from agent_panes.api import card_api
        source = await card_api.prepare(execute)
        if terminal and (terminal["address"], terminal["created_ms"]) not in source[1]:
            raise Failure("stale_target", "Mission caller changed during discovery.")
    location = team_api.scope(terminal) if action in team_api.METHODS else None
    readonly = action in {"list", "whoami", "sent", "inbox", "thread", "status", "overview", "inspect",
                          "mission.list", "mission.get", "artifact.get", "artifact.history", "artifact.list"}
    try:
        with ledger(mailbox=True, readonly=readonly) as store:
            db = store.db
            with (store.lock("wake") if action in ("bind", "unbind", "team") else nullcontext()), db:
                db.execute("BEGIN" if readonly else "BEGIN IMMEDIATE")
                me = OPERATOR if action in ("bind", "unbind") else actor(db, terminal)
                if EXPECTED.get() is not None:
                    expected = EXPECTED.get()
                    identity(db, expected)
                    permit(expected == me, "MCP mailbox does not match the caller.")
                if action in ("bind", "unbind"):
                    return bind(db, action, p, terminal)
                if source:
                    p = card_api.resolve_nodes(db, me, p, source)
                if location:
                    return team_api.operate(db, me, action, p, location)
                return operate(db, me, action, p)
    except sqlite3.Error as error:
        raise Failure("unavailable", "Mailbox storage unavailable.") from error
