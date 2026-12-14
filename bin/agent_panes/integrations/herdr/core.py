"""Herdr Core queries, subscription, and terminal state."""
import asyncio
import json
import subprocess as sp
import time

from agent_panes import LINE_LIMIT
from agent_panes.shared.process import stop_process


def core_terminals():
    request = '{"jsonrpc":"2.0","id":1,"method":"terminal.list","params":{}}'
    reply = sp.run(["hc", "connect"], input=request + "\n", capture_output=True,
                   text=True, check=True)
    try:
        response = json.loads(reply.stdout)
    except json.JSONDecodeError as error:
        raise ValueError("hc connect returned no valid reply. Check hc --version and hc server status.") from error
    if isinstance(response, dict) and isinstance(response.get("error"), dict):
        raise ValueError("hc connect: " + str(response["error"].get("message") or "request failed"))
    result = response.get("result") if isinstance(response, dict) else None
    terminals = result.get("terminals") if isinstance(result, dict) else None
    if not isinstance(terminals, list):
        raise ValueError("hc connect returned an unexpected terminal list. Check hc --version.")
    return [t for t in terminals if "/" not in t["address"]]


def program_label(terminal):
    labels = terminal.get("labels") or {}
    return labels.get("tmux-agent-panes-program") or labels.get("tmux-herdr-program")


def eligible(term):
    status = term.get("status") or {}
    return (term.get("state") == "live" and status.get("state") == "idle"
            and status.get("app") and term.get("created_ms") is not None)


def blocked(t):
    return (t.get("status") or {}).get("state") == "blocked"


def agent_name(t):
    return (t.get("display_name") or t.get("name") or program_label(t) or (t.get("status") or {}).get("app")
            or t.get("agent") or t["address"])


def attachment_name(t):
    return (program_label(t) or t.get("name") or (t.get("status") or {}).get("app")
            or (t.get("foreground") or {}).get("name") or t["address"])


def update_terminal(t, kind, data):
    if kind == "status":
        old = t.get("status") or {}
        status = data.get("status") or {}
        t["status"] = status
        if status.get("app"):
            t["agent"] = status["app"]
        state = status.get("state")
        if state in ("working", "blocked"):
            t["turn_announced"] = False
        if state == "blocked" and old.get("state") != "blocked":
            return "input", "needs input"
        completed = state == "done" and old.get("state") != "done"
    elif kind == "turn":
        completed = data.get("state") in ("idle", "done")
        if not completed:
            t["turn_announced"] = False
    elif kind == "finished":
        if data.get("signal"):
            return "error", f"exited (signal {data['signal']})"
        if data.get("exit_code"):
            return "error", f"exited (code {data['exit_code']})"
        return "exit", "exited"
    else:
        if kind == "labels":
            t["labels"] = data["labels"]
        return
    if completed and not t.get("turn_announced"):
        t["turn_announced"] = True
        return "turn", "finished a turn"


class TerminalState:
    def __init__(self):
        self.terminals = {}
        self.sequence = -1
        self.ready = False

    def disconnect(self):
        self.ready = False
        self.terminals.clear()

    def apply(self, event):
        if "terminals" in event:
            self.terminals = {t["address"]: t for t in event["terminals"]
                              if t["state"] == "live" and "/" not in t["address"]}
            self.sequence = event["seq"]
            self.ready = True
            return True, None
        address = event.get("terminal")
        if not address or "/" in address or event["seq"] <= self.sequence:
            return False, None
        self.sequence = event["seq"]
        kind, data = event.get("type"), event.get("data") or {}
        terminal = self.terminals.get(address)
        notice = None
        if kind in ("created", "restarted"):
            self.terminals[address] = data
        elif terminal is None:
            return False, None
        elif kind == "title":
            title = data.get("title")
            if terminal.get("title") == title:
                return False, None
            terminal["title"] = title
        elif kind in ("status", "turn", "labels", "finished", "removed", "lost"):
            if kind == "status":
                old = (terminal.get("status") or {}).get("state")
                new = (data.get("status") or {}).get("state")
                if "status_ms" in data:
                    terminal["status_ms"] = data["status_ms"]
                elif old != new:
                    # Older Core versions omit the timestamp from status events.
                    terminal["status_ms"] = int(time.time() * 1000)
            notice = update_terminal(terminal, kind, data)
            if kind in ("finished", "removed"):
                del self.terminals[address]
        else:
            return False, None
        return True, (terminal, *notice) if notice else None


async def subscribe(on_event, on_disconnect):
    payload = b'{"jsonrpc":"2.0","id":1,"method":"events.subscribe","params":{}}\n'
    while True:
        try:
            process = await asyncio.create_subprocess_exec(
                "hc", "connect", stdin=sp.PIPE, stdout=sp.PIPE, stderr=sp.DEVNULL,
                limit=LINE_LIMIT)
            try:
                process.stdin.write(payload)
                await process.stdin.drain()
                async for line in process.stdout:
                    message = json.loads(line)
                    if "error" in message:
                        break
                    await on_event(message.get("result") or message.get("params") or {})
            finally:
                await stop_process(process)
        except (OSError, ValueError):
            pass
        await on_disconnect()
        await asyncio.sleep(1)
