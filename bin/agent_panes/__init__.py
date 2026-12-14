"""tmux-agent-panes implementation."""
from pathlib import Path


VERSION = "0.35.0"
LAUNCHER = str(Path(__file__).resolve().parents[1] / "tmux-agent-panes")
LINE_LIMIT = 4 * 1024 * 1024
