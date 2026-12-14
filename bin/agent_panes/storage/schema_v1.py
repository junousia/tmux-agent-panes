"""Immutable baseline for ledgers through v0.40, including optional tables."""

COMMON = (
    """CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY, argv TEXT NOT NULL, cwd TEXT NOT NULL, created_ms INTEGER NOT NULL
)""",
    """CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, task_id TEXT NOT NULL, key TEXT,
    state TEXT NOT NULL, started_ms INTEGER NOT NULL, updated_ms INTEGER NOT NULL,
    address TEXT, created_ms INTEGER, exit_code INTEGER, error TEXT,
    UNIQUE(task_id, key)
)""",
    """CREATE INDEX IF NOT EXISTS runs_by_task ON runs(task_id)""",
    """PRAGMA user_version=1""",
)

AUTOMATION = (
    """CREATE TABLE IF NOT EXISTS triggers (id TEXT PRIMARY KEY, config TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS deliveries (
    id TEXT PRIMARY KEY, trigger_id TEXT, event TEXT, observed_ms INTEGER,
    context TEXT, state TEXT, reference TEXT)""",
    """CREATE INDEX IF NOT EXISTS deliveries_rule ON deliveries(trigger_id, observed_ms)""",
    """CREATE TABLE IF NOT EXISTS guards (
        root TEXT PRIMARY KEY, mode TEXT NOT NULL, daily INTEGER)""",
    """CREATE TABLE IF NOT EXISTS audit (
        time_ms INTEGER, root TEXT, event TEXT, task_id TEXT, run_id TEXT, detail TEXT)""",
    """CREATE INDEX IF NOT EXISTS audit_by_root ON audit(root,event,time_ms)""",
    """CREATE INDEX IF NOT EXISTS audit_by_run ON audit(run_id)""",
    """CREATE TABLE IF NOT EXISTS workflows (id TEXT PRIMARY KEY, data TEXT)""",
    """CREATE TABLE IF NOT EXISTS schedules (
        schedule_id TEXT PRIMARY KEY, task_id TEXT UNIQUE, every INTEGER, daily TEXT,
        zone TEXT, missed TEXT, next_ms INTEGER, enabled INTEGER, approval INTEGER,
        approved_ms INTEGER, last_result TEXT)""",
)

MAIL = (
    """CREATE TABLE IF NOT EXISTS missions (
        id TEXT PRIMARY KEY, team TEXT, root TEXT, owner TEXT, data TEXT)""",
    """CREATE TABLE IF NOT EXISTS profile_launches (
                    token TEXT PRIMARY KEY, name TEXT UNIQUE, membership TEXT, expires INTEGER)""",
    """CREATE TABLE IF NOT EXISTS identities (
    name TEXT PRIMARY KEY, address TEXT UNIQUE, created_ms INTEGER)""",
    """INSERT OR IGNORE INTO identities(name) VALUES ('operator')""",
    """CREATE TABLE IF NOT EXISTS memberships (
    name TEXT PRIMARY KEY, team TEXT, role TEXT, daily INTEGER)""",
    """CREATE TABLE IF NOT EXISTS messages (
    message_id TEXT PRIMARY KEY, thread_id TEXT, parent_id TEXT,
    sender TEXT, recipient TEXT, kind TEXT, text TEXT, payload TEXT,
    depth INTEGER, sent_ms INTEGER, read_ms INTEGER)""",
    """CREATE INDEX IF NOT EXISTS inbox ON messages(recipient,sent_ms)""",
    """CREATE INDEX IF NOT EXISTS sent ON messages(sender,sent_ms)""",
    """CREATE INDEX IF NOT EXISTS replies ON messages(parent_id)""",
    """CREATE INDEX IF NOT EXISTS thread ON messages(thread_id)""",
    """CREATE TABLE IF NOT EXISTS artifacts (
        team TEXT, root TEXT, name TEXT, revision INTEGER, kind TEXT, author TEXT,
        created_ms INTEGER, checkout TEXT, sha256 TEXT, text TEXT,
        PRIMARY KEY(team,root,name,revision))""",
    """CREATE TABLE IF NOT EXISTS wake_routes (
    name TEXT PRIMARY KEY, mode TEXT, sender TEXT, quiet TEXT, daily INTEGER)""",
    """CREATE TABLE IF NOT EXISTS wakes (
    message_id TEXT PRIMARY KEY, recipient TEXT, address TEXT, created_ms INTEGER,
    state TEXT, updated_ms INTEGER, attempted_ms INTEGER, detail TEXT)""",
    """CREATE INDEX IF NOT EXISTS wake_state ON wakes(state,recipient)""",
    """CREATE INDEX IF NOT EXISTS wake_usage ON wakes(recipient,attempted_ms)""",
)
