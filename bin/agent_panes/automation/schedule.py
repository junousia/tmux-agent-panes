"""One durable cursor per recurring task. All times stored as Unix milliseconds."""
from datetime import datetime, timedelta
import sqlite3
import re
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from agent_panes.shared.errors import Failure, require
from agent_panes.storage.task_store import ledger, now


def next_time(spec, after):
    if spec.get("every"):
        return after + spec["every"] * 1000
    zone = ZoneInfo(spec["zone"])
    hour, minute = map(int, spec["daily"].split(":"))
    day = datetime.fromtimestamp(after / 1000, zone).date()
    while True:
        local = datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone)
        stamp = int(local.timestamp() * 1000)
        # Skip nonexistent wall times and use only the first fold.
        if stamp > after and datetime.fromtimestamp(stamp / 1000, zone) == local:
            return stamp
        day += timedelta(days=1)


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS schedules (
        schedule_id TEXT PRIMARY KEY, task_id TEXT UNIQUE, every INTEGER, daily TEXT,
        zone TEXT, missed TEXT, next_ms INTEGER, enabled INTEGER, approval INTEGER,
        approved_ms INTEGER, last_result TEXT)""")


def listing(db):
    return [dict(r) for r in db.execute("SELECT * FROM schedules ORDER BY next_ms")]


def change(store, action, p):
    db = store.db
    if action == "create":
        store.tasks(p["task_id"])
        every, daily = p.get("every"), p.get("daily")
        require(("every" in p) != ("daily" in p), "Choose every or daily.")
        if "every" in p:
            require(type(every) is int and 1 <= every <= 31536000 and "zone" not in p,
                    "Expected interval seconds from 1 to 31536000 without zone.")
        else:
            require(isinstance(daily, str) and re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", daily),
                    "Expected HH:MM.")
        zone = p.get("zone", "UTC")
        require(isinstance(zone, str), "Expected IANA time zone.")
        try:
            ZoneInfo(zone)
        except (ValueError, ZoneInfoNotFoundError):
            raise Failure("invalid_request", "Unknown time zone.") from None
        missed = p.get("missed", "skip")
        require(missed in ("skip", "once") and type(p.get("approval", False)) is bool,
                "Expected skip or once and boolean approval.")
        sid = uuid.uuid4().hex
        due = next_time(dict(p, zone=zone), now())
        try:
            with db:
                db.execute("INSERT INTO schedules VALUES (?,?,?,?,?,?,?,1,?,NULL,NULL)",
                           (sid, p["task_id"], every, daily, zone, missed, due, p.get("approval", False)))
        except sqlite3.IntegrityError:
            raise Failure("busy", "This task already has a schedule.") from None
    else:
        sid = p["schedule_id"]
        row = next((s for s in listing(db) if s["schedule_id"] == sid), None)
        if not row:
            raise Failure("not_found", "Unknown schedule.")
        with db:
            if action == "approve":
                require(type(p["next_ms"]) is int and row["approval"] and row["enabled"]
                        and row["next_ms"] == p["next_ms"], "Check the pending occurrence.")
                db.execute("UPDATE schedules SET approved_ms=next_ms WHERE schedule_id=?", (sid,))
            elif action == "pause":
                db.execute("UPDATE schedules SET enabled=0, approved_ms=NULL WHERE schedule_id=?", (sid,))
            elif action == "resume":
                require(not row["enabled"], "Already enabled.")
                db.execute("UPDATE schedules SET enabled=1,next_ms=? WHERE schedule_id=?", (next_time(row, now()), sid))
            elif action == "remove":
                db.execute("DELETE FROM schedules WHERE schedule_id=?", (sid,))
                return row
    return next(s for s in listing(db) if s["schedule_id"] == sid)


async def tick(store, execute, limit):
    require(type(limit) is int and 1 <= limit <= 64, "Limit must be 1 to 64.")
    results = []
    stamp = now()
    due_rows = [s for s in listing(store.db) if s["enabled"] and s["next_ms"] <= stamp]
    if not due_rows:
        return []
    active = 0
    for tid, in store.db.execute("""SELECT DISTINCT task_id FROM runs WHERE key LIKE 'schedule.%'
                                    AND state IN ('starting','running','uncertain')""").fetchall():
        try:
            run = (await execute("task.status", dict(task_id=tid)))["run"]
            active += run["state"] in ("running", "uncertain")
        except Failure:
            active += 1
    for row in due_rows:
        due = row["next_ms"]
        sid = row["schedule_id"]
        following = next_time(row, due)
        if following <= stamp and row["missed"] == "skip":
            outcome = "skipped"
        elif row["approval"] and row["approved_ms"] != due:
            results.append(dict(schedule_id=sid, result="approval"))
            continue
        elif active >= limit:
            results.append(dict(schedule_id=sid, result="capacity"))
            continue
        else:
            try:
                run = await execute("task.run", dict(task_id=row["task_id"], key=f"schedule.{sid}.{due}"))
                outcome = run["state"]
                active += outcome in ("starting", "running", "uncertain")
            except Failure as err:
                outcome = err.kind
                active += outcome == "unconfirmed"
        if row["every"]:
            period = row["every"] * 1000
            following = due + ((stamp - due) // period + 1) * period
        else:
            following = next_time(row, stamp)
        with store.db:
            store.db.execute("""UPDATE schedules SET next_ms=?,approved_ms=NULL,last_result=?
                                WHERE schedule_id=?""", (following, outcome, sid))
        results.append(dict(schedule_id=sid, result=outcome))
    return results


async def dispatch(action, params, execute):
    try:
        with ledger() as store:
            install(store.db)
            if action == "list":
                return listing(store.db)
            with store.lock("scheduler"):
                if action == "tick":
                    return await tick(store, execute, params.get("limit", 2))
                return change(store, action, params)
    except sqlite3.Error as error:
        raise Failure("unavailable", "Schedule storage failed. Check task history.") from error
