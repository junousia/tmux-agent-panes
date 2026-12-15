"""Public metadata only. Never copy launch parameters or permissions into a card."""
import json
import os
from pathlib import Path
import re
import tempfile


def text(value, field, limit=120):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
        raise ValueError(f"Expected printable {field} (1–{limit} characters).")
    return value.strip()


def metadata(fields, alias):
    skills = fields.get("skills", [])
    if not isinstance(skills, list) or len(skills) > 64:
        raise ValueError("Expected up to 64 skills.")
    result = []
    ids = set()
    for skill in skills:
        if not isinstance(skill, dict):
            raise ValueError("Expected a skill table.")
        key = text(skill.get("id"), "skill id", 64)
        if key.casefold() in ids:
            raise ValueError(f"Duplicate skill {key}.")
        ids.add(key.casefold())
        tags = skill.get("tags")
        if not isinstance(tags, list) or not 1 <= len(tags) <= 32:
            raise ValueError("Provide 1 to 32 tags per skill.")
        result.append(dict(id=key, name=text(skill.get("name"), "skill name"),
                           description=text(skill.get("description"), "skill description", 1024),
                           tags=[text(t, "tag", 64) for t in tags]))
    return dict(name=text(fields.get("name", alias), "name"),
                description=text(fields.get("description", "No specialization configured"), "description", 1024),
                version=text(fields.get("version", "1.0.0"), "version", 64), skills=result)


def directory():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "tmux-agent-panes/cards"


def imported():
    result = {}
    for path in sorted(directory().glob("*.json")):
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", path.stem):
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"Invalid local card {path.name}.")
        result[path.stem] = metadata(data, path.stem)
    return result


def store(alias, data):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", alias) or alias == "operator":
        raise ValueError("Choose a lowercase agent alias.")
    if not isinstance(data, dict) or not {"name", "description", "version", "skills"} <= data.keys():
        raise ValueError("Expected an Agent Card with name, description, version and skills.")
    card = metadata(data, alias)
    folder = directory()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, mode="w", encoding="utf-8") as temp:
        json.dump(card, temp, indent=2)
        temp.flush()
        try:
            os.link(temp.name, folder / (alias + ".json"))
        except FileExistsError:
            raise ValueError("Card already exists. Edit the local metadata file explicitly.") from None
    return card


def matches(card, skill):
    return any(skill.casefold() in {s["id"].casefold(), *(tag.casefold() for tag in s["tags"])}
               for s in card["skills"])


def export(card, port):
    if not card["skills"]:
        raise ValueError("Declare at least one skill before exporting.")
    if not 1 <= port <= 65535:
        raise ValueError("Choose a port from 1 to 65535.")
    return dict(card, supportedInterfaces=[dict(url=f"http://127.0.0.1:{port}/a2a",
                                                protocolBinding="JSONRPC", protocolVersion="1.0")],
                capabilities={}, defaultInputModes=["text/plain"], defaultOutputModes=["text/plain"],
                securitySchemes={"bearer": {"httpAuthSecurityScheme": {"scheme": "Bearer"}}},
                securityRequirements=[{"schemes": {"bearer": {"list": []}}}])
