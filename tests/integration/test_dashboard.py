"""Native dashboard regression tests using the isolated tmux test harness."""
import asyncio
import json
import os
from pathlib import Path
import subprocess as sp
import tempfile
import unittest
from unittest.mock import patch

from integration import test_attention
from agent_panes.integrations.workspaces.checkouts import CheckoutIndex
from agent_panes.ui.components.screen import Screen, clipped
from agent_panes.shared.ipc import request


class PreviewTest(unittest.IsolatedAsyncioTestCase):
    async def test_preview_retries_new_bridge_without_follow(self):
        from agent_panes.ui.dashboard import dashboard_preview as preview
        events = asyncio.Queue()
        selected = preview.Preview("old", "client", True, events)
        with (patch.object(preview, "request", side_effect=[OSError(), {"pane": "%9"}]) as resolve,
              patch.object(preview, "socket_path", return_value="new"),
              patch.object(preview, "capture", return_value=["ready"])):
            await selected.run("t3", False, 1)
        self.assertEqual([call.args[0] for call in resolve.call_args_list], ["old", "new"])
        self.assertEqual(events.get_nowait(), ("preview", 1, ["ready"]))


class RenderingTest(unittest.TestCase):
    def test_preview_keeps_colors_clips_wide_text_and_strips_control(self):
        value = "\x1b[31m界x\x1b[0m!"
        self.assertEqual(clipped(value, 3, True), "\x1b[31m界x")
        self.assertEqual(clipped(value, 3, False), "界x")
        for control in ("\x1b[2J", "\x1b]0;title\x07", "\r"):
            self.assertNotIn(control, clipped(control, 100, True))

    def test_repaint_only_changed_regions(self):
        async def run():
            screen = Screen()
            with patch.object(screen, "write") as write:
                screen.paint([(0, 0, 8, ["left"]), (8, 0, 12, ["preview"])])
                screen.paint([(0, 0, 8, ["left"]), (8, 0, 12, ["changed"])])
                update = write.call_args.args[0]
                self.assertNotIn("left", update)
                self.assertIn("changed", update)
                self.assertIn("\033[1;9H", update)
        asyncio.run(run())

    def test_repository_groups_linked_worktrees_without_merging_checkouts(self):
        with tempfile.TemporaryDirectory() as directory:
            main = Path(directory).resolve() / "main"
            work = main.parent / "feature"
            sp.run(["git", "init", "-q", str(main)], check=True)
            sp.run(["git", "-C", str(main), "-c", "user.name=Test", "-c", "user.email=t@example.org",
                    "commit", "-qm", "base", "--allow-empty"], check=True)
            sp.run(["git", "-C", str(main), "worktree", "add", "-q", "--detach", str(work)], check=True)
            a, b = CheckoutIndex().decorate([{"cwd": str(main)}, {"cwd": str(work)}])
            self.assertNotEqual(a["checkout"], b["checkout"])
            self.assertEqual(a["repository"], b["repository"])


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self.tm = test_attention.AttentionTest()
        self.addCleanup(self.tm.doCleanups)
        self.tm.setUp()

    def test_direct_core_snapshot_keeps_focus_available_without_delegation(self):
        tm = self.tm
        agent = tm.start_agent()
        tm.tmux("set-option", "-gu", "@agent-panes-bridge")
        tm.key(b"A")
        tm.wait_for_text(b"Search", b"kiro-cli")
        os.write(tm.client, b"\x14")
        tm.wait_for_text(b"Delegate needs a bridge snapshot")
        os.write(tm.client, b"\r")
        tm.wait(lambda: tm.active() == agent)

    def test_preview_opens_at_bottom_and_pages(self):
        tm = self.tm
        pane = tm.start_agent()
        tm.command(pane, "pages")
        tm.wait(lambda: "preview-row-31" in tm.tmux("capture-pane", "-p", "-t", pane))
        tm.key(b"A")
        tm.wait_for_text(b"preview-row-31")
        os.write(tm.client, b"\x19")
        tm.wait_for_text(b"preview-row-0")
        os.write(tm.client, b"\x16")
        tm.wait_for_text(b"preview-row-31")

    def test_rename_group_follow_and_handoff(self):
        tm = self.tm
        pane = tm.start_agent()
        tm.key(b"A")
        tm.wait_for_text(b"Search", b"AGENT-READY")
        os.write(tm.client, b"\t")
        tm.wait_for_text(b"workspace")
        os.write(tm.client, b"\x0e")
        tm.wait_for_text(b"Rename")
        os.write(tm.client, b"Review API\r")
        tm.wait(lambda: json.loads(tm.hr("list", "--json"))[0]["name"] == "Review API")
        os.write(tm.client, b"\x0c")
        tm.wait_for_text(b"Following")
        tm.command(pane, "paint")
        tm.wait_for_text(b"COLOR-LINE")
        old = tm.tmux("show-option", "-gqv", "@agent-panes-bridge")
        tm.tmux("run-shell", "tmux-agent-panes restart")
        tm.wait(lambda: tm.tmux("show-option", "-gqv", "@agent-panes-bridge") != old)
        endpoint = tm.tmux("show-option", "-gqv", "@agent-panes-bridge")
        tm.wait(lambda: request(endpoint, "diagnostics")["subscribers"] == 1)
        agent, = json.loads(tm.hr("list", "--json"))
        self.assertEqual(agent["name"], "Review API")
        tm.hr("name", agent["address"])
        tm.wait_for_text(b"kiro-cli")
        os.write(tm.client, b"\r")
        tm.wait(lambda: tm.active() == pane)

    def test_mouse_selects_another_agent_before_opening(self):
        tm = self.tm
        tm.tmux("set-option", "-g", "mouse", "on")
        first = tm.start_agent()
        second = tm.start_agent()
        tm.command(first, "first-mark")
        tm.command(second, "second-mark")
        tm.key(b"A")
        tm.wait_for_text(b"FIRST-AGENT-MARK")
        # In the harness's 160x40 terminal the second row is at y=11.
        os.write(tm.client, b"\x1b[<0;22;11M\x1b[<0;22;11m")
        tm.wait_for_text(b"SECOND-AGENT-MARK")
        os.write(tm.client, b"\r")
        tm.wait(lambda: tm.active() == second)

    def test_split_shortcut_works_from_actions_menu(self):
        tm = self.tm
        source = tm.active()
        agent = tm.start_agent()
        tm.key(b"A")
        tm.wait_for_text(b"AGENT-READY")
        os.write(tm.client, b"\x0f")
        tm.wait_for_text(b"Delegate", b"Enter run")
        os.write(tm.client, b"\x13")
        tm.wait(lambda: tm.active() not in (source, agent))


if __name__ == "__main__":
    unittest.main()
