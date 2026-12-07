"""tmux-agent-panes implementation."""
from pathlib import Path


LAUNCHER = str(Path(__file__).resolve().parents[1] / "tmux-agent-panes")
LINE_LIMIT = 4 * 1024 * 1024
