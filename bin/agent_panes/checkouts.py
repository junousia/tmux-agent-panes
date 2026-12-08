"""Canonical checkout IDs for launch directories and picker scopes."""
from functools import lru_cache
from pathlib import Path
import subprocess as sp

from .core import agent_name, blocked


WORKSPACE_API = 1


def checkout_id(cwd):
    path = Path(cwd).resolve()
    if path.is_dir():
        try:
            result = sp.run(["git", "-C", str(path), "rev-parse", "--show-toplevel"],
                            stdout=sp.PIPE, stderr=sp.DEVNULL, text=True, timeout=2)
            if result.returncode == 0:
                return str(Path(result.stdout.rstrip("\n")).resolve())
        except (OSError, sp.TimeoutExpired):
            pass
        for parent in (path, *path.parents):
            if (parent / ".tmux-workspace").is_file():
                return str(parent)
    return str(path)


class CheckoutIndex:
    def __init__(self):
        self.resolve = lru_cache(maxsize=256)(checkout_id)

    def decorate(self, terminals):
        return [dict(terminal, checkout=self.resolve(terminal["cwd"])) for terminal in terminals]


def in_checkout(terminal, cwd):
    if not cwd:
        return True
    identity = terminal.get("checkout")
    return (identity if identity is not None else checkout_id(terminal["cwd"])) == cwd


def workspace_agents(terminals):
    return [{"checkout": t["checkout"], "address": t["address"], "name": agent_name(t),
             "blocked": blocked(t), "state": (t.get("status") or {}).get("state") or "live",
             "attached": t["attached"]}
            for t in terminals]
