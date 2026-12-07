"""Plain and ANSI-styled picker text."""
import os
from pathlib import Path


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
