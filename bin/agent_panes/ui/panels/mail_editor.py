"""Present live terminal identity, team permissions and wake policy separately."""
from agent_panes.agents import profiles
from agent_panes.settings import mail
from agent_panes.ui.panels.profile_editor import field


def describe(t):
    status = t.get("status")
    if isinstance(status, dict):
        status = status.get("state")
    return " · ".join(filter(None, (t["address"], t.get("name"), status, t.get("cwd"))))


def open_mail(menu, selected=None, section="Mailboxes", offer=None):
    depth = len(menu.stack)

    def refresh(notice=""):
        del menu.stack[depth:]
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
                    msg += f" Cancelled {result['cancelled']} pending notices."
                refresh(msg)
            menu.request(mail.change(name, identities.get(name), action, values), done)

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
            draft = dict(mode="manual", daily=8, sender="", quiet="")
            if name in routes:
                draft.update({k: routes[name][k] or "" for k in draft})
            def save():
                values = {k:v for k,v in draft.items() if v != ""}
                if values["mode"] != "auto":
                    values.pop("sender", None)
                menu.confirm("Save wake route?", "Changing mode or sender cancels pending wakes.",
                             lambda: change(name, "wake", values))
            def items():
                rows = [field(menu, draft, "mode", "Delivery", choices=["manual", "approval", "auto"])]
                if draft["mode"] == "auto":
                    rows.append(field(menu, draft, "sender", "Trusted sender",
                                      choices=["operator", *(n for n in identities if n != name)]))
                return rows + [field(menu, draft, "daily", "Daily wake limit", int),
                               field(menu, draft, "quiet", "Quiet HH:MM-HH:MM"),
                               ("+ Save wake route", "", save)]
            menu.push("Wake-ups · " + name, "Delivery requires hr wake serve or periodic hr wake tick.", items)

        def manage(name):
            row = identities[name]
            choices = [("Teams & permissions", row["team"] + " / " + row["role"], lambda: permissions(name))]
            if row["address"]:
                choices += [("Wake-ups", routes.get(name, {}).get("mode", "manual"), lambda: wakes(name)),
                            ("Unbind", row["address"], lambda: menu.confirm(f"Unbind {name}?",
                             "Retains mail history. Clears related wake routes. The terminal stays open.",
                             lambda: change(name, "unbind", {})))]
            menu.push(name, "Mailbox settings", lambda: choices)

        if section == "Mailboxes":
            for t in sorted(live, key=lambda t: mail.pin(t) != selected):
                if mail.pin(t) not in occupied:
                    options.append(("+ Bind " + t["address"], describe(t), lambda t=t: choose(t)))
        for name, row in sorted(identities.items(), key=lambda pair: mail.pin(pair[1]) != selected):
            addr = row["address"] or "unbound"
            state = "live" if mail.pin(row) in available else "offline"
            if section == "Wake-ups":
                if state == "live":
                    options.append((name, routes.get(name, {}).get("mode", "manual"), lambda n=name: wakes(n)))
            elif section == "Teams & permissions":
                options.append((name, row["team"] + " / " + row["role"], lambda n=name: permissions(n)))
            else:
                options.append((name, f"{addr} · {state} · {row['team']} / {row['role']}", lambda n=name: manage(n)))
        if not options:
            options.append(("No agents available", "Launch a profile with hr NAME", menu.pop))
        menu.push(section, "Select a terminal or a named mailbox. Esc returns to Settings.", lambda: options)
        if offer and not menu.notice:
            term = next((t for t in live if mail.pin(t) == selected), None)
            if term and selected not in occupied:
                bind(offer, term)
            else:
                menu.notice = "Profile saved. The selected terminal is unavailable or already bound."
    refresh()
