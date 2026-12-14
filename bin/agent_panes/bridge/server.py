"""Coordinate Core state, tmux panes, and local picker clients."""
import asyncio
import json
import logging
import os
from pathlib import Path
import re
import time
from uuid import uuid4

from agent_panes import LAUNCHER
from agent_panes import LINE_LIMIT
from agent_panes import VERSION
from agent_panes.attention.service import Attention
from agent_panes.integrations.workspaces.checkouts import CheckoutIndex, WORKSPACE_API, workspace_agents
from agent_panes.integrations.tmux.control import connect
from agent_panes.shared.process import stop_process
from agent_panes.integrations.herdr.core import TerminalState, attachment_name, blocked, subscribe
from agent_panes.ui.monitor import Monitors
from agent_panes.forge.service import Forge
from agent_panes.forge.automation import Automation
from agent_panes.forge.controls import controls
from agent_panes.bridge.outbox import Outbox
from agent_panes.agents.names import Names
from agent_panes.attention.notifications import Notifications
from agent_panes.shared.ipc import VIEW_API, core_route
from agent_panes.integrations.tmux.panes import CLIENT_FIELDS, PANE_FIELDS, TARGET, PaneTarget, PaneView, client_location, preferred_view
from agent_panes.integrations.herdr.rpc import CoreRPC
from agent_panes.bridge.subscriptions import INBOX_STREAM, PICKER_API, PickerFeed
from agent_panes.bridge.titles import PickerTitles
from agent_panes.bridge.views import ViewRegistry, validate


