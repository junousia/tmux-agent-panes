"""Edit one standard TOML section. Verify the entire result before replacing it."""
import json
import re
from agent_panes.agents import cards, profiles
from agent_panes.settings import files


def decode(raw):
    doc = profiles.document(raw)
    profiles.parsed(doc)
    return doc


def load_document():
    raw = files.read(profiles.config_path())
    return raw, decode(raw)


def load():
    raw, doc = load_document()
    return raw, doc.get("agents", {})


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
    doc = decode(original)
    current = doc.get("agents", {})
    profiles.parse(name, fields)
    profiles.check(not new or name not in current, "Profile name already exists.")
    profiles.check(name not in cards.imported(), "This name has an imported card. Choose another alias.")
    doc["agents"] = {**current, name: fields}
    replace_section(original, doc, name, encode(name, fields), new)


def save_forward(original, names):
    doc = decode(original)
    new = "environment" not in doc
    doc["environment"] = {"forward": names}
    section = "[environment]\nforward = " + json.dumps(names) + "\n"
    replace_section(original, doc, None, section, new)


def replace_section(original, expected, name, section, new):
    path = profiles.config_path()
    text = (original or b"").decode()
    if new:
        text += ("\n\n" if text else "") + section
    else:
        header = re.compile(r'''(?m)^[ \t]*\[(?:(wake)|environment|agents\.(?:"([^"]+)"|'([^']+)'|([\w-]+)))\][ \t]*(?:#.*)?$''')
        headers = list(header.finditer(text))
        start = next((i for i, h in enumerate(headers) if not h[1] and next(filter(None, h.groups()[1:]), None) == name), None)
        profiles.check(start is not None, "Use a standard [environment] or [agents.NAME] table.")
        end = headers[start+1].start() if start+1 < len(headers) else len(text)
        text = text[:headers[start].start()] + section + "\n" + text[end:]
    data = text.encode()
    profiles.check(decode(data) == expected, "Unsupported table layout. Edit agents.toml directly.")
    with files.editing(path, original):
        if original is not None:
            backup = path.with_suffix(".toml.bak")
            profiles.check(not backup.is_symlink(), "Choose a regular backup file.")
            files.replace(backup, original)
        files.replace(path, data)
