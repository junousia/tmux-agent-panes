"""Transactional, per-ledger additive upgrades within storage format 1."""
from agent_panes.shared.errors import Failure
from agent_panes.storage import schema_v1, watcher_schema

# Append a tuple of SQL statements for each new revision. Never modify old steps.
RESULT_WAKES = (
    "ALTER TABLE wake_routes ADD COLUMN allow_results INTEGER NOT NULL DEFAULT 0",
    """CREATE TABLE result_wakes (
        request_id TEXT PRIMARY KEY, requester TEXT NOT NULL, responder TEXT NOT NULL,
        address TEXT NOT NULL, created_ms INTEGER NOT NULL)""",
    "CREATE INDEX result_requester ON result_wakes(requester)",
    "CREATE INDEX result_responder ON result_wakes(responder)",
)

STEPS = {
    "automation": (schema_v1.COMMON + schema_v1.AUTOMATION,),
    "mail": (schema_v1.COMMON + schema_v1.MAIL, watcher_schema.STEP, RESULT_WAKES),
}


UPGRADE_MAIL = ("Back up the mail ledger and upgrade all clients and runners sharing it. "
                "Then run hr setup upgrade-mail from an operator shell.")


def revision(db, kind):
    if db.execute("PRAGMA user_version").fetchone()[0] > 1:
        raise Failure("unavailable", "Task database requires a newer hr.")
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_revision'").fetchone():
        return 0
    row = db.execute("SELECT kind, revision FROM schema_revision").fetchone()
    if not row or row[0] != kind or not 1 <= row[1] <= len(STEPS[kind]):
        raise Failure("unavailable", "Unknown ledger type or revision. Check the installed hr version.")
    return row[1]


def migrate(db, *, mailbox, allow_upgrade=True):
    kind = "mail" if mailbox else "automation"
    steps = STEPS[kind]
    if revision(db, kind) == len(steps):
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        # A concurrent opener may have finished while we waited for the writer.
        start = revision(db, kind)
        if mailbox and not allow_upgrade and start < len(steps):
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                raise Failure("unavailable", UPGRADE_MAIL)
        if not start:
            db.execute("CREATE TABLE schema_revision (kind TEXT PRIMARY KEY, revision INTEGER NOT NULL)")
        for index, statements in enumerate(steps[start:], start + 1):
            for statement in statements:
                db.execute(statement)
            db.execute("INSERT OR REPLACE INTO schema_revision VALUES (?, ?)", (kind, index))
