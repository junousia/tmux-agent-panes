"""Operator-owned trigger definitions and a durable, at-most-once dispatch log."""
from dataclasses import asdict
import asyncio
import json
import os
import sqlite3
import uuid

from agent_panes.communication import mailbox
from agent_panes.forge.discovery import discover
from agent_panes.forge.service import run
from agent_panes.shared.errors import Conflict, Failure, require
from agent_panes.storage.task_store import ledger

EVENTS = ("ci.failed", "review.opened", "review.comment", "agent.done", "agent.exited", "agent.blocked")


def rules(db):
    return [json.loads(row[0]) for row in db.execute("SELECT config FROM triggers ORDER BY rowid")]


async def define(store, p, execute):
    event = p["event"]
    require(event in EVENTS, "Unknown event. See hr trigger add --help.")
    require(not ("task_id" in p and "to" in p), "Choose one action.")
    daily = p.get("daily", 8)
    require(type(daily) is int and 1 <= daily <= 1000, "Expected daily limit 1 to 1000.")
    rule = dict(trigger_id=uuid.uuid4().hex, event=event, daily=daily)
    if "task_id" in p:
        rule["task_id"] = store.tasks(p["task_id"])[0]["task_id"]
    if event.startswith("agent."):
        require("to" not in p, "Agent events cannot use --to. Choose a saved task or operator output.")
        require("address" in p and not {"cwd", "remote", "gitlab_host", "to"}.intersection(p),
                "Agent events require --address and support a saved task or operator output.")
        term = await execute("get", dict(address=p["address"]))
        require(term["state"] == "live", "Choose a live terminal.")
        rule.update(address=term["address"], created_ms=term["created_ms"])
    else:
        require("address" not in p, "Forge events use --cwd.")
        cwd = p.get("cwd", os.getcwd())
        remote = p.get("remote", "origin")
        host = p.get("gitlab_host")
        require(isinstance(cwd, str) and "\0" not in cwd and os.path.isdir(cwd), "Invalid checkout.")
        require(host is None or isinstance(host, str), "Invalid GitLab host.")
        try:
            root = await run("git", "-C", os.path.realpath(cwd), "rev-parse", "--show-toplevel")
            require(root, "No checkout found.")
            key = await discover(run, root, remote, host)
        except (ValueError, asyncio.TimeoutError) as err:
            raise Failure("unavailable", str(err) or "Checkout lookup timed out.") from err
        rule.update(cwd=root, remote=remote, gitlab_host=host, source=asdict(key))
        if "to" in p:
            mailbox.validate(dict(to=p["to"]))
            with ledger(mailbox=True, readonly=True) as mail:
                target = mailbox.identity(mail.db, p["to"])
            require(target["address"] and target["role"] != "observer", "Choose a bound recipient.")
            rule.update(to=target["name"], target=[target["address"], target["created_ms"]])
    if event == "agent.blocked":
        after = p.get("after", 300)
        require(type(after) is int and 1 <= after <= 86400, "Expected delay of 1 to 86400 seconds.")
        rule["after"] = after
    else:
        require("after" not in p, "Only agent.blocked accepts a delay.")
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        for saved in rules(store.db):
            if dict(saved, trigger_id=rule["trigger_id"]) == rule:
                raise Conflict("Identical trigger already exists.")
        store.db.execute("INSERT INTO triggers VALUES (?,?)", (rule["trigger_id"], json.dumps(rule)))
    return rule


async def dispatch(action, p, execute):
    mailbox.permit(not os.environ.get("HC_TERMINAL_ID"), "Use trigger controls outside Core.")
    try:
        with ledger() as store:
            db = store.db
            if action == "add":
                return await define(store, p, execute)
            if action == "list":
                return rules(db)
            if action == "history":
                return [dict(row, context=json.loads(row["context"])) for row in db.execute(
                    "SELECT * FROM deliveries ORDER BY rowid DESC LIMIT 200")]
            if action == "remove":
                with db:
                    if not db.execute("DELETE FROM triggers WHERE id=?", (p["trigger_id"],)).rowcount:
                        raise Failure("not_found", "Unknown trigger.")
                return p
            from agent_panes.automation.trigger_runner import serve
            with store.lock("trigger-runner"):
                await serve(db, rules(db), p["dry_run"], execute)
    except sqlite3.Error as err:
        raise Failure("unavailable", "Trigger storage failed. Check trigger history.") from err
