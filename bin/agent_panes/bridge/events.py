"""Apply Core events and invalidate derived state on reconnect."""
from uuid import uuid4


async def event(bridge, event):
    if event.get("type") == "title":
        bridge.title_events += 1
    changed, notice = bridge.core.apply(event)
    if changed:
        kind = event.get("type")
        address = event.get("terminal")
        if kind == "title":
            bridge.titles.update(address, bridge.core.terminals[address])
            return
        if "terminals" in event:
            bridge.preview_epoch = uuid4().hex
            bridge.titles.reset(bridge.core.terminals.values())
            for stale in bridge.names.aliases.keys() - bridge.core.terminals.keys():
                bridge.names.set(stale, None)
            for terminal in bridge.core.terminals.values():
                bridge.names.apply(terminal)
        elif kind in ("created", "restarted", "finished", "removed"):
            if bridge.automation.rule and bridge.automation.rule.address == address:
                bridge.automation.stop("agent lifecycle changed")
            terminal = bridge.core.terminals.get(address)
            bridge.titles.replace(address, terminal)
            if terminal:
                bridge.names.apply(terminal)
            else:
                bridge.names.set(address, None)
        bridge.attention.observe(event, notice)
        await bridge.publish()

async def disconnected(bridge):
    bridge.titles.reset()
    bridge.automation.stop("Core disconnected")
    bridge.core.disconnect()
    bridge.checkouts.resolve.cache_clear()
    bridge.checkouts.repository.cache_clear()
    while not bridge.notices.empty():
        bridge.notices.get_nowait()
    await bridge.publish()
