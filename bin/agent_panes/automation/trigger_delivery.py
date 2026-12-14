"""Reserve a trigger occurrence before dispatching its side effects."""
import hashlib
import json

from agent_panes.communication import mailbox
from agent_panes.shared.errors import Failure
from agent_panes.storage.task_store import ledger, now

DAY = 86400000


def reserve(db, rule, context):
    rid = rule["trigger_id"]
    raw = json.dumps(context, sort_keys=True)
    key = hashlib.sha256((rid + raw).encode()).hexdigest()
    stamp = now()
    with db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM triggers WHERE id=?", (rid,)).fetchone():
            return None
        used = db.execute("""SELECT count(*) FROM deliveries WHERE trigger_id=? AND observed_ms>=?
                             AND state!='limited'""", (rid, stamp // DAY * DAY)).fetchone()[0]
        state = "limited" if used >= rule["daily"] else "uncertain"
        if not db.execute("INSERT OR IGNORE INTO deliveries VALUES (?,?,?,?,?,?,NULL)",
                          (key, rid, rule["event"], stamp, raw, state)).rowcount:
            return None
    return key, state


def request_review(rule, context):
    with ledger(mailbox=True) as mail:
        db = mail.db
        with db:
            db.execute("BEGIN IMMEDIATE")
            target = mailbox.identity(db, rule["to"])
            if [target["address"], target["created_ms"]] != rule["target"]:
                raise Failure("stale_target", "Mailbox binding changed.")
            text = {"ci.failed": "Investigate the failed CI checks.", "review.opened": "Review the new change.",
                    "review.comment": "Check the new review comments."}[rule["event"]]
            request = mailbox.operate(db, mailbox.OPERATOR, "request", dict(
                to=rule["to"], text=text, data=dict(context, event=rule["event"], source=rule["source"])))
            return request["message_id"]
