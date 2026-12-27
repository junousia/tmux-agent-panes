"""Bounded operator snapshots. Never advance work or copy prompts into this view."""
import json
import os
import sqlite3

from agent_panes.communication import mailbox
from agent_panes.shared.errors import Failure
from agent_panes.storage.task_store import ledger, now
from agent_panes.automation.runner_health import runner_hint, services

LIMIT = 100


def item(group, state, name, detail, ident, **fields):
    return dict(group=group, state=state, name=name, detail=detail, id=ident, **fields)


def automation(db, section=None):
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if section in (None, "Tasks"):
        for row in db.execute("""SELECT t.*,r.run_id,r.state,r.exit_code FROM tasks t LEFT JOIN runs r
                ON r.rowid=(SELECT max(rowid) FROM runs WHERE task_id=t.task_id)
                ORDER BY t.rowid DESC LIMIT ?""", (LIMIT,)):
            yield item("Tasks", row["state"] or "saved", os.path.basename(json.loads(row["argv"])[0]),
                       row["cwd"], row["task_id"], run=row["run_id"], exit_code=row["exit_code"])
    if section in (None, "Schedules") and "schedules" in tables:
        for r in db.execute("SELECT * FROM schedules ORDER BY next_ms LIMIT ?", (LIMIT,)):
            state = "paused" if not r["enabled"] else ("approval" if r["approval"] and
                    r["approved_ms"] != r["next_ms"] else "scheduled")
            interval = f"every {r['every']}s" if r["every"] else f"{r['daily']} {r['zone']}"
            yield item("Schedules", state, interval, r["last_result"] or "No runs", r["schedule_id"],
                       task=r["task_id"], next_ms=r["next_ms"])
    if section in (None, "Workflows") and "workflows" in tables:
        for row in db.execute("SELECT data FROM workflows ORDER BY rowid DESC LIMIT ?", (LIMIT,)):
            flow = json.loads(row[0])
            yield item("Workflows", flow["state"], flow["workflow_id"][:10],
                       f"{len(flow['results'])}/{len(flow['nodes'])} recorded", flow["workflow_id"])
    if section in (None, "Triggers") and "triggers" in tables:
        for row in db.execute("SELECT config FROM triggers ORDER BY rowid DESC LIMIT ?", (LIMIT,)):
            rule = json.loads(row[0])
            latest = db.execute("SELECT state FROM deliveries WHERE trigger_id=? ORDER BY observed_ms DESC LIMIT 1",
                                (rule["trigger_id"],)).fetchone()
            yield item("Triggers", latest[0] if latest else "saved", rule["event"],
                       rule.get("to") or rule.get("task_id") or "Report", rule["trigger_id"],
                       source=rule.get("cwd") or rule.get("address"))


def collaboration(db, terms):
    from agent_panes.communication.conversations import overview
    live = {(t["address"], t["created_ms"]): t for t in terms}
    for r in db.execute("SELECT * FROM identities WHERE name!='operator' ORDER BY name LIMIT ?", (LIMIT,)):
        profile = mailbox.identity(db, r["name"])
        term = live.pop((r["address"], r["created_ms"]), None)
        status = (term.get("status") or "live") if term else ("bound" if r["address"] else "offline")
        if isinstance(status, dict):
            status = status.get("state") or "live"
        yield item("Agents", status, r["name"], profile["team"] + " · " + profile["role"],
                   r["address"], created_ms=r["created_ms"])
    for t in list(live.values())[:LIMIT]:
        state = t.get("status")
        if isinstance(state, dict):
            state = state.get("state")
        yield item("Agents", state or "live", t.get("name") or t["address"], t["cwd"], t["address"], created_ms=t["created_ms"])
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "missions" in tables:
        for row in db.execute("SELECT data FROM missions ORDER BY rowid DESC LIMIT ?", (LIMIT,)):
            m = json.loads(row[0])
            done = sum(n["state"] == "done" for n in m["nodes"].values())
            yield item("Missions", m["state"], m["title"], f"{m['team']} · {done}/{len(m['nodes'])} done",
                       m["mission_id"], owner=m["owner"], root=m["root"],
                       assignments={k: n["state"] for k, n in m["nodes"].items()})
    for r in overview(db, LIMIT):
        yield item("Threads", r["state"], r["sender"] + " → " + r["recipient"],
                   str(r['entries']) + (" message" if r['entries'] == 1 else " messages"), r["message_id"])
    for r in db.execute("SELECT * FROM wakes ORDER BY rowid DESC LIMIT ?", (LIMIT,)):
        yield item("Wakes", r["state"], r["recipient"], r["detail"] or r["address"], r["message_id"])


def automation_rows(section=None):
    mailbox.permit(not os.environ.get("HC_TERMINAL_ID"), "Operations is an operator view.")
    rows = []
    if section != "Runners":
        try:
            with ledger(readonly=True) as store:
                store.db.execute("BEGIN")
                rows.extend(automation(store.db, section))
        except sqlite3.Error as exc:
            raise Failure("unavailable", "Cannot read automation ledger.") from exc
    if section in (None, "Runners"):
        rows.extend(item("Runners", state, name, runner_hint(name, state), name)
                    for name, state in services().items())
    return rows


def snapshot(terms):
    mailbox.permit(not os.environ.get("HC_TERMINAL_ID"), "Operations is an operator view.")
    try:
        with ledger(mailbox=True, readonly=True) as store:
            store.db.execute("BEGIN")
            rows = list(collaboration(store.db, terms))
    except sqlite3.Error as exc:
        raise Failure("unavailable", "Cannot read operations ledger.") from exc
    rows.extend(automation_rows())
    return dict(sampled_ms=now(), rows=rows)
