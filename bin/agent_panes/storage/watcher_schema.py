"""Mail revision 2. Alert state and outgoing mail commit together."""
STEP = (
    """CREATE TABLE watcher_jobs (
        name TEXT PRIMARY KEY, due INTEGER NOT NULL DEFAULT 0, paused INTEGER NOT NULL DEFAULT 0,
        target TEXT, last_ms INTEGER, result TEXT)""",
    """CREATE TABLE watcher_events (
        name TEXT, fingerprint TEXT, severity INTEGER NOT NULL, active INTEGER NOT NULL,
        delivered INTEGER NOT NULL, PRIMARY KEY(name, fingerprint))""",
    """CREATE TABLE watcher_history (
        name TEXT, stamp INTEGER, state TEXT, sent INTEGER, summary TEXT)""",
    "CREATE INDEX watcher_daily ON watcher_history(name,stamp)",
)
