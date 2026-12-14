"""Terminal text and tmux overlay styles."""
import os
from pathlib import Path
import re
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


def axolotl_color_fields(*names):
    return "|".join(f"#{{@axolotl-pal-rgb-{name}}}" for name in names)


async def floating_palette(control, target):
    fields = axolotl_color_fields("surface", "fg", "accent")
    palette, = await control.command("display-message", "-p", "-t", target, fields)
    surface, fg, border = palette.split("|")
    return (f"bg={surface or 'colour235'},fg={fg or 'colour252'}",
            f"bg={surface or 'colour235'},fg={border or 'colour109'}")


def sgr_color(color, fallback, *, background=False):
    """Translate a tmux color to an SGR parameter."""
    prefix = 48 if background else 38
    ansi = ("black", "red", "green", "yellow", "blue", "magenta", "cyan", "white")
    for value in (color.lower(), fallback):
        if re.fullmatch(r"#[a-f0-9]{6}", value):
            channels = (str(int(value[i:i + 2], 16)) for i in (1, 3, 5))
            return f"{prefix};2;" + ";".join(channels)
        index = re.fullmatch(r"colou?r([0-9]{1,3})", value)
        if index and int(index[1]) <= 255:
            return f"{prefix};5;{index[1]}"
        name = value[6:] if value.startswith("bright") else value
        if name in ansi:
            return str((90 if name != value else 30) + ansi.index(name) + 10 * background)
