"""Cell-aware text primitives shared by interactive panels."""
from agent_panes.shared.formatting import text_width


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


def wrap(text, width):
    line = ""
    size = 0
    for ch in text:
        cells = text_width(ch)
        if size + cells > width:
            yield line
            line, size = "", 0
        line += ch
        size += cells
    yield line


def age_label(time_ms, now_ms):
    seconds = max(0, (now_ms - time_ms) // 1000)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    if seconds < 86400:
        return f"{seconds // 3600}h"
    return f"{seconds // 86400}d"
