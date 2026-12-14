"""Local durable mail. No terminal injection, implicit reads or automatic execution."""
from contextvars import ContextVar
import os
import re
import sqlite3
import uuid
from contextlib import nullcontext

from agent_panes.communication import conversations
from agent_panes.communication import teams
from agent_panes.communication import wake_policy
from agent_panes.api import team_api
from agent_panes.shared.errors import Failure, require
from agent_panes.storage.task_store import ledger, now

OPERATOR = "operator"
EXPECTED = ContextVar("expected_mailbox", default=None)


def install(db):
    wake_policy.install(db)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS identities (
            name TEXT PRIMARY KEY, address TEXT UNIQUE, created_ms INTEGER);
        INSERT OR IGNORE INTO identities(name) VALUES ('operator');
        CREATE TABLE IF NOT EXISTS memberships (
            name TEXT PRIMARY KEY, team TEXT, role TEXT, daily INTEGER);
        CREATE TABLE IF NOT EXISTS messages (
            message_id TEXT PRIMARY KEY, thread_id TEXT, parent_id TEXT,
            sender TEXT, recipient TEXT, kind TEXT, text TEXT, payload TEXT,
            depth INTEGER, sent_ms INTEGER, read_ms INTEGER);
        CREATE INDEX IF NOT EXISTS inbox ON messages(recipient,sent_ms);
        CREATE INDEX IF NOT EXISTS sent ON messages(sender,sent_ms);
        CREATE INDEX IF NOT EXISTS replies ON messages(parent_id);
        CREATE INDEX IF NOT EXISTS thread ON messages(thread_id);
    """)


def permit(condition, reason="Permission denied for this mailbox."):
    if not condition:
        raise Failure("forbidden", reason)


def identity(db, name):
    row = db.execute("SELECT * FROM identities WHERE name=?", (name,)).fetchone()
    if not row:
        raise Failure("not_found", "Unknown mailbox.")
    return dict(row, **teams.profile(db, name))


def actor(db, terminal):
    if terminal is None:
        return OPERATOR
    row = db.execute("SELECT name FROM identities WHERE address=? AND created_ms=?",
                     (terminal["address"], terminal["created_ms"])).fetchone()
    permit(row, "Operator must bind this Core terminal before it can use mail.")
    return row[0]


def validate(p):
    for key in ("name", "to", "message_id", "team"):
        if key in p:
            require(isinstance(p[key], str) and re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", p[key]),
                    f"Invalid {key}. Use lowercase letters, digits, dot, dash or underscore.")
    if "text" in p:
        text = p["text"]
        require(isinstance(text, str) and text.strip() and len(text) <= 16000
                and all(c.isprintable() or c in "\n\t" for c in text), "Invalid message text.")
    limit = p.get("limit", 50)
    require(type(limit) is int and 1 <= limit <= 500, "Expected limit 1 to 500.")
    require(type(p.get("unread", False)) is bool, "Expected boolean unread.")


def bind(db, action, p, terminal):
    name = p["name"]
    permit(name != OPERATOR)
    if action == "unbind":
        identity(db, name)
        wake_policy.reset(db, name)
        for row in db.execute("SELECT name FROM wake_routes WHERE sender=?", (name,)).fetchall():
            wake_policy.reset(db, row[0])
        db.execute("UPDATE identities SET address=NULL,created_ms=NULL WHERE name=?", (name,))
    else:
        if p.get("created_ms", terminal["created_ms"]) != terminal["created_ms"]:
            raise Failure("stale_target", "Creation stamp changed.")
        db.execute("INSERT OR IGNORE INTO identities(name) VALUES (?)", (name,))
        if identity(db, name)["address"]:
            raise Failure("busy", "Unbind this mailbox before transferring its history.")
        try:
            db.execute("UPDATE identities SET address=?,created_ms=? WHERE name=?",
                       (terminal["address"], terminal["created_ms"], name))
        except sqlite3.IntegrityError:
            raise Failure("busy", "Terminal already has a mailbox.") from None
    return identity(db, name)


def deliver(db, sender, recipient, text, kind="note", parent=None, payload=None, depth=0):
    identity(db, recipient)
    require(sender != recipient, "Choose another mailbox.")
    teams.authorize(db, sender, recipient, kind, depth)
    mid = uuid.uuid4().hex
    db.execute("INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?,?,NULL)",
               (mid, parent["thread_id"] if parent else mid, parent["message_id"] if parent else None,
                sender, recipient, kind, text, payload, depth, now()))
    if kind == "request":
        wake_policy.enqueue(db, mid, sender, recipient)
    return conversations.decode(db.execute("SELECT * FROM messages WHERE message_id=?", (mid,)).fetchone())


def operate(db, me, action, p):
    if action in ("overview", "inspect"):
        permit(me == OPERATOR)
        if action == "overview":
            return conversations.overview(db, p.get("limit", 50))
        return [conversations.decode(row) for row in db.execute(
            """SELECT m.*,w.state AS wake_state FROM messages m LEFT JOIN wakes w USING(message_id)
               WHERE thread_id=(SELECT thread_id FROM messages WHERE message_id=?) ORDER BY m.rowid""",
            (p["message_id"],))]
    if action == "team":
        permit(me == OPERATOR and p["name"] != OPERATOR)
        identity(db, p["name"])
        return teams.assign(db, p)
    if action == "broadcast":
        return teams.broadcast(db, me, p, deliver)
    if action == "whoami":
        return identity(db, me)
    if action == "list":
        return [identity(db, row[0]) for row in db.execute("SELECT name FROM identities ORDER BY name")]
    if action == "send":
        return deliver(db, me, p["to"], p["text"])
    if action == "ack":
        cursor = db.execute("""UPDATE messages SET read_ms=coalesce(read_ms,?)
                               WHERE recipient=? AND message_id=?""", (now(), me, p["message_id"]))
        permit(cursor.rowcount)
        return dict(message_id=p["message_id"], acknowledged=True)
    if action not in ("inbox", "sent"):
        return conversations.handle(db, me, action, p, deliver)
    field = "recipient" if action == "inbox" else "sender"
    unread = " AND read_ms IS NULL" if p.get("unread") else ""
    return [conversations.decode(r) for r in db.execute(f"SELECT * FROM messages WHERE {field}=?{unread} ORDER BY rowid DESC LIMIT ?",
                                        (me, p.get("limit", 50)))]


async def dispatch(action, p, execute):
    validate({k: v for k, v in p.items() if k != "text"} if action in team_api.METHODS else p)
    caller = os.environ.get("HC_TERMINAL_ID")
    if action in ("bind", "unbind"):
        permit(not caller, "Bind mailboxes from an operator shell outside Core.")
    address = p.get("address") or caller
    terminal = None
    if address:
        terminal = await execute("get", dict(address=address))
        if terminal["state"] != "live" or terminal["address"] != address:
            raise Failure("stale_target", "Expected a live local terminal.")
    location = team_api.scope(terminal) if action in team_api.METHODS else None
    try:
        with ledger(mailbox=True) as store:
            db = store.db
            install(db)
            with (store.lock("wake") if action in ("bind", "unbind", "team") else nullcontext()), db:
                db.execute("BEGIN IMMEDIATE")
                me = OPERATOR if action in ("bind", "unbind") else actor(db, terminal)
                if EXPECTED.get() is not None:
                    permit(EXPECTED.get() == me, "MCP mailbox does not match the caller.")
                if action in ("bind", "unbind"):
                    return bind(db, action, p, terminal)
                if location:
                    return team_api.operate(db, me, action, p, location)
                return operate(db, me, action, p)
    except sqlite3.Error as error:
        raise Failure("unavailable", "Mailbox storage unavailable.") from error
