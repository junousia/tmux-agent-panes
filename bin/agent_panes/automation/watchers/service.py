"""Independent foreground runner. All entry points require an operator."""
import json
import os
import sqlite3

from agent_panes.automation.watchers import config, check, delivery
from agent_panes.communication import mailbox
from agent_panes.shared.errors import Failure, require
from agent_panes.storage.migrations import UPGRADE_MAIL, revision
from agent_panes.storage.task_store import ledger, now


def listing(db, rules):
    rows = {r["name"]:r for r in db.execute("SELECT * FROM watcher_jobs")}
    result = []
    for name, rule in rules.items():
        row = rows.get(name)
        result.append(dict(name=name, paused=bool(row and row["paused"]),
                           next_ms=(row["due"] if row else 0) if "argv" in rule else None,
                           target=rule.get("recipient") or "skill:" + rule["skill"],
                           every=rule["every"] if "argv" in rule else None, wake=rule["wake"],
                           last_ms=row and row["last_ms"], last=json.loads(row["result"]) if row and row["result"] else None))
    return result


async def process(store, rule, action, p, execute):
    db, name = store.db, rule["name"]
    dry = p.get("dry_run", False)
    with store.lock("watcher-job-" + name):
        row = db.execute("SELECT paused,due FROM watcher_jobs WHERE name=?", (name,)).fetchone()
        if not dry and not row:
            with db:
                db.execute("INSERT INTO watcher_jobs(name) VALUES (?)", (name,))
        if action == "retarget":
            require("recipient" in rule, "Skill routing selects the recipient on each run.")
            term = await execute("get", {"address": p["address"]})
            require(term["state"] == "live" and term["address"] == p["address"] and
                    term["created_ms"] == p["created_ms"], "Recipient is no longer live.")
        if action in ("pause", "resume", "retarget"):
            with db:
                db.execute("BEGIN IMMEDIATE")
                if action == "retarget":
                    target = mailbox.identity(db, rule["recipient"])
                    require(target["address"] and target["address"] == p["address"] and
                            target["created_ms"] == p["created_ms"], "Check the current binding.")
                    pin = [target[k] for k in ("name", "team", "address", "created_ms")]
                    db.execute("UPDATE watcher_jobs SET target=? WHERE name=?", (json.dumps(pin), name))
                else:
                    db.execute("UPDATE watcher_jobs SET paused=?,due=0 WHERE name=?", (action == "pause", name))
            return dict(name=name, action=action)
        if row and row["paused"] and not dry:
            raise Failure("paused", "Resume this watcher before delivery.")
        if action == "tick":
            stamp = now()
            if row and row["due"] > stamp:
                return None
            with db:
                db.execute("UPDATE watcher_jobs SET due=? WHERE name=?", (stamp + rule["every"] * 1000, name))
        try:
            items = check.events(rule, p["events"]) if action == "ingest" else await check.run(rule)
            if items and config.load().get(name) != rule:
                raise Failure("changed", "Watcher changed during the check. Review the new settings.")
            return await delivery.deliver(db, rule, items, execute, dry)
        except (Failure, OSError, ValueError) as error:
            failure = error if isinstance(error, Failure) else Failure("unavailable", "Check local files and profiles.")
            result = dict(name=name, state="error", kind=failure.kind, message=str(failure))
            if not dry:
                with db:
                    delivery.record(db, rule, now(), result)
            if action != "tick":
                raise failure
            return result


async def dispatch(action, p, execute):
    mailbox.permit(not os.environ.get("HC_TERMINAL_ID"), "Use an operator shell outside Core.")
    require(type(p.get("dry_run", False)) is bool, "Expected boolean dry_run.")
    if "name" in p:
        mailbox.validate(p)
    try:
        with ledger(mailbox=True, readonly=action in ("list", "history")) as store:
            if action in ("list", "history") and revision(store.db, "mail") < 2:
                raise Failure("unavailable", UPGRADE_MAIL)
            if action == "history":
                return [dict(json.loads(row[1]), time_ms=row[0]) for row in store.db.execute(
                    "SELECT stamp,summary FROM watcher_history WHERE name=? ORDER BY rowid DESC LIMIT 100", (p["name"],))]
            rules = config.load()
            if action == "list":
                return listing(store.db, rules)
            if action == "tick":
                results = []
                for item in listing(store.db, rules):
                    if item["paused"] or item["next_ms"] is None or item["next_ms"] > now():
                        continue
                    try:
                        result = await process(store, rules[item["name"]], action, p, execute)
                    except Failure as exc:
                        if exc.kind not in ("busy", "paused"):
                            raise
                        continue
                    if result:
                        results.append(result)
                return results
            require(p["name"] in rules, "Unknown watcher. Open hr setup → Watchers.")
            return await process(store, rules[p["name"]], action, p, execute)
    except (OSError, ValueError) as exc:
        raise Failure("invalid_request", f"Check watchers.toml. {exc}") from exc
    except sqlite3.Error as exc:
        raise Failure("unavailable", "Watcher storage unavailable.") from exc
