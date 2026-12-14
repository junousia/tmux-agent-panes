"""One on-demand page of inline GitHub comments or GitLab discussions."""
import json
from urllib.parse import quote

from .logs import download, sanitize
from agent_panes.shared.formatting import clean


def groups(provider, rows):
    if provider == "github":
        threads = {}
        for note in rows:
            root = note.get("in_reply_to_id") or note["id"]
            threads.setdefault(root, []).append(note)
        yield from threads.items()
    else:
        for discussion in rows:
            notes = [n for n in discussion["notes"] if not n.get("system")]
            if notes:
                yield notes[0]["id"], notes


async def inspect(source):
    github = source.provider == "github"
    if github:
        path = f"repos/{source.project}/pulls/{source.number}/comments?per_page=50"
    else:
        project = quote(source.project, safe="")
        path = f"projects/{project}/merge_requests/{source.number}/discussions?per_page=50"
    raw = await download("gh" if github else "glab", source.host, path, document=True)
    try:
        rows = json.loads(raw)
        if not isinstance(rows, list):
            raise TypeError
        results = []
        for ident, notes in groups(source.provider, rows[:50]):
            if type(ident) is not int or ident <= 0:
                continue
            lines = []
            for note in notes[:20]:
                user = (note.get("user") or {}).get("login") if github else note["author"]["username"]
                location = note.get("path") if github else (note.get("position") or {}).get("new_path")
                lines.append(clean(f"@{user or 'unknown'}  {location or ''}")[:160])
                lines.extend(sanitize(note["body"].encode()) or ["(empty)"])
                lines.append("")
            # Bound the whole IPC reply, including escaped Unicode.
            text = "\n".join(lines)
            if len(text) > 5000 or len(notes) > 20:
                text = text[:5000] + "\n[Thread truncated]"
            results.append(dict(id=ident, name=f"{lines[0]} · {lines[1][:80]}", lines=text.splitlines()))
        return results
    except (AttributeError, KeyError, TypeError, ValueError, RecursionError):
        raise ValueError("Invalid review thread response.") from None
