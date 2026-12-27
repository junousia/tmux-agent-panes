"""Local runner diagnostics. Lock ownership indicates liveness without PID polling."""
import fcntl
import os
import sqlite3

from agent_panes.shared.errors import Failure
from agent_panes.storage.task_store import ledger, ledger_path, now

RUNNERS = {"automation": ("schedule", "trigger"), "mail": ("wake", "watcher")}

COUNTS = {
    "runs": ("starting", "running", "uncertain", "rejected"),
    "deliveries": ("uncertain", "limited", "blocked"),
    "wakes": ("scheduled", "pending", "queued", "sending", "uncertain", "failed", "blocked"),
}


def runner(directory, name):
    path = directory / (name + "-runner.lock")
    try:
        with path.open("r") as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return "running"
    except FileNotFoundError:
        pass
    return "stopped"


def services():
    if os.environ.get("HC_TERMINAL_ID"):
        raise Failure("forbidden", "Inspect runners from the operator shell.")
    states = {}
    for key, names in RUNNERS.items():
        directory = ledger_path(key == "mail").parent
        for name in names:
            try:
                states[name] = runner(directory, name)
            except OSError:
                states[name] = "unknown"
    return states


def runner_hint(name, state):
    if state == "unknown":
        return "Cannot read runner lock · check hr health"
    return "Runner active" if state == "running" else f"Optional · start with hr {name} serve"


def inspect(store, names, verify):
    db = store.db
    db.execute("BEGIN")
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    path = store.directory / "tasks.sqlite3"
    result = dict(runners={name: runner(store.directory, name) for name in names},
                  bytes=path.stat().st_size if path.exists() else 0,
                  version=db.execute("PRAGMA user_version").fetchone()[0], counts={})
    if verify:
        result["integrity"] = db.execute("PRAGMA quick_check(1)").fetchone()[0]
    for table, states in COUNTS.items():
        if table not in tables:
            continue
        counts = dict(db.execute(f"SELECT state,count(*) FROM {table} GROUP BY state"))
        result["counts"][table] = {s:counts.get(s, 0) for s in states}
    if "wakes" in tables:
        result["oldest_queued_ms"] = db.execute(
            "SELECT min(updated_ms) FROM wakes WHERE state='queued'").fetchone()[0]
    if "schedules" in tables:
        result["due"] = db.execute("SELECT count(*) FROM schedules WHERE enabled AND next_ms<=?", (now(),)).fetchone()[0]
    return result


def collect(verify=False):
    if os.environ.get("HC_TERMINAL_ID"):
        raise Failure("forbidden", "Run health from the operator shell.")
    if type(verify) is not bool:
        raise Failure("invalid_request", "Expected boolean verify.")
    result = dict(sampled_ms=now())
    for key, names in RUNNERS.items():
        try:
            with ledger(mailbox=key == "mail", readonly=True) as store:
                result[key] = inspect(store, names, verify)
        except (sqlite3.Error, OSError, Failure) as error:
            raise Failure("unavailable", f"Cannot inspect {key} ledger.") from error
    return result
