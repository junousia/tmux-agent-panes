"""Operator selection for provider resumes. Never infer a conversation ID."""
import asyncio
import os
from pathlib import Path
import sqlite3
import sys

from agent_panes.communication import mailbox
from agent_panes.integrations.herdr.core import program_label
from agent_panes.integrations.herdr.rpc import CoreRPC
from agent_panes.storage.task_store import ledger


def provider(argv):
    name = Path(argv[0]).name
    args = argv[1:]
    if "--" in args:
        args = args[:args.index("--")]
    if name == "codex" and args[:1] == ["resume"]:
        return name
    if name in ("kiro", "kiro-cli"):
        if name == "kiro-cli" and args[:1] != ["chat"]:
            return None
        flags = {"--resume", "--resume-id"}
        name = "kiro-cli"
    elif name == "claude":
        flags = {"--resume", "-r", "--continue", "-c"}
    else:
        return None
    if any(arg.split("=", 1)[0] in flags for arg in args):
        return name


async def terminals():
    rpc = CoreRPC()
    try:
        return (await rpc.call("terminal.list", {"all": True}))["terminals"]
    finally:
        await rpc.close()


def candidates(identities, terms, name, cwd):
    for term in terms:
        pin = (term["address"], term.get("created_ms"))
        if pin not in identities or term["state"] not in ("live", "finished"):
            continue
        if not term.get("cwd") or os.path.realpath(term["cwd"]) != cwd:
            continue
        app = (term.get("status") or {}).get("app")
        if name in (program_label(term), app) or (name == "claude" and app == "claude-code"):
            yield identities[pin], term["state"]


def choose(argv):
    name = provider(argv)
    if not name or os.environ.get("HC_TERMINAL_ID") or not (sys.stdin.isatty() and sys.stdout.isatty()):
        return None
    try:
        with ledger(mailbox=True, readonly=True) as store:
            rows = store.db.execute("SELECT * FROM identities WHERE address IS NOT NULL")
            identities = {(r["address"], r["created_ms"]): mailbox.identity(store.db, r["name"])
                          for r in rows}
        if not identities:
            return None
        options = list(candidates(identities, asyncio.run(terminals()), name, os.getcwd()))
    except (sqlite3.Error, OSError, ValueError, KeyError) as error:
        raise ValueError("Cannot check previous mailboxes. Use hr -- PROGRAM ... to skip.") from error
    if not options:
        return None
    print(f"Previous {name} mailboxes in this directory")
    print("Attach keeps the running session and skips the provider picker.")
    print("Reconnect transfers mail history and clears wake routes.")
    for index, (item, state) in enumerate(options, 1):
        action = "attach to running agent" if state == "live" else "reconnect on launch"
        print(f"  {index}  {item['name']}  ({item['address']})  {action}")
    try:
        choice = input("Choose a number or press Enter to resume without a mailbox: ").strip()
    except EOFError:
        choice = "cancel"
    if not choice:
        return None
    if choice not in {str(i + 1) for i in range(len(options))}:
        raise ValueError("Launch cancelled. Mailboxes unchanged.")
    selected = options[int(choice) - 1]
    if selected[1] == "finished":
        print("Mailbox access starts before the conversation picker opens.")
        print("Choose only a conversation you trust with this mailbox.")
    return selected


def verify_live(previous):
    from agent_panes.api.headless import execute
    from agent_panes.shared.errors import Failure
    try:
        term = asyncio.run(execute("get", {"address": previous["address"]}))
        with ledger(mailbox=True, readonly=True) as store:
            current = mailbox.identity(store.db, previous["name"])
    except (sqlite3.Error, Failure) as error:
        raise ValueError("Cannot verify the selected mailbox. Retry the resume.") from error
    if (previous != current or term["state"] != "live" or term["address"] != previous["address"]
            or term["created_ms"] != previous["created_ms"]):
        raise ValueError("Terminal or mailbox changed. Retry the resume.")
