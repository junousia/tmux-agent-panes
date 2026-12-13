"""Item-scoped action menu and on-demand job viewer for the native Inbox."""
import asyncio
import subprocess
import time

from .dashboard_layout import fit, sgr
from .dashboard_screen import MOUSE
from .formatting import clean
from .ipc import inspect_job


def actions(item):
    options = []
    if item.get("ref"):
        options.append(("jobs", "Inspect CI jobs"))
    if item["live"]:
        options.append(("enter", "Focus agent"))
    if item["state"] == "pending":
        options.append(("ctrl-a", "Acknowledge"))
    if item["live"] and (item["state"] == "pending" or item.get("snoozed_until", 0) > time.time()):
        wake = item.get("snoozed_until", 0) > time.time()
        options.append(("ctrl-s", "Wake agent" if wake else "Snooze agent for 10 minutes"))
    if item["state"] != "dismissed":
        options.append(("ctrl-x", "Dismiss"))
    return options


class ActionPanel:
    def __init__(self, item, events):
        self.item = item
        self.events = events
        self.page = "Actions"
        self.options = actions(item)
        self.index = self.offset = 0
        self.jobs = []
        self.lines = []
        self.notice = ""
        self.task = None

    def cancel(self):
        if self.task:
            self.task.cancel()
            self.task = None

    async def fetch(self, job_id):
        try:
            response = await inspect_job(self.item["id"], job_id)
        except asyncio.TimeoutError:
            response = {"error": "Job request timed out."}
        except (ValueError, OSError, subprocess.CalledProcessError) as error:
            response = {"error": clean(str(error))}
        self.events.put_nowait((self, asyncio.current_task(), response))

    def loaded(self, task, response):
        if self.task is not task:
            return
        self.task = None
        if "error" in response:
            self.notice = response["error"]
        elif "jobs" in response:
            self.jobs = sorted(response["jobs"], key=lambda j: j["state"] != "failed")
            self.page = "CI jobs"
            self.index = 0
        else:
            self.page = "Log tail"
            self.lines = response["lines"] or ["No output."]
            self.index = max(0, len(self.lines) - self.rows)
            self.offset = 0

    def draw(self, screen, width, height, color, accent, highlight, reset):
        self.rows = max(1, height - 4)
        head = self.page + " · " + self.item["message"]
        sub = self.item.get("url") or self.item["name"]
        if self.page == "Log tail":
            sub = self.jobs[self.job_index]["name"] + " · " + str(len(self.lines)) + " captured lines"
            self.index = min(self.index, max(0, len(self.lines) - self.rows))
            body = [fit(line[self.offset:], width) for line in self.lines[self.index:self.index + self.rows]]
            footer = "↑ ↓ scroll · PgUp PgDn page · ← → pan · Esc jobs"
            hint = "Local view · Automatic redaction can miss secrets"
        else:
            labels = ([name for _, name in self.options] if self.page == "Actions" else
                      [f"{j['state']:<11} {j['name']}" + ("" if j.get("id") else " · no log")
                       for j in self.jobs])
            self.start = max(0, self.index - self.rows + 1)
            body = []
            for i, label in enumerate(labels[self.start:self.start + self.rows], self.start):
                style = highlight if i == self.index else ("31" if label.startswith("failed ") else "")
                body.append(sgr(fit(("▌ " if i == self.index else "  ") + label, width), style, color))
            footer = "↑ ↓ select · Enter " + ("run" if self.page == "Actions" else "view log") + " · Esc back"
            hint = self.notice or ("Jobs captured when this alert arrived" if self.jobs else "")
            if self.task:
                hint = "Loading… · Esc cancel"
        content = [sgr(fit(head, width), "1;" + accent, color), sgr(fit(sub, width), "2", color)]
        content.extend((body + [""] * self.rows)[:self.rows])
        content.extend([fit(hint, width), sgr(fit(footer, width), accent, color)])
        screen.paint([(0, 0, width, content[:height])], reset)

    def handle(self, key):
        self.notice = ""
        if self.task:
            if key == "\033":
                self.cancel()
            return
        if key == "\033":
            if self.page == "Actions":
                return "back"
            if self.page == "Log tail":
                self.page, self.index, self.lines = "CI jobs", self.job_index, []
            else:
                self.page, self.index, self.jobs = "Actions", 0, []
            return
        log = self.page == "Log tail"
        count = len(self.lines) if log else len(self.jobs if self.page == "CI jobs" else self.options)
        mouse = MOUSE.fullmatch(key)
        if mouse:
            button, _, y = map(int, mouse.groups()[:3])
            if mouse[4] == "m":
                return
            if button in (64, 65):
                key = "\033[A" if button == 64 else "\033[B"
            elif not log and button == 0 and 0 <= y - 3 < self.rows and self.start + y - 3 < count:
                self.index = self.start + y - 3
                return
        if key in ("\033[A", "\033[B", "\033[5~", "\033[6~"):
            step = self.rows if key.endswith("~") else 1
            delta = step if key.endswith(("B", "6~")) else -step
            self.index = max(0, min(count - (self.rows if log else 1), self.index + delta))
        elif log and key in ("\033[C", "\033[D"):
            limit = max(map(len, self.lines), default=0)
            self.offset = max(0, min(limit - 1, self.offset + (16 if key.endswith("C") else -16)))
        elif not log and key == "\r" and count:
            job_id = None
            if self.page == "Actions":
                action = self.options[self.index][0]
                if action != "jobs":
                    return action
            else:
                self.job_index = self.index
                job_id = self.jobs[self.index].get("id")
                if not job_id:
                    self.notice = "No provider log for this check."
                    return
            self.task = asyncio.create_task(self.fetch(job_id))
