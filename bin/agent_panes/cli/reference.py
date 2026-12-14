"""Read packaged agent documentation without touching user or Core state."""
import argparse
from pathlib import Path
import sys

from agent_panes import LAUNCHER

BUNDLE = Path(LAUNCHER).with_name("llms-all.txt")
MARKER = "\n<!-- hr topic: "


def main(args):
    parser = argparse.ArgumentParser(prog="hr --llms", description="Print offline agent documentation.")
    parser.add_argument("topic", nargs="?", default="index", help="index, all, or a topic from the index")
    topic = parser.parse_args(args).topic
    try:
        bundle = BUNDLE.read_text(encoding="utf-8")
    except OSError as error:
        parser.error(f"Cannot read the installed agent guide. Reinstall the full plugin ({error}).")
    index, *sections = bundle.split(MARKER)
    pages = {"index": index, "all": bundle}
    for section in sections:
        key, _, content = section.partition(" -->\n")
        pages[key] = content
    if topic not in pages:
        parser.error("Choose one of " + ", ".join(pages))
    try:
        sys.stdout.buffer.write(pages[topic].encode("utf-8"))
        sys.stdout.buffer.flush()
    except BrokenPipeError:
        sys.stdout.close()
    return 0
