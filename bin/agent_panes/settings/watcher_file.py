"""Edit operator-owned watcher definitions without sourcing shell code."""
import json
import re
from agent_panes.automation.watchers import config
from agent_panes.settings import files
from agent_panes.shared.errors import require


def save(raw, name, fields, new):
    config.parse(name, fields)
    entries = config.read(raw)
    require((name not in entries) == new, "Watcher name already exists or was removed.")
    text = (raw or b"").decode()
    key = json.dumps(name) if "." in name else name
    body = [f"[watchers.{key}]"]
    for field, value in fields.items():
        body.append(f"{field} = {json.dumps(value, ensure_ascii=False)}")
    section = "\n".join(body) + "\n"
    if new:
        text += ("\n\n" if text else "") + section
    else:
        headers = list(re.finditer(r'''(?m)^[ \t]*\[watchers\.(?:"([^"]+)"|'([^']+)'|([\w-]+))\][ \t]*(?:#.*)?$''', text))
        pos = next((i for i,h in enumerate(headers) if name in h.groups()), None)
        require(pos is not None, "Use a standard [watchers.NAME] table to edit.")
        end = headers[pos+1].start() if pos+1 < len(headers) else len(text)
        text = text[:headers[pos].start()] + section + "\n" + text[end:]
    data = text.encode()
    require(config.read(data) == {**entries, name:fields}, "Unsupported table layout. Edit watchers.toml directly.")
    path = config.path()
    with files.editing(path, raw):
        if raw is not None:
            backup = path.with_suffix(".toml.bak")
            require(not backup.is_symlink(), "Choose a regular backup file.")
            files.replace(backup, raw)
        files.replace(path, data)
