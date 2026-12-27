"""Shared configuration and audit browser. No check runs while drawing."""
import shlex
import time

from agent_panes.api.headless import execute
from agent_panes.automation.runner_health import runner_hint, services
from agent_panes.automation.watchers import config
from agent_panes.settings import files, watcher_file, mail
from agent_panes.ui.panels.profile_editor import field
from agent_panes.ui.panels.settings_menu import Menu


def stamp(ms):
    return time.strftime("%m-%d %H:%M", time.localtime(ms / 1000)) if ms else "due"


def summary(item):
    if not item:
        return "never run"
    if item["state"] == "error":
        return item["kind"]
    return f"{item['sent']} sent · {item['suppressed']} skipped · {item['limited']} limited"


def editor(menu, refresh, name=None):
    raw = files.read(config.path())
    settings = config.read(raw)
    original = settings[name] if name else {}
    draft = dict(config.DEFAULTS, **original)
    if isinstance(draft.get("command"), list):
        draft["command"] = shlex.join(draft["command"])
    draft.setdefault("min_severity", "info")
    alias = {"name": name or ""}

    def save():
        fields = {k:v for k,v in draft.items() if v != ""}
        watcher_file.save(raw, alias["name"], fields, not name)
        refresh("Saved. Use Dry run to check routing. Scheduled checks require hr watcher serve.")

    def items():
        rows = [] if name else [field(menu, alias, "name", "Name")]
        rows.extend([field(menu, draft, "command", "Command"),
                     field(menu, draft, "cwd", "Directory"),
                     field(menu, draft, "every", "Interval"),
                     field(menu, draft, "timeout", "Timeout"),
                     field(menu, draft, "recipient", "Mailbox"),
                     field(menu, draft, "skill", "Or idle skill"),
                     field(menu, draft, "team", "Team filter"),
                     field(menu, draft, "instruction", "Instruction"),
                     field(menu, draft, "deduplicate", "Fingerprint field"),
                     field(menu, draft, "min_severity", "Minimum severity", choices=config.SEVERITIES),
                     field(menu, draft, "cooldown", "Reopen cooldown"),
                     field(menu, draft, "daily_limit", "Daily requests", int)])
        for k, label in (("notify_resolved", "Notify resolved"), ("wake", "Use wake policy")):
            rows.append((label, "on" if draft[k] else "off", lambda k=k: draft.update({k: not draft[k]})))
        return rows + [("+ Save watcher", "Runner picks up changes automatically", save)]
    menu.push(name or "New watcher", "Trusted program and args. Leave command blank for external events only.", items)


def open_page(menu):
    mail.operator()
    root = len(menu.stack)
    menu.push("Watchers", "Loading…", lambda: [])

    def refresh(notice=""):
        del menu.stack[root+1:]
        menu.index = menu.stack[-1].index = 0
        menu.notice = notice
        menu.request(execute("watcher.list", {}), show)

    def history(rows):
        choices = [(stamp(r["time_ms"]), summary(r), lambda r=r: setattr(menu, "notice",
                    r.get("message") or str(r.get("message_ids", [])))) for r in rows]
        menu.push("Watcher history", "Newest first · Enter shows receipts or error details",
                  lambda: choices or [("No recorded checks", "", menu.pop)])

    def preview(result):
        if "routing_error" in result:
            menu.notice = f"Dry run · {len(result['preview'])} qualifying · {result['routing_error']['message']}"
            return
        menu.notice = (f"Dry run · {len(result['preview'])} would go to {result.get('recipient', 'no recipient')}"
                       f" · {result['suppressed']} suppressed · {result['limited']} limited")

    def manage(row):
        name = row["name"]
        def invoke(action, done, **kw):
            menu.request(execute("watcher." + action, dict(name=name, **kw)), done)
        def confirm_target(card):
            if not card.get("address"):
                menu.notice = "Mailbox offline. Bind a live agent first."
                return
            menu.confirm(f"Accept {card['alias']} on {card['address']}?",
                         f"{card['team']} / {card['role']} · {card['workspace']} · future alerts go here",
                         lambda: invoke("retarget", lambda _: refresh("Recipient binding confirmed."),
                                        address=card["address"], created_ms=card["created_ms"]))

        action = "resume" if row["paused"] else "pause"
        rows = [("Edit", row["target"], lambda: editor(menu, refresh, name)),
                ("History", summary(row["last"]), lambda: invoke("history", history)),
                (action.title(), "", lambda: invoke(action, lambda _: refresh()))]
        if not row["target"].startswith("skill:"):
            rows.append(("Confirm recipient", row["target"],
                         lambda: menu.request(execute("agent.card", {"name":row["target"]}), confirm_target)))
        if row["every"]:
            rows.append(("Dry run", "Runs the check without delivery",
                         lambda: invoke("run", preview, dry_run=True)))
        menu.push(name, "Dry runs execute the configured program and consume guard budget.", lambda: rows)

    def show(rows):
        options = [("+ New watcher", "Scheduled script or external events", lambda: editor(menu, refresh))]
        for row in rows:
            state = "paused" if row["paused"] else stamp(row["next_ms"]) if row["every"] else "external"
            label = f"{state} · {row['target']} · {summary(row['last'])}"
            options.append((row["name"], label, lambda row=row: manage(row)))
        options.append(("Refresh", "Reload configuration and history", refresh))
        page = menu.stack[root]
        page.items = lambda: options
        state = services()["watcher"]
        page.hint = f"Next · target · last   |   {state} · {runner_hint('watcher', state)}"
    refresh()


class Watchers(Menu):
    def __init__(self, events):
        super().__init__(events)
        open_page(self)
