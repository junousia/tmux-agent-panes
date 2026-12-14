"""On-demand dashboard for saved tasks. Never poll or launch on draw."""
import asyncio
import json
import os
import time

from agent_panes.ui.panels.action_panel import Panel
from agent_panes.shared.formatting import clean
from agent_panes.api.headless import execute, Failure
from agent_panes.ui.panels.task_panel import wrap


def stamp(ms):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ms / 1000))


def label(task, schedule):
    name = clean(os.path.basename(task["argv"][0]))
    if not schedule:
        return f"·  Manual     {'—':16}   {name}   {clean(task['cwd'])}"
    s = schedule
    state = "Scheduled"
    if not s["enabled"]:
        state = "Paused"
    elif s["approval"]:
        state = "Approved" if s["approved_ms"] == s["next_ms"] else "Review"
    period = f"every {s['every']}s" if s["every"] else f"{s['daily']} {s['zone']}"
    return f"◆  {state:10} {stamp(s['next_ms'])}   {name}   {period}   {clean(task['cwd'])}"


class AutomationPanel(Panel):
    def __init__(self, events):
        self.events = events
        self.options = []
        self.rows = 1
        self.lines = []
        self.notice = ""
        self.index = self.offset = 0
        self.request()

    def request(self, method=None, **params):
        self.task = asyncio.create_task(self.fetch(method, params))

    async def fetch(self, method, params):
        try:
            if method == "task.history":
                result = dict(history=await execute(method, params))
            else:
                if method:
                    await execute(method, params)
                result = dict(tasks=await execute("task.list", {}),
                              schedules=await execute("schedule.list", {}))
        except (Failure, OSError) as exc:
            result = dict(error=clean(str(exc)))
        self.events.put_nowait((self, asyncio.current_task(), result))

    def loaded(self, task, result):
        if self.task is not task:
            return
        self.task = None
        self.notice = result.get("error", "")
        if self.notice:
            return
        self.index = 0
        if "history" in result:
            self.lines = self.details + ["", "Run history · newest first"]
            for run in result["history"]:
                self.lines.append(f"{stamp(run['started_ms'])}   {run['state']:10}   "
                                  f"{run['address'] or '—'}   exit {run['exit_code']}   {run['run_id']}")
            if not result["history"]:
                self.lines.append("No runs recorded")
            return
        self.lines = []
        schedules = {s["task_id"]: s for s in result["schedules"]}
        self.options = []
        for t in result["tasks"]:
            s = schedules.get(t["task_id"])
            self.options.append(((t, s), label(t, s)))

    def handle(self, key):
        if key == "\033":
            if self.task:
                self.task.cancel()
            if self.lines:
                self.lines = []
                self.request()
                return
            return "back"
        if self.task:
            return
        if key == "\x12":
            self.request()
        elif self.lines and self.schedule and key in ("\x19", "\x10"):
            s = self.schedule
            if key == "\x19":
                self.request("schedule.approve", schedule_id=s["schedule_id"], next_ms=s["next_ms"])
            else:
                action = "pause" if s["enabled"] else "resume"
                self.request("schedule." + action, schedule_id=s["schedule_id"])
        elif self.activate(key, pan=False):
            (t, self.schedule), title = self.options[self.index]
            self.details = [title, "Task " + t["task_id"], "Directory " + json.dumps(t["cwd"]),
                            "Arguments " + json.dumps(t["argv"])]
            if self.schedule:
                s = self.schedule
                self.details.append(f"Occurrence {s['next_ms']} · missed {s['missed']} · last {s['last_result'] or '—'}")
            self.request("task.history", task_id=t["task_id"])

    def draw(self, screen, width, height, color, accent, highlight, reset):
        self.rows = max(1, height - 4)
        hint = "Enter details & history · Ctrl-R refresh · Esc back"
        if self.lines:
            lines = [part for line in self.lines for part in wrap(line, width)]
            self.count = len(lines)
            body = lines[self.index:self.index + self.rows]
            hint = "↑ ↓ scroll · Esc back"
            if self.schedule:
                s = self.schedule
                hint = ("Ctrl-P pause" if s["enabled"] else "Ctrl-P resume") + " · " + hint
                if s["approval"] and s["enabled"] and s["approved_ms"] != s["next_ms"]:
                    hint = "Ctrl-Y approve occurrence · " + hint
        else:
            body = self.choices(width, color, highlight) or ["No saved tasks · hr task create -- PROGRAM"]
        self.paint(screen, width, height, color, accent, reset, "Automation  /  Saved tasks",
                   "State          Next local time     Program & schedule", body,
                   "Loading…" if self.task else "Recorded states · hr task status refreshes process state", hint)
