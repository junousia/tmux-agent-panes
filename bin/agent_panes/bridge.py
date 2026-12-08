"""Coordinate Core state, tmux panes, and local picker clients."""
import asyncio
import fcntl
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import time
from uuid import uuid4

from . import LAUNCHER, LINE_LIMIT
from .checkouts import CheckoutIndex, WORKSPACE_API, workspace_agents
from .control import PANES, connect
from .process import stop_process
from .core import TerminalState, attachment_name, blocked, subscribe
from .notifications import Notifications
from .ipc import VIEW_API, core_route
from .rpc import CoreRPC
from .views import ViewRegistry, validate


class Bridge:
    def __init__(self, control):
        self.tmux = control
        self.core = TerminalState()
        self.revision = 0
        self.generation = uuid4().hex
        self.changed = asyncio.Condition()
        self.count = None
        self.panes = []
        self.opening = {}
        self.navigation = asyncio.Lock()
        self.notifications = Notifications(control)
        self.notices = asyncio.Queue(maxsize=64)
        self.checkouts = CheckoutIndex()
        self.rpc = CoreRPC()
        self.views = ViewRegistry(control)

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

    async def deliver_notifications(self):
        while True:
            notice = await self.notices.get()
            try:
                await self.toast(*notice)
            except (OSError, ValueError):
                logging.getLogger(__name__).debug("Unable to display agent toast", exc_info=True)

    async def event(self, event):
        changed, notice = self.core.apply(event)
        if changed:
            if event.get("type") in ("finished", "removed"):
                self.opening.pop(event.get("terminal"), None)
            await self.publish()
        if notice:
            if self.notices.full():
                self.notices.get_nowait()
            self.notices.put_nowait(notice)

    async def disconnected(self):
        self.core.disconnect()
        self.opening.clear()
        self.checkouts.resolve.cache_clear()
        while not self.notices.empty():
            self.notices.get_nowait()
        await self.publish()

    @property
    def cursor(self):
        return f"{self.generation}:{self.revision}"

    async def snapshot(self):
        # Capture state and its revision together before resolving checkout paths.
        state = {"ready": self.core.ready, "revision": self.revision, "cursor": self.cursor}
        terminals = [dict(t) for t in self.core.terminals.values()]
        state["terminals"] = await asyncio.get_running_loop().run_in_executor(
            None, self.checkouts.decorate, terminals)
        return state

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

    async def workspace_launch(self, args):
        if not self.core.ready:
            raise ValueError("Core is reconnecting. Try the launch again once Agents is available.")
        client, window = args["client"], args["window"]
        cwd = str(Path(args["cwd"]).resolve(strict=True))
        if not os.path.isdir(cwd):
            raise ValueError("The checkout is no longer available")
        async with self.navigation:
            targets = await self.tmux.command(
                "display-message", "-p", "-c", client, "#{client_pid} #{session_id} #{pane_id}")
            if not targets or len(targets[0].split()) != 3:
                raise ValueError("The originating tmux client was closed")
            pid, session, source = targets[0].split()
            if pid != args["pid"]:
                raise ValueError("The originating tmux client changed")
            create = ("new-window", "-dP", "-t", session + ":")
            if re.fullmatch(r"@[0-9]+", window):
                try:
                    requested = await self.tmux.command(
                        "display-message", "-p", "-t", f"{session}:{window}",
                        "#{session_id} #{window_id} #{pane_id} #{@worktree}")
                except ValueError:
                    requested = []  # The window may have closed while the picker was open.
                if requested:
                    found = requested[0].split(" ", 3)
                    if (len(found) == 4 and found[:2] == [session, window]
                            and str(Path(found[3]).resolve()) == cwd):
                        create = ("split-window", "-hdP", "-t", found[2])
            target, = await self.tmux.command(*create, "-F", "#{pane_id}", "-c", cwd,
                                              LAUNCHER, "run-view", *args["program"])
            await self.tmux.command("switch-client", "-c", client, "-t", target)
            await self.remember_source(pid, source)
        return True

    async def remember_source(self, pid, source, history=None):
        previous = f"@agent-panes-return-{pid}"
        if history is None:
            history = " ".join(await self.tmux.command("show-option", "-gqv", previous)).split()
        await self.tmux.command("set-option", "-g", previous, " ".join(history[-31:] + [source]))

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
            await self.remember_source(pid, source, history)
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

    async def launch(self, args):
        pane = args["pane"]
        validate(pane)
        target = await self.tmux.command("display-message", "-p", "-t", pane, "#{pane_id}")
        if target != [pane]:
            raise ValueError("The launch pane was closed")
        params = {"argv": args["argv"], "cwd": args["cwd"],
                  "labels": {"tmux-agent-panes-program": args["name"]}}
        if args.get("caller"):
            params["caller"] = args["caller"]
        terminal = await self.rpc.call("terminal.run", params)
        try:
            return await self.views.register(pane, terminal["address"], args["name"])
        except ValueError as error:
            raise ValueError(f"Agent {terminal['address']} started in Core. "
                             "Open it from Agents to attach.") from error

    async def register_view(self, pane, address):
        validate(pane)
        terminal = self.core.terminals.get(address)
        if terminal is None:
            terminal = await self.rpc.call("terminal.get", {"terminal": address})
        return await self.views.register(pane, terminal["address"], attachment_name(terminal))

    async def handle(self, reader, writer):
        try:
            data = json.loads(await asyncio.wait_for(reader.readline(), 3))
            method = data["method"]
            if method == "wait" or (method == "workspace-feed" and data.get("cursor")):
                async with self.changed:
                    try:
                        await asyncio.wait_for(self.changed.wait_for(
                            lambda: (data["cursor"] != self.cursor if method == "workspace-feed"
                                     else data.get("revision") != self.revision)), 15)
                    except asyncio.TimeoutError:
                        pass
            if method in ("snapshot", "wait"):
                result = dict(await self.snapshot(), view_api=VIEW_API, core_route=core_route())
            elif method == "capabilities":
                result = {"view_api": VIEW_API, "core_route": core_route()}
            elif method == "workspace-feed":
                snapshot = await self.snapshot()
                result = {"version": WORKSPACE_API, "cursor": snapshot["cursor"],
                          "state": "live" if snapshot["ready"] else "reconnecting",
                          "agents": workspace_agents(snapshot["terminals"])}
            elif method == "launch":
                result = await self.launch(data)
            elif method == "workspace-launch":
                result = await self.workspace_launch(data)
            elif method == "register-view":
                result = await self.register_view(data["pane"], data["address"])
            elif method == "detach-view":
                result = await self.views.detach(data["pane"], data["token"])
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
            workers = (asyncio.create_task(subscribe(bridge.event, bridge.disconnected)),
                       asyncio.create_task(bridge.track_panes()),
                       asyncio.create_task(bridge.deliver_notifications()))
            try:
                finished, _ = await asyncio.wait((*workers, control.reader),
                                                 return_when=asyncio.FIRST_COMPLETED)
                for task in finished:
                    task.result()
            finally:
                for task in workers:
                    task.cancel()
                await asyncio.gather(*workers, return_exceptions=True)
                await bridge.rpc.close()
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
