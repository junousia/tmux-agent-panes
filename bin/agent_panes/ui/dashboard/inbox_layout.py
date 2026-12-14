"""Native terminal row layout for the attention inbox."""
import time
import unicodedata

from agent_panes.ui.components.text import fit, pad, sgr
from agent_panes.shared.formatting import clean, text_width
from agent_panes.ui.components.text import age_label
from agent_panes.ui.theme import KIND_COLORS


def _searchable(item):
    values = (item.get("id"), item.get("address"), item.get("name"), item.get("cwd"),
              item.get("kind"), item.get("state"), item.get("message"),
              "checkout" if not item.get("address") else "live" if item.get("live") else "exited")
    return unicodedata.normalize("NFC", " ".join(clean(str(v)) for v in values if v is not None)).casefold()


def _matches(item, tokens):
    content = None
    for token in tokens:
        field, sep, value = token.partition(":")
        if sep and value and field in ("kind", "id", "state"):
            actual = str(item.get({"kind": "kind", "id": "address", "state": "state"}[field], ""))
            if unicodedata.normalize("NFC", actual).casefold() != value:
                return False
        else:
            if content is None:
                content = _searchable(item)
            characters = iter(content)
            if not all(char in characters for char in token):
                return False
    return True


def _row(item, selected, width, now_ms, color, highlight):
    if width <= 0:
        return ""
    marker = "▌" if selected else " "
    if width == 1:
        return sgr(marker, "1", color)
    kind = clean(str(item.get("kind", "")))
    name = clean(str(item.get("name") or item.get("address", "")))
    cwd = clean(str(item.get("cwd", ""))).rstrip("/").rsplit("/", 1)[-1]
    elapsed = age_label(item["time_ms"], now_ms)
    until = item.get("snoozed_until", 0)
    state = clean(item["state"])
    if until * 1000 > now_ms:
        state += " until " + time.strftime("%H:%M", time.localtime(until))
    availability = "checkout" if not item.get("address") else "live" if item.get("live") else "exited"
    detail = " · ".join(part for part in (item["address"], cwd, elapsed, availability, state) if part)
    prefix = f"{marker} {kind:<10}  {name}  {detail}"
    message = clean(str(item.get("message", "")))
    if item.get("ref"):
        prefix = f"{marker} {kind:<10}  {message}  ·  {name}  {detail}"
        message = ""
    separator = "  " if message and width > text_width(prefix) else ""
    line = fit(prefix + separator + message, width)
    if selected and color:
        line = pad(line, width)
    if color and kind in KIND_COLORS and line.startswith(marker + " " + kind):
        reset = "0;" + highlight if selected else "0"
        line = line.replace(kind, sgr(kind, KIND_COLORS[kind], color, reset), 1)
    if selected and color:
        return f"\x1b[{highlight}m{line}\x1b[0m"
    return line


def layout(items, query, selected, height, width, now_ms, color=True, highlight="7"):
    """Return visible rows, visible item IDs, and all matching IDs."""
    tokens = unicodedata.normalize("NFC", clean(query)).casefold().split()
    matches = [item for item in items if _matches(item, tokens)]
    ordered = [item["id"] for item in matches]
    if height <= 0 or width <= 0:
        return [], [], ordered
    if not matches:
        return [sgr(fit("No matching inbox items" if tokens else "No inbox items", width), "2", color)], [None], []
    if selected not in ordered:
        selected = ordered[0]
    start = max(0, ordered.index(selected) - height + 1)
    visible = matches[start:start + height]
    ids = [item["id"] for item in visible]
    return [_row(item, item["id"] == selected, width, now_ms, color, highlight) for item in visible], ids, ordered
