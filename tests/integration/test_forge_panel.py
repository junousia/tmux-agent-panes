"""Private tmux tests for pinned Git controls and explicit confirmations."""
import json
import os
import subprocess as sp
import unittest

from integration import test_attention


class ControlsTest(unittest.TestCase):
    def test_watch_dry_run_and_stop(self):
        tm = test_attention.AttentionTest()
        tm.setUp()
        self.addCleanup(tm.doCleanups)
        repo = tm.root / "project"
        sp.run(["git", "init", "-q", "-b", "topic", repo], check=True)
        sp.run(["git", "-C", repo, "remote", "add", "origin", "git@gitlab.com:team/api.git"], check=True)
        (tm.root / "kiro-cli").write_text(test_attention.PROBE.replace('report("working")', 'report("idle")'))
        glab = tm.root / "glab"
        glab.write_text("""#!/bin/sh
case "$6" in
  */merge_requests/19) echo '{"source_branch":"topic","state":"opened","head_pipeline":{"id":12,"status":"failed"}}' ;;
  */pipelines/12/jobs*) echo '[{"id":913,"name":"integration-tests","status":"failed"}]' ;;
  */approvals) echo '{"approved":false,"approved_by":[]}' ;;
  *) echo '[{"iid":19,"source_branch":"topic","source_project_id":3,"target_project_id":3,
"web_url":"https://gitlab.com/team/api/-/merge_requests/19","target_branch":"main","title":"Update tests"}]' ;;
esac
""")
        glab.chmod(0o755)
        pane = tm.tmux("new-window", "-dP", "-F", "#{pane_id}", "-c", str(repo), "/bin/sh")
        tm.command(pane, "hr kiro --agent 'two words'")
        tm.wait(lambda: "AGENT-READY" in tm.tmux("capture-pane", "-p", "-t", pane))
        tm.key(b"A")
        tm.wait_for_text(b"AGENT-READY")

        def press(keys, text):
            os.write(tm.client, keys)
            tm.wait_for_text(text)

        down = b"\x1b[B"
        press(b"\x0f", b"Repository")
        from agent_panes.ui.dashboard.agents import ACTIONS
        git_index = next(i for i, (_, _, key) in enumerate(ACTIONS) if key == "\x07")
        press(down * git_index + b"\r", b"Watch branch")
        press(b"\r", b"Ctrl-Y confirm")
        self.assertIn("No watched", tm.hr("forge", "--watches"))
        press(b"\x19", b"Start dry run")
        press(b"\r", b"integration-tests")
        press(b"\x1b", b"Start dry run")
        press(down * 2 + b"\r", b"No prompts")
        press(b"\x19", b"Stop automation")
        self.assertEqual(json.loads(tm.hr("forge", "--automation", "--json"))["rule"]["mode"], "dry-run-ci")
        press(down * 3 + b"\r", b"dry-run-ci enabled")
        press(b"\x1b", b"Stop automation")
        press(down * 2 + b"\r", b"Submitted prompts")
        press(b"\x19", b"Start dry run")
        press(down * 3 + b"\r", b"Authorize unattended")
        tm.hr("forge", "--unwatch", tm.tmux("display", "-p", "-t", pane, "#{@agent-panes-terminal}"))
        press(b"\x19", b"Watch or automation changed")
        self.assertIn("Automation off", tm.hr("forge", "--automation"))
        press(b"\x12", b"Watch branch")
        press(b"\x1b", b"AGENT-READY")
        os.write(tm.client, b"\x03")


class PanelTest(unittest.IsolatedAsyncioTestCase):
    async def test_old_session_and_watch_cannot_be_retargeted(self):
        from agent_panes.bridge.server import Bridge
        from agent_panes.forge.controls import controls
        from unittest.mock import AsyncMock

        bridge = Bridge(None)
        bridge.core.ready = True
        term = dict(address="t2", created_ms=123, cwd="/project", checkout="/project")
        bridge.core.terminals["t2"] = term.copy()
        request = dict(term, version=1, action="status")
        bridge.forge.run = AsyncMock(return_value="/project")
        initial = await controls(bridge, request)
        bridge.forge.run.assert_not_called()
        request.update(action="watch", context=initial["context"])
        bridge.core.terminals["t2"]["created_ms"] += 1
        with self.assertRaisesRegex(ValueError, "agent changed"):
            await controls(bridge, request)
        bridge.core.terminals["t2"].update(term)
        bridge.generation = "restarted"
        with self.assertRaisesRegex(ValueError, "automation changed"):
            await controls(bridge, request)
        self.assertFalse(bridge.forge.watches.tasks)

    async def test_compact_and_wide_panels_share_selection(self):
        import asyncio
        from unittest.mock import Mock, patch
        from agent_panes.forge.panel import ForgePanel
        events = asyncio.Queue()
        term = dict(address="t3", cwd="/project", checkout="/project", created_ms=123)
        state = dict(project="github.com/team/app · topic", badge=None, owner="t3", rule=None,
                     reviews=[], audit=[], idle=True)
        with patch("agent_panes.forge.panel.panel_request", return_value=state) as call:
            panel = ForgePanel(term, events)
            current, task, result = await events.get()
            current.loaded(task, result)
            screen = Mock()
            panel.draw(screen, 120, 25, False, "", "", True)
            panel.handle("\033[B")
            panel.draw(screen, 45, 7, False, "", "", True)
            self.assertEqual(panel.options[panel.index][0], "unwatch")
            panel.handle("\r")
            panel.draw(screen, 45, 7, False, "", "", False)
            panel.handle("\033")
            self.assertFalse(panel.pending)
            call.assert_awaited_once()
