"""Directed conversation links. Only request recipients can complete work."""
import json

from agent_panes.shared.errors import Conflict, Failure, require
from agent_panes.communication.teams import DEPTH


def encode(data):
    require(isinstance(data, dict), "Expected a JSON object for data.")
    try:
        raw = json.dumps(data, allow_nan=False, separators=(",", ":"))
    except (ValueError, TypeError, RecursionError):
        raise Failure("invalid_request", "Expected finite JSON data.") from None
    require(len(raw) <= 32768, "Encoded data exceeds 32 KiB.")
    return raw


def decode(row):
    result = dict(row)
    payload = result.pop("payload")
    result["data"] = json.loads(payload) if payload else None
    return result


def lookup(db, me, mid):
    row = db.execute("""SELECT * FROM messages WHERE message_id=?
                        AND (sender=? OR recipient=?)""", (mid, me, me)).fetchone()
    if not row:
        raise Failure("not_found", "Message unavailable.")
    return decode(row)


def outcome(db, parent):
    require(parent["kind"] == "request", "Expected a request ID.")
    row = db.execute("SELECT * FROM messages WHERE parent_id=? AND kind='result'",
                     (parent["message_id"],)).fetchone()
    return decode(row) if row else None


def receipt(db, parent, result):
    """Report observed events only. Never infer a read from a terminal state."""
    wake = db.execute("SELECT state, updated_ms FROM wakes WHERE message_id=?",
                      (parent["message_id"],)).fetchone()
    if result:
        followup = db.execute("SELECT state FROM wakes WHERE message_id=?", (result["message_id"],)).fetchone()
        result_wake = followup[0] if followup else None
    elif db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='result_wakes'").fetchone():
        reserved = db.execute("SELECT 1 FROM result_wakes WHERE request_id=?", (parent["message_id"],)).fetchone()
        result_wake = "awaiting_result" if reserved else None
    else:
        result_wake = None
    return dict(saved_ms=parent["sent_ms"], result_wake_state=result_wake,
                wake_state=wake["state"] if wake else None,
                submitted_ms=wake["updated_ms"] if wake and wake["state"] == "submitted" else None,
                acknowledged_ms=parent["read_ms"],
                result_ms=result["sent_ms"] if result else None)


def handle(db, me, action, p, deliver):
    if action == "request":
        return deliver(db, me, p["to"], p["text"], "request", payload=encode(p.get("data", {})))
    parent = lookup(db, me, p["message_id"])
    if action == "delegate":
        require(parent["kind"] == "request", "Delegate a request ID, not a note, reply or result.")
        require(parent["recipient"] == me, "Only the recipient can delegate this request.")
        require(parent["depth"] < DEPTH, f"Delegation depth limit of {DEPTH} reached.")
        ancestor = parent
        while ancestor:
            require(not outcome(db, ancestor), "Request already closed.")
            require(p["to"] not in (ancestor["sender"], ancestor["recipient"]), "Delegation cycle.")
            ancestor = db.execute("SELECT * FROM messages WHERE message_id=?", (ancestor["parent_id"],)).fetchone()
        return deliver(db, me, p["to"], p["text"], "request", parent,
                       encode(p.get("data", {})), parent["depth"] + 1)
    if action == "forward":
        require(parent["kind"] == "request" and parent["sender"] == me and parent["parent_id"],
                "Expected a delegated child request you sent.")
        result = outcome(db, parent)
        require(result, "Child request has no result.")
        return handle(db, me, "result", dict(message_id=parent["parent_id"], text=result["text"],
                      status=result["data"]["status"], data=result["data"]["output"]), deliver)
    if action == "thread":
        return [decode(r) for r in db.execute("""SELECT * FROM messages WHERE thread_id=?
                     AND (sender=? OR recipient=?) ORDER BY rowid""", (parent["thread_id"], me, me))]
    if action == "status":
        result = outcome(db, parent)
        return dict(request=parent, state=result["data"]["status"] if result else "open",
                    result=result, receipt=receipt(db, parent, result))
    require(parent["recipient"] == me, "Only the recipient can respond.")
    if action == "reply":
        return deliver(db, me, parent["sender"], p["text"], "reply", parent, depth=parent["depth"])
    require(p["status"] in ("done", "failed", "declined"), "Choose done, failed or declined.")
    if outcome(db, parent):
        raise Conflict("This request already has a result.")
    require(isinstance(p.get("data", {}), dict), "Expected a JSON object for data.")
    payload = encode(dict(status=p["status"], output=p.get("data", {})))
    return deliver(db, me, parent["sender"], p["text"], "result", parent, payload, parent["depth"])


def participating(db, alias, limit):
    """Show the last exchange involving this mailbox, even deep in a thread."""
    rows = db.execute("""SELECT m.message_id,m.thread_id,m.sender,m.recipient,m.text,
                               m.sent_ms AS updated,s.unread
        FROM (SELECT thread_id,max(rowid) AS last,
                     sum(recipient=? AND read_ms IS NULL) AS unread
              FROM messages WHERE sender=? OR recipient=?
              GROUP BY thread_id ORDER BY last DESC LIMIT ?) s
        JOIN messages m ON m.rowid=s.last ORDER BY s.last DESC""",
        (alias, alias, alias, limit))
    return [dict(row) for row in rows]


def overview(db, limit):
    rows = db.execute("""SELECT root.*, summary.entries, summary.updated, result.payload AS final
        FROM (SELECT thread_id,count(*) AS entries,max(sent_ms) AS updated,max(rowid) AS last
              FROM messages GROUP BY thread_id ORDER BY last DESC LIMIT ?) summary
        JOIN messages root ON root.message_id=summary.thread_id
        LEFT JOIN messages result ON result.parent_id=root.message_id AND result.kind='result'
        ORDER BY summary.last DESC""", (limit,))
    result = []
    for row in rows:
        item = decode(row)
        final = item.pop("final")
        item["state"] = (json.loads(final)["status"] if final else
                         "open" if item["kind"] == "request" else item["kind"])
        result.append(item)
    return result
