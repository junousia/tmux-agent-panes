"""Supervisor-owned assignment graphs. Each step commits its mail and state together."""
from graphlib import TopologicalSorter, CycleError
import json
import uuid

from agent_panes.communication import artifacts
from agent_panes.communication import conversations
from agent_panes.communication import mailbox
from agent_panes.shared.errors import Failure, require
from agent_panes.storage.task_store import now


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS missions (
        id TEXT PRIMARY KEY, team TEXT, root TEXT, owner TEXT, data TEXT)""")


def binding(who):
    return [who["address"], who["created_ms"]]


def validate(db, spec, user, team, root):
    require(isinstance(spec, dict) and 1 <= len(spec) <= 32, "Expected 1 to 32 assignments.")
    nodes = {}
    for name, options in spec.items():
        mailbox.validate(dict(name=name))
        require(isinstance(options, dict) and {"text", "to"} <= options.keys() <=
                {"text", "to", "after", "artifacts"}, "Each assignment needs to and text.")
        mailbox.validate(options)
        target = mailbox.identity(db, options["to"])
        require(target["address"] and target["team"] == team and target["role"] != "observer"
                and target["name"] != user["name"], "Choose another bound worker in this team.")
        after = options.get("after", [])
        require(isinstance(after, list) and all(isinstance(d, str) and d in spec for d in after)
                and len(set(after)) == len(after), "Invalid dependencies.")
        refs = options.get("artifacts", {})
        require(isinstance(refs, dict) and len(refs) <= 16, "Expected up to 16 artifact revisions.")
        for key, revision in refs.items():
            mailbox.validate(dict(name=key))
            require(type(revision) is int and 0 < revision < 2**63, "Pin a positive artifact revision.")
            artifacts.read(db, (team, root, key), revision)
        nodes[name] = dict(options, target=binding(target), after=after, artifacts=refs, state="waiting")
    try:
        order = TopologicalSorter({k: n["after"] for k, n in nodes.items()}).static_order()
        return {k: nodes[k] for k in order}
    except CycleError:
        raise Failure("invalid_request", "Cyclic assignments.") from None


def collect(db, mission):
    for node in mission["nodes"].values():
        if node["state"] == "sent":
            result = conversations.outcome(db, dict(kind="request", message_id=node["message_id"]))
            if result:
                node.update(state=result["data"]["status"], result_id=result["message_id"])


def snapshot(db, mission):
    for node in mission["nodes"].values():
        if "result_id" in node:
            node["result"] = conversations.lookup(db, mission["owner"], node["result_id"])
    return mission


def advance(db, mission):
    nodes = mission["nodes"]
    collect(db, mission)
    occupied = {n["to"] for n in nodes.values() if n["state"] == "sent"}
    for key, node in nodes.items():
        if node["state"] != "waiting":
            continue
        parents = {k: nodes[k] for k in node["after"]}
        if any(n["state"] in ("failed", "declined", "skipped") for n in parents.values()):
            node["state"] = "skipped"
            continue
        if (len(occupied) >= mission["limit"] or node["to"] in occupied or
                any(n["state"] != "done" for n in parents.values())):
            continue
        target = mailbox.identity(db, node["to"])
        if (binding(target) != node["target"] or target["team"] != mission["team"]
                or target["role"] == "observer"):
            raise Failure("stale_target", "Assignment binding changed. Review and cancel this mission.")
        inputs = {}
        for name, parent in parents.items():
            result = conversations.lookup(db, mission["owner"], parent["result_id"])
            inputs[name] = dict(result_id=result["message_id"], summary=result["text"][:128])
        data = dict(mission_id=mission["mission_id"], assignment=key, artifacts=node["artifacts"],
                    inputs=inputs, repository=mission["root"])
        request = mailbox.deliver(db, mission["owner"], node["to"], node["text"], "request",
                                  payload=conversations.encode(data))
        node.update(state="sent", message_id=request["message_id"])
        occupied.add(node["to"])
    states = {n["state"] for n in nodes.values()}
    mission["state"] = ("running" if states & {"sent", "waiting"} else
                        "review" if states == {"done"} else "failed")


def save(db, mission):
    mission["updated_ms"] = now()
    db.execute("INSERT OR REPLACE INTO missions VALUES (?,?,?,?,?)",
               (mission["mission_id"], mission["team"], mission["root"], mission["owner"], json.dumps(mission)))


def operate(db, user, team, location, action, p):
    root, _ = location
    install(db)
    artifacts.install(db)
    operator = user["role"] == "operator"
    mailbox.permit(operator or user["role"] == "coordinator")
    if action == "create":
        title, limit = p["title"], p.get("limit", 3)
        require(isinstance(title, str) and title.strip() and title.isprintable() and len(title) <= 120,
                "Expected a short mission title.")
        require(type(limit) is int and 1 <= limit <= 16, "Expected limit 1 to 16.")
        nodes = validate(db, p["nodes"], user, team, root)
        mission = dict(mission_id=uuid.uuid4().hex, title=title, limit=limit, team=team, root=root,
                       owner=user["name"], binding=binding(user), state="draft", nodes=nodes)
        save(db, mission)
        return mission
    if action == "list":
        saved = [json.loads(row[0]) for row in db.execute("""SELECT data FROM missions WHERE team=? AND root=?
                    AND (? OR owner=?) ORDER BY rowid DESC""", (team, root, operator, user["name"]))]
        return [m for m in saved if operator or m["binding"] == binding(user)]
    mid = p["mission_id"]
    require(isinstance(mid, str), "Expected mission ID.")
    row = db.execute("SELECT data FROM missions WHERE id=? AND team=? AND root=?", (mid, team, root)).fetchone()
    if not row:
        raise Failure("not_found", "Unknown mission in this team and repository.")
    mission = json.loads(row[0])
    owner = mission["owner"] == user["name"] and mission["binding"] == binding(user)
    mailbox.permit(operator or owner)
    if action == "get":
        return snapshot(db, mission)
    if action == "accept":
        mailbox.permit(operator)
        require(mission["state"] == "review", "All assignments must report done first.")
        mission["state"] = "accepted"
    elif action == "cancel":
        require(mission["state"] in ("draft", "running", "review"), "Mission already closed.")
        mission["state"] = "cancelled"
        for node in mission["nodes"].values():
            if node["state"] in ("waiting", "sent"):
                if node["state"] == "sent":
                    db.execute("""UPDATE wakes SET state='cancelled',updated_ms=? WHERE message_id=?
                                  AND state IN ('queued','pending')""", (now(), node["message_id"]))
                node["state"] = "cancelled"
    elif mission["state"] in ("draft", "running"):
        mailbox.permit(owner)
        before = json.dumps(mission)
        advance(db, mission)
        if json.dumps(mission) == before:
            return snapshot(db, mission)
    else:
        return snapshot(db, mission)
    save(db, mission)
    return snapshot(db, mission)
