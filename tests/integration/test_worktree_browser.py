"""Both picker entry points use a single Workspaces inventory."""
import os
from pathlib import Path
import shlex
import time
import subprocess as sp
import unittest

from integration import test_attention


@unittest.skipUnless(os.environ.get("TEST_TMUX_WORKSPACES"), "requires Workspaces checkout")
class WorktreeBrowserTest(unittest.TestCase):
    def test_select_unopened_tree_and_confirm_creation(self):
        tm = test_attention.AttentionTest()
        tm.setUp()
        tm.tmux("setenv", "-gu", "NO_COLOR")
        self.addCleanup(tm.doCleanups)
        plugin = Path(os.environ["TEST_TMUX_WORKSPACES"]).resolve() / "tmux-git-workspaces.tmux"
        tm.tmux("run-shell", shlex.quote(str(plugin)))
        repo, linked = tm.root / "api", tm.root / "review tree"
        sp.run(["git", "init", "-q", "-b", "main", repo], check=True)
        git = ["git", "-C", repo, "-c", "user.name=Demo", "-c", "user.email=t@example.org"]
        sp.run([*git, "commit", "-q", "--allow-empty", "-m", "fixture"], check=True)
        sp.run([*git, "worktree", "add", "-q", "-b", "review", linked], check=True)
        (repo / "changes.txt").touch()
        (linked / "review-only.txt").touch()
        for i in range(2):
            pane = tm.tmux("new-window", "-dP", "-F", "#{pane_id}", "-c", str(repo), "/bin/sh")
            tm.command(pane, "hr kiro --agent 'two words'")
            tm.wait(lambda: "AGENT-READY" in tm.tmux("capture-pane", "-p", "-t", pane))
        tm.key(b"A")
        tm.wait_for_text(b"AGENT-READY")
        os.write(tm.client, b"\x17")
        tm.wait_for_text(b"Shared files", b"changes.txt", b"review tree")
        os.write(tm.client, b"review")
        tm.wait_for_text(b"review-only.txt")
        os.write(tm.client, b"\r")
        tm.wait(lambda: tm.tmux("display", "-p", "-t", tm.active(), "#{pane_current_path}") == str(linked))
        time.sleep(1.2)  # Let the Agents popup exit after the new-window hook.
        tm.key(b"w")
        tm.wait_for_text(b"Recent commits")
        os.write(tm.client, b"\x14")
        tm.wait_for_text(b"Worktrees")
        os.write(tm.client, b"\x0e")
        tm.wait_for_text(b"Ctrl-Y create")
        self.assertFalse(list(tm.root.glob("review tree-work-*")))
        os.write(tm.client, b"\x19")
        tm.wait(lambda: "review tree-work-" in tm.tmux("display", "-p", "-t", tm.active(), "#{pane_current_path}"))
        created, = tm.root.glob("review tree-work-*")
        self.assertTrue((created / ".git").is_file())
