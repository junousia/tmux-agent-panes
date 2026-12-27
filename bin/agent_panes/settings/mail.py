"""Operator changes anchored to the identity shown when the editor opened."""
import os
from agent_panes.api.headless import execute
from agent_panes.communication import mailbox, teams, wake_policy
from agent_panes.storage.task_store import ledger


def operator():
    mailbox.permit(not os.environ.get("HC_TERMINAL_ID"), "Open settings from an operator shell outside Core.")


async def inventory():
    operator()
    live = await execute("list", {})
    rows = await execute("message.list", {})
    routes = await execute("wake.list", {})
    return live, {r["name"]: r for r in rows if r["name"] != mailbox.OPERATOR}, {r["name"]: r for r in routes}


def pin(term):
    return term["address"], term["created_ms"]


async def change(name, previous, action, values, *, previous_route=None):
    operator()
    mailbox.permit(action in ("bind", "unbind", "team", "wake"))
    mailbox.validate({"name": name})
    mailbox.permit(name != mailbox.OPERATOR)
    if action == "bind":
        if previous and previous["address"]:
            live = await execute("list", {})
            mailbox.permit(all(pin(t) != pin(previous) for t in live), "Unbind the live mailbox first.")
        current = await execute("get", {"address": values["address"]})
        mailbox.permit(current["state"] == "live" and pin(current) == pin(values), "Terminal changed. Reload settings.")
    with ledger(mailbox=True) as store, store.lock("wake"), store.db as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT name FROM identities WHERE name=?", (name,)).fetchone()
        actual = mailbox.identity(db, name) if row else None
        mailbox.permit(actual == previous, "Mailbox changed. Reload settings.")
        if action == "team":
            mailbox.validate(values)
            return mailbox.operate(db, mailbox.OPERATOR, "team", dict(values, name=name))
        if action == "wake":
            route = db.execute("SELECT * FROM wake_routes WHERE name=?", (name,)).fetchone()
            mailbox.permit((dict(route) if route else None) == previous_route,
                           "Wake route changed. Reload settings before editing.")
            return wake_policy.configure(db, dict(values, name=name))
        if previous and previous["address"]:
            mailbox.bind(db, "unbind", {"name": name}, None)
        if action == "bind":
            mailbox.bind(db, "bind", {"name": name, "created_ms": current["created_ms"]}, current)
            if "membership" in values:
                teams.assign(db, dict(values["membership"], name=name))
