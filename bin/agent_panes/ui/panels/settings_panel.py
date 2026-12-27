"""Interactive operator settings, shared by the standalone CLI and popup."""
import asyncio
import os

from agent_panes.automation.runner_health import runner_hint, services
from agent_panes.settings import mail, profile_file, tmux_options as opts
from agent_panes.shared.formatting import picker_color
from agent_panes.ui.components.screen import Screen
from agent_panes.ui.panels import mail_editor, profile_editor, watcher_panel
from agent_panes.ui.panels.settings_menu import Menu
from agent_panes.ui.theme import palette


class Settings(Menu):
    def __init__(self, events, inspect, term=None):
        super().__init__(events)
        mail.operator()
        self.inspect = inspect
        self.term = term
        self.selected = mail.pin(term) if term and "created_ms" in term else None
        self.push("Agent Panes", "Choose a category. Changes require an explicit save or confirmation.", self.home)

    def home(self):
        rows = [("Agents & profiles", "Launch aliases, skills and MCP", self.profiles),
                ("Mailboxes", "Bind or reconnect a terminal", lambda: mail_editor.open_mail(self, self.selected)),
                ("Teams & permissions", "Roles and delivery limits", lambda: mail_editor.open_mail(self, self.selected, "Teams & permissions")),
                ("Keyboard shortcuts", "tmux prefix keys", lambda: self.options_page("Shortcuts")),
                ("Notifications", "Toast style and events", lambda: self.options_page("Notifications")),
                ("Wake-ups", "Delivery and quiet hours", lambda: mail_editor.open_mail(self, self.selected, "Wake-ups")),
                ("Appearance", "Grouping, preview and colors", lambda: self.options_page("Appearance")),
                ("Watchers", "Conditional checks and alert routing", lambda: watcher_panel.open_page(self)),
                ("Diagnostics", "Paths and configuration", self.diagnostics),
                ("Environment", "Forward exports to all new agents", self.environment)]
        if self.term:
            rows.insert(0, ("Selected agent", mail_editor.describe(self.term), self.configure))
        return rows

    def configure(self):
        entry = self.term.get("card_entry") or {}
        name = entry.get("alias")
        raw, profiles = profile_file.load()
        app = (self.term.get("status") or {}).get("app") or self.term.get("agent") or ""
        command = {"kiro": "kiro-cli", "claude-code": "claude"}.get(app, app)
        if command not in ("kiro-cli", "codex", "claude", "opencode"):
            command = ""
        membership = f"{entry['team']} / {entry['role']}" if entry.get("role") else "Current mailbox role and limits"
        self.push("Selected agent", mail_editor.describe(self.term), lambda: [
            ("Edit profile" if name in profiles else "+ Create profile", name or command,
             lambda: self.edit(raw, profiles.get(name), name or "", command, offer=not name)),
            ("Mailboxes", "Bind or update permissions", lambda: mail_editor.open_mail(self, self.selected)),
            ("Teams & permissions", membership,
             lambda: mail_editor.open_mail(self, self.selected, "Teams & permissions")),
            ("Wake-ups", "Delivery and quiet hours",
             lambda: mail_editor.open_mail(self, self.selected, "Wake-ups"))])

    def edit(self, raw, original, name, command, offer=False):
        def finish(alias):
            self.stack = self.stack[:1]
            self.index = self.stack[0].index
            if offer:
                mail_editor.open_mail(self, self.selected, offer=alias)
                return
            self.notice = f"Saved. Run hr {alias} or open Mailboxes to bind an existing terminal."
        profile_editor.edit(self, raw, original, name, command, finish)

    def environment(self):
        raw, doc = profile_file.load_document()
        names = doc.get("environment", {}).get("forward", [])

        def update(value):
            names[:] = profile_editor.csv(value)

        def save():
            profile_file.save_forward(raw, names)
            self.pop()
            self.notice = "Saved global forwarding for new agent launches."

        def items():
            text = ", ".join(names)
            return [("Forward names", text or "None", lambda: self.ask(
                "Comma-separated export names", text, update)),
                    ("+ Save forwarding", "Skip names missing from the shell", save)]

        self.push("Environment", "Core saves values on disk. Only include non-secret exports.", items)

    def profiles(self):
        raw, profiles = profile_file.load()
        def create():
            choices = {"Codex": "codex", "Claude": "claude", "Kiro": "kiro-cli", "OpenCode": "opencode", "Other": ""}
            self.choose("Program", list(choices), None, lambda k: self.edit(raw, None, "", choices[k]))
        self.push("Profiles", "New profiles bind automatically when launched with hr NAME.",
                  lambda: [("+ New profile", "Choose a program", create)] + [
                      (n, p["command"] + " · " + p.get("team", "default"), lambda n=n: self.edit(raw, profiles[n], n, ""))
                      for n,p in profiles.items()])

    def options_page(self, group):
        raw, original = opts.load()
        draft = original.copy()
        if group == "Shortcuts":
            labels = {k: v[0] for k,v in opts.KEYS.items()}
            hint = "After prefix · letter, M-a, C-g, F1–F12 or off. Occupied keys are protected."
        elif group == "Notifications":
            labels = {"toast-style": "Style", **opts.ALERTS}
            hint = "Auto uses corner notifications when supported. Status uses the tmux message bar."
        else:
            labels = {"group":"Group agents by", "preview-live":"Follow preview",
                      **{k:v[0] for k,v in opts.STYLE.items()}}
            hint = "Use color names, #rrggbb or colour0–colour255. Reopen the view for changes."
        def save():
            changes = {k: draft[k] for k in labels if draft[k] != original[k]}
            if changes:
                opts.save(raw, original, changes)
            self.pop()
            self.notice = "Saved tmux preferences." if changes else "No changes."
        def items():
            return [profile_editor.field(self, draft, k, label, choices=opts.CHOICES.get(k))
                    for k,label in labels.items()] + [("+ Save", "Apply and remember", save)]
        self.push(group, hint, items)

    def diagnostics(self):
        report = self.inspect()
        rows = [("Action needed", err, lambda err=err: setattr(self, "notice", err)) for err in report["errors"]]
        def explain(text):
            return lambda: setattr(self, "notice", text)
        rows.extend([("tmux & Core", "hr doctor", explain("Run hr doctor from the operator shell.")),
                     ("Stored work", "hr health", explain("Run hr health to check queues and ledgers."))])
        for name, state in services().items():
            hint = runner_hint(name, state)
            rows.append((name + " runner", state + " · " + hint, explain(hint)))
        rows.extend([("Profile file", report["config"], self.profiles), ("tmux preferences", str(opts.path()), explain(str(opts.path())))])
        for group in ("paths", "agents", "profiles"):
            rows.extend((name, path or "missing", explain(path or name + " missing")) for name, path in report[group].items())
        self.push("Diagnostics", f"hr {report['version']} · Python {report['python']} · hr setup check for full paths",
                  lambda: rows)


async def run(inspect):
    highlight, accent = palette("", "")
    with Screen() as screen:
        panel = Settings(screen.events, inspect)
        reset = True
        while True:
            width, height = os.get_terminal_size()
            panel.draw(screen, max(1, width-1), height, picker_color(), accent, highlight, reset)
            event = await screen.events.get()
            reset = event == "resize"
            if isinstance(event, tuple):
                panel.loaded(*event[1:])
            elif event in ("\x03", "\x04") or (not reset and panel.handle(event) == "back"):
                if panel.task:
                    panel.task.cancel()
                return 0
