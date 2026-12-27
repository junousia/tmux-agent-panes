"""One-use operator authorization for binding a newly launched profile."""
import asyncio
import json
import os
import secrets
import sqlite3
import sys
import time

from agent_panes import LAUNCHER
from agent_panes.communication import mailbox
from agent_panes.communication import teams
from agent_panes.api.headless import execute
from agent_panes.shared.errors import Failure
from agent_panes.storage.task_store import ledger, now


def reconnect(previous):
    name = previous["name"]
    reason = f"{name} already bound to {previous['address']}. Open hr setup → Mailboxes."
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError(reason)
    try:
        live = asyncio.run(execute("list", {}))
    except Failure as error:
        raise ValueError(reason) from error
    if any((t["address"], t["created_ms"]) == (previous["address"], previous["created_ms"]) for t in live):
        raise ValueError(reason)
    print(f"{name} was bound to {previous['address']}, which is no longer live.")
    try:
        answer = input("Give this launch access to previous mail and clear related wake routes? [y/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        raise ValueError("Launch cancelled. Mailbox unchanged.")


def prepare(profile, argv, *, expected=None):
    if os.environ.get("HC_TERMINAL_ID"):
        raise ValueError("Launch profiles from an operator shell outside Core.")
    name = profile["name"]
    token = secrets.token_hex(24)
    membership = {key: profile[key] for key in ("name", "team", "role", "daily")}
    try:
        with ledger(mailbox=True, readonly=True) as store:
            bound = store.db.execute("SELECT name FROM identities WHERE name=? AND address IS NOT NULL", (name,)).fetchone()
            previous = mailbox.identity(store.db, name) if bound else None
    except sqlite3.Error as exc:
        raise ValueError("Cannot check mailbox binding.") from exc
    if expected is not None and previous != expected:
        raise ValueError("Mailbox changed during selection. Retry the resume.")
    if previous:
        reconnect(previous)
        membership["previous"] = previous
    try:
        with ledger(mailbox=True) as store:
            db = store.db
            with db:
                db.execute("DELETE FROM profile_launches WHERE expires<=?", (now(),))
                if not previous and db.execute("SELECT 1 FROM identities WHERE name=? AND address IS NOT NULL", (name,)).fetchone():
                    raise ValueError(f"{name} already bound. Review hr message list before unbinding.")
                db.execute("INSERT INTO profile_launches VALUES (?,?,?,?)",
                           (token, name, json.dumps(membership), now() + 60000))
    except sqlite3.IntegrityError:
        raise ValueError("Profile launch already pending. Check Agents before retrying.") from None
    except sqlite3.Error as exc:
        raise ValueError("Cannot reserve profile launch.") from exc
    path = os.path.dirname(LAUNCHER) + os.pathsep + os.environ.get("PATH", os.defpath)
    return ["env", "PATH=" + path, sys.executable, LAUNCHER, "profile-exec", token, *argv]


def claim(db, token, term):
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT membership FROM profile_launches WHERE token=? AND expires>?",
                         (token, now())).fetchone()
        if not row:
            raise ValueError("Missing or expired profile launch. Check Core session and XDG state.")
        membership = json.loads(row[0])
        previous = membership.pop("previous", None)
        if previous:
            mailbox.permit(mailbox.identity(db, membership["name"]) == previous, "Binding changed. Retry from setup.")
            mailbox.bind(db, "unbind", membership, None)
        mailbox.bind(db, "bind", membership, term)
        teams.assign(db, membership)
        db.execute("DELETE FROM profile_launches WHERE token=?", (token,))


def start(token, argv):
    address = os.environ.get("HC_TERMINAL_ID")
    if not address or not argv:
        raise ValueError("Profile startup requires a Core terminal.")
    try:
        term = asyncio.run(execute("get", dict(address=address)))
        if term["address"] != address or term["state"] != "live":
            raise ValueError("Profile terminal no longer live.")
        with ledger(mailbox=True) as store:
            for attempt in range(50):
                try:
                    with store.lock("wake"):
                        claim(store.db, token, term)
                    break
                except Failure as err:
                    if err.kind != "busy" or attempt == 49:
                        raise
                    time.sleep(.1)
    except (Failure, sqlite3.Error) as err:
        raise ValueError(f"Profile binding failed. {err}") from err
    os.execvp(argv[0], argv)
