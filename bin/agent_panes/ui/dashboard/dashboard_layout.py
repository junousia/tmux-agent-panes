"""List rendering for the native Agents dashboard."""
from collections import Counter
from pathlib import Path
import unicodedata

from agent_panes.integrations.herdr.core import agent_name
from agent_panes.shared.formatting import clean, text_width


# The order keeps waiting requests and failures visible ahead of routine work.
STATUS = {
    "blocked": ("●", "Waiting", "1;33"),
    "error": ("!", "Error", "1;31"),
    "working": ("◉", "Working", "36"),
    "done": ("✓", "Done", "32"),
    "idle": ("○", "Idle", "2"),
    "live": ("·", "Live", ""),
}
GROUP_MODES = ("status", "workspace", "repository", "none")


def fit(text, width):
    """Clip plain terminal text to its available columns."""
    if width <= 0:
        return ""
    if text_width(text) <= width:
        return text
    remaining = width - 1
    visible = []
    for character in text:
        cells = text_width(character)
        if cells > remaining:
            break
        if visible or cells:
            visible.append(character)
        remaining -= cells
    return "".join(visible) + "…"


def pad(text, width):
    text = fit(text, width)
    return text + " " * max(0, width - text_width(text))


def sgr(text, style, color, reset="0"):
    return f"\x1b[{style}m{text}\x1b[{reset}m" if text and color and style else text


def path_name(path):
    return clean(Path(path).name or path) if path else ""


def group_id(term, group):
    if group == "status":
        return state_of(term)
    if group in ("workspace", "repository"):
        workspace = term.get("checkout") or term.get("cwd") or ""
        return (term.get("repository") or workspace) if group == "repository" else workspace
    return ""


def state_of(term):
    state = (term.get("status") or {}).get("state")
    return state if state in STATUS else "live"


def group_titles(groups, group):
    if group == "status":
        return {key: ("Needs input" if key == "blocked" else STATUS[key][1]) for key in groups}
    names = {key: path_name(key) or "No checkout" for key in groups}
    counts = Counter(names.values())
    return {key: clean(key) if counts[name] > 1 and key else name
            for key, name in names.items()}


def age(term, now_ms):
    timestamp = term.get("status_ms")
    if timestamp is None:
        return ""
    seconds = max(0, (now_ms - timestamp) // 1000)
    for scale, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= scale:
            return f"{seconds // scale}{unit}"
    return f"{seconds}s"


def detail_text(term):
    status = term.get("status") or {}
    fields = (status.get("kind"), status.get("msg") or status.get("title") or term.get("title"))
    return " · ".join(clean(value) for value in fields if value)


def searchable(term):
    status = term.get("status") or {}
    state = state_of(term)
    fields = (term["address"], agent_name(term), state, STATUS[state][1], term.get("cwd"),
              term.get("checkout"), term.get("repository"), detail_text(term),
              status.get("title"), term.get("title"), status.get("app"), term.get("agent"),
              (term.get("forge") or {}).get("label"))
    return unicodedata.normalize("NFC", " ".join(clean(value) for value in fields if value)).casefold()


def matches(term, tokens):
    if not tokens:
        return True
    content = None
    for token in tokens:
        field, _, value = token.partition(":")
        if value and field in ("state", "kind", "agent", "id"):
            status = term.get("status") or {}
            actual = {"state": state_of(term), "kind": status.get("kind"),
                      "agent": term.get("agent") or status.get("app"), "id": term["address"]}[field]
            if field == "state" and value == "waiting":
                value = "blocked"
            if unicodedata.normalize("NFC", actual or "").casefold() != value:
                return False
            continue
        if content is None:
            content = searchable(term)
        characters = iter(content)
        if not all(character in characters for character in token):
            return False
    return True


def agent_row(term, selected, width, now_ms, color, highlight):
    glyph, label, tint = STATUS[state_of(term)]
    marker = "▌" if selected else " "
    if width == 1:
        return sgr(marker if selected else glyph, tint, color)
    if width == 2:
        return marker + sgr(glyph, tint, color)
    remaining = width - 2
    name = clean(agent_name(term)) or clean(term["address"])
    checkout = path_name(term.get("checkout") or term.get("cwd"))
    elapsed = age(term, now_ms)
    details = detail_text(term)
    if width >= 46:
        badge = pad(f"{glyph} {label}", 10)
        name_width = min(23, max(10, width // 4))
        main = pad(name, name_width)
        metadata = " · ".join(value for value in (checkout, elapsed, details) if value)
        pieces = ((badge, tint), (" " + main, "1"), ("  " + metadata if metadata else "", "2"))
    elif width >= 25:
        badge = pad(f"{glyph} {label}", 10)
        tail = f" · {checkout}" if checkout else ""
        if elapsed:
            tail += f" · {elapsed}"
        name_width = min(remaining - 11, max(10, width // 3)) if tail else remaining - 11
        pieces = ((badge, tint), (" " + fit(name, name_width), "1"), (tail, "2"))
    else:
        pieces = ((glyph, tint), (" " + name, "1"))
    review = term.get("forge")
    if review and width >= 25:
        style = {"failed": "1;31", "running": "36", "passed": "32"}.get(review["state"], "33")
        pieces = (*pieces[:2], ("  " + clean(review["label"]), "33" if review["stale"] else style),
                  *pieces[2:])
    result = marker + " "
    for segment, style in pieces:
        visible = fit(segment, remaining)
        if not visible:
            break
        result += sgr(visible, style, color, reset="0;" + highlight if selected else "0")
        remaining -= text_width(visible)
    if selected and color:
        return f"\x1b[{highlight}m" + result + " " * remaining + "\x1b[0m"
    return result


def group_row(label, count, width, color):
    if width < 7:
        return sgr(fit(label, width), "1", color)
    count_text = str(count)
    content_width = width - len(count_text) - 5
    if content_width <= 0:
        return sgr(fit(label, width), "1", color)
    title = fit(label, content_width)
    line = "── " + title + " " + count_text
    return sgr(line + " " + "─" * (width - text_width(line) - 1), "1;2", color)


def layout(terms, group, query, selected, height, width, now_ms, color=True, highlight="7"):
    """Return visible lines, their action targets, and all filtered agent addresses."""
    group = group if group in GROUP_MODES else "status"
    tokens = unicodedata.normalize("NFC", clean(query)).casefold().split()
    groups = {}
    for term in terms:
        if matches(term, tokens):
            groups.setdefault(group_id(term, group), []).append(term)
    keys = sorted(groups, key=tuple(STATUS).index) if group == "status" else groups
    titles = group_titles(groups, group)
    rows = []
    addresses = []
    ordered = []
    for key in keys:
        members = groups[key]
        if group == "status" and key == "blocked":
            members = sorted(members, key=lambda term: term.get("status_ms") or now_ms)
        if group != "none":
            rows.append((titles[key], len(members)))
            addresses.append(None)
        for term in members:
            rows.append(term)
            addresses.append(term["address"])
            ordered.append(term["address"])

    if height <= 0 or width <= 0:
        return [], [], ordered
    if not rows:
        empty = "No matching agents" if tokens else "No agents"
        return [sgr(fit(empty, width), "2", color)], [None], ordered
    if selected not in ordered:
        selected = ordered[0]
    start = max(0, addresses.index(selected) - height + 1)
    window = slice(start, start + height)
    lines = [group_row(*row, width, color) if address is None
             else agent_row(row, address == selected, width, now_ms, color, highlight)
             for row, address in zip(rows[window], addresses[window])]
    return lines, addresses[window], ordered
