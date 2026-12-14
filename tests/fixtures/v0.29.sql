CREATE TABLE IF NOT EXISTS identities (
    name TEXT PRIMARY KEY, address TEXT UNIQUE, created_ms INTEGER);
INSERT OR IGNORE INTO identities(name) VALUES ('operator');
CREATE TABLE IF NOT EXISTS messages (
    message_id TEXT PRIMARY KEY, thread_id TEXT, parent_id TEXT,
    sender TEXT, recipient TEXT, kind TEXT, text TEXT, payload TEXT,
    depth INTEGER, sent_ms INTEGER, read_ms INTEGER);
CREATE INDEX IF NOT EXISTS inbox ON messages(recipient,sent_ms);
CREATE INDEX IF NOT EXISTS sent ON messages(sender,sent_ms);
CREATE INDEX IF NOT EXISTS thread ON messages(thread_id);
