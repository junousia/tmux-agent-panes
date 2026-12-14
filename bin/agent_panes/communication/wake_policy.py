"""Transactional, opt-in wake routes and per-request decisions."""
import re
import time

from agent_panes.shared.errors import require
from agent_panes.storage.task_store import now


def install(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS wake_routes (
            name TEXT PRIMARY KEY, mode TEXT, sender TEXT, quiet TEXT, daily INTEGER);
        CREATE TABLE IF NOT EXISTS wakes (
            message_id TEXT PRIMARY KEY, recipient TEXT, address TEXT, created_ms INTEGER,
            state TEXT, updated_ms INTEGER, attempted_ms INTEGER, detail TEXT);
        CREATE INDEX IF NOT EXISTS wake_state ON wakes(state,recipient);
        CREATE INDEX IF NOT EXISTS wake_usage ON wakes(recipient,attempted_ms);
    """)


def quiet_now(span):
    if not span:
        return False
    start, end = span.split("-")
    clock = time.strftime("%H:%M")
    return start <= clock < end if start < end else clock >= start or clock < end


def reset(db, name):
    db.execute("DELETE FROM wake_routes WHERE name=?", (name,))
    db.execute("""UPDATE wakes SET state='cancelled',updated_ms=? WHERE recipient=?
                  AND state IN ('pending','queued')""", (now(), name))


def configure(db, p):
    from agent_panes.communication.mailbox import identity
    name, mode = p["name"], p["mode"]
    require(isinstance(name, str) and identity(db, name)["address"], "Bind the recipient first.")
    require(mode in ("manual", "approval", "auto"), "Choose manual, approval or auto.")
    daily, quiet, sender = p.get("daily", 8), p.get("quiet"), p.get("sender")
    require(type(daily) is int and 1 <= daily <= 1000, "Daily limit must be 1 to 1000.")
    if quiet is not None:
        clock = r"(?:[01][0-9]|2[0-3]):[0-5][0-9]"
        require(isinstance(quiet, str) and re.fullmatch(clock + "-" + clock, quiet)
                and quiet[:5] != quiet[6:], "Expected local HH:MM-HH:MM with distinct times.")
    if mode == "auto":
        require(isinstance(sender, str), "Auto requires a trusted --sender.")
        identity(db, sender)
        routes = dict(db.execute("SELECT name,sender FROM wake_routes WHERE mode='auto'"))
        cursor = sender
        while cursor:
            require(cursor != name, "Automatic wake cycle.")
            cursor = routes.get(cursor)
    else:
        require(sender is None, "Sender applies only to auto.")
    reset(db, name)
    db.execute("INSERT INTO wake_routes VALUES (?,?,?,?,?)", (name, mode, sender, quiet, daily))
    return dict(name=name, mode=mode, sender=sender, quiet=quiet, daily=daily)


def enqueue(db, mid, sender, recipient):
    route = db.execute("SELECT * FROM wake_routes WHERE name=?", (recipient,)).fetchone()
    if not route or route["mode"] == "manual":
        return
    state = "queued" if route["mode"] == "auto" and sender == route["sender"] else "pending"
    db.execute("""INSERT INTO wakes SELECT ?,name,address,created_ms,?,?,NULL,NULL
                  FROM identities WHERE name=? AND address IS NOT NULL""", (mid, state, now(), recipient))


def manage(db, action, p):
    if action == "set":
        return configure(db, p)
    if action == "list":
        return [dict(row) for row in db.execute("SELECT * FROM wake_routes ORDER BY name")]
    if action == "history":
        return [dict(row) for row in db.execute("""SELECT w.*,m.sender FROM wakes w JOIN messages m
                USING(message_id) ORDER BY w.updated_ms DESC,w.rowid DESC LIMIT 200""")]
    mid = p["message_id"]
    require(isinstance(mid, str), "Invalid message ID.")
    state = "queued" if action == "approve" else "cancelled"
    row = db.execute("SELECT state FROM wakes WHERE message_id=?", (mid,)).fetchone()
    require(row and (row[0] == "pending" or (action == "cancel" and row[0] == "queued")),
            "Check wake history for pending requests.")
    db.execute("UPDATE wakes SET state=?,updated_ms=? WHERE message_id=?", (state, now(), mid))
    return dict(message_id=mid, state=state)
