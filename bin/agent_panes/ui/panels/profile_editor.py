"""Profile drafts stay in memory until the operator explicitly saves."""
import shlex
from pathlib import Path

from agent_panes.agents import cards, profiles
from agent_panes.settings import profile_file


ROLE_HINTS = {
    "worker": "Can delegate an existing request only",
    "peer": "Can start requests within the team",
    "coordinator": "Can start requests and broadcast to the team",
    "observer": "Cannot send messages or receive requests",
}


def csv(value):
    return list(dict.fromkeys(t.strip() for t in value.split(",") if t.strip()))


def field(menu, data, key, label, convert=str, choices=None, descriptions=None):
    value = data.get(key, "")
    def update(text):
        data[key] = convert(text)
    if choices:
        return label, value, lambda: menu.choose(
            label, choices, value, update, ROLE_HINTS if key == "role" else descriptions)
    return label, value, lambda: menu.ask(label, value, update)


def skill_editor(menu, skills, index=None):
    skill = skills[index].copy() if index is not None else dict(id="", name="", description="", tags=[])

    def save():
        key = skill["id"]
        candidate = dict(skill, name=skill["name"] or key, description=skill["description"] or skill["name"] or key,
                         tags=skill["tags"] or [key])
        updated = list(skills)
        if index is None:
            updated.append(candidate)
        else:
            updated[index] = candidate
        skills[:] = cards.metadata({"skills": updated}, "draft")["skills"]
        menu.pop()

    def remove():
        del skills[index]
        menu.pop()

    def items():
        rows = [field(menu, skill, k, title) for k, title in
                (("id", "Skill ID"), ("name", "Display name"), ("description", "Description"))]
        tags = ", ".join(skill["tags"])
        rows.extend([("Tags", tags, lambda: menu.ask("Comma-separated tags", tags,
                                                      lambda text: skill.update(tags=csv(text)))),
                     ("+ Keep skill", "In this draft", save)])
        if index is not None:
            rows.append(("Remove skill", "From draft", remove))
        return rows
    menu.push("Skill", "Enter an ID. Empty fields default to the skill ID.", items)


def skills_page(menu, skills):
    def toggle(key):
        skills.append(dict(id=key, name=key.title(), description=key.title(), tags=[key]))

    def items():
        ids = {s["id"].casefold() for s in skills}
        return ([("+ Custom skill", "ID, name, description and tags", lambda: skill_editor(menu, skills))]
                + [(s["name"], "✓ " + ", ".join(s["tags"]), lambda i=i: skill_editor(menu, skills, i))
                   for i, s in enumerate(skills)]
                + [("+ " + key.title(), "Add", lambda k=key: toggle(k)) for key in
                   ("python", "review", "architecture", "testing", "documentation", "git", "devops") if key not in ids])
    menu.push("Skills", "Select an existing skill to edit or remove it. Esc returns to your draft.", items)


def edit(menu, raw, original, name, command, finish):
    new = original is None
    alias = {"alias": name}
    draft = dict(original or {"command": command, "args": ["chat"] if command == "kiro-cli" else []})
    draft.setdefault("team", "default")
    draft.setdefault("role", "worker")
    draft.setdefault("daily", 100)
    skills = list(draft.get("skills", []))

    def save():
        fields = {k: v for k, v in draft.items() if v != "" or k == "command"}
        if skills:
            fields["skills"] = skills
        else:
            fields.pop("skills", None)
        profile_file.save(raw, alias["alias"], fields, new)
        finish(alias["alias"])

    def items():
        args = shlex.join(draft.get("args", []))
        exports = ", ".join(draft.get("env", []))
        tools = ", ".join(draft.get("tools", profiles.DEFAULT_TOOLS))
        rows = [field(menu, alias, "alias", "Launch alias") if new else
                ("Launch alias", name, lambda: setattr(menu, "notice", "Create another profile to use a new alias.")),
                field(menu, draft, "command", "Program"),
                ("Arguments", args, lambda: menu.ask("Arguments", args, lambda v: draft.update(args=shlex.split(v)))),
                field(menu, draft, "name", "Display name"), field(menu, draft, "description", "Description"),
                field(menu, draft, "version", "Card version"), field(menu, draft, "team", "Team"),
                field(menu, draft, "role", "Role", choices=["worker", "coordinator", "observer"]),
                field(menu, draft, "daily", "Messages per day", int),
                ("Skills", ", ".join(s["id"] for s in skills) or "Choose…", lambda: skills_page(menu, skills)),
                ("MCP", "on" if draft.get("mcp") else "off", lambda: draft.update(mcp=not draft.get("mcp")))]
        if draft.get("mcp") or Path(draft["command"]).name not in ("codex", "claude"):
            rows.extend([field(menu, draft, "mcp_python", "MCP Python"),
                         ("MCP tools", tools, lambda: menu.ask("Tool names", tools, lambda v: draft.update(tools=csv(v))))])
        rows.append(("Environment names", exports or "Default", lambda: menu.ask(
            "Export names, comma-separated. Core saves values on disk.", exports, lambda v: draft.update(env=csv(v)))))
        return rows + [("+ Save profile", "Apply on next launch", save)]
    menu.push("New profile" if new else "Edit " + name,
              "Enter edits a field. Save writes agents.toml. Esc discards this draft.", items)
