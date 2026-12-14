"""Serialize focus changes and manage foreground attachment destinations."""
import asyncio
import os
from pathlib import Path
import re
from agent_panes import LAUNCHER
from agent_panes.integrations.herdr.core import attachment_name, blocked
from agent_panes.integrations.tmux.panes import CLIENT_FIELDS, TARGET, PaneTarget, client_location, preferred_view
from agent_panes.bridge.views import validate


class Navigation:
    def __init__(self, bridge):
        self.bridge = bridge
        self.lock = asyncio.Lock()

    async def create_view(self, source, address, terminal, split):
        cwd = terminal["cwd"] if os.path.isdir(terminal["cwd"]) else str(Path.home())
        if split:
            create = ("split-window", "-hdP", "-t", source.target)
        else:
            create = ("new-window", "-dP", "-t", source.session + ":", "-n", address)
        return await self.bridge.views.open(create, cwd, address)

    async def client_origin(self, client, pid=None):
        # list-clients resolves session/window/pane in each client's context.
        lines = await self.bridge.tmux.command("list-clients", "-F", CLIENT_FIELDS)
        return client_location(lines, client, pid)

    async def workspace_launch(self, args):
        if not self.bridge.core.ready:
            raise ValueError("Core is reconnecting. Try the launch again once Agents is available.")
        client, window = args["client"], args["window"]
        cwd = str(Path(args["cwd"]).resolve(strict=True))
        if not os.path.isdir(cwd):
            raise ValueError("The checkout is no longer available")
        async with self.lock:
            source = await self.client_origin(client, args["pid"])
            create = ("new-window", "-dP", "-t", source.session + ":")
            if re.fullmatch(r"@[0-9]+", window):
                try:
                    requested = await self.bridge.tmux.command(
                        "display-message", "-p", "-t", f"{source.session}:{window}",
                        "#{session_id} #{window_id} #{pane_id} #{@worktree}")
                except ValueError:
                    requested = []  # The window may have closed while the picker was open.
                if requested:
                    found = requested[0].split(" ", 3)
                    if (len(found) == 4 and found[:2] == [source.session, window]
                            and str(Path(found[3]).resolve()) == cwd):
                        create = ("split-window", "-hdP", "-t", PaneTarget(*found[:3]).target)
            target, = await self.bridge.tmux.command(*create, "-F", TARGET, "-c", cwd,
                                              LAUNCHER, "run-view", *args["program"])
            await self.bridge.tmux.command("switch-client", "-c", client, "-t", target)
            await self.remember_source(args["pid"], source.target)
        return True

    async def remember_source(self, pid, source, history=None):
        previous = f"@agent-panes-return-{pid}"
        if history is None:
            history = " ".join(await self.bridge.tmux.command("show-option", "-gqv", previous)).split()
        await self.bridge.tmux.command("set-option", "-g", previous, " ".join(history[-31:] + [source]))

    async def focus(self, args):
        client, pid = args["client"], args["pid"]
        previous = f"@agent-panes-return-{pid}"
        async with self.lock:
            origin = await self.client_origin(client, pid)
            history = " ".join(await self.bridge.tmux.command("show-option", "-gqv", previous)).split()
            if args["method"] == "back":
                while history:
                    target = history.pop()
                    if target not in (origin.pane, origin.target):
                        try:
                            await self.bridge.tmux.command("switch-client", "-c", client, "-t", target)
                            break
                        except ValueError:
                            pass
                await self.bridge.tmux.command("set-option", "-g", previous, " ".join(history))
                return True
            address = args["address"]
            terminal = self.bridge.core.terminals.get(address)
            if terminal is None:
                raise ValueError("Agent has exited or Core is reconnecting")
            if args.get("item_id"):
                item = self.bridge.attention.inbox.find(args["item_id"])
                if item["closed"] or item["address"] != address:
                    raise ValueError("The original agent has exited")
            if args.get("attention") and not blocked(terminal):
                raise ValueError("Agent is no longer waiting")
            await self.bridge.refresh_panes()
            split = args.get("split")
            source = next((p.location for p in self.bridge.panes if not p.dead and p.location.session == origin.session
                           and p.location.pane == args.get("source")), origin)
            target = None if split else preferred_view(self.bridge.panes, address, origin, include_opening=True)
            if target == origin:
                return True
            if target:
                try:
                    await self.bridge.tmux.command("switch-client", "-c", client, "-t", target.target)
                except ValueError:
                    # An attachment can close after its pane was listed.
                    await self.bridge.refresh_panes()
                    if any(p.location == target and not p.dead for p in self.bridge.panes):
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
                    await self.bridge.tmux.command("switch-client", "-c", client, "-t", destination)
                except ValueError:
                    await self.bridge.refresh_panes()
                    if any(p.location.target == destination and not p.dead for p in self.bridge.panes):
                        raise
                    raise ValueError("The attachment closed before tmux could focus it") from None
            await self.remember_source(pid, source.target, history)
            return True

    async def resolve_view(self, address, client):
        terminal = self.bridge.core.terminals.get(address)
        if terminal is None:
            return None
        origin = await self.client_origin(client) if client else None
        await self.bridge.refresh_panes()
        preferred = preferred_view(self.bridge.panes, address, origin)
        return {"terminal": terminal, "pane": preferred.pane if preferred else None}

    async def open_toast(self, args):
        client, toast = args["client"], args["toast"]
        address = await self.bridge.notifications.clicked_agent(toast)
        if address not in self.bridge.core.terminals:
            return False
        await self.focus({**args, "address": address})
        await self.bridge.notifications.dismiss(toast)
        return True

    async def toggle_monitor(self, args):
        source = await self.client_origin(args["client"], args["pid"])
        await self.bridge.monitors.toggle(source)
        return True

    async def open_monitor(self, args):
        source = await self.client_origin(args["client"], args["pid"])
        address = await self.bridge.monitors.clicked_agent(source.window, args["pane"], int(args["row"]))
        if address not in self.bridge.core.terminals:
            return False
        return await self.focus({**args, "address": address, "source": source.pane})

    async def launch(self, args):
        pane = args["pane"]
        validate(pane)
        target = await self.bridge.tmux.command("display-message", "-p", "-t", pane, "#{pane_id}")
        if target != [pane]:
            raise ValueError("The launch pane was closed")
        params = {"argv": args["argv"], "cwd": args["cwd"],
                  "labels": {"tmux-agent-panes-program": args["name"]}}
        if args.get("caller"):
            params["caller"] = args["caller"]
        terminal = await self.bridge.rpc.call("terminal.run", params)
        try:
            return await self.bridge.views.register(pane, terminal["address"], args["name"])
        except ValueError as error:
            raise ValueError(f"Agent {terminal['address']} started in Core. "
                             "Open it from Agents to attach.") from error

    async def register_view(self, pane, address):
        validate(pane)
        terminal = self.bridge.core.terminals.get(address)
        if terminal is None:
            terminal = await self.bridge.rpc.call("terminal.get", {"terminal": address})
        return await self.bridge.views.register(pane, terminal["address"], attachment_name(terminal))
