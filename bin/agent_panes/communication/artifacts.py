"""Immutable revisions of small text artifacts, scoped by repository and team."""
import hashlib

from agent_panes.shared.errors import Failure, require
from agent_panes.storage.task_store import now

KINDS = ("note", "plan", "decision", "review", "report", "commit", "worktree")
FIELDS = "name,revision,kind,author,created_ms,checkout,sha256,team,root"


def read(db, key, revision=None):
    row = db.execute("""SELECT * FROM artifacts WHERE team=? AND root=? AND name=?
                        AND (? IS NULL OR revision=?) ORDER BY revision DESC LIMIT 1""",
                     (*key, revision, revision)).fetchone()
    if not row:
        team, root, name = key
        if not db.execute("SELECT 1 FROM artifacts WHERE team=? AND root=? LIMIT 1", (team, root)).fetchone():
            raise Failure("not_found", f"No artifacts for team {team} in this repository. Check --team and checkout.")
        if revision is not None and db.execute(
                "SELECT 1 FROM artifacts WHERE team=? AND root=? AND name=?", key).fetchone():
            raise Failure("not_found", f"No revision {revision} for {name}. Check hr artifact history.")
        raise Failure("not_found", f"No artifact named {name} for team {team} in this repository.")
    return dict(row)


def operate(db, user, team, location, action, p):
    root, checkout = location
    if action == "list":
        return [dict(row) for row in db.execute(f"""SELECT {FIELDS} FROM artifacts
            WHERE team=? AND root=? AND (name,revision) IN
            (SELECT name,max(revision) FROM artifacts WHERE team=? AND root=? GROUP BY name)
            ORDER BY rowid DESC""", (team, root, team, root))]
    key = team, root, p["name"]
    if action == "history":
        return [dict(row) for row in db.execute(f"""SELECT {FIELDS} FROM artifacts
                WHERE team=? AND root=? AND name=? ORDER BY revision DESC""", key)]
    if action == "get":
        if "revision" in p:
            require(type(p["revision"]) is int and 1 <= p["revision"] < 2**63, "Invalid revision.")
        return read(db, key, p.get("revision"))
    if user["role"] == "observer":
        raise Failure("forbidden", "Observers cannot publish artifacts.")
    text, kind = p["text"], p.get("kind", "note")
    require(kind in KINDS, "Expected one of " + ", ".join(KINDS))
    require(isinstance(text, str) and text.strip(), "Artifact text cannot be empty.")
    require(len(text.encode()) <= 131072
            and all(c.isprintable() or c in "\n\r\t" for c in text), "Expected up to 128 KiB of text.")
    latest = db.execute("SELECT max(revision) FROM artifacts WHERE team=? AND root=? AND name=?", key).fetchone()[0] or 0
    expected = p.get("expected", 0)
    require(type(expected) is int and expected >= 0, "Invalid expected revision.")
    if latest != expected:
        raise Failure("conflict", f"Current revision is {latest}. Read it before updating with --expected.")
    db.execute("INSERT INTO artifacts VALUES (?,?,?,?,?,?,?,?,?,?)",
               (*key, latest + 1, kind, user["name"], now(), checkout, hashlib.sha256(text.encode()).hexdigest(), text))
    return dict(db.execute(f"SELECT {FIELDS} FROM artifacts WHERE rowid=last_insert_rowid()").fetchone())
