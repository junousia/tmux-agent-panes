"""Start one bridge per tmux server and hand it over after a plugin update."""
import asyncio
import fcntl
import hashlib
import json
from pathlib import Path
import shlex
import subprocess as sp
import tempfile
import time

from agent_panes import LAUNCHER
from agent_panes.bridge.server import serve
from agent_panes.shared.ipc import request
from agent_panes.shared.process import output


ENDPOINT_GONE = (FileNotFoundError, ConnectionRefusedError, ConnectionResetError, json.JSONDecodeError)


def build_id():
    digest = hashlib.sha256(LAUNCHER.encode())
    root = Path(__file__).resolve().parents[1]
    for path in sorted(root.rglob("*.py")):
        digest.update(str(path.relative_to(root)).encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def acquire(lock):
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def ps(pid, field):
    return sp.run(["ps", "-ww", "-p", pid, "-o", field + "="], capture_output=True,
                  text=True).stdout.strip()


def detach_legacy_bridge(tmux_cmd):
    clients = output(*tmux_cmd, "list-clients", "-f", "#{client_control_mode}",
                     "-F", "#{client_name} #{client_pid}").splitlines()
    matches = []
    for client, pid in (line.rsplit(" ", 1) for line in clients):
        parent = ps(pid, "ppid")
        if parent.isdecimal() and ps(parent, "args").endswith("/tmux-agent-panes watch"):
            matches.append(client)
    if len(matches) != 1:
        raise ValueError("Could not identify the old Agent Panes bridge client. See the troubleshooting guide.")
    output(*tmux_cmd, "detach-client", "-t", matches[0])


def take_ownership(owner, tmux_cmd, build, restart):
    deadline = time.monotonic() + 30
    requested_shutdown = False
    while time.monotonic() < deadline:
        if acquire(owner):
            return True
        if not requested_shutdown:
            path = output(*tmux_cmd, "show-option", "-gqv", "@agent-panes-bridge")
            try:
                try:
                    current = request(path, "capabilities")
                except ValueError as error:
                    if str(error) != "Unknown Agent Panes request":
                        raise
                    current = request(path, "snapshot")
            except ENDPOINT_GONE:
                current = None
            if current is not None:
                if current.get("build") == build and not restart:
                    return False
                if current.get("build"):
                    try:
                        request(path, "shutdown")
                    except ENDPOINT_GONE:
                        pass  # The old process may already be exiting.
                else:
                    detach_legacy_bridge(tmux_cmd)
                requested_shutdown = True
        time.sleep(0.05)
    raise ValueError("Timed out waiting for the Agent Panes bridge to release its lock.")


def watch(tmux_socket, restart=False):
    tmux_cmd = ("tmux", "-S", tmux_socket)
    build = build_id()
    # Keep the lifetime lock compatible with installed versions. The startup
    # lock serializes replacements until their new endpoint is published.
    prefix = tmux_socket + ".agent-panes-watch"
    with open(prefix + ".startup", "a") as startup, open(prefix, "a") as owner:
        fcntl.flock(startup, fcntl.LOCK_EX)
        if take_ownership(owner, tmux_cmd, build, restart):
            with tempfile.TemporaryDirectory(prefix="agent-panes-") as directory:
                endpoint = str(Path(directory) / "bridge.sock")
                asyncio.run(serve(tmux_socket, endpoint, build,
                                  lambda: fcntl.flock(startup, fcntl.LOCK_UN)))


def restart_bridge(tmux_socket):
    output("tmux", "-S", tmux_socket, "run-shell", "-b", shlex.join((LAUNCHER, "watch", "--restart")))
