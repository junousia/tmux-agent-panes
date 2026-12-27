"""Operator-run dispatcher. Never replay a possibly submitted notification."""
import os
import sqlite3

from agent_panes.automation import guard
from agent_panes.communication import mailbox, wake_notice, wake_policy
from agent_panes.shared.errors import Failure
from agent_panes.storage.task_store import ledger, now


def record(db, mid, state, detail=None, attempt=False):
    stamp = now()
    with db:
        db.execute("""UPDATE wakes SET state=?,detail=?,updated_ms=?,
                      attempted_ms=coalesce(?,attempted_ms) WHERE message_id=?""",
                   (state, detail, stamp, stamp if attempt else None, mid))
    return state


def current(db, mid):
    return db.execute("""SELECT 1 FROM messages m WHERE m.message_id=? AND m.read_ms IS NULL
        AND NOT EXISTS (SELECT 1 FROM messages r WHERE r.parent_id=m.message_id AND r.kind='result')""",
                      (mid,)).fetchone()


async def attempt(db, row, execute, live):
    mid, address = row["message_id"], row["address"]
    request_id = row["parent_id"] if row["kind"] == "result" else None
    if not current(db, mid):
        return record(db, mid, "cancelled", "read_or_completed")
    def defer(reason, detail=None):
        detail = detail or reason
        if row["detail"] != detail:
            with db:
                db.execute("""UPDATE wakes SET detail=?,updated_ms=?
                              WHERE message_id=? AND state='queued'""", (detail, now(), mid))
        return reason

    if wake_policy.quiet_now(row["quiet"]):
        return defer("quiet")
    start = now() // guard.DAY * guard.DAY
    used = db.execute("SELECT count(*) FROM wakes WHERE recipient=? AND attempted_ms>=?",
                      (row["recipient"], start)).fetchone()[0]
    if used >= row["daily"]:
        return defer("daily_limit")
    try:
        term = await live(address) if live else None
        if term is None:
            # Core omits finished terminals from its live snapshot. An omission
            # alone cannot establish exit or a change of identity.
            term = await execute("get", dict(address=address))
        if term["address"] != address or term["created_ms"] != row["created_ms"]:
            return record(db, mid, "cancelled", "stale_target")
        if term["state"] != "live":
            detail = "target_exited" if term["state"] == "finished" else "stale_target"
            return record(db, mid, "cancelled", detail)
        done = term.get("status") == "done"
        if done:
            if not wake_notice.enabled():
                return defer("waiting", "waiting_done")
            if not wake_notice.matches(term):
                return defer("waiting", "unverified_foreground")
        elif not term["can_send"]:
            return defer("waiting", "waiting_blocked" if term.get("status") == "blocked" else None)
        root = guard.root_for(term["cwd"])
    except Failure as err:
        return defer(err.kind)
    if not current(db, mid):
        return record(db, mid, "cancelled", "read_or_completed")
    record(db, mid, "sending", attempt=True)
    denial = guard.reserve_wake(root, mid)
    if denial:
        return record(db, mid, "blocked", denial)
    try:
        if done:
            await wake_notice.submit_done(term, mid, request_id)
        else:
            await execute("send", dict(address=address, created_ms=row["created_ms"],
                                       text=wake_notice.text(mid, request_id)))
    except Failure as err:
        if err.kind == "unconfirmed":
            return record(db, mid, "uncertain", err.kind)
        if err.kind in ("busy", "not_idle", "changed_agent"):
            return record(db, mid, "queued", err.kind)
        return record(db, mid, "failed", err.kind)
    return record(db, mid, "submitted", "unguarded_done" if done else None)


async def dispatch(action, params, execute):
    mailbox.permit(not os.environ.get("HC_TERMINAL_ID"), "Wake controls require an operator shell.")
    try:
        if action in ("list", "history"):
            with ledger(mailbox=True, readonly=True) as store:
                return wake_policy.manage(store.db, action, params)
        with ledger(mailbox=True) as store:
            db = store.db
            with store.lock("wake"):
                with db:
                    db.execute("UPDATE wakes SET state='uncertain',detail='interrupted',updated_ms=? WHERE state='sending'", (now(),))
                    if action != "tick":
                        return wake_policy.manage(db, action, params)
                    wake_policy.promote_due(db)
                rows = db.execute("""SELECT w.*,r.quiet,r.daily,m.kind,m.parent_id FROM wakes w
                    JOIN messages m USING(message_id)
                    JOIN wake_routes r ON r.name=w.recipient
                    JOIN identities i ON i.name=w.recipient AND i.address=w.address AND i.created_ms=w.created_ms
                    WHERE w.rowid IN (SELECT min(rowid) FROM wakes WHERE state='queued' GROUP BY recipient)
                    ORDER BY w.rowid""").fetchall()
                # Lazy sampling keeps empty, quiet and budget-limited queues offline.
                snapshot = None
                failure = None

                async def lookup(address):
                    nonlocal snapshot, failure
                    if failure:
                        raise failure
                    if snapshot is None:
                        try:
                            snapshot = {term["address"]: term for term in await execute("list", {})}
                        except Failure as err:
                            failure = err
                            raise
                    return snapshot.get(address)

                results = []
                for row in rows:
                    state = await attempt(db, row, execute, lookup if len(rows) > 1 else None)
                    results.append(dict(message_id=row["message_id"], state=state))
                return results
    except sqlite3.Error as error:
        raise Failure("unavailable", "Wake storage failed. Check wake history.") from error
