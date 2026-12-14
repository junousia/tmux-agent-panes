"""Resumable dependency graphs of saved tasks, advanced explicitly by the caller."""
import asyncio
from graphlib import TopologicalSorter, CycleError
import json
import sqlite3
import uuid

from agent_panes.shared.errors import Failure, require
from agent_panes.storage.task_store import ledger, now


def validate_graph(store, nodes):
    require(isinstance(nodes, dict) and 1 <= len(nodes) <= 128, "Expected 1 to 128 tasks.")
    for tid, deps in nodes.items():
        require(isinstance(tid, str) and isinstance(deps, list)
                and all(isinstance(d, str) and d in nodes for d in deps), "Unknown dependency.")
        store.tasks(tid)
    try:
        tuple(TopologicalSorter(nodes).static_order())
    except CycleError:
        raise Failure("invalid_request", "Cyclic workflow.") from None


def save(db, flow):
    with db:
        db.execute("INSERT OR REPLACE INTO workflows VALUES (?,?)",
                   (flow["workflow_id"], json.dumps(flow)))


async def advance(store, flow, execute):
    nodes, results = flow["nodes"], flow["results"]
    key = "workflow." + flow["workflow_id"]
    for tid, run in list(results.items()):
        if run["state"] in ("running", "starting", "uncertain"):
            await execute("task.status", dict(task_id=tid))
            results[tid] = store.runs(tid, key=key)[0]
    passed = {tid for tid, r in results.items() if r["state"] == "exited" and r["exit_code"] == 0}
    failed = {tid for tid, r in results.items() if r["state"] in
              ("exited", "released", "rejected", "skipped")} - passed
    ready = []
    for tid in TopologicalSorter(nodes).static_order():
        if tid in results:
            continue
        if failed.intersection(nodes[tid]):
            results[tid] = dict(state="skipped")
            failed.add(tid)
        elif passed.issuperset(nodes[tid]):
            ready.append(tid)
    active = sum(r["state"] in ("running", "starting", "uncertain") for r in results.values())

    async def launch(tid):
        try:
            results[tid] = await execute("task.run", dict(task_id=tid, key=key))
        except Failure as err:
            saved = store.runs(tid, key=key)
            if saved:
                results[tid] = saved[0]
            elif err.kind != "busy":
                results[tid] = dict(state="rejected", error=err.kind)

    await asyncio.gather(*(launch(tid) for tid in ready[:max(0, flow["limit"] - active)]))
    states = [r["state"] for r in results.values()]
    if "uncertain" in states:
        flow["state"] = "uncertain"
    elif len(results) == len(nodes) and not {"running", "starting"}.intersection(states):
        flow["state"] = "passed" if all(r["state"] == "exited" and r["exit_code"] == 0
                                        for r in results.values()) else "failed"
    else:
        flow["state"] = "pending"
    save(store.db, flow)
    return flow


async def dispatch(action, params, execute):
    try:
        with ledger() as store:
            db = store.db
            db.execute("CREATE TABLE IF NOT EXISTS workflows (id TEXT PRIMARY KEY, data TEXT)")
            if action == "create":
                validate_graph(store, params["nodes"])
                limit = params.get("limit", 2)
                require(type(limit) is int and 1 <= limit <= 64, "Limit must be 1 to 64.")
                flow = dict(workflow_id=uuid.uuid4().hex, created_ms=now(), state="pending",
                            limit=limit, nodes=params["nodes"], results={})
                save(db, flow)
                return flow
            if action == "list":
                return [json.loads(row[0]) for row in db.execute("SELECT data FROM workflows")]
            wid = params["workflow_id"]
            with store.lock("flow-" + wid):
                row = db.execute("SELECT data FROM workflows WHERE id=?", (wid,)).fetchone()
                if not row:
                    raise Failure("not_found", "Unknown workflow.")
                flow = json.loads(row[0])
                if action == "step" and flow["state"] in ("pending", "uncertain"):
                    return await advance(store, flow, execute)
                return flow
    except sqlite3.Error as error:
        raise Failure("unavailable", "Workflow storage failed. Check task history.") from error
