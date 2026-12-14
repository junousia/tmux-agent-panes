"""Item-scoped action menu and on-demand job viewer for the native Inbox."""
import asyncio
import subprocess
import time
import textwrap

from agent_panes.ui.components.text import fit
from agent_panes.ui.panels.action_panel import Panel
from agent_panes.shared.formatting import clean
from agent_panes.shared.ipc import inspect_job, bridge_request, attention as request_attention


def actions(item):
    options = []
    if item.get("ref"):
        options.append(("jobs", "Inspect CI jobs"))
        options.append(("threads", "Inspect review threads"))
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


class ActionPanel(Panel):
    def __init__(self, item, events):
        self.item = item
        self.events = events
        self.page = "Actions"
        self.options = actions(item)
        self.index = self.offset = 0
        self.jobs = []
        self.stack = []
        self.rows = 1
        self.context = {}
        self.sending = False
        self.lines = []
        self.notice = ""
        self.task = None

    def cancel(self):
        if self.task:
            self.task.cancel()
            self.task = None

    def request(self, action, **params):
        self.sending = action == "confirm"
        self.task = asyncio.create_task(self.fetch(action, params))

    async def fetch(self, action, params):
        try:
            response = await inspect_job(self.item["id"], params.pop("job_id", None), action, **params)
        except (ValueError, OSError, subprocess.CalledProcessError, asyncio.TimeoutError) as error:
            message = clean(str(error)) or "Request timed out."
            if action == "confirm":
                message = "Check Agents before retrying. " + message
            response = {"error": message}
        self.events.put_nowait((self, asyncio.current_task(), response))

    def push(self, page, options=(), lines=()):
        self.stack.append((self.page, self.options, self.lines, self.index, self.offset))
        self.page, self.options, self.lines = page, options, lines
        self.index = self.offset = 0

    def back(self):
        self.page, self.options, self.lines, self.index, self.offset = self.stack.pop()

    def loaded(self, task, response):
        if self.task is not task:
            return
        self.task = None
        if self.sending:
            self.sending = False
            while self.stack:
                self.back()
            self.notice = response.get("result") or response.get("error")
        elif "error" in response:
            self.notice = response["error"]
        elif "jobs" in response:
            self.jobs = sorted(response["jobs"], key=lambda j: j["state"] != "failed")
            if not self.jobs:
                self.notice = "No jobs captured for this alert."
                return
            self.push("CI jobs", [(j.get("id"), f"{j['state']:<11} {j['name']}" +
                                   ("" if j.get("id") else " · no log")) for j in self.jobs])
        elif "threads" in response:
            self.threads = response["threads"]
            if self.threads:
                self.push("Review threads", [(t["id"], t["name"]) for t in self.threads])
            else:
                self.notice = "No review threads on the first page."
        elif "targets" in response:
            if response["targets"]:
                self.push("Destination", response["targets"])
            else:
                self.notice = "No idle agents or supported executables found."
        elif "preview" in response:
            self.token = response["token"]
            self.push("Confirm investigation", lines=response["preview"])
        else:
            self.push("Log tail", lines=response["lines"] or ["No output."])
            self.index = max(0, len(self.lines) - self.rows)

    def draw(self, screen, width, height, color, accent, highlight, reset):
        self.rows = max(1, height - 4)
        head = self.page + " · " + self.item["message"]
        sub = self.item.get("url") or self.item["name"]
        if self.lines:
            lines = self.lines
            if self.page == "Confirm investigation":
                lines = [part for line in lines for part in
                         (textwrap.wrap(line, max(1, width // 2), replace_whitespace=False,
                                        drop_whitespace=False) or [""])]
                hint = "Only the prompt is sent · Expires in 2 minutes"
                footer = "Ctrl-Y confirm · Esc cancel · ↑ ↓ scroll"
            else:
                if self.page == "Log tail":
                    sub = self.jobs[self.job_index]["name"] + " · " + str(len(lines)) + " captured lines"
                hint = "Untrusted content · Automatic redaction can miss secrets"
                footer = "Ctrl-D investigate · ↑ ↓ scroll · PgUp PgDn page · ← → pan · Esc back"
            self.count = len(lines)
            self.index = min(self.index, max(0, self.count - self.rows))
            body = [fit(line[self.offset:], width) for line in lines[self.index:self.index + self.rows]]
        else:
            self.count = len(self.options)
            body = self.choices(width, color, highlight)
            footer = "↑ ↓ select · Enter open · Esc back"
            hint = {"CI jobs": "Jobs captured when this alert arrived",
                    "Review threads": "Untrusted comments · First 50 provider records",
                    "Destination": "Idle agents in this checkout and new Core sessions · Enter to preview"
                    }.get(self.page, "")
        if self.task:
            hint = "Submitting… · Check Agents if interrupted" if self.sending else "Loading… · Esc cancel"
        self.paint(screen, width, height, color, accent, reset, head, sub, body, hint, footer)

    def handle(self, key):
        self.notice = ""
        if self.task:
            if key == "\033" and not self.sending:
                self.cancel()
            return
        if key == "\033":
            if not self.stack:
                return "back"
            self.back()
            return
        if key == "\x19" and self.page == "Confirm investigation":
            self.request("confirm", token=self.token)
            return
        if key == "\x04" and self.page in ("Log tail", "Review thread"):
            self.request("destinations")
            return
        if self.activate(key, pan=self.page != "Confirm investigation"):
            action = self.options[self.index][0]
            if self.page == "Actions":
                if action not in ("jobs", "threads"):
                    return action
                self.request(action)
            elif self.page == "CI jobs":
                if not action:
                    self.notice = "No provider log for this check."
                    return
                self.job_index = self.index
                self.context = {"job_id": action}
                self.request("jobs", **self.context)
            elif self.page == "Review threads":
                self.context = {"comment": action}
                self.push("Review thread", lines=self.threads[self.index]["lines"])
            elif self.page == "Destination":
                self.request("prepare", target=action, **self.context)


ACTIONS = {"ctrl-a": "ack", "ctrl-x": "dismiss", "ctrl-s": "snooze"}


def perform(key, item, client, pid, source):
    item_id = item["id"]
    try:
        if key == "ctrl-s":
            seconds = 0 if item.get("snoozed_until", 0) > time.time() else 600
            request_attention("snooze", id=item_id, seconds=seconds)
            notice = "Snoozed for 10 minutes" if seconds else "Snooze cleared"
        elif key in ACTIONS:
            request_attention(ACTIONS[key], id=item_id)
            notice = "Acknowledged" if key == "ctrl-a" else "Dismissed"
        elif item["live"]:
            if bridge_request("focus", client=client, pid=pid, source=source,
                              address=item["address"], item_id=item_id):
                return
            notice = "The Agent Panes bridge is unavailable. Press Ctrl-R to retry."
        else:
            notice = "This agent has exited." if item["address"] else "No agent linked to this checkout."
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        notice = str(error)

    return notice
