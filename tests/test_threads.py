"""Read-only review retrieval and grouping."""
import json
import unittest
from unittest.mock import patch

import test_attention
from agent_panes.forge.events import Source
from agent_panes.forge.threads import inspect


class ThreadTest(unittest.IsolatedAsyncioTestCase):
    async def test_github_replies_are_grouped_and_cleaned(self):
        source = Source("github", "github.com", "team/app", [], "topic", "origin", 3)
        rows = [dict(id=11, body="\033[31mHello", path="test.py", user={"login": "alex"}),
                dict(id=14, body="TOKEN=private", in_reply_to_id=11)]
        with patch("agent_panes.forge.threads.download", return_value=json.dumps(rows)) as fetch:
            thread, = await inspect(source)
            fetch.assert_awaited_once_with("gh", "github.com", "repos/team/app/pulls/3/comments?per_page=50",
                                           document=True)
        self.assertEqual(thread["id"], 11)
        self.assertIn("Hello", thread["lines"])
        self.assertNotIn("private", str(thread))
        self.assertNotIn("\033", "".join(thread["lines"]))

    async def test_gitlab_system_notes_and_limits(self):
        source = Source("gitlab", "gitlab.com", "team/app", [], "topic", "origin", 3)
        rows = [{"notes": [{"system": True}]},
                {"notes": [dict(id=92, author={"username": "alex"}, body="long\n" * 150)]}]
        with patch("agent_panes.forge.threads.download", return_value=json.dumps(rows)) as fetch:
            thread, = await inspect(source)
            self.assertIn("team%2Fapp/merge_requests/3/discussions", fetch.call_args.args[2])
            self.assertEqual(thread["id"], 92)
            fetch.return_value = "{}"
            with self.assertRaises(ValueError):
                await inspect(source)


class ConfirmationTest(unittest.IsolatedAsyncioTestCase):
    async def test_confirmation_requires_explicit_key_and_is_not_replayed(self):
        import asyncio
        from agent_panes.ui.inbox_actions import ActionPanel

        events = asyncio.Queue()
        item = dict(id="item", live=False, state="pending", ref="#3")
        panel = ActionPanel(item, events)
        panel.count = 1
        panel.loaded(None, dict(token="once", preview=["Exact prompt", "investigate"]))
        with patch("agent_panes.ui.inbox_actions.inspect_job", return_value={"result": "Sent."}) as rpc:
            panel.handle("\r")
            panel.handle("\033")
            rpc.assert_not_called()
            self.assertEqual(panel.page, "Actions")
            panel.loaded(None, dict(token="twice", preview=["Exact prompt", "investigate"]))
            panel.handle("\x19")
            panel.handle("\x19")
            await panel.task
            current, task, result = events.get_nowait()
            current.loaded(task, result)
            rpc.assert_awaited_once_with("item", None, "confirm", token="twice")
            self.assertEqual(panel.page, "Actions")
            self.assertEqual(panel.notice, "Sent.")
