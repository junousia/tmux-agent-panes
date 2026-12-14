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
from agent_panes.api.headless import execute, Failure
from agent_panes.storage.task_store import ledger, now


def prepare(profile, argv):
    if os.environ.get("HC_TERMINAL_ID"):
        raise ValueError("Launch profiles from an operator shell outside Core.")
    name = profile["name"]
    token = secrets.token_hex(24)
    membership = {key: profile[key] for key in ("name", "team", "role", "daily")}
    try:
        with ledger(mailbox=True) as store:
            db = store.db
            mailbox.install(db)
            with db:
                db.execute("""CREATE TABLE IF NOT EXISTS profile_launches (
                    token TEXT PRIMARY KEY, name TEXT UNIQUE, membership TEXT, expires INTEGER)""")
                db.execute("DELETE FROM profile_launches WHERE expires<=?", (now(),))
                if db.execute("SELECT 1 FROM identities WHERE name=? AND address IS NOT NULL", (name,)).fetchone():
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
