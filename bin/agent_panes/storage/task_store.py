"""Private per-Core-route SQLite ledger. Never hold a transaction across RPC."""
from contextlib import contextmanager, closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid

from agent_panes.storage.migrations import UPGRADE_MAIL, migrate, revision
from agent_panes.shared.ipc import core_route
from agent_panes.shared.errors import Failure


def now():
    return time.time_ns() // 1_000_000


def ledger_path(mailbox):
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    # Keep the ledger across hc binary upgrades.
    identity = core_route()[1:]
    if mailbox:
        # Core injects HC_TERMINAL_SOCKET into children only.
        identity = ["mail", identity[0] or "default", identity[1]]
    route = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    directory = base / "tmux-agent-panes" / route
    return directory / "tasks.sqlite3"


@contextmanager
def ledger(*, mailbox=False, readonly=False, upgrade=False):
    """Only explicit upgrades may change an existing mail schema."""
    path = ledger_path(mailbox)
    kind = "mail" if mailbox else "automation"
    if readonly:
        # Absent ledgers have empty, current tables without touching user storage.
        empty = not path.exists()
        target = ":memory:" if empty else path.absolute().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(target, uri=True)) as db:
            db.row_factory = sqlite3.Row
            if empty:
                migrate(db, mailbox=mailbox)
            elif not revision(db, kind):
                raise Failure("unavailable", UPGRADE_MAIL if mailbox else "Legacy automation ledger. Run hr task list.")
            db.execute("PRAGMA query_only=ON")
            yield Store(db, path.parent)
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        path.touch(mode=0o600, exist_ok=True)
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        migrate(db, mailbox=mailbox, allow_upgrade=upgrade)
        yield Store(db, path.parent)


class Store:
    def __init__(self, db, directory):
        self.db = db
        self.directory = directory

    @contextmanager
    def lock(self, task_id):
        with (self.directory / (task_id + ".lock")).open("a") as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if task_id.endswith("-runner"):
                    raise Failure("busy", f"Another {task_id[:-7]} runner holds this ledger. Check hr health.") from None
                if task_id in ("wake", "scheduler"):
                    raise Failure("busy", f"Another caller holds the {task_id} lock.") from None
                raise Failure("busy", "Another caller is updating this task.") from None
            yield

    def create(self, argv, cwd):
        task_id = uuid.uuid4().hex
        with self.db:
            self.db.execute("INSERT INTO tasks VALUES (?,?,?,?)", (task_id, json.dumps(argv), cwd, now()))
        return self.tasks(task_id)[0]

    def tasks(self, task_id=None):
        rows = self.db.execute("SELECT * FROM tasks WHERE ? IS NULL OR task_id=? ORDER BY rowid DESC",
                               (task_id, task_id))
        result = [dict(row, argv=json.loads(row["argv"])) for row in rows]
        if task_id and not result:
            raise Failure("not_found", "Unknown task in this Core environment.")
        return result

    def runs(self, task_id, key=None, latest=False):
        sql = "SELECT * FROM runs WHERE task_id=? AND (? IS NULL OR key=?) ORDER BY rowid DESC"
        if latest:
            sql += " LIMIT 1"
        return [dict(row) for row in self.db.execute(sql, (task_id, key, key))]

    def insert_run(self, task_id, key):
        stamp = now()
        self.db.execute("INSERT INTO runs (run_id,task_id,key,state,started_ms,updated_ms) VALUES (?,?,?,?,?,?)",
                        (uuid.uuid4().hex, task_id, key, "starting", stamp, stamp))
        return self.runs(task_id, latest=True)[0]

    def update(self, run, state, **changes):
        row = dict(run, state=state, updated_ms=now(), **changes)
        with self.db:
            self.db.execute("""UPDATE runs SET state=:state, updated_ms=:updated_ms, address=:address,
                            created_ms=:created_ms, exit_code=:exit_code, error=:error WHERE run_id=:run_id""", row)
            root = self.db.execute("SELECT root FROM audit WHERE run_id=? AND event='reserved'",
                                   (run["run_id"],)).fetchone()
            if root and run["state"] != state:
                log(self.db, root[0], state, run["task_id"], run["run_id"], row["error"])
        return row


def log(db, root, event, task_id=None, run_id=None, detail=None):
    db.execute("INSERT INTO audit VALUES (?,?,?,?,?,?)", (now(), root, event, task_id, run_id, detail))
