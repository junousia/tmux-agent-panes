"""Terminal text and tmux overlay styles."""
import os
from pathlib import Path
import unicodedata


def clean(text):
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def styled(text, sgr, color):
    text = clean(text)
    return f"\x1b[{sgr}m{text}\x1b[0m" if color and text else text


def short_path(path):
    home = str(Path.home())
    return "~" + path[len(home):] if path.startswith(home + "/") else path


def picker_color():
    return not os.environ.get("NO_COLOR") and os.environ.get("TERM", "dumb") != "dumb"


def text_width(text):
    return sum(0 if unicodedata.combining(ch) else
               2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


async def floating_palette(control, target):
    fields = "#{@axolotl-pal-rgb-surface}|#{@axolotl-pal-rgb-fg}|#{@axolotl-pal-rgb-accent}"
    palette, = await control.command("display-message", "-p", "-t", target, fields)
    surface, fg, accent = palette.split("|")
    return (f"bg={surface or 'colour235'},fg={fg or 'colour252'}",
            f"bg={surface or 'colour235'},fg={accent or 'colour109'}")
