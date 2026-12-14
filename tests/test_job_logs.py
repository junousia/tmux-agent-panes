"""Job identity, terminal safety, bounded output and item-scoped actions."""
import asyncio
import unittest
from unittest.mock import patch

import test_attention
from agent_panes.forge.discovery import identify
from agent_panes.forge.events import Source
from agent_panes.forge.logs import JobStore, github_id, sanitize, MAX_BYTES, MAX_LINES
from agent_panes.ui.inbox_actions import ActionPanel, actions


class JobTest(unittest.IsolatedAsyncioTestCase):
    def test_terminal_safety(self):
        data = (b"\x1b[31mfailed\x1b[0m\x1b[2J\nAuthorization: Bearer hidden\n"
                b"API_TOKEN=hidden\nhttps://user:hidden@github.com\n"
                b"-----BEGIN OPENSSH PRIVATE KEY-----\nhidden\n-----END OPENSSH PRIVATE KEY-----\n"
                b"ghp_hidden123456\n\x1b]52;c;hidden\x07ok")
        result = sanitize(data)
        self.assertEqual(result[0], "failed")
        self.assertEqual(result[-1], "ok")
        self.assertNotIn("hidden", str(result))
        self.assertTrue(all(line.isprintable() for line in result))
        self.assertEqual(len(sanitize(b"X" * MAX_BYTES)[0]), 2000)
        self.assertEqual(len(sanitize(b"x\n" * 700)), MAX_LINES)
        self.assertEqual(sanitize(b"partial\nend", True), ["end"])

    def test_actions_job_url_is_bound_to_project(self):
        key = identify("git@github.com:org/api.git", "topic")
        link = "https://github.com/org/api/actions/runs/42/job/73"
        self.assertEqual(github_id(key, dict(detailsUrl=link)), 73)
        for url in (link.replace("org/", "other/"), link + "/logs", "https://example.org/run/73"):
            self.assertIsNone(github_id(key, dict(detailsUrl=url)))

    async def test_only_captured_ids_are_fetchable(self):
        store = JobStore()
        item = {"id": "episode"}
        store.remember(item, Source("gitlab", "gitlab.com", "group/team/api", [{"id": 77}], "topic", "origin", 3))
        with patch("agent_panes.forge.logs.download", return_value=["failure"]) as fetch:
            with self.assertRaises(ValueError):
                await store.inspect(item, 78)
            with self.assertRaises(ValueError):
                await store.inspect({"id": "other"}, 77)
            await store.inspect(item)
            fetch.assert_not_called()
            self.assertEqual((await store.inspect(item, 77))["lines"], ["failure"])
            fetch.assert_awaited_once_with("glab", "gitlab.com", "projects/group%2Fteam%2Fapi/jobs/77/trace")

    async def test_cancel_ignores_late_results(self):
        item = {"id": "one", "live": False, "state": "pending", "ref": "#10"}
        panel = ActionPanel(item, asyncio.Queue())
        self.assertNotIn("enter", dict(actions(item)))
        with patch("agent_panes.ui.inbox_actions.inspect_job", return_value={"jobs": []}):
            panel.handle("\r")
            task = panel.task
            panel.handle("\033")
            await asyncio.gather(task, return_exceptions=True)
            panel.loaded(task, {"jobs": [{"id": 9}]})
        self.assertEqual(panel.page, "Actions")
        self.assertFalse(panel.jobs)
