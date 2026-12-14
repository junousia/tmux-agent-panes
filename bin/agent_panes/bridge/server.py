"""Own one Core connection and the lifetime of a tmux bridge."""
import asyncio
import logging
import time
from uuid import uuid4
from agent_panes import LINE_LIMIT
from agent_panes import VERSION
from agent_panes.attention.service import Attention
from agent_panes.integrations.workspaces.checkouts import CheckoutIndex
from agent_panes.integrations.tmux.control import connect
from agent_panes.shared.process import stop_process
from agent_panes.integrations.herdr.core import TerminalState, blocked, subscribe
from agent_panes.ui.monitor import Monitors
from agent_panes.forge.service import Forge
from agent_panes.forge.automation import Automation
from agent_panes.bridge.outbox import Outbox
from agent_panes.agents.names import Names
from agent_panes.attention.notifications import Notifications
from agent_panes.integrations.tmux.panes import PANE_FIELDS, PaneView
from agent_panes.integrations.herdr.rpc import CoreRPC
from agent_panes.bridge.subscriptions import PickerFeed
from agent_panes.bridge.titles import PickerTitles
from agent_panes.bridge.views import ViewRegistry
from agent_panes.bridge import events, requests
from agent_panes.bridge.navigation import Navigation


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
        self.navigation = Navigation(self)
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
        await events.event(self, event)

    async def disconnected(self):
        await events.disconnected(self)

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

    def diagnostics(self):
        return {"version": 1, "ready": self.core.ready, "terminals": len(self.core.terminals),
                "plugin_version": VERSION, "build": self.build,
                "inbox_subscribers": self.attention.feed.subscribers, "inbox_wakeups": self.attention.feed.frames,
                "attached": len(self.attached), "subscribers": self.picker_feed.subscribers,
                "frames": self.picker_feed.frames, "preview_requests": self.preview_requests,
                "title_events": self.title_events, "title_updates": self.title_updates,
                "uptime_seconds": int(time.monotonic() - self.started)}

    async def handle(self, reader, writer):
        await requests.handle(self, reader, writer)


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
