"""Saved-task controls. A budget slot and launch intent commit together."""
import os
import sqlite3

from agent_panes.integrations.workspaces.checkouts import checkout_id, repository_id
from agent_panes.shared.errors import Failure, require
from agent_panes.storage.task_store import ledger, now

DAY = 86400000


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS guards (
        root TEXT PRIMARY KEY, mode TEXT NOT NULL, daily INTEGER)""")
    db.execute("""CREATE TABLE IF NOT EXISTS audit (
        time_ms INTEGER, root TEXT, event TEXT, task_id TEXT, run_id TEXT, detail TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS audit_by_root ON audit(root,event,time_ms)")
    db.execute("CREATE INDEX IF NOT EXISTS audit_by_run ON audit(run_id)")


def root_for(path):
    require(isinstance(path, str) and path and "\0" not in path and os.path.isdir(path), "Invalid repository.")
    path = os.path.realpath(path)
    checkout = checkout_id(path)
    # A missing git binary must not silently split a repository budget.
    from pathlib import Path
    for parent in (Path(path), *Path(path).parents):
        if (parent / ".git").exists():
            if checkout != str(parent):
                raise Failure("unavailable", "Cannot verify repository. Check git on PATH.")
            break
    root = repository_id(checkout)
    if (Path(checkout) / ".git").is_file() and root == checkout:
        import shutil
        if not shutil.which("git"):
            raise Failure("unavailable", "Cannot verify worktree. Check git on PATH.")
    return root


def log(db, root, event, task_id=None, run_id=None, detail=None):
    db.execute("INSERT INTO audit VALUES (?,?,?,?,?,?)", (now(), root, event, task_id, run_id, detail))


def check(db, root):
    policy = db.execute("SELECT * FROM guards WHERE root=?", (root,)).fetchone()
    denial = None
    if policy:
        if policy["mode"] == "deny":
            denial = "policy_denied"
        elif policy["daily"] is not None:
            day = now() // DAY * DAY
            used = db.execute("""SELECT count(*) FROM audit WHERE root=? AND event='reserved'
                                 AND time_ms>=? AND time_ms<?""", (root, day, day + DAY)).fetchone()[0]
            if used >= policy["daily"]:
                denial = "budget_exhausted"
    return denial


def reserve_wake(root, mid):
    with ledger() as store:
        db = store.db
        install(db)
        with db:
            db.execute("BEGIN IMMEDIATE")
            denial = check(db, root)
            log(db, root, denial or "reserved", detail="wake." + mid)
        return denial


def reserve(store, task, key):
    db = store.db
    root = root_for(task["cwd"])
    tid = task["task_id"]
    with db:
        db.execute("BEGIN IMMEDIATE")
        denial = check(db, root)
        if denial:
            log(db, root, denial, tid)
        else:
            run = store.insert_run(tid, key)
            log(db, root, "reserved", tid, run["run_id"], key)
    if denial:
        raise Failure(denial, "Saved task blocked by repository controls. Check hr guard audit.")
    return run


def dispatch(action, params):
    try:
        with ledger() as store:
            db = store.db
            install(db)
            if action == "list":
                return [dict(row) for row in db.execute("SELECT * FROM guards ORDER BY root")]
            if action == "audit":
                limit = params.get("limit", 100)
                require(type(limit) is int and 1 <= limit <= 1000, "Expected limit 1 to 1000.")
                root = root_for(params["cwd"]) if "cwd" in params else None
                return [dict(r) for r in db.execute("""SELECT * FROM audit WHERE ? IS NULL OR root=?
                                                       ORDER BY rowid DESC LIMIT ?""", (root, root, limit))]
            root = root_for(params["cwd"])
            mode, daily = params["mode"], params.get("daily")
            require(mode in ("allow", "deny"), "Choose allow or deny.")
            require("daily" not in params or (mode == "allow" and type(daily) is int and 1 <= daily <= 100000),
                    "Expected daily launch budget from 1 to 100000 in allow mode.")
            with db:
                db.execute("INSERT OR REPLACE INTO guards VALUES (?,?,?)", (root, mode, daily))
                log(db, root, mode, detail=str(daily) if daily else None)
            return dict(root=root, mode=mode, daily=daily)
    except sqlite3.Error as error:
        raise Failure("unavailable", "Cannot access repository controls.") from error
