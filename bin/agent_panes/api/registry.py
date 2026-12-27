"""API v1 schemas, lazy domain handlers and explicit MCP permissions."""
from importlib import import_module

from agent_panes.api import message_api, team_api

# Required and optional fields are shared with capability discovery.
METHODS = {
    "watcher.list": ((), ()),
    "watcher.history": (("name",), ()),
    "watcher.run": (("name",), ("dry_run",)),
    "watcher.ingest": (("name", "events"), ("dry_run",)),
    "watcher.tick": ((), ()),
    "watcher.pause": (("name",), ()),
    "watcher.resume": (("name",), ()),
    "watcher.retarget": (("name", "address", "created_ms"), ()),


    "agent.find": ((), ("skill", "capability", "workspace", "team", "idle")),
    "agent.card": (("name",), ()),
    "agent.delegate": (("skill", "text"), ("name", "team", "workspace", "parent", "idle")),
    **message_api.METHODS,
    **team_api.METHODS,
    "trigger.add": (("event",), ("task_id", "to", "daily", "address", "cwd", "remote", "gitlab_host", "after")),
    "trigger.list": ((), ()),
    "trigger.history": ((), ()),
    "trigger.remove": (("trigger_id",), ()),
    "wake.set": (("name", "mode"), ("sender", "quiet", "daily", "allow_results")),
    "wake.list": ((), ()),
    "wake.history": ((), ()),
    "wake.approve": (("message_id",), ("not_before",)),
    "wake.cancel": (("message_id",), ()),
    "wake.tick": ((), ()),
    "guard.set": (("cwd", "mode"), ("daily",)),
    "guard.reset": (("cwd",), ()),
    "guard.list": ((), ()),
    "guard.audit": ((), ("cwd", "limit")),
    "workflow.create": (("nodes",), ("limit",)),
    "workflow.list": ((), ()),
    "workflow.get": (("workflow_id",), ()),
    "workflow.step": (("workflow_id",), ()),
    "schedule.create": (("task_id",), ("every", "daily", "zone", "missed", "approval")),
    "schedule.list": ((), ()),
    "schedule.pause": (("schedule_id",), ()),
    "schedule.resume": (("schedule_id",), ()),
    "schedule.remove": (("schedule_id",), ()),
    "schedule.approve": (("schedule_id", "next_ms"), ()),
    "schedule.tick": ((), ("limit",)),
    "task.create": (("argv",), ("cwd",)),
    "task.list": ((), ()),
    "task.run": (("task_id",), ("key",)),
    "task.status": (("task_id",), ()),
    "task.history": (("task_id",), ()),
    "task.resolve": (("task_id", "run_id"), ()),
    "health": ((), ("verify",)),
    "ops": ((), ()),
    "capabilities": ((), ()),
    "list": ((), ()),
    "get": (("address",), ()),
    "start": (("argv",), ("cwd",)),
    "read": (("address",), ("lines",)),
    "send": (("address", "created_ms", "text"), ("wait", "timeout")),
    "wait": (("address",), ("timeout",)),
}


READ = frozenset(("capabilities", "list", "get", "read", "task.list", "task.history",
                  "schedule.list", "workflow.get", "workflow.list"))
# New methods stay private until explicitly reviewed.
OPT_IN = frozenset("""
agent.find agent.card agent.delegate
artifact.get artifact.history artifact.list artifact.put guard.audit guard.list guard.set
message.ack message.broadcast message.delegate message.forward message.inbox
message.list message.reply message.request message.result
message.send message.sent message.status message.thread
message.whoami mission.cancel mission.create mission.get mission.list mission.step
schedule.approve schedule.create schedule.pause schedule.remove schedule.resume schedule.tick
send start task.create task.resolve task.run task.status wait workflow.create workflow.step
""".split())

# Resolve only the requested subsystem so short-lived clients stay light.
HANDLERS = {
    "watcher": "automation.watchers.service",
    "agent": "api.card_api",
    "trigger": "automation.trigger_rules",
    "wake": "communication.wake",
    "message": "api.mail_dispatch",
    "mission": "api.mail_dispatch",
    "artifact": "api.mail_dispatch",
    "workflow": "automation.workflow",
    "schedule": "automation.schedule",
    "task": "automation.tasks",
}


async def dispatch(method, params, execute):
    if method == "health":
        from agent_panes.automation.runner_health import collect
        return collect(params.get("verify", False))
    if method == "ops":
        from agent_panes.automation.operations import snapshot
        return snapshot([])
    domain, _, action = method.partition(".")
    if domain == "guard":
        from agent_panes.automation.guard import dispatch as guard
        return guard(action, params)
    handler = import_module("agent_panes." + HANDLERS[domain]).dispatch
    return await handler(method if method in team_api.METHODS else action, params, execute)
