"""Serve one local socket request, including subscriptions and shutdown."""
import asyncio
import json
from agent_panes.integrations.workspaces.checkouts import WORKSPACE_API, workspace_agents
from agent_panes.forge.controls import controls
from agent_panes.shared.ipc import VIEW_API, core_route
from agent_panes.bridge.subscriptions import INBOX_STREAM, PICKER_API


async def handle(bridge, reader, writer):
    task = asyncio.current_task()
    bridge.requests.add(task)
    try:
        data = json.loads(await asyncio.wait_for(reader.readline(), 3))
        method = data["method"]
        if bridge.stopping.is_set() and method not in ("capabilities", "shutdown"):
            raise ValueError("The Agent Panes bridge is restarting. Try again shortly.")
        if method == "wait" or (method == "workspace-feed" and data.get("cursor")):
            async with bridge.changed:
                try:
                    await asyncio.wait_for(bridge.changed.wait_for(
                        lambda: bridge.stopping.is_set() or
                        (data["cursor"] != bridge.cursor if method == "workspace-feed"
                         else data.get("revision") != bridge.revision)), 15)
                except asyncio.TimeoutError:
                    pass
        if method == "subscribe-inbox":
            await bridge.attention.feed.serve(reader, writer, data.get("version"))
            return
        if method == "subscribe-picker":
            await bridge.picker_feed.serve(reader, writer, data.get("version"))
            return
        if method == "name":
            address = data["address"]
            terminal = bridge.core.terminals.get(address)
            if terminal is None:
                raise ValueError("This agent is no longer available")
            bridge.names.set(address, data["name"])
            bridge.names.apply(terminal)
            bridge.attention.save()
            await bridge.publish()
            result = True
        elif method == "attention" and data.get("action") in ("jobs", "threads", "destinations", "prepare"):
            fetch = asyncio.create_task(bridge.attention.request(data))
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
            result = await bridge.attention.request(data)
        elif method == "tasks":
            result = await bridge.outbox.request(data)
        elif method == "forge-controls":
            result = await controls(bridge, data)
        elif method == "automation":
            result = bridge.automation.request(data)
        elif method == "forge":
            result = await bridge.forge.request(data, bridge.core)
        elif method == "diagnostics":
            result = bridge.diagnostics()
            if data.get("inspect_core") is True and result["ready"]:
                from agent_panes.integrations.herdr.capabilities import probe
                result["core"] = await probe()
        elif method in ("snapshot", "wait"):
            result = dict(await bridge.snapshot(), view_api=VIEW_API, core_route=core_route())
        elif method == "capabilities":
            result = {"forge_ci": 1, "forge_api": 1, "inbox_stream": INBOX_STREAM, "dashboard_api": 1, "attention_api": 1, "picker_api": PICKER_API, "view_api": VIEW_API, "launch_env": True,
                      "core_route": core_route(), "build": bridge.build}
        elif method == "shutdown":
            bridge.stopping.set()
            bridge.attention.feed.invalidate()
            async with bridge.changed:
                bridge.changed.notify_all()
            result = True
        elif method == "workspace-feed":
            snapshot = await bridge.snapshot()
            result = {"version": WORKSPACE_API, "cursor": snapshot["cursor"],
                      "state": "live" if snapshot["ready"] else "reconnecting",
                      "view_actions": True, "forge": snapshot["forge"],
                      "agents": workspace_agents(snapshot["terminals"])}
        elif method == "launch":
            result = await bridge.navigation.launch(data)
            await bridge.refresh_panes()
        elif method == "workspace-launch":
            result = await bridge.navigation.workspace_launch(data)
        elif method == "register-view":
            result = await bridge.navigation.register_view(data["pane"], data["address"])
            await bridge.refresh_panes()
        elif method == "detach-view":
            result = await bridge.views.detach(data["pane"], data["token"])
            await bridge.refresh_panes()
        elif method == "fail-view":
            result = await bridge.views.abandon(data["pane"], data["token"])
        elif method == "resolve-view":
            bridge.preview_requests += 1
            result = await bridge.navigation.resolve_view(data["address"], data.get("client"))
        elif method == "open-toast":
            result = await bridge.navigation.open_toast(data)
        elif method == "toggle-monitor":
            result = await bridge.navigation.toggle_monitor(data)
        elif method == "open-monitor":
            result = await bridge.navigation.open_monitor(data)
        elif method in ("focus", "back"):
            result = await bridge.navigation.focus(data)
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
            bridge.requests.discard(task)
