"""On-demand dashboard for saved tasks. Never poll or launch on draw."""
import asyncio
import json
import os
import time

from agent_panes.automation.operations import automation_rows
from agent_panes.ui.panels.operations_panel import recorded
from agent_panes.ui.panels.action_panel import Panel
from agent_panes.shared.formatting import clean
from agent_panes.api.headless import execute
from agent_panes.shared.errors import Failure
from agent_panes.ui.components.text import pad, wrap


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


SECTIONS = ("Saved tasks", "Triggers", "Workflows", "Runners")


class AutomationPanel(Panel):
    def __init__(self, events, task_id=None, schedule_id=None):
        self.task_id = task_id
        self.schedule_id = schedule_id
        self.schedule = None
        self.section = SECTIONS[0]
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
            if self.section != SECTIONS[0]:
                rows = await asyncio.get_running_loop().run_in_executor(None, automation_rows, self.section)
                result = dict(records=rows)
            elif method == "task.history":
                result = dict(history=await execute(method, params))
            else:
                if method:
                    await execute(method, params)
                result = dict(tasks=await execute("task.list", {}),
                              schedules=await execute("schedule.list", {}))
        except (Failure, OSError, ValueError) as exc:
            result = dict(error=clean(str(exc)))
        self.events.put_nowait((self, asyncio.current_task(), result))

    def loaded(self, task, result):
        if self.task is not task:
            return
        self.task = None
        self.notice = result.get("error", "")
        if self.notice:
            if self.task_id:
                self.schedule = None
                self.lines = ["Cannot open this task. Refresh or return to Operations."]
                self.count = 1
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
        if "records" in result:
            self.options = [(row, pad(clean(row["state"]), 13) + clean(row["name"] + " · " + row["detail"]))
                            for row in result["records"]]
            return
        schedules = {s["task_id"]: s for s in result["schedules"]}
        self.options = []
        for t in result["tasks"]:
            s = schedules.get(t["task_id"])
            self.options.append(((t, s), label(t, s)))
        if self.task_id:
            for i, ((task, schedule), _) in enumerate(self.options):
                if task["task_id"] != self.task_id:
                    continue
                if self.schedule_id and (not schedule or schedule["schedule_id"] != self.schedule_id):
                    break
                self.index = i
                self.open_task()
                return
            self.schedule = None
            self.lines = ["Task or schedule changed. Return to Operations and check the selection."]
            self.count = 1

    def handle(self, key):
        if key == "\033":
            if self.task:
                self.task.cancel()
            if self.task_id:
                return "back"
            if self.lines:
                self.lines = []
                self.index = self.saved
                return
            return "back"
        if self.task:
            return
        if key == "\x12":
            self.request()
        elif key == "\t" and not self.lines:
            self.section = SECTIONS[(SECTIONS.index(self.section) + 1) % len(SECTIONS)]
            self.options = []
            self.index = 0
            self.request()
        elif self.lines and self.schedule and key in ("\x19", "\x10"):
            s = self.schedule
            if key == "\x19":
                if not s["approval"] or not s["enabled"] or s["approved_ms"] == s["next_ms"]:
                    return
                self.request("schedule.approve", schedule_id=s["schedule_id"], next_ms=s["next_ms"])
            else:
                action = "pause" if s["enabled"] else "resume"
                self.request("schedule." + action, schedule_id=s["schedule_id"])
        elif self.activate(key, pan=False):
            self.saved = self.index
            if self.section != SECTIONS[0]:
                self.schedule = None
                self.lines = recorded(self.options[self.index][0])
                self.index = 0
                self.count = len(self.lines)
                return
            self.open_task()

    def open_task(self):
        (t, self.schedule), title = self.options[self.index]
        self.details = [title, "Task " + t["task_id"], "Directory " + json.dumps(t["cwd"]),
                        "Arguments " + json.dumps(t["argv"])]
        if self.schedule:
            s = self.schedule
            self.details.append(f"Occurrence {s['next_ms']} · missed {s['missed']} · last {s['last_result'] or '—'}")
        self.request("task.history", task_id=t["task_id"])

    def draw(self, screen, width, height, color, accent, highlight, reset):
        self.rows = max(1, height - 4)
        hint = "Tab sections · Enter details · Ctrl-W watchers · Ctrl-R refresh · Esc back"
        if self.lines:
            lines = [part for line in self.lines for part in wrap(line, width)]
            body = self.detail_page(lines)
            hint = "↑ ↓ scroll · " + ("Esc operations" if self.task_id else "Esc back")
            if self.schedule:
                s = self.schedule
                hint = ("Ctrl-P pause" if s["enabled"] else "Ctrl-P resume") + " · " + hint
                if s["approval"] and s["enabled"] and s["approved_ms"] != s["next_ms"]:
                    hint = "Ctrl-Y approve occurrence · " + hint
        else:
            empty = {"Saved tasks": "No saved tasks · hr task create -- PROGRAM",
                     "Triggers": "No triggers · hr trigger --help",
                     "Workflows": "No workflows · hr workflow --help"}
            body = self.choices(width, color, highlight) or ([] if self.task else [empty.get(self.section, "")])
        sub = "State          Next local time     Program & schedule" if self.section == SECTIONS[0] else "State          Name · Details"
        tabs = "   ".join(f"[{s}]" if s == self.section else s for s in SECTIONS)
        if self.task_id:
            tabs = "Schedule" if self.schedule_id else "Task"
            if not self.lines:
                body = []
                hint = "Esc operations"
        heading = ("Operations  /  Automation  /  " if self.task_id else "Automation  /  ") + tabs
        self.paint(screen, width, height, color, accent, reset, heading,
                   "Recorded details" if self.lines else sub, body,
                   "Loading…" if self.task else "Recorded states · Refresh on demand", hint)
