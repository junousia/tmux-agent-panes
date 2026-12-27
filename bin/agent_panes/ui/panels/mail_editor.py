"""Present live terminal identity, team permissions and wake policy separately."""
from agent_panes.agents import profiles
from agent_panes.settings import mail
from agent_panes.ui.panels.profile_editor import field
from agent_panes.ui.panels.settings_menu import Menu


DELIVERY = {
    "manual": "Save mail without waking the agent",
    "approval": "Ask before waking for a request",
    "auto": "Wake for a trusted sender, ask for others",
}


def describe(t):
    status = t.get("status")
    if isinstance(status, dict):
        status = status.get("state")
    return " · ".join(filter(None, (t["address"], t.get("name"), status, t.get("cwd"))))


class CardMailbox(Menu):
    """Edit only the terminal shown on the card, including after a save."""

    def __init__(self, events, term):
        super().__init__(events)
        self.term = term
        open_mail(self, mail.pin(term), focused=True)


def open_mail(menu, selected=None, section="Mailboxes", offer=None, *, focused=False):
    depth = len(menu.stack)

    def refresh(notice=""):
        del menu.stack[depth:]
        if focused:
            menu.push("Mailbox", "Checking the selected terminal…", lambda: [])
        menu.index = menu.stack[-1].index
        menu.notice = notice
        menu.request(mail.inventory(), show)

    def show(data):
        live, identities, routes = data
        available = {mail.pin(t) for t in live}
        occupied = {mail.pin(i) for i in identities.values()}
        options = []

        def change(name, action, values):
            def done(result):
                msg = f"Updated {name}."
                if action == "wake":
                    notices = result["cancelled"]
                    subs = result["cancelled_subscriptions"]
                    if notices or subs:
                        msg += (f" Cancelled {notices} notice{'s' if notices != 1 else ''}"
                                f" and {subs} subscription{'s' if subs != 1 else ''}.")
                refresh(msg)
            menu.request(mail.change(name, identities.get(name), action, values,
                                     previous_route=routes.get(name)), done)

        def bind(name, term):
            previous = identities.get(name)
            if previous and mail.pin(previous) in available:
                raise ValueError(f"{name} is live. Unbind it explicitly before transferring.")
            values = dict(term)
            profile = profiles.load().get(name)
            if profile:
                values["membership"] = {k: profile[k] for k in ("team", "role", "daily")}
            info = values.get("membership") or previous or {"team": "default", "role": "peer"}
            warning = "Transfers mail history and clears old wake routes." if previous else "Bind this terminal?"
            menu.confirm(f"{name} → {term['address']} · {info['team']} / {info['role']}",
                         warning + " " + describe(term), lambda: change(name, "bind", values))

        def choose(term):
            names = sorted((set(identities) | set(profiles.load())) -
                           {k for k, row in identities.items() if mail.pin(row) in available})
            menu.push("Bind mailbox", describe(term), lambda: [
                ("+ New mailbox", "Enter an alias", lambda: menu.ask("Alias", "", lambda n: bind(n, term)))
            ] + [(n, "Transfer history" if n in identities else "Profile", lambda n=n: bind(n, term)) for n in names])

        def permissions(name):
            draft = {k: identities[name][k] for k in ("team", "role", "daily")}
            menu.push("Permissions · " + name, "Applies immediately. Edit Profiles separately for future launches.",
                      lambda: [field(menu, draft, "team", "Team"),
                               field(menu, draft, "role", "Role", choices=["peer", "worker", "coordinator", "observer"]),
                               field(menu, draft, "daily", "Messages per day", int),
                               ("+ Save permissions", "Current mailbox", lambda: change(name, "team", draft))])

        def wakes(name):
            original = routes.get(name, {})
            draft = dict(mode=original.get("mode", "manual"), daily=original.get("daily", 8),
                         sender=original.get("sender") or "", quiet=original.get("quiet") or "",
                         allow_results=original.get("allow_results", False))

            def toggle_results():
                draft["allow_results"] = not draft["allow_results"]

            def save():
                values = {k:v for k,v in draft.items() if v != ""}
                if values["mode"] != "auto":
                    values.pop("sender", None)
                if values["mode"] == "manual":
                    values["allow_results"] = False
                title, hint = "Save wake route?", "Keep outstanding wakes and subscriptions."
                if original and any(original[k] != values.get(k) for k in ("mode", "sender")):
                    hint = "Changing mode or sender cancels pending wakes and result subscriptions."
                elif values["allow_results"] and not original.get("allow_results"):
                    hint = "Requested final results can start a billable turn without further approval."
                if original.get("allow_results") and not values["allow_results"]:
                    title = "Revoke result wakes?"
                    if values["mode"] == original["mode"] and values.get("sender") == original["sender"]:
                        hint = "Cancel outstanding subscriptions and queued result wakes. Keep other notices."
                menu.confirm(title, hint, lambda: change(name, "wake", values))

            def items():
                rows = [field(menu, draft, "mode", "Delivery", choices=list(DELIVERY), descriptions=DELIVERY)]
                if draft["mode"] == "auto":
                    rows.append(field(menu, draft, "sender", "Trusted sender",
                                      choices=["operator", *(n for n in identities if n != name)]))
                rows += [field(menu, draft, "daily", "Daily wake limit", int),
                         field(menu, draft, "quiet", "Quiet HH:MM-HH:MM")]
                if draft["mode"] != "manual":
                    rows.append(("Result wakes", "on" if draft["allow_results"] else "off", toggle_results))
                return rows + [("+ Save wake route", "", save)]
            menu.push("Wake-ups · " + name, "Delivery requires hr wake serve or periodic hr wake tick.", items)

        def manage(name):
            row = identities[name]
            choices = [("Teams & permissions", row["team"] + " / " + row["role"], lambda: permissions(name))]
            if row["address"]:
                mode = routes.get(name, {}).get("mode", "manual")
                choices += [("Wake-ups", mode + " · " + DELIVERY[mode], lambda: wakes(name)),
                            ("Unbind", row["address"], lambda: menu.confirm(f"Unbind {name}?",
                             "Retains mail history. Clears related wake routes. The terminal stays open.",
                             lambda: change(name, "unbind", {})))]
            menu.push(name, "Mailbox settings · " + (row["address"] or "unbound"), lambda: choices)

        if focused:
            term = next((t for t in live if mail.pin(t) == selected), None)
            if not term or term.get("state") != "live":
                menu.stack[-1].hint = "Terminal changed or closed. Esc returns to the card."
                return
            alias = next((n for n, row in identities.items() if mail.pin(row) == selected), None)
            if alias:
                manage(alias)
            else:
                choose(term)
            # Replace the loading page only after building the editor successfully.
            del menu.stack[depth]
            return

        connected = occupied & available
        unbound = [t for t in live if mail.pin(t) not in occupied]
        for t in unbound:
            if section == "Mailboxes" or mail.pin(t) == selected or not connected:
                options.append(("+ Bind " + t["address"], describe(t), lambda t=t: choose(t)))
        for name, row in identities.items():
            addr = row["address"] or "unbound"
            state = "live" if mail.pin(row) in available else "offline"
            if section == "Wake-ups":
                if state == "live":
                    options.append((name, routes.get(name, {}).get("mode", "manual"), lambda n=name: wakes(n)))
            elif section == "Teams & permissions":
                options.append((name, row["team"] + " / " + row["role"], lambda n=name: permissions(n)))
            else:
                options.append((name, f"{addr} · {state} · {row['team']} / {row['role']}", lambda n=name: manage(n)))
        if selected:
            preferred = {name for name, row in identities.items() if mail.pin(row) == selected}
            if selected not in occupied:
                preferred.add("+ Bind " + selected[0])
            options.sort(key=lambda option: option[0] not in preferred)
        if not options:
            options.append(("No agents available", "Launch a profile with hr NAME", menu.pop))
        hint = "Select a terminal or a named mailbox. Esc returns to Settings."
        if selected and selected not in available:
            hint = "Selected terminal is offline. Check the target before making changes."
        elif unbound and not connected:
            hint = "No mailboxes connected. Bind a terminal to configure delivery."
        menu.push(section, hint, lambda: options)
        if offer and not menu.notice:
            term = next((t for t in live if mail.pin(t) == selected), None)
            if term and selected not in occupied:
                bind(offer, term)
            else:
                menu.notice = "Profile saved. The selected terminal is unavailable or already bound."
    refresh()
