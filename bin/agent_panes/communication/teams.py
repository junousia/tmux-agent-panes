"""Transactional team permissions and per-mailbox delivery budgets."""
from agent_panes.shared.errors import Failure, require
from agent_panes.storage.task_store import now

DEPTH = 3
DAY = 86400000


def profile(db, name):
    row = db.execute("SELECT team,role,daily FROM memberships WHERE name=?", (name,)).fetchone()
    if row:
        return dict(row)
    return dict(team="default", role="operator" if name == "operator" else "peer", daily=100)


def assign(db, p):
    require(p["role"] in ("peer", "coordinator", "worker", "observer"),
            "Choose peer, coordinator, worker or observer.")
    daily = p.get("daily", 100)
    require(type(daily) is int and 1 <= daily <= 10000, "Expected daily delivery budget 1 to 10000.")
    db.execute("INSERT OR REPLACE INTO memberships VALUES (?,?,?,?)", (p["name"], p["team"], p["role"], daily))
    return dict(name=p["name"], **profile(db, p["name"]))


def authorize(db, sender, recipient, kind, depth):
    source, target = profile(db, sender), profile(db, recipient)
    if kind == "request" and target["role"] == "observer":
        raise Failure("forbidden", "Observers cannot receive requests.")
    if sender == "operator":
        return
    if recipient != "operator" and source["team"] != target["team"]:
        raise Failure("forbidden", "Recipient belongs to a different team.")
    if source["role"] == "observer":
        raise Failure("forbidden", "Observers cannot send messages.")
    if kind == "request" and not depth and source["role"] == "worker":
        raise Failure("forbidden", "Workers can delegate an open request only.")
    start = now() // DAY * DAY
    used = db.execute("SELECT count(*) FROM messages WHERE sender=? AND sent_ms>=? AND sent_ms<?",
                      (sender, start, start + DAY)).fetchone()[0]
    if used >= source["daily"]:
        raise Failure("budget_exhausted", "Daily delivery budget reached.")


def broadcast(db, me, p, deliver):
    sender = profile(db, me)
    team = p.get("team", sender["team"])
    if me != "operator" and (sender["role"] != "coordinator" or team != sender["team"]):
        raise Failure("forbidden", "Only coordinators can broadcast to their own team.")
    recipients = [r[0] for r in db.execute("""SELECT i.name FROM identities i
                  LEFT JOIN memberships m ON m.name=i.name WHERE coalesce(m.team,'default')=?
                  AND i.name NOT IN ('operator',?) ORDER BY i.name""", (team, me))]
    require(recipients, "No other team members.")
    return [deliver(db, me, name, p["text"], "broadcast") for name in recipients]


def identity(db, name):
    row = db.execute("SELECT * FROM identities WHERE name=?", (name,)).fetchone()
    if not row:
        raise Failure("not_found", "Unknown mailbox.")
    return dict(row, **profile(db, name))
