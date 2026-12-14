"""One detached process at a time per task, with explicit ambiguity handling."""
import os
import sqlite3

from agent_panes.shared.errors import Failure
from agent_panes.automation import guard
from agent_panes.storage.task_store import ledger


async def refresh(store, run, execute):
    if not run:
        return None
    if run["state"] == "starting":
        # We acquired the lock, so the caller that reserved this run is gone.
        return store.update(run, "uncertain", error="interrupted")
    if run["state"] != "running":
        return run
    try:
        term = await execute("get", {"address": run["address"]})
    except Failure as error:
        if error.kind != "core_error":
            raise
        return store.update(run, "uncertain", error=error.kind)
    if (term["address"], term["created_ms"]) != (run["address"], run["created_ms"]):
        return store.update(run, "uncertain", error="stale_target")
    return observe(store, run, term)


def observe(store, run, term):
    identity = dict(address=term["address"], created_ms=term["created_ms"])
    if term["state"] == "finished":
        return store.update(run, "exited", exit_code=term["exit_code"], **identity)
    if term["state"] != "live":
        return store.update(run, "uncertain", error="unknown_state", **identity)
    return store.update(run, "running", **identity)


async def dispatch(action, params, execute):
    try:
        with ledger() as store:
            guard.install(store.db)
            if action == "create":
                return store.create(params["argv"], os.path.realpath(params.get("cwd", os.getcwd())))
            if action == "list":
                return store.tasks()
            task_id = params["task_id"]
            task = store.tasks(task_id)[0]
            if action == "history":
                return store.runs(task_id)
            with store.lock(task_id):
                return await apply_action(store, task, action, params, execute)
    except sqlite3.Error as error:
        raise Failure("unavailable", "Task storage failed. Check task status before retrying.") from error


async def apply_action(store, task, action, params, execute):
    task_id = task["task_id"]
    key = params.get("key")
    if key:
        previous = store.runs(task_id, key=key)
        if previous:
            return previous[0]
    latest = store.runs(task_id, latest=True)
    run = await refresh(store, latest[0] if latest else None, execute)
    if action == "status":
        return dict(task=task, run=run)
    if action == "resolve":
        if not run or run["run_id"] != params["run_id"] or run["state"] != "uncertain":
            raise Failure("invalid_request", "Only the latest uncertain run can be released.")
        return store.update(run, "released")
    if run and run["state"] in ("running", "uncertain"):
        raise Failure("busy", "Check task status. A running or uncertain run blocks another launch.")
    reserved = guard.reserve(store, task, key)
    try:
        term = await execute("start", dict(argv=task["argv"], cwd=task["cwd"]))
    except Failure as error:
        state = "uncertain" if error.kind == "unconfirmed" else "rejected"
        store.update(reserved, state, error=error.kind)
        raise
    return observe(store, reserved, term)
