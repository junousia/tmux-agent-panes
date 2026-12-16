"""Plan changes before Core lookup, then recompute and commit with mailbox delivery."""
import hashlib
import json

from agent_panes.agents import directory
from agent_panes.automation.watchers.config import SEVERITIES
from agent_panes.communication import conversations, mailbox
from agent_panes.shared.errors import Failure
from agent_panes.storage.task_store import now

DAY = 86400000


def record(db, rule, stamp, result):
    name = rule["name"]
    summary = json.dumps(result)
    db.execute("UPDATE watcher_jobs SET last_ms=?, result=? WHERE name=?", (stamp, summary, name))
    db.execute("INSERT INTO watcher_history VALUES (?,?,?,?,?)",
               (name, stamp, result["state"], result.get("sent", 0), summary))
    db.execute("DELETE FROM watcher_history WHERE name=? AND stamp<?", (name, stamp - 30 * DAY))


def plan(db, rule, items, stamp):
    name = rule["name"]
    used = db.execute("SELECT coalesce(sum(sent),0) FROM watcher_history WHERE name=? AND stamp>=?",
                      (name, stamp // DAY * DAY)).fetchone()[0]
    pending, updates = [], []
    counts = dict(suppressed=0, limited=0, resolved=0)
    threshold = SEVERITIES.index(rule.get("min_severity", "info"))
    for event in items:
        key = hashlib.sha256(event[rule["deduplicate"]].encode()).hexdigest()
        row = db.execute("SELECT * FROM watcher_events WHERE name=? AND fingerprint=?", (name, key)).fetchone()
        active = row and row["active"]
        level = SEVERITIES.index(event.get("severity", "info"))
        if event.get("status") == "resolved":
            if not active:
                counts["suppressed"] += 1
                continue
            counts["resolved"] += 1
            updates.append((name, key, row["severity"], 0, row["delivered"]))
            if not rule["notify_resolved"]:
                continue
            reason = "resolved"
        else:
            rising = row and level > row["severity"]
            if level < threshold or (row and not rising and
                    (active or stamp - row["delivered"] < rule["cooldown"] * 1000)):
                counts["suppressed"] += 1
                continue
            reason = "escalated" if active else "new"
        if used + len(pending) >= rule["daily_limit"]:
            counts["limited"] += 1
            continue
        pending.append((reason, event))
        if reason != "resolved":
            updates.append((name, key, level, 1, stamp))
    return pending, updates, counts


def select(db, rule, live, definitions):
    team = rule.get("team")
    if "skill" in rule:
        rows = directory.entries(db, definitions, live, mailbox.OPERATOR, team)
        return directory.select(rows, mailbox.OPERATOR, {"skill": rule["skill"], "idle": True})["alias"]
    name = rule["recipient"]
    target = mailbox.identity(db, name)
    mailbox.permit(target["role"] != "observer" and (not team or team == target["team"]))
    if (target["address"], target["created_ms"]) not in live:
        raise Failure("stale_target", "Recipient is offline or the binding is stale.")
    pin = json.dumps([name, target["team"], target["address"], target["created_ms"]])
    saved = db.execute("SELECT target FROM watcher_jobs WHERE name=?", (rule["name"],)).fetchone()
    if saved and saved[0] and saved[0] != pin:
        raise Failure("stale_target", "Binding changed. Review the recipient and use hr watcher retarget.")
    db.execute("UPDATE watcher_jobs SET target=? WHERE name=?", (pin, rule["name"]))
    return name


async def deliver(db, rule, items, execute, dry):
    live = definitions = problem = None
    if plan(db, rule, items, now())[0]:
        try:
            live = directory.snapshot(await execute("list", {}), workspaces=False)
            if "skill" in rule:
                definitions = directory.definitions()
        except Failure as error:
            if not dry:
                raise
            problem = error
    with db:
        db.execute("BEGIN IMMEDIATE")
        stamp = now()
        pending, updates, counts = plan(db, rule, items, stamp)
        result = dict(name=rule["name"], state="quiet", received=len(items), sent=0, **counts)
        if pending:
            try:
                if problem:
                    raise problem
                if live is None:
                    raise Failure("busy", "Delivery window changed. Retry the check.")
                recipient = select(db, rule, live, definitions)
                result["recipient"] = recipient
            except Failure as error:
                if not dry:
                    raise
                result["routing_error"] = dict(kind=error.kind, message=str(error))
            result["state"] = "preview" if dry else "delivered"
        if dry:
            db.rollback()
            return dict(result, dry_run=True, preview=[dict(reason=k, event=v) for k,v in pending])
        receipts = []
        for reason, event in pending:
            data = dict(source="watcher", watcher=rule["name"], reason=reason, event=event)
            request = mailbox.deliver(db, mailbox.OPERATOR, recipient, rule["instruction"], "request",
                                      payload=conversations.encode(data), wake=rule["wake"])
            receipts.append(request["message_id"])
        if receipts:
            result.update(sent=len(receipts), message_ids=receipts)
        db.executemany("INSERT OR REPLACE INTO watcher_events VALUES (?,?,?,?,?)", updates)
        record(db, rule, stamp, result)
        return result
