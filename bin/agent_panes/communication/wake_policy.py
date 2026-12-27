"""Transactional, opt-in wake routes and per-request decisions."""
from datetime import datetime, timezone
import re
import time

from agent_panes.communication.teams import identity
from agent_panes.shared.errors import Failure, require
from agent_panes.storage.task_store import now


def quiet_now(span):
    if not span:
        return False
    start, end = span.split("-")
    clock = time.strftime("%H:%M")
    return start <= clock < end if start < end else clock >= start or clock < end


def reset(db, name, reason="binding_changed"):
    subscriptions = db.execute("DELETE FROM result_wakes WHERE requester=?", (name,)).rowcount
    db.execute("DELETE FROM wake_routes WHERE name=?", (name,))
    notices = db.execute("""UPDATE wakes SET state='cancelled',updated_ms=?,detail=? WHERE recipient=?
                  AND state IN ('pending','queued','scheduled')""", (now(), reason, name)).rowcount
    return notices, subscriptions


def configure(db, p):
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
    allow = p.get("allow_results", False)
    require(type(allow) is bool and not (allow and mode == "manual"),
            "Result wakes require an approval or auto route and boolean allow_results.")
    previous = db.execute("SELECT mode,sender,allow_results FROM wake_routes WHERE name=?", (name,)).fetchone()
    cancelled = subscriptions = 0
    if previous and tuple(previous)[:2] != (mode, sender):
        cancelled, subscriptions = reset(db, name, "route_changed")
    elif previous and previous["allow_results"] and not allow:
        subscriptions = db.execute("DELETE FROM result_wakes WHERE requester=?", (name,)).rowcount
        cancelled = db.execute("""UPDATE wakes SET state='cancelled',updated_ms=?,detail='route_changed'
            WHERE recipient=? AND state='queued' AND message_id IN
            (SELECT message_id FROM messages WHERE recipient=? AND kind='result')""",
            (now(), name, name)).rowcount
    db.execute("""INSERT OR REPLACE INTO wake_routes(name,mode,sender,quiet,daily,allow_results)
                  VALUES (?,?,?,?,?,?)""", (name, mode, sender, quiet, daily, allow))
    return dict(name=name, mode=mode, sender=sender, quiet=quiet, daily=daily, allow_results=allow,
                cancelled=cancelled, cancelled_subscriptions=subscriptions)


def enqueue(db, mid, sender, recipient):
    route = db.execute("SELECT * FROM wake_routes WHERE name=?", (recipient,)).fetchone()
    if not route or route["mode"] == "manual":
        return
    state = "queued" if route["mode"] == "auto" and sender == route["sender"] else "pending"
    db.execute("""INSERT INTO wakes SELECT ?,name,address,created_ms,?,?,NULL,NULL
                  FROM identities WHERE name=? AND address IS NOT NULL""", (mid, state, now(), recipient))


def expect_result(db, request):
    """Pin explicit consent to this request and the current requesting terminal."""
    saved = db.execute("""INSERT INTO result_wakes
        SELECT ?,i.name,?,i.address,i.created_ms FROM identities i
        JOIN wake_routes r ON r.name=i.name
        WHERE i.name=? AND i.address IS NOT NULL AND r.allow_results=1 AND r.mode!='manual'""",
        (request["message_id"], request["recipient"], request["sender"]))
    require(saved.rowcount, "Use a bound requester with hr wake set NAME approval --allow-results.")


def result_arrived(db, request_id, result_id):
    """Consume the reservation in the transaction that stored the final result."""
    db.execute("""INSERT INTO wakes
        SELECT ?,p.requester,p.address,p.created_ms,'queued',?,NULL,NULL
        FROM result_wakes p JOIN identities i ON i.name=p.requester
        JOIN wake_routes r ON r.name=i.name
        WHERE p.request_id=? AND i.address=p.address AND i.created_ms=p.created_ms
        AND r.allow_results=1 AND r.mode!='manual'""", (result_id, now(), request_id))
    db.execute("DELETE FROM result_wakes WHERE request_id=?", (request_id,))


def utc_stamp():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def schedule(db, mid, when):
    """Only queued decisions can be delayed. Never upgrade pending approval."""
    require(isinstance(when, str), "Expected an ISO 8601 timestamp with timezone.")
    try:
        stamp = datetime.fromisoformat(when.removesuffix("Z") + ("+00:00" if when.endswith("Z") else ""))
        if stamp.tzinfo is None:
            raise ValueError
        deadline = stamp.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, OverflowError):
        raise Failure("invalid_request", "Expected ISO 8601 with timezone, e.g. 2030-01-02T03:04:05Z.") from None
    require(deadline > utc_stamp(), "Choose a future wake time.")
    changed = db.execute("""UPDATE wakes SET state='scheduled',detail=?,updated_ms=?
                            WHERE message_id=? AND state='queued'""", (deadline, now(), mid))
    require(changed.rowcount, "Delayed requests need an automatic route trusting the sender. "
            "For approval routes, use hr wake approve ID --not-before TIME.")
    return dict(message_id=mid, state="scheduled", not_before=deadline)


def promote_due(db):
    # Scheduled rows store a canonical UTC deadline in detail until promotion.
    # Older dispatchers select only queued rows and cannot deliver them early.
    db.execute("""UPDATE wakes SET state='queued',detail=NULL,updated_ms=?
                  WHERE state='scheduled' AND detail<=?""", (now(), utc_stamp()))


def manage(db, action, p):
    if action == "set":
        return configure(db, p)
    if action == "list":
        return [dict(row, allow_results=bool(dict(row).get("allow_results")))
                for row in db.execute("SELECT * FROM wake_routes ORDER BY name")]
    if action == "history":
        return [dict(row) for row in db.execute("""SELECT w.*,m.sender,m.kind,m.parent_id FROM wakes w JOIN messages m
                USING(message_id) ORDER BY w.updated_ms DESC,w.rowid DESC LIMIT 200""")]
    mid = p["message_id"]
    require(isinstance(mid, str), "Invalid message ID.")
    state = "queued" if action == "approve" else "cancelled"
    row = db.execute("SELECT state FROM wakes WHERE message_id=?", (mid,)).fetchone()
    require(row and (row[0] == "pending" or (action == "cancel" and row[0] in ("queued", "scheduled"))),
            "Check wake history for pending requests.")
    detail = "operator_cancelled" if action == "cancel" else None
    db.execute("UPDATE wakes SET state=?,updated_ms=?,detail=? WHERE message_id=?", (state, now(), detail, mid))
    if action == "approve" and "not_before" in p:
        return schedule(db, mid, p["not_before"])
    return dict(message_id=mid, state=state)
