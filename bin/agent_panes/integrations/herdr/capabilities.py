"""Read-only, on-demand inspection of the bridge's Core endpoint."""
import asyncio
import re

from agent_panes.integrations.herdr.contract import send_contract
from agent_panes.integrations.herdr.rpc import CoreRPC


async def inspect(rpc, report):
    hello = await rpc.call("hello", {})
    version = hello.get("version")
    if isinstance(version, str) and re.fullmatch(r"[a-zA-Z0-9._+-]{1,80}", version):
        report["version"] = version
    for field in ("methods", "features"):
        values = hello.get(field)
        if isinstance(values, list) and all(isinstance(v, str) for v in values):
            report[field] = sorted(set(values))
    if "rpc.discover" in (report["methods"] or ()):
        schema = await rpc.call("rpc.discover", {})
        report["send_guards"], report["send_parameters"] = send_contract(schema)


async def probe():
    # Keep a slow or unsupported schema request off the live command connection.
    rpc = CoreRPC()
    report = dict(version=None, methods=None, features=None, send_guards=None, send_parameters=None)
    try:
        await asyncio.wait_for(inspect(rpc, report), timeout=1.5)
    except (OSError, asyncio.TimeoutError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        pass
    finally:
        await rpc.close()
    return report
