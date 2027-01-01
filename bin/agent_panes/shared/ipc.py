"""Local bridge client used by picker and navigation commands."""
import asyncio
import json
import os
import shutil
import socket

from agent_panes import LINE_LIMIT
from agent_panes.shared.process import output


VIEW_API = 1


def core_route():
    variables = ("HC_SESSION", "HC_SOCKET", "HC_TERMINAL_SOCKET",
                 "XDG_RUNTIME_DIR", "XDG_STATE_HOME", "XDG_CONFIG_HOME", "HOME")
    core = shutil.which("hc")
    return [os.path.realpath(core) if core else None,
            *(os.environ.get(key) or None for key in variables)]


def socket_path():
    return output("tmux", "show-option", "-gqv", "@agent-panes-bridge").strip()


def request(path, method, **params):
    if not path:
        return None
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(24 if (method == "attention" and params.get("action") in
                                     ("jobs", "threads", "destinations", "prepare", "confirm")) or method in
                              ("forge", "launch", "register-view", "workspace-feed", "workspace-launch") else 3)
        connection.connect(path)
        with connection.makefile("rwb") as stream:
            stream.write(json.dumps({"method": method, **params}).encode() + b"\n")
            stream.flush()
            response = json.loads(stream.readline(LINE_LIMIT))
    if "error" in response:
        raise ValueError(response["error"])
    return response["result"]


def bridge_request(method, **params):
    try:
        return request(socket_path(), method, **params)
    except (FileNotFoundError, ConnectionRefusedError):
        return None


def capabilities(path):
    """The v0.52 bridge advertises all native views and launch overrides."""
    try:
        info = request(path, "capabilities")
    except (FileNotFoundError, ConnectionRefusedError):
        return None
    except ValueError as exc:
        raise ValueError("Cannot query the bridge. Check hr doctor and reload the plugin.") from exc
    if info is not None and (info.get("view_api") != VIEW_API or not info.get("launch_env")
                             or info.get("dashboard_api") != 1 or info.get("inbox_stream") != 1):
        raise ValueError("Bridge v0.52+ required. Run tmux-agent-panes restart inside tmux.")
    return info


def view_request(method, **params):
    path = socket_path()
    info = capabilities(path)
    if info is None:
        return None
    if method in ("launch", "register-view") and info.get("core_route") != core_route():
        return None
    try:
        return request(path, method, **params)
    except (OSError, json.JSONDecodeError) as error:
        if method == "launch":
            raise ValueError("The bridge did not confirm the launch. Check Agents before retrying.") from error
        raise


def attention(action, **params):
    result = bridge_request("attention", version=1, action=action, **params)
    if not result:
        raise ValueError("The Agent Panes bridge is unavailable.")
    if result.get("version") != 1:
        raise ValueError("Unsupported attention API version. Reload the plugin after upgrading.")
    return result

async def inspect_job(item_id, job_id, action="jobs", **params):
    return await panel_request("attention", action=action, id=item_id, job_id=job_id, **params)


async def panel_request(method, **params):
    """One asynchronous local request per action, independent of dashboard refreshes."""
    path = socket_path()
    if not path:
        raise ValueError("The bridge is unavailable.")
    reader, writer = await asyncio.open_unix_connection(path, limit=LINE_LIMIT)
    try:
        data = dict(method=method, version=1, **params)
        writer.write(json.dumps(data).encode() + b"\n")
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), 30)
        if not line:
            raise ValueError("Bridge disconnected. Check status before retrying.")
        response = json.loads(line)
        if "error" in response:
            raise ValueError(response["error"])
        return response["result"]
    finally:
        writer.close()
        await writer.wait_closed()
