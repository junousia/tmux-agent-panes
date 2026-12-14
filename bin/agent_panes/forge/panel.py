"""Native Git and CI controls. Rendering never initiates provider requests."""
import asyncio
import subprocess
import time

from agent_panes.ui.panels.action_panel import Panel
from agent_panes.integrations.herdr.core import agent_name
from agent_panes.ui.dashboard.dashboard_layout import fit, sgr
from agent_panes.shared.formatting import clean
from agent_panes.shared.ipc import panel_request


def history(state):
    for row in reversed(state["audit"]):
        stamp = time.strftime("%m-%d %H:%M:%S", time.localtime(row["time"]))
        yield f"{stamp}  {row['decision']}"
        yield "    " + row["scope"]


def reviews(state):
    for row in state["reviews"]:
        yield f"{row['number']} · {row['title']} → {row['target']}"
        yield row["url"]
        ci = row.get("ci", {})
        yield "CI · " + ci.get("state", "unavailable")
        for job in ci.get("jobs", []):
            yield f"  {job['state']:<11} {job['name']}"
        yield ""


class ForgePanel(Panel):
    def __init__(self, term, events):
        self.target = {k: term.get(k) for k in ("address", "created_ms", "cwd", "checkout")}
        self.name = clean(agent_name(term))
        self.events = events
        self.state = {}
        self.split = False
        self.options = []
        self.rows = 1
        self.notice = ""
        self.reset()
        self.request("status")

    def reset(self):
        self.page = "Git & CI"
        self.pending = None
        self.lines = []
        self.offset = self.index = 0

    def request(self, action):
        self.notice = ""
        self.task = asyncio.create_task(self.fetch(action))

    async def fetch(self, action):
        try:
            response = await panel_request("forge-controls", action=action, **self.target,
                                           context=self.state.get("context"))
        except (ValueError, OSError, subprocess.CalledProcessError, asyncio.TimeoutError) as error:
            response = {"error": clean(str(error)) or "Timed out. Check status with Ctrl-R."}
        self.events.put_nowait((self, asyncio.current_task(), response))

    def loaded(self, task, state):
        if self.task is not task:
            return
        self.task = None
        self.reset()
        self.options = []
        if "error" in state:
            self.notice = state["error"] + " · Ctrl-R refresh"
            return
        self.state = state
        rule = state["rule"]
        if state["project"]:
            owner = state["owner"] or "checkout"
            self.options.append(("reviews", "Reviews & jobs   ·   " +
                                 (state.get("badge") or {}).get("label", "watching")))
            self.options.append(("unwatch", f"Stop watching   ·   {owner}"))
            if not rule and owner == self.target["address"] and state["idle"]:
                self.options.extend([("dry-run-ci", "Start dry run   ·   1 hour"),
                                     ("auto-ci", "Enable CI investigations   ·   1 hour")])
        else:
            self.options.append(("watch", "Watch branch   ·   origin"))
        if rule:
            self.options.append(("stop-auto", "Stop automation   ·   this tmux server"))
        self.options.append(("audit", f"Automation history   ·   {len(state['audit'])} decisions"))

    def handle(self, key):
        if self.task:
            if key == "\033" and not self.pending:
                self.task.cancel()
                return "back"
            return
        if key == "\033":
            if not self.lines:
                return "back"
            self.reset()
        elif key == "\x12":
            self.reset()
            self.request("status")
        elif key == "\x19" and self.pending:
            self.request(self.pending)
        elif self.activate(key):
            action, label = self.options[self.index]
            self.index = self.offset = 0
            self.page = label.split("   ")[0]
            if action in ("audit", "reviews"):
                rows = history if action == "audit" else reviews
                self.lines = list(rows(self.state)) or ["No entries yet."]
            else:
                self.pending = action
                rule = self.state["rule"]
                self.lines = {
                    "watch": ["Query origin for this checkout and follow its current branch.",
                              "For custom remotes or self-managed GitLab use hr forge --watch."],
                    "unwatch": ["Stop this checkout's shared watch, including its automation."],
                    "stop-auto": ["Stop the server rule. Submitted prompts cannot be recalled.",
                                  rule["scope"] if rule else ""],
                    "dry-run-ci": ["Record eligible failures for one hour. No prompts will be sent."],
                    "auto-ci": ["Authorize unattended investigation prompts for one hour.",
                                "Future failures on this branch · matching HEAD · idle agent only",
                                "At most 3 per hour · agent retains its usual permissions and costs."],
                }[action]
                if action != "stop-auto":
                    self.lines += ["", self.target["checkout"]]
                    if self.state["project"]:
                        self.lines.append(self.state["project"])

    def draw(self, screen, width, height, color, accent, highlight, reset):
        self.rows = max(1, height - 4)
        head = self.page + " · " + self.name + " · " + self.target["address"]
        sub = self.state.get("project") or self.target["checkout"] or self.target["cwd"]
        rule = self.state.get("rule")
        hint = "Automation off"
        if rule:
            expiry = time.strftime("%H:%M", time.localtime(rule["expires"]))
            hint = f"{rule['mode']} until {expiry} · {rule['scope']}"
        elif self.state.get("project"):
            if self.state["owner"] != self.target["address"]:
                hint += " · Requires a watch for this agent"
            elif not self.state["idle"]:
                hint += " · Agent must report idle"
        split = bool(not self.lines and width >= 92 and self.state and self.options)
        reset = reset or self.split != split
        self.split = split
        if self.lines:
            self.count = len(self.lines)
            self.index = min(self.index, max(0, self.count - self.rows))
            body = [fit(clean(line)[self.offset:], width) for line in self.lines[self.index:self.index+self.rows]]
            footer = ("Ctrl-Y confirm · " if self.pending else "") + "↑ ↓ scroll · ← → pan · Esc back"
        else:
            left = min(58, width // 2) if split else width
            body = self.choices(left - 1, color, highlight)
            footer = "↑ ↓ select · Enter open · Ctrl-R refresh · Esc back"
        if self.task:
            hint = "Applying…" if self.pending else "Loading…"
        if split:
            panel = self.summary(width - left - 2, color, accent, hint)
            border = sgr("│ ", "2", color)
            screen.paint([(0, 0, width, [sgr(fit(head, width), "1;" + accent, color),
                                         sgr(fit(clean(sub), width), "2", color)]),
                          (0, 2, left, (body + [""] * self.rows)[:self.rows]),
                          (left, 2, width-left, [border + s for s in (panel + [""]*self.rows)[:self.rows]]),
                          (0, height-2, width, [fit(self.notice or clean(hint), width),
                                               sgr(fit(footer, width), accent, color)])], reset)
        else:
            self.paint(screen, width, height, color, accent, reset, head, clean(sub), body, clean(hint), footer)

    def summary(self, width, color, accent, hint):
        status = self.state["badge"] or {}
        tone = {"failed": "31", "running": "33", "passed": "32"}.get(status.get("state"), "2")
        def line(value, style=""):
            return sgr(fit(clean(value), width), style, color)

        rows = [line("Checkout", "1;" + accent), line(self.target["checkout"]),
                line("● " + status.get("label", "Not watched"), tone), ""]
        for review in self.state["reviews"][:3]:
            rows.append(line(f"{review['number']} · {review['title']}", "1"))
            for job in review.get("ci", {}).get("jobs", [])[:4]:
                rows.append(line(job["state"] + "  ·  " + job["name"],
                                 {"failed": "31", "running": "33", "passed": "32"}.get(job["state"], "2")))
        rows += ["", line("Server automation", "1;" + accent), line(hint)]
        if self.state["audit"]:
            rows += ["", line("Recent decisions", "1;" + accent)]
            rows.extend(line(row) for row in list(history(self.state))[::2][:4])
        return rows
