"""One persistent runner per subsystem and ledger, with graceful signal handling."""
import asyncio
import json
import signal
import sqlite3

from agent_panes.api.headless import execute
from agent_panes.automation.runner_health import RUNNERS
from agent_panes.shared.errors import Failure
from agent_panes.storage.task_store import ledger


async def ticks(params, method):
    previous = None
    while True:
        try:
            result = await execute(method, params)
            if result and (method in ("schedule.tick", "watcher.tick") or previous != result):
                print(json.dumps(dict(version=1, ok=True, result=result)), flush=True)
            previous = result
        except Failure as error:
            if error.kind != "busy":
                raise
        await asyncio.sleep(3 if method == "wake.tick" else 1)


async def worker(name, params):
    if name == "trigger":
        from agent_panes.automation import trigger_rules, trigger_runner
        trigger_rules.require_operator()
    try:
        with ledger(mailbox=name in RUNNERS["mail"]) as store:
            with store.lock(name + "-runner"):
                if name == "trigger":
                    await trigger_runner.serve(store.db, trigger_rules.rules(store.db), params["dry_run"], execute)
                else:
                    await ticks(params, name + ".tick")
    except sqlite3.Error as error:
        raise Failure("unavailable", "Cannot start local runner.") from error


async def serve(name, params):
    loop = asyncio.get_running_loop()
    task = asyncio.create_task(worker(name, params))
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, task.cancel)
    try:
        await task
    except asyncio.CancelledError:
        pass
    finally:
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.remove_signal_handler(sig)
