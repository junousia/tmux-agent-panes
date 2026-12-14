"""Canonical checkout IDs for launch directories and picker scopes."""
from functools import lru_cache
from pathlib import Path
import subprocess as sp

from agent_panes.integrations.herdr.core import agent_name, blocked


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


def repository_id(checkout):
    """Linked worktrees share a common Git directory. Submodules stay separate."""
    path = Path(checkout)
    if (path / ".git").is_file():
        try:
            common = sp.check_output(["git", "-C", checkout, "rev-parse", "--git-common-dir"],
                                     text=True, timeout=2, stderr=sp.DEVNULL).rstrip("\n")
            directory = (path / common).resolve()
            if directory.name == ".git":
                return str(directory.parent)
        except (OSError, sp.SubprocessError):
            pass
    return checkout


class CheckoutIndex:
    def __init__(self):
        self.resolve = lru_cache(maxsize=256)(checkout_id)
        self.repository = lru_cache(maxsize=256)(repository_id)

    def decorate(self, terminals):
        result = []
        for terminal in terminals:
            checkout = self.resolve(terminal["cwd"])
            result.append(dict(terminal, checkout=checkout, repository=self.repository(checkout)))
        return result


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
