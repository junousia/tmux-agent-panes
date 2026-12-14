"""Versioned, local Core operations independent of tmux and bridge lifetime."""
import asyncio
import fcntl
import os
from contextlib import contextmanager
from pathlib import Path
import re

from agent_panes import VERSION
from agent_panes.api import message_api
from agent_panes.api import team_api
from agent_panes.shared.errors import Failure, require
from agent_panes.integrations.herdr.core import agent_name, eligible
from agent_panes.shared.formatting import clean
from agent_panes.integrations.herdr.rpc import CoreRPC, CoreRejected


# Required and optional fields are shared with capability discovery.
METHODS = {
    **message_api.METHODS,
    **team_api.METHODS,
    "trigger.add": (("event",), ("task_id", "to", "daily", "address", "cwd", "remote", "gitlab_host", "after")),
    "trigger.list": ((), ()),
    "trigger.history": ((), ()),
    "trigger.remove": (("trigger_id",), ()),
    "wake.set": (("name", "mode"), ("sender", "quiet", "daily")),
    "wake.list": ((), ()),
    "wake.history": ((), ()),
    "wake.approve": (("message_id",), ()),
    "wake.cancel": (("message_id",), ()),
    "wake.tick": ((), ()),
    "guard.set": (("cwd", "mode"), ("daily",)),
    "guard.list": ((), ()),
    "guard.audit": ((), ("cwd", "limit")),
    "workflow.create": (("nodes",), ("limit",)),
    "workflow.list": ((), ()),
    "workflow.get": (("workflow_id",), ()),
    "workflow.step": (("workflow_id",), ()),
    "schedule.create": (("task_id",), ("every", "daily", "zone", "missed", "approval")),
    "schedule.list": ((), ()),
    "schedule.pause": (("schedule_id",), ()),
    "schedule.resume": (("schedule_id",), ()),
    "schedule.remove": (("schedule_id",), ()),
    "schedule.approve": (("schedule_id", "next_ms"), ()),
    "schedule.tick": ((), ("limit",)),
    "task.create": (("argv",), ("cwd",)),
    "task.list": ((), ()),
    "task.run": (("task_id",), ("key",)),
    "task.status": (("task_id",), ()),
    "task.history": (("task_id",), ()),
    "task.resolve": (("task_id", "run_id"), ()),
    "health": ((), ("verify",)),
    "ops": ((), ()),
    "capabilities": ((), ()),
    "list": ((), ()),
    "get": (("address",), ()),
    "start": (("argv",), ("cwd",)),
    "read": (("address",), ("lines",)),
    "send": (("address", "created_ms", "text"), ("wait", "timeout")),
    "wait": (("address",), ("timeout",)),
}


def validate(method, params):
    require(isinstance(method, str) and method in METHODS, "Unknown method. Run hr capabilities.")
    required, optional = METHODS[method]
    require(isinstance(params, dict) and set(required) <= params.keys() <= set(required + optional),
            f"Invalid parameters for {method}. Run hr capabilities.")
    if "address" in required:
        address = params["address"]
        require(isinstance(address, str) and re.fullmatch(r"t[0-9]+", address), "Expected a local Core address.")
    for key, low, high in (("timeout", 1, 3600), ("lines", 0, 1000), ("created_ms", 0, 2**64-1)):
        if key in params:
            require(type(params[key]) is int and low <= params[key] <= high, f"Invalid {key}.")
    for field in ("trigger_id", "workflow_id", "schedule_id", "task_id", "run_id", "key"):
        if field in params:
            require(isinstance(params[field], str) and re.fullmatch(r"[a-zA-Z0-9._-]{1,128}", params[field]),
                    f"Invalid {field}.")
    if method in ("start", "task.create"):
        argv = params["argv"]
        require(isinstance(argv, list) and argv and all(isinstance(a, str) and "\0" not in a for a in argv)
                and argv[0], "Provide a program and argument array.")
        cwd = params.get("cwd", os.getcwd())
        require(isinstance(cwd, str) and "\0" not in cwd and os.path.isdir(cwd), "Invalid working directory.")
    if method == "send":
        text = params["text"]
        require(isinstance(text, str) and text.strip() and len(text) <= 16000
                and all(c.isprintable() or c in "\n\t" for c in text), "Expected 1–16000 characters of text.")
        require(type(params.get("wait", False)) is bool, "wait must be boolean.")
        require("timeout" not in params or params.get("wait"), "A send timeout requires wait.")


def summary(term):
    status = term.get("status") or {}
    return dict(address=term["address"], created_ms=term["created_ms"], name=clean(agent_name(term)),
                cwd=term["cwd"], state=term["state"], status=status.get("state"),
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
    if method.startswith("trigger."):
        from agent_panes.automation.trigger_rules import dispatch
        return await dispatch(method.split(".")[1], params, execute)
    if method.startswith("wake."):
        from agent_panes.communication.wake import dispatch
        return await dispatch(method.split(".")[1], params, execute)
    if method == "health":
        from agent_panes.automation.runner_health import collect
        return collect(params.get("verify", False))
    if method == "ops":
        from agent_panes.automation.operations import snapshot
        return snapshot([])
    if method in team_api.METHODS:
        from agent_panes.communication.mailbox import dispatch
        return await dispatch(method, params, execute)
    if method.startswith("message."):
        from agent_panes.communication.mailbox import dispatch
        return await dispatch(method.split(".")[1], params, execute)
    if method.startswith("guard."):
        from agent_panes.automation.guard import dispatch
        return dispatch(method.split(".")[1], params)
    if method.startswith("workflow."):
        from agent_panes.automation.workflow import dispatch
        return await dispatch(method.split(".")[1], params, execute)
    if method.startswith("schedule."):
        from agent_panes.automation.schedule import dispatch
        return await dispatch(method.split(".")[1], params, execute)
    if method.startswith("task."):
        from agent_panes.automation.tasks import dispatch
        return await dispatch(method[5:], params, execute)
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
