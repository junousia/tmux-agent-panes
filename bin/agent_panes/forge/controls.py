"""Item-scoped controls shared by clients of the private tmux bridge."""
from agent_panes.integrations.herdr.core import eligible


def target(bridge, data):
    term = bridge.core.terminals.get(data["address"])
    if (not bridge.core.ready or not term or term.get("created_ms") is None
            or term["created_ms"] != data["created_ms"] or term["cwd"] != data["cwd"]):
        raise ValueError("Selected agent changed. Reopen Agents.")
    return term


def context(bridge, root):
    token, _ = bridge.forge.watches.snapshots.get(root, (None, None))
    rule = bridge.automation.rule
    return [bridge.generation, root, token, rule.expires if rule else None]


async def controls(bridge, data):
    if data.get("version") != 1:
        raise ValueError("Unsupported Git controls version.")
    term = target(bridge, data)
    address = term["address"]
    forge = bridge.forge
    watches = forge.watches
    action = data["action"]
    root = data["checkout"]
    if not isinstance(root, str) or not root:
        raise ValueError("Checkout unavailable. Reopen Agents after Core reconnects.")
    if action != "status":
        if action != "stop-auto":
            actual = await forge.run("git", "-C", term["cwd"], "rev-parse", "--show-toplevel")
            if actual != root:
                raise ValueError("Checkout unavailable or changed. Reopen Agents.")
        target(bridge, data)
        if data.get("context") != context(bridge, root):
            raise ValueError("Watch or automation changed. Press Ctrl-R to refresh.")
        if action == "watch":
            if root in watches.tasks:
                raise ValueError("Already watched. Refresh the panel.")
            result = await forge.lookup(root, ci=True)
            target(bridge, data)
            if root in watches.tasks or data["context"] != context(bridge, root):
                raise ValueError("Watch changed during lookup. Press Ctrl-R.")
            await watches.start(root, "origin", None, result, address)
        elif action == "unwatch":
            await watches.stop(root)
        elif action in ("dry-run-ci", "auto-ci"):
            if watches.bindings.get(root, (None,))[0] != address:
                raise ValueError("Start a watch for this agent first.")
            bridge.automation.arm(action, address)
        elif action == "stop-auto":
            bridge.automation.stop()
        else:
            raise ValueError("Unknown Git control.")
    term = target(bridge, data)
    state = bridge.automation.request(dict(version=1, mode="automation"))
    owner, key = watches.bindings.get(root, (None, None))
    _, result = watches.snapshots.get(root, (None, {}))
    return dict(state, context=context(bridge, root), idle=bool(eligible(term)),
                owner=owner, badge=watches.values.get(root),
                project=f"{key.host}/{key.project} · {key.branch}" if key else None,
                reviews=result.get("reviews", []))
