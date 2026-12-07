"""Local bridge client used by picker and navigation commands."""
import json
import socket

from . import LINE_LIMIT
from .process import output


def socket_path():
    return output("tmux", "show-option", "-gqv", "@agent-panes-bridge").strip()


def request(path, method, **params):
    if not path:
        return None
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(24 if method == "wait" else 3)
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
