"""Coordinate Core state, tmux panes, and local picker clients."""
import asyncio
import fcntl
import json
import os
from pathlib import Path
import tempfile

from . import LAUNCHER, LINE_LIMIT
from .control import PANES, connect
from .process import stop_process
from .core import TerminalState, agent_name, blocked, subscribe
from .formatting import clean


TOAST_OPTIONS = ("toasts", "toast-input", "toast-turn", "toast-exit", "toast-error")


class Bridge:
    def __init__(self, control):
        self.tmux = control
        self.core = TerminalState()
        self.revision = 0
        self.changed = asyncio.Condition()
        self.count = None
        self.panes = []
        self.navigation = asyncio.Lock()

    async def refresh_panes(self):
        self.panes = [line.split(" ", 5) for line in
                      await self.tmux.command("list-panes", "-a", "-F", PANES)]

    async def track_panes(self):
        while True:
            await self.tmux.pane_events.wait()
            self.tmux.pane_events.clear()
            await self.refresh_panes()

    async def publish(self):
        async with self.changed:
            self.revision += 1
            self.changed.notify_all()
        count = sum(blocked(t) for t in self.core.terminals.values())
        if self.count != count:
            summary = f"{count} need{'s' if count == 1 else ''} input" if count else ""
            await self.tmux.command("set-option", "-g", "@agent-panes-status", summary)
            self.count = count

    async def toast(self, terminal, category, message):
        fields = "|".join(f"#{{@agent-panes-{name}}}" for name in TOAST_OPTIONS)
        settings = await self.tmux.command("display-message", "-p", fields)
        if settings:
            options = dict(zip(TOAST_OPTIONS, settings[0].split("|")))
            if "off" in (options.get("toasts"), options.get("toast-" + category)):
                return
        await self.refresh_panes()
        visible = {window for _, window, zoomed, active, dead, address in self.panes
                   if address == terminal["address"] and dead == "0" and (zoomed == "0" or active == "1")}
        clients = await self.tmux.command("list-clients", "-F",
                                          "#{client_control_mode} #{window_id} #{client_name}")
        checkout = Path(terminal.get("cwd") or "/").name
        label = clean(f"{checkout} · {agent_name(terminal)}")[:100]
        for row in clients:
            control, window, client = row.split(" ", 2)
            if control == "0" and window not in visible:
                try:
                    await self.tmux.command("display-message", "-l", "-c", client, "-d", "4000",
                                            f"{label} {message}")
                except ValueError:
                    pass  # The real client can detach between listing and notifying.

    async def event(self, event):
        changed, notice = self.core.apply(event)
        if notice:
            await self.toast(*notice)
        if changed:
            await self.publish()

    async def disconnected(self):
        self.core.disconnect()
        await self.publish()

    async def focus(self, args):
        client, source, pid = args["client"], args["source"], int(args["pid"])
        previous = f"@agent-panes-return-{pid}"
        async with self.navigation:
            history = " ".join(await self.tmux.command("show-option", "-gqv", previous)).split()
            if args["method"] == "back":
                while history:
                    target = history.pop()
                    if target != source:
                        try:
                            await self.tmux.command("switch-client", "-c", client, "-t", target)
                            break
                        except ValueError:
                            pass
                await self.tmux.command("set-option", "-g", previous, " ".join(history))
                return True
            address = args["address"]
            terminal = self.core.terminals.get(address)
            if terminal is None:
                raise ValueError("Agent has exited or Core is reconnecting")
            if args.get("attention") and not blocked(terminal):
                raise ValueError("Agent is no longer waiting")
            # Pane options can change before the corresponding tmux event arrives.
            await self.refresh_panes()
            split = args.get("split")
            target = None if split else next((pane for pane, _, _, _, dead, value in self.panes
                                              if value == address and dead == "0"), None)
            if target is None:
                cwd = terminal["cwd"] if os.path.isdir(terminal["cwd"]) else str(Path.home())
                if split:
                    create = ("split-window", "-hdP", "-t", source, "-F", "#{pane_id}")
                else:
                    session, = await self.tmux.command("display-message", "-p", "-t", source, "#{session_id}")
                    create = ("new-window", "-dP", "-t", session + ":", "-F", "#{pane_id}", "-n", address)
                target, = await self.tmux.command(*create, "-c", cwd, LAUNCHER, "attach", address)
                await self.tmux.command("set-option", "-p", "-t", target, "@agent-panes-terminal", address)
            if target != source:
                await self.tmux.command("switch-client", "-c", client, "-t", target)
                await self.tmux.command("set-option", "-g", previous, " ".join(history[-31:] + [source]))
            return True

    async def handle(self, reader, writer):
        try:
            data = json.loads(await asyncio.wait_for(reader.readline(), 3))
            method = data["method"]
            if method == "wait":
                async with self.changed:
                    try:
                        await asyncio.wait_for(self.changed.wait_for(
                            lambda: data.get("revision") != self.revision), 15)
                    except asyncio.TimeoutError:
                        pass
            if method in ("snapshot", "wait"):
                result = {"ready": self.core.ready, "revision": self.revision,
                          "terminals": list(self.core.terminals.values())}
            elif method in ("focus", "back"):
                result = await self.focus(data)
            else:
                raise ValueError("Unknown Agent Panes request")
            writer.write(json.dumps({"result": result}).encode() + b"\n")
            await writer.drain()
        except (OSError, ValueError, KeyError, asyncio.TimeoutError) as error:
            try:
                writer.write(json.dumps({"error": str(error)}).encode() + b"\n")
                await writer.drain()
            except OSError:
                pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


async def serve(tmux_socket, path):
    control = await connect(tmux_socket)
    try:
        bridge = Bridge(control)
        server = await asyncio.start_unix_server(bridge.handle, path, limit=LINE_LIMIT)
        async with server:
            await control.command("set-option", "-g", "@agent-panes-bridge", path)
            workers = (asyncio.create_task(subscribe(bridge.event, bridge.disconnected)), asyncio.create_task(bridge.track_panes()))
            try:
                finished, _ = await asyncio.wait((*workers, control.reader),
                                                 return_when=asyncio.FIRST_COMPLETED)
                for task in finished:
                    task.result()
            finally:
                for task in workers:
                    task.cancel()
                await asyncio.gather(*workers, return_exceptions=True)
    finally:
        await stop_process(control.process)
        await control.reader


def run(tmux_socket):
    with open(tmux_socket + ".agent-panes-watch", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        with tempfile.TemporaryDirectory(prefix="agent-panes-") as directory:
            asyncio.run(serve(tmux_socket, str(Path(directory) / "bridge.sock")))
