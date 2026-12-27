"""Local durable mail. No terminal injection, implicit reads or automatic execution."""
from contextvars import ContextVar
import re
import sqlite3
import uuid

from agent_panes.communication import conversations
from agent_panes.communication import teams
from agent_panes.communication import wake_policy
from agent_panes.communication.teams import identity
from agent_panes.shared.errors import Conflict, Failure, require
from agent_panes.storage.task_store import now

OPERATOR = "operator"
EXPECTED = ContextVar("expected_mailbox", default=None)


def permit(condition, reason="Permission denied for this mailbox."):
    if not condition:
        raise Failure("forbidden", reason)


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
        require(isinstance(text, str) and text.strip(), "Message text cannot be empty.")
        require(len(text) <= 16000, "Message exceeds 16,000 characters.")
        require(all(c.isprintable() or c in "\n\t" for c in text), "Message contains unsupported control characters.")
    limit = p.get("limit", 50)
    require(type(limit) is int and 1 <= limit <= 500, "Expected limit 1 to 500.")
    require(type(p.get("unread", False)) is bool, "Expected boolean unread.")


def bind(db, action, p, terminal):
    name = p["name"]
    permit(name != OPERATOR)
    if action == "unbind":
        identity(db, name)
        wake_policy.reset(db, name)
        db.execute("DELETE FROM result_wakes WHERE responder=?", (name,))
        for row in db.execute("SELECT name FROM wake_routes WHERE sender=?", (name,)).fetchall():
            wake_policy.reset(db, row[0])
        db.execute("UPDATE identities SET address=NULL,created_ms=NULL WHERE name=?", (name,))
    else:
        if p.get("created_ms", terminal["created_ms"]) != terminal["created_ms"]:
            raise Failure("stale_target", "Creation stamp changed.")
        db.execute("INSERT OR IGNORE INTO identities(name) VALUES (?)", (name,))
        if identity(db, name)["address"]:
            raise Conflict("Unbind this mailbox before transferring its history.")
        try:
            db.execute("UPDATE identities SET address=?,created_ms=? WHERE name=?",
                       (terminal["address"], terminal["created_ms"], name))
        except sqlite3.IntegrityError:
            raise Conflict("Terminal already has a mailbox.") from None
    return identity(db, name)


def deliver(db, sender, recipient, text, kind="note", parent=None, payload=None, depth=0, *, wake=True):
    identity(db, recipient)
    require(sender != recipient, "Choose another mailbox.")
    teams.authorize(db, sender, recipient, kind, depth)
    mid = uuid.uuid4().hex
    db.execute("INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?,?,NULL)",
               (mid, parent["thread_id"] if parent else mid, parent["message_id"] if parent else None,
                sender, recipient, kind, text, payload, depth, now()))
    if kind == "request" and wake:
        wake_policy.enqueue(db, mid, sender, recipient)
    elif kind == "result":
        wake_policy.result_arrived(db, parent["message_id"], mid)
    return conversations.decode(db.execute("SELECT * FROM messages WHERE message_id=?", (mid,)).fetchone())


def operate(db, me, action, p):
    if action in ("overview", "inspect"):
        permit(me == OPERATOR)
        if action == "overview":
            return conversations.overview(db, p.get("limit", 50))
        return [conversations.decode(row) for row in db.execute(
            """SELECT m.*,w.state AS wake_state,w.detail AS wake_detail FROM messages m LEFT JOIN wakes w USING(message_id)
               WHERE thread_id=(SELECT thread_id FROM messages WHERE message_id=?) ORDER BY m.rowid""",
            (p["message_id"],))]
    if action == "team":
        permit(me == OPERATOR and p["name"] != OPERATOR)
        identity(db, p["name"])
        return teams.assign(db, p)
    if action in ("request", "delegate"):
        require(type(p.get("wake_on_result", False)) is bool, "Expected boolean wake_on_result.")
        result = conversations.handle(db, me, action, p, deliver)
        if p.get("wake_on_result"):
            wake_policy.expect_result(db, result)
            result["wake_on_result"] = True
        if "wake_not_before" in p:
            result["wake"] = wake_policy.schedule(db, result["message_id"], p["wake_not_before"])
        return result
    if action == "broadcast":
        return teams.broadcast(db, me, p, deliver)
    if action == "whoami":
        return identity(db, me)
    if action == "list":
        bound = p.get("bound", False)
        require(type(bound) is bool, "Expected boolean bound.")
        rows = db.execute("SELECT name FROM identities WHERE NOT ? OR address IS NOT NULL ORDER BY name", (bound,))
        return [identity(db, row[0]) for row in rows]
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
