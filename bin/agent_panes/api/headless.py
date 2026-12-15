"""Versioned, local Core operations independent of tmux and bridge lifetime."""
import asyncio
import fcntl
import os
from contextlib import contextmanager
from pathlib import Path

from agent_panes import VERSION
from agent_panes.api.registry import METHODS, dispatch
from agent_panes.api.validation import validate
from agent_panes.shared.errors import Failure
from agent_panes.integrations.herdr.core import agent_name, eligible
from agent_panes.shared.formatting import clean
from agent_panes.integrations.herdr.rpc import CoreRPC, CoreRejected


def summary(term):
    status = term.get("status") or {}
    return dict(address=term["address"], created_ms=term["created_ms"], name=clean(agent_name(term)),
                cwd=term["cwd"], state=term["state"], status=status.get("state"),
                activity=clean(status.get("msg") or status.get("title") or term.get("title") or ""),
                app=status.get("app"), turn=term.get("turn"), exit_code=term.get("exit_code"),
                can_send=bool(eligible(term)))


@contextmanager
def send_lock(address):
    # Advisory exclusion across headless clients using the same runtime directory.
    base = Path(os.environ.get("XDG_RUNTIME_DIR") or Path.home() / ".cache")
    path = base / "tmux-agent-panes"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (path / (address + ".lock")).open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Failure("busy", "Another headless send is pending for this address.") from None
        yield


async def execute(method, params):
    validate(method, params)
    if method == "capabilities":
        return dict(plugin_version=VERSION, methods={
            key: dict(required=required, optional=optional) for key, (required, optional) in METHODS.items()},
            local_only=True, tmux_required=False, persistent_tasks=True, schedules=True)
    if "." in method or method in ("health", "ops"):
        return await dispatch(method, params, execute)
    rpc = CoreRPC()
    submitted = False

    def writing():
        nonlocal submitted
        submitted = True

    address = params.get("address")
    terminal = dict(terminal=address)
    timeout = params.get("timeout", 60)
    try:
        if method == "list":
            result = await rpc.call("terminal.list", {})
            return [summary(t) for t in result["terminals"] if "/" not in t["address"] and t["state"] == "live"]
        if method == "get":
            return summary(await rpc.call("terminal.get", terminal))
        if method == "start":
            argv = params["argv"]
            request = dict(argv=argv, cwd=os.path.realpath(params.get("cwd", os.getcwd())),
                           no_parent=True, labels={"tmux-agent-panes-program": Path(argv[0]).name})
            return summary(await rpc.call("terminal.run", request, before_write=writing, reply_timeout=30))
        if method == "read":
            result = await rpc.call("terminal.read", dict(terminal, lines=params.get("lines", 0)))
            return dict(address=address, text=result["text"], complete=result.get("complete"))
        if method == "wait":
            return await rpc.call("terminal.wait", dict(terminal, timeout=timeout), reply_timeout=timeout + 10)
        with send_lock(address):
            current = await rpc.call("terminal.get", terminal)
            if current["created_ms"] != params["created_ms"] or current["address"] != address:
                raise Failure("stale_target", "The terminal identity changed. Check hr agent get.")
            if not eligible(current):
                raise Failure("not_idle", "Only a live agent reporting idle can receive a prompt.")
            request = dict(terminal, text=params["text"], **{"if": "idle"})
            if params.get("wait"):
                request.update(wait=True, timeout=timeout)
            result = await rpc.call("terminal.send", request, before_write=writing, reply_timeout=timeout + 15)
            if not isinstance(result, dict) or "turn" not in result:
                raise ValueError("Invalid Core send response")
            return result
    except CoreRejected as error:
        raise Failure("core_error", clean(str(error))) from error
    except (OSError, ValueError, TypeError, KeyError, AttributeError, asyncio.TimeoutError) as error:
        if submitted:
            raise Failure("unconfirmed", "Check Core before retrying. The operation may have succeeded.") from error
        raise Failure("unavailable", "Cannot reach Core or decode its response. Check hc and its session.") from error
    finally:
        await rpc.close()
