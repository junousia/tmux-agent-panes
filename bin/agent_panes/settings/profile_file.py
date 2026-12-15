"""Edit one standard TOML section. Verify the entire result before replacing it."""
import json
import re
from agent_panes.agents import cards, profiles
from agent_panes.settings import files


def decode(raw):
    try:
        import tomllib
    except ImportError:
        raise ValueError("Editing profiles requires Python 3.11+.") from None
    if raw is None:
        return {}
    doc = tomllib.loads(raw.decode())
    profiles.check(set(doc) == {"agents"} and isinstance(doc["agents"], dict), "Expected [agents.NAME] sections.")
    for name, fields in doc["agents"].items():
        profiles.parse(name, fields)
    return doc["agents"]


def load():
    raw = files.read(profiles.config_path())
    return raw, decode(raw)


def encode(name, fields):
    key = "agents." + json.dumps(name)
    lines = [f"[{key}]"]
    for field, value in fields.items():
        if field != "skills":
            lines.append(f"{field} = {json.dumps(value, ensure_ascii=False)}")
    for skill in fields.get("skills", []):
        lines.extend(["", f"[[{key}.skills]]"])
        for field in ("id", "name", "description", "tags"):
            lines.append(f"{field} = {json.dumps(skill[field], ensure_ascii=False)}")
    return "\n".join(lines) + "\n"


def save(original, name, fields, new):
    path = profiles.config_path()
    current = decode(original)
    profiles.parse(name, fields)
    profiles.check(not new or name not in current, "Profile name already exists.")
    profiles.check(name not in cards.imported(), "This name has an imported card. Choose another alias.")
    text = (original or b"").decode()
    section = encode(name, fields)
    if new:
        text += ("\n\n" if text else "") + section
    else:
        header = re.compile(r'''(?m)^[ \t]*\[agents\.(?:"([^"]+)"|'([^']+)'|([\w-]+))\][ \t]*(?:#.*)?$''')
        headers = list(header.finditer(text))
        start = next((i for i, h in enumerate(headers) if name in h.groups()), None)
        profiles.check(start is not None, "Use a standard [agents.NAME] table to edit this profile.")
        end = headers[start+1].start() if start+1 < len(headers) else len(text)
        text = text[:headers[start].start()] + section + "\n" + text[end:]
    data = text.encode()
    profiles.check(decode(data) == {**current, name: fields}, "Unsupported table layout. Edit agents.toml directly.")
    with files.editing(path, original):
        if original is not None:
            backup = path.with_suffix(".toml.bak")
            profiles.check(not backup.is_symlink(), "Choose a regular backup file.")
            files.replace(backup, original)
        files.replace(path, data)
