"""Coordinate Core state, tmux panes, and local picker clients."""
import asyncio
import fcntl
import json
import os
from pathlib import Path
import tempfile
import time

from . import LAUNCHER, LINE_LIMIT
from .control import PANES, connect
from .process import stop_process
from .core import TerminalState, blocked, subscribe
from .notifications import Notifications


class Bridge:
    def __init__(self, control):
        self.tmux = control
        self.core = TerminalState()
        self.revision = 0
        self.changed = asyncio.Condition()
        self.count = None
        self.panes = []
        self.opening = {}
        self.navigation = asyncio.Lock()
        self.notifications = Notifications(control)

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
        await self.refresh_panes()
        await self.notifications.show(terminal, category, message, self.panes)

    async def event(self, event):
        changed, notice = self.core.apply(event)
        if notice:
            await self.toast(*notice)
        if changed:
            if event.get("type") in ("finished", "removed"):
                self.opening.pop(event.get("terminal"), None)
            await self.publish()

    async def disconnected(self):
        self.core.disconnect()
        self.opening.clear()
        await self.publish()

    async def create_view(self, client, source, address, terminal, split):
        cwd = terminal["cwd"] if os.path.isdir(terminal["cwd"]) else str(Path.home())
        if split:
            create = ("split-window", "-hdP", "-t", source, "-F", "#{pane_id}")
        else:
            sessions = await self.tmux.command("display-message", "-p", "-t", source, "#{session_id}")
            if not sessions or not sessions[0]:
                sessions = await self.tmux.command("display-message", "-p", "-c", client, "#{session_id}")
            if not sessions or not sessions[0]:
                raise ValueError("The originating tmux session was closed")
            create = ("new-window", "-dP", "-t", sessions[0] + ":", "-F", "#{pane_id}", "-n", address)
        target, = await self.tmux.command(*create, "-c", cwd, LAUNCHER, "attach-view", address)
        # Reuse a view if a second selection arrives before its launcher registers.
        self.opening[address] = (target, time.monotonic() + 3)
        return target

    def visible_view(self, address):
        current = {pane: value for pane, _, _, _, dead, value in self.panes if dead == "0"}
        opening = self.opening.get(address)
        if opening:
            pane, expiry = opening
            if current.get(pane) == "" and time.monotonic() < expiry:
                return pane
            self.opening.pop(address, None)
        return next((pane for pane, value in current.items() if value == address), None)

    async def current_source(self, client):
        panes = await self.tmux.command("display-message", "-p", "-c", client, "#{pane_id}")
        if not panes or not panes[0]:
            raise ValueError("The originating tmux client was closed")
        return panes[0]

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
            await self.refresh_panes()
            split = args.get("split")
            if not any(pane == source and dead == "0" for pane, _, _, _, dead, _ in self.panes):
                source = await self.current_source(client)
            target = None if split else self.visible_view(address)
            if target == source:
                return True
            if target:
                try:
                    await self.tmux.command("switch-client", "-c", client, "-t", target)
                except ValueError:
                    # An attachment can close after its pane was listed.
                    await self.refresh_panes()
                    if any(pane == target and dead == "0" for pane, _, _, _, dead, _ in self.panes):
                        raise
                    target = None
            if not target:
                try:
                    target = await self.create_view(client, source, address, terminal, split)
                except ValueError:
                    current = await self.current_source(client)
                    if current == source:
                        raise
                    source = current
                    target = await self.create_view(client, source, address, terminal, split)
                try:
                    await self.tmux.command("switch-client", "-c", client, "-t", target)
                except ValueError:
                    await self.refresh_panes()
                    if any(pane == target and dead == "0" for pane, _, _, _, dead, _ in self.panes):
                        raise
                    raise ValueError("The attachment closed before tmux could focus it") from None
            await self.tmux.command("set-option", "-g", previous, " ".join(history[-31:] + [source]))
            return True

    async def open_toast(self, args):
        client, toast = args["client"], args["toast"]
        address = await self.notifications.clicked_agent(toast)
        if address not in self.core.terminals:
            return False
        source, = await self.tmux.command("display-message", "-p", "-c", client, "#{pane_id}")
        await self.focus({**args, "source": source, "address": address})
        await self.notifications.dismiss(toast)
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
            elif method == "open-toast":
                result = await self.open_toast(data)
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
