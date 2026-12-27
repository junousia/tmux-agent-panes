"""Join trusted profiles, mailbox membership and a single Core snapshot."""
from functools import lru_cache
import json
import subprocess

from agent_panes.agents import cards, profiles
from agent_panes.communication import mailbox
from agent_panes.integrations.workspaces.checkouts import checkout_id
from agent_panes.shared.errors import Failure, require
from agent_panes.storage.task_store import ledger, ledger_path


def definitions():
    entries = cards.imported()
    for alias, profile in profiles.load().items():
        if alias in entries:
            raise ValueError(f"Duplicate card for {alias}. Remove the imported copy or profile.")
        entries[alias] = profile["card"]
    return entries


def snapshot(terms, workspaces=True):
    checkout = lru_cache(maxsize=None)(checkout_id)
    return {(t["address"], t["created_ms"]): dict(t, workspace=checkout(t["cwd"]) if workspaces else t.get("checkout"))
            for t in terms if t.get("state", "live") == "live" and "created_ms" in t}


def entries(db, definitions, live, me, team=None):
    caller = mailbox.identity(db, me)
    if me != mailbox.OPERATOR:
        mailbox.permit(team is None or team == caller["team"])
        team = caller["team"]
    for row in db.execute("""SELECT i.*,coalesce(m.team,'default') team,coalesce(m.role,'peer') role
                             FROM identities i LEFT JOIN memberships m USING(name)
                             WHERE i.name!='operator' ORDER BY i.name"""):
        if team is not None and row["team"] != team:
            continue
        term = live.get((row["address"], row["created_ms"]))
        if term is None:
            continue
        alias = row["name"]
        card = definitions.get(alias) or cards.metadata({}, alias)
        yield dict(alias=alias, card=card, team=row["team"], role=row["role"],
                   address=row["address"], created_ms=row["created_ms"], workspace=term["workspace"],
                   activity=term.get("activity", ""), engine=term.get("app"),
                   state=term.get("status"), can_send=term.get("can_send", False))


def filter_entries(rows, p):
    for field in ("skill", "capability", "team", "name", "workspace"):
        if field in p:
            require(isinstance(p[field], str) and p[field].strip() and "\0" not in p[field], f"Invalid {field}.")
    require(type(p.get("idle", False)) is bool, "Expected boolean idle.")
    return [r for r in rows if ("name" not in p or r["alias"] == p["name"])
            and ("workspace" not in p or r["workspace"] == p["workspace"])
            and (not p.get("idle") or r["can_send"])
            and all(cards.matches(r["card"], p[k]) for k in ("skill", "capability") if k in p)]


def select(rows, me, p):
    eligible = [r for r in filter_entries(rows, p) if r["alias"] != me and r["role"] != "observer"]
    if not eligible:
        raise Failure("not_found", "No eligible live teammate matches this skill and scope.")
    if len(eligible) != 1:
        raise Failure("ambiguous", "Several teammates match. Narrow the scope or specify a recipient.")
    return eligible[0]


def branch(workspace):
    try:
        return subprocess.check_output(["git", "-C", workspace, "branch", "--show-current"],
                                       stderr=subprocess.DEVNULL, text=True, timeout=2).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def details(db, entry):
    name = entry["alias"]
    unread = db.execute("SELECT count(*) FROM messages WHERE recipient=? AND read_ms IS NULL", (name,)).fetchone()[0]
    assignments = []
    for row in db.execute("SELECT data FROM missions WHERE team=?", (entry["team"],)):
        mission = json.loads(row[0])
        if mission["state"] == "running":
            for key, node in mission["nodes"].items():
                if (node["state"] == "sent" and node["to"] == name and
                        node["target"] == [entry["address"], entry["created_ms"]]):
                    assignments.append(dict(mission=mission["title"], node=key, text=node["text"]))
    return dict(entry, unread=unread, assignments=assignments)


def for_dashboard(terms, detail=False):
    if not ledger_path(mailbox=True).exists():
        return {}
    public = definitions()
    live = snapshot(terms, workspaces=False)
    with ledger(mailbox=True, readonly=True) as store, store.db:
        store.db.execute("BEGIN")
        return {(r["address"], r["created_ms"]): details(store.db, r) if detail else r
                for r in entries(store.db, public, live, mailbox.OPERATOR)}