class Bridge:
    def __init__(self, control, build=None):
        self.started = time.monotonic()
        self.title_events = 0
        self.title_updates = 0
        self.preview_requests = 0
        self.picker_feed = PickerFeed(self)
        self.tmux = control
        self.build = build
        self.stopping = asyncio.Event()
        self.requests = set()
        self.core = TerminalState()
        self.names = Names()
        self.attention = Attention(self)
        self.forge = Forge(publish=self.advance_revision, notify=self.attention.forge_events)
        self.automation = Automation(self)
        self.outbox = Outbox(self)
        self.forge.watches.on_poll = self.automation.poll
        self.revision = 0
        self.workspace_revision = 0
        self.titles = PickerTitles(self.title_changed)
        self.generation = uuid4().hex
        self.preview_epoch = self.generation
        self.changed = asyncio.Condition()
        self.count = None
        self.panes = []
        self.attached = set()
        self.navigation = asyncio.Lock()
        self.notifications = Notifications(control)
        self.monitors = Monitors(control)
        self.notices = asyncio.Queue(maxsize=64)
        self.checkouts = CheckoutIndex()
        self.rpc = CoreRPC()
        self.views = ViewRegistry(control)

    async def refresh_panes(self):
        panes = [PaneView.from_tmux(line) for line in
                 await self.tmux.command("list-panes", "-a", "-F", PANE_FIELDS)]
        attached = {p.address for p in panes if p.address and not p.dead}
        changed = attached != self.attached
        self.panes, self.attached = panes, attached
        if changed:
            await self.advance_revision()

    async def track_panes(self):
        await self.refresh_panes()
        while True:
            await self.tmux.pane_events.wait()
            self.tmux.pane_events.clear()
            await self.refresh_panes()
            self.monitors.dirty.set()

    async def title_changed(self):
        self.title_updates += 1
        await self.advance_revision(workspaces=False)

    async def advance_revision(self, *, workspaces=True):
        async with self.changed:
            self.revision += 1
            if workspaces:
                self.workspace_revision += 1
            self.changed.notify_all()

    async def publish(self):
        await self.advance_revision()
        self.monitors.dirty.set()
        count = sum(blocked(t) for t in self.core.terminals.values())
        if self.count != count:
            summary = f"{count} need{'s' if count == 1 else ''} input" if count else ""
            await self.tmux.command("set-option", "-g", "@agent-panes-status", summary)
            self.count = count

    def enqueue(self, terminal, category, message, item_id):
        if self.notices.full():
            self.notices.get_nowait()
        self.notices.put_nowait((terminal, category, message, item_id))

    async def toast(self, terminal, category, message, item_id):
        await self.refresh_panes()
        if await self.attention.allows(terminal, category, item_id):
            await self.notifications.show(terminal, category, message, self.panes, item_id)

    async def deliver_notifications(self):
        while True:
            notice = await self.notices.get()
            try:
                await self.toast(*notice)
            except (OSError, ValueError):
                logging.getLogger(__name__).debug("Unable to display agent toast", exc_info=True)

    async def event(self, event):
        if event.get("type") == "title":
            self.title_events += 1
        changed, notice = self.core.apply(event)
        if changed:
            kind = event.get("type")
            address = event.get("terminal")
            if kind == "title":
                self.titles.update(address, self.core.terminals[address])
                return
            if "terminals" in event:
                self.preview_epoch = uuid4().hex
                self.titles.reset(self.core.terminals.values())
                for stale in self.names.aliases.keys() - self.core.terminals.keys():
                    self.names.set(stale, None)
                for terminal in self.core.terminals.values():
                    self.names.apply(terminal)
            elif kind in ("created", "restarted", "finished", "removed"):
                if self.automation.rule and self.automation.rule.address == address:
                    self.automation.stop("agent lifecycle changed")
                terminal = self.core.terminals.get(address)
                self.titles.replace(address, terminal)
                if terminal:
                    self.names.apply(terminal)
                else:
                    self.names.set(address, None)
            self.attention.observe(event, notice)
            await self.publish()

    async def disconnected(self):
        self.titles.reset()
        self.automation.stop("Core disconnected")
        self.core.disconnect()
        self.checkouts.resolve.cache_clear()
        self.checkouts.repository.cache_clear()
        while not self.notices.empty():
            self.notices.get_nowait()
        await self.publish()

    @property
    def cursor(self):
        return f"{self.generation}:{self.workspace_revision}"

    async def snapshot(self):
        # Capture state and its revision together before resolving checkout paths.
        state = {"ready": self.core.ready, "revision": self.revision, "cursor": self.cursor}
        terminals = [dict(t, attached=key in self.attached, preview_epoch=self.preview_epoch,
                          title=self.titles.visible.get(key))
                     for key, t in self.core.terminals.items()]
        state["forge"] = self.forge.watches.values.copy()
        state["terminals"] = await asyncio.get_running_loop().run_in_executor(
            None, self.checkouts.decorate, terminals)
        for terminal in state["terminals"]:
            if terminal["checkout"] in state["forge"]:
                terminal["forge"] = state["forge"][terminal["checkout"]]
        return state

    async def create_view(self, source, address, terminal, split):
        cwd = terminal["cwd"] if os.path.isdir(terminal["cwd"]) else str(Path.home())
        if split:
            create = ("split-window", "-hdP", "-t", source.target)
        else:
            create = ("new-window", "-dP", "-t", source.session + ":", "-n", address)
        return await self.views.open(create, cwd, address)

    async def client_origin(self, client, pid=None):
        # list-clients resolves session/window/pane in each client's context.
        lines = await self.tmux.command("list-clients", "-F", CLIENT_FIELDS)
        return client_location(lines, client, pid)

    async def workspace_launch(self, args):
        if not self.core.ready:
            raise ValueError("Core is reconnecting. Try the launch again once Agents is available.")
        client, window = args["client"], args["window"]
        cwd = str(Path(args["cwd"]).resolve(strict=True))
        if not os.path.isdir(cwd):
            raise ValueError("The checkout is no longer available")
        async with self.navigation:
            source = await self.client_origin(client, args["pid"])
            create = ("new-window", "-dP", "-t", source.session + ":")
            if re.fullmatch(r"@[0-9]+", window):
                try:
                    requested = await self.tmux.command(
                        "display-message", "-p", "-t", f"{source.session}:{window}",
                        "#{session_id} #{window_id} #{pane_id} #{@worktree}")
                except ValueError:
                    requested = []  # The window may have closed while the picker was open.
                if requested:
                    found = requested[0].split(" ", 3)
                    if (len(found) == 4 and found[:2] == [source.session, window]
                            and str(Path(found[3]).resolve()) == cwd):
                        create = ("split-window", "-hdP", "-t", PaneTarget(*found[:3]).target)
            target, = await self.tmux.command(*create, "-F", TARGET, "-c", cwd,
                                              LAUNCHER, "run-view", *args["program"])
            await self.tmux.command("switch-client", "-c", client, "-t", target)
            await self.remember_source(args["pid"], source.target)
        return True

    async def remember_source(self, pid, source, history=None):
        previous = f"@agent-panes-return-{pid}"
        if history is None:
            history = " ".join(await self.tmux.command("show-option", "-gqv", previous)).split()
        await self.tmux.command("set-option", "-g", previous, " ".join(history[-31:] + [source]))

    async def focus(self, args):
        client, pid = args["client"], args["pid"]
        previous = f"@agent-panes-return-{pid}"
        async with self.navigation:
            origin = await self.client_origin(client, pid)
            history = " ".join(await self.tmux.command("show-option", "-gqv", previous)).split()
            if args["method"] == "back":
                while history:
                    target = history.pop()
                    if target not in (origin.pane, origin.target):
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
            if args.get("item_id"):
                item = self.attention.inbox.find(args["item_id"])
                if item["closed"] or item["address"] != address:
                    raise ValueError("The original agent has exited")
            if args.get("attention") and not blocked(terminal):
                raise ValueError("Agent is no longer waiting")
            await self.refresh_panes()
            split = args.get("split")
            source = next((p.location for p in self.panes if not p.dead and p.location.session == origin.session
                           and p.location.pane == args.get("source")), origin)
            target = None if split else preferred_view(self.panes, address, origin, include_opening=True)
            if target == origin:
                return True
            if target:
                try:
                    await self.tmux.command("switch-client", "-c", client, "-t", target.target)
                except ValueError:
                    # An attachment can close after its pane was listed.
                    await self.refresh_panes()
                    if any(p.location == target and not p.dead for p in self.panes):
                        raise
                    target = None
            if not target:
                try:
                    destination = await self.create_view(source, address, terminal, split)
                except ValueError:
                    current = await self.client_origin(client, pid)
                    if current == source:
                        raise
                    source = current
                    destination = await self.create_view(source, address, terminal, split)
                try:
                    await self.tmux.command("switch-client", "-c", client, "-t", destination)
                except ValueError:
                    await self.refresh_panes()
                    if any(p.location.target == destination and not p.dead for p in self.panes):
                        raise
                    raise ValueError("The attachment closed before tmux could focus it") from None
            await self.remember_source(pid, source.target, history)
            return True

    async def resolve_view(self, address, client):
        terminal = self.core.terminals.get(address)
        if terminal is None:
            return None
        origin = await self.client_origin(client) if client else None
        await self.refresh_panes()
        preferred = preferred_view(self.panes, address, origin)
        return {"terminal": terminal, "pane": preferred.pane if preferred else None}

    async def open_toast(self, args):
        client, toast = args["client"], args["toast"]
        address = await self.notifications.clicked_agent(toast)
        if address not in self.core.terminals:
            return False
        await self.focus({**args, "address": address})
        await self.notifications.dismiss(toast)
        return True

    async def toggle_monitor(self, args):
        source = await self.client_origin(args["client"], args["pid"])
        await self.monitors.toggle(source)
        return True

    async def open_monitor(self, args):
        source = await self.client_origin(args["client"], args["pid"])
        address = await self.monitors.clicked_agent(source.window, args["pane"], int(args["row"]))
        if address not in self.core.terminals:
            return False
        return await self.focus({**args, "address": address, "source": source.pane})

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

    def diagnostics(self):
        return {"version": 1, "ready": self.core.ready, "terminals": len(self.core.terminals),
                "plugin_version": VERSION, "build": self.build,
                "inbox_subscribers": self.attention.feed.subscribers, "inbox_wakeups": self.attention.feed.frames,
                "attached": len(self.attached), "subscribers": self.picker_feed.subscribers,
                "frames": self.picker_feed.frames, "preview_requests": self.preview_requests,
                "title_events": self.title_events, "title_updates": self.title_updates,
                "uptime_seconds": int(time.monotonic() - self.started)}

    async def handle(self, reader, writer):
        task = asyncio.current_task()
        self.requests.add(task)
        try:
            data = json.loads(await asyncio.wait_for(reader.readline(), 3))
            method = data["method"]
            if self.stopping.is_set() and method not in ("capabilities", "shutdown"):
                raise ValueError("The Agent Panes bridge is restarting. Try again shortly.")
            if method == "wait" or (method == "workspace-feed" and data.get("cursor")):
                async with self.changed:
                    try:
                        await asyncio.wait_for(self.changed.wait_for(
                            lambda: self.stopping.is_set() or
                            (data["cursor"] != self.cursor if method == "workspace-feed"
                             else data.get("revision") != self.revision)), 15)
                    except asyncio.TimeoutError:
                        pass
            if method == "subscribe-inbox":
                await self.attention.feed.serve(reader, writer, data.get("version"))
                return
            if method == "subscribe-picker":
                await self.picker_feed.serve(reader, writer, data.get("version"))
                return
            if method == "name":
                address = data["address"]
                terminal = self.core.terminals.get(address)
                if terminal is None:
                    raise ValueError("This agent is no longer available")
                self.names.set(address, data["name"])
                self.names.apply(terminal)
                self.attention.save()
                await self.publish()
                result = True
            elif method == "attention" and data.get("action") in ("jobs", "threads", "destinations", "prepare"):
                fetch = asyncio.create_task(self.attention.request(data))
                disconnect = asyncio.create_task(reader.read(1))
                try:
                    done, _ = await asyncio.wait((fetch, disconnect), return_when=asyncio.FIRST_COMPLETED)
                    if disconnect in done:
                        return
                    result = fetch.result()
                finally:
                    fetch.cancel()
                    disconnect.cancel()
                    await asyncio.gather(fetch, disconnect, return_exceptions=True)
            elif method == "attention":
                result = await self.attention.request(data)
            elif method == "tasks":
                result = await self.outbox.request(data)
            elif method == "forge-controls":
                result = await controls(self, data)
            elif method == "automation":
                result = self.automation.request(data)
            elif method == "forge":
                result = await self.forge.request(data, self.core)
            elif method == "diagnostics":
                result = self.diagnostics()
            elif method in ("snapshot", "wait"):
                result = dict(await self.snapshot(), view_api=VIEW_API, core_route=core_route())
            elif method == "capabilities":
                result = {"forge_ci": 1, "forge_api": 1, "inbox_stream": INBOX_STREAM, "dashboard_api": 1, "attention_api": 1, "picker_api": PICKER_API, "view_api": VIEW_API,
                          "core_route": core_route(), "build": self.build}
            elif method == "shutdown":
                self.stopping.set()
                self.attention.feed.invalidate()
                async with self.changed:
                    self.changed.notify_all()
                result = True
            elif method == "workspace-feed":
                snapshot = await self.snapshot()
                result = {"version": WORKSPACE_API, "cursor": snapshot["cursor"],
                          "state": "live" if snapshot["ready"] else "reconnecting",
                          "view_actions": True, "forge": snapshot["forge"],
                          "agents": workspace_agents(snapshot["terminals"])}
            elif method == "launch":
                result = await self.launch(data)
                await self.refresh_panes()
            elif method == "workspace-launch":
                result = await self.workspace_launch(data)
            elif method == "register-view":
                result = await self.register_view(data["pane"], data["address"])
                await self.refresh_panes()
            elif method == "detach-view":
                result = await self.views.detach(data["pane"], data["token"])
                await self.refresh_panes()
            elif method == "fail-view":
                result = await self.views.abandon(data["pane"], data["token"])
            elif method == "resolve-view":
                self.preview_requests += 1
                result = await self.resolve_view(data["address"], data.get("client"))
            elif method == "open-toast":
                result = await self.open_toast(data)
            elif method == "toggle-monitor":
                result = await self.toggle_monitor(data)
            elif method == "open-monitor":
                result = await self.open_monitor(data)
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
            finally:
                self.requests.discard(task)


