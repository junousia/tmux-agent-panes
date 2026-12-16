"""Run bounded, noninteractive probes. Never include stderr in mail or history."""
import asyncio
import json
import os
import signal

from agent_panes.automation import guard
from agent_panes.automation.watchers.config import SEVERITIES
from agent_panes.shared.errors import Failure, require
from agent_panes.storage.task_store import ledger, log

MAX_BYTES = 262144


def events(rule, items):
    require(isinstance(items, list) and len(items) <= 100, "Expected up to 100 events.")
    seen = set()
    for item in items:
        require(isinstance(item, dict), "Expected an event object.")
        key = item.get(rule["deduplicate"])
        require(isinstance(key, str) and key.strip() and key.isprintable() and len(key) <= 256,
                "Missing or invalid event fingerprint.")
        require(key not in seen, "Duplicate fingerprint in one batch.")
        seen.add(key)
        require(item.get("status", "firing") in ("firing", "resolved"), "Unknown event status.")
        require(item.get("severity", "info") in SEVERITIES, "Unknown event severity.")
        try:
            raw = json.dumps(item, allow_nan=False)
        except (ValueError, RecursionError):
            raise Failure("invalid_request", "Expected finite JSON event data.") from None
        require(len(raw) <= 30000, "Event exceeds 30,000 encoded characters.")
    return items


def reserve(rule):
    root = guard.root_for(rule["cwd"])
    with ledger() as store, store.db as db:
        db.execute("BEGIN IMMEDIATE")
        denial = guard.check(db, root)
        log(db, root, denial or "reserved", detail="watcher." + rule["name"])
    if denial:
        raise Failure(denial, "Repository guard blocked this check.")


async def collect(proc):
    data = bytearray()
    while chunk := await proc.stdout.read(16384):
        data.extend(chunk)
        if len(data) > MAX_BYTES:
            raise Failure("output_limit", "Check exceeded 256 KiB.")
    if await proc.wait():
        raise Failure("check_failed", f"Check exited with code {proc.returncode}.")
    return data


async def run(rule):
    require("argv" in rule, "This watcher accepts external events only.")
    reserve(rule)
    try:
        proc = await asyncio.create_subprocess_exec(*rule["argv"], cwd=rule["cwd"], start_new_session=True,
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    except OSError as exc:
        raise Failure("launch_failed", "Check program or working directory unavailable.") from exc
    try:
        data = await asyncio.wait_for(collect(proc), rule["timeout"])
    except asyncio.TimeoutError:
        raise Failure("timeout", "Check timed out.") from None
    finally:
        if proc.returncode is None or not proc.stdout.at_eof():
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await proc.stdout.read()
            await proc.wait()
    try:
        body = json.loads(data.decode())
    except (ValueError, RecursionError):
        raise Failure("invalid_output", "Expected UTF-8 JSON with an events array.") from None
    require(isinstance(body, dict) and "events" in body, "Expected an events array.")
    return events(rule, body["events"])
