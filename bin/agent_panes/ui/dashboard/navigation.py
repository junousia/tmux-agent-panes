"""Contextual links between existing panels. Only explicit keys open a view."""
import os

from agent_panes.ui.panels.automation_panel import AutomationPanel
from agent_panes.ui.panels.card_panel import CardPanel
from agent_panes.ui.panels.mail_editor import CardMailbox
from agent_panes.ui.panels.message_panel import MessagePanel
from agent_panes.ui.panels.operations_panel import OperationsPanel
from agent_panes.ui.panels.watcher_panel import Watchers


def related(panel, key):
    if isinstance(panel, CardPanel) and key == "\x02":
        if os.environ.get("HC_TERMINAL_ID"):
            panel.notice = "Open settings from an operator shell."
        elif panel.term.get("created_ms") is None:
            panel.notice = "Terminal identity unavailable. Reopen Agents."
        else:
            if panel.task:
                panel.task.cancel()
            return CardMailbox(panel.events, panel.term)
    if panel.task:
        return
    if isinstance(panel, CardPanel) and key == "\x06":
        entry = panel.data.get("entry")
        if os.environ.get("HC_TERMINAL_ID"):
            panel.notice = "Open conversations from an operator shell."
        elif not entry:
            panel.notice = "Ctrl-B connects a mailbox to this agent."
        else:
            binding = entry["alias"], entry["address"], entry["created_ms"]
            return MessagePanel(panel.events, binding=binding)
    if isinstance(panel, AutomationPanel) and key == "\x17":
        if os.environ.get("HC_TERMINAL_ID"):
            panel.notice = "Use an operator shell for watchers."
        else:
            return Watchers(panel.events)
    if isinstance(panel, OperationsPanel):
        row = panel.linked(key)
        if not row:
            return
        if row["group"] == "Agents":
            for term in panel.terms():
                if (term["address"], term["created_ms"]) == (row["id"], row["created_ms"]):
                    return CardPanel(term, panel.events)
            panel.notice = "Agent unavailable in this view. Ctrl-R refreshes Operations."
        elif row["group"] in ("Threads", "Wakes"):
            return MessagePanel(panel.events, message_id=row["id"])
        elif row["group"] == "Schedules":
            return AutomationPanel(panel.events, task_id=row["task"], schedule_id=row["id"])
        elif row["group"] == "Tasks":
            return AutomationPanel(panel.events, task_id=row["id"])


def resume(panel):
    if isinstance(panel, (OperationsPanel, CardPanel)):
        panel.request()
    elif isinstance(panel, AutomationPanel) and (panel.task_id or panel.section == "Runners"):
        panel.request()
    return panel