async def serve(tmux_socket, path, build, ready):
    control = await connect(tmux_socket)
    try:
        bridge = Bridge(control, build)
        identity, = await control.command("display-message", "-p", "#{pid}:#{start_time}")
        bridge.attention.load(tmux_socket, identity)
        server = await asyncio.start_unix_server(bridge.handle, path, limit=LINE_LIMIT)
        async with server:
            await control.command("set-option", "-g", "@agent-panes-bridge", path)
            ready()
            workers = (asyncio.create_task(subscribe(bridge.event, bridge.disconnected)),
                       asyncio.create_task(bridge.track_panes()),
                       asyncio.create_task(bridge.deliver_notifications()),
                       asyncio.create_task(bridge.monitors.run(bridge.core)),
                       asyncio.create_task(bridge.stopping.wait()))
            try:
                finished, _ = await asyncio.wait((*workers, control.reader),
                                                 return_when=asyncio.FIRST_COMPLETED)
                for task in finished:
                    task.result()
                if bridge.stopping.is_set():
                    server.close()
                    if bridge.requests:
                        _, pending = await asyncio.wait(bridge.requests, timeout=20)
                        for task in pending:
                            task.cancel()
                        await asyncio.gather(*pending, return_exceptions=True)
            finally:
                await bridge.automation.close()
                await bridge.forge.watches.close()
                bridge.titles.reset()
                for task in workers:
                    task.cancel()
                await asyncio.gather(*workers, return_exceptions=True)
                bridge.attention.close(tmux_socket)
                await bridge.rpc.close()
    finally:
        await stop_process(control.process)
        await control.reader
