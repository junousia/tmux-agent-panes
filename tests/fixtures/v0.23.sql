CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY, argv TEXT NOT NULL, cwd TEXT NOT NULL, created_ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY, task_id TEXT NOT NULL, key TEXT,
    state TEXT NOT NULL, started_ms INTEGER NOT NULL, updated_ms INTEGER NOT NULL,
    address TEXT, created_ms INTEGER, exit_code INTEGER, error TEXT,
    UNIQUE(task_id, key)
);
CREATE INDEX IF NOT EXISTS runs_by_task ON runs(task_id);
PRAGMA user_version=1;
