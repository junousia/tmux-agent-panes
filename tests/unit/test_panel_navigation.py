import asyncio
import unittest
from unittest.mock import patch

from agent_panes.ui.panels.automation_panel import AutomationPanel
from agent_panes.ui.panels.message_panel import MessagePanel
from agent_panes.ui.panels.operations_panel import OperationsPanel


class NavigationTest(unittest.IsolatedAsyncioTestCase):
    async def load(self, panel):
        source, task, data = await asyncio.wait_for(panel.events.get(), 2)
        self.assertIs(source, panel)
        panel.loaded(task, data)

    async def test_cancelled_child_never_selects_pending_parent(self):
        base = dict(kind="request", sent_ms=0, text="Review", data={}, sender="one", recipient="two")
        thread = [dict(base, message_id="root", depth=0, wake_state="pending"),
                  dict(base, message_id="child", depth=1, wake_state="cancelled")]
        with patch("agent_panes.ui.panels.message_panel.execute", return_value=thread) as api, \
                patch("agent_panes.ui.panels.message_panel.services", return_value={"wake": "stopped"}):
            panel = MessagePanel(asyncio.Queue(), message_id="child")
            await self.load(panel)
            self.assertIsNone(panel.active)
            panel.handle("\x19")
            self.assertIsNone(panel.task)
            api.assert_awaited_once_with("message.inspect", {"message_id": "child"})
            panel.handle("\t")
            self.assertEqual(panel.active, "root")
            self.assertEqual(panel.handle("\033"), "back")

    async def test_schedule_replaced_on_same_task(self):
        task = dict(task_id="task", argv=["echo"], cwd="/")
        schedule = dict(task_id="task", schedule_id="new", enabled=True, approval=True,
                        approved_ms=None, next_ms=1000, every=3600)
        with patch("agent_panes.ui.panels.automation_panel.execute", side_effect=[[task], [schedule]]) as api:
            panel = AutomationPanel(asyncio.Queue(), task_id="task", schedule_id="old")
            await self.load(panel)
            self.assertIn("changed", panel.lines[0])
            for key in ("\x19", "\x10"):
                panel.handle(key)
                self.assertIsNone(panel.task)
            self.assertEqual(api.await_count, 2)

    async def test_refresh_preserves_group_and_message_in_details(self):
        thread = dict(group="Threads", id="one", state="open", detail="one message")
        wake = dict(group="Wakes", id="one", state="pending", detail="approval")
        first = dict(rows=[thread, wake])
        second = dict(rows=[thread, dict(wake, id="two"), dict(wake, state="queued")])
        with patch("agent_panes.ui.panels.operations_panel.snapshot", side_effect=[first, second]):
            panel = OperationsPanel(asyncio.Queue(), lambda: [])
            await self.load(panel)
            panel.handle("\t")
            panel.handle("\t")
            panel.handle("\r")
            panel.request()
            await self.load(panel)
            self.assertEqual(panel.group, "Wakes")
            self.assertEqual(panel.current()["id"], "one")
            self.assertIn("queued", str(panel.lines))
            panel.handle("\033")
            self.assertEqual(panel.index, 1)

    async def test_return_from_mailbox_during_card_load(self):
        from agent_panes.ui.dashboard import navigation
        from agent_panes.ui.panels.card_panel import CardPanel
        term = dict(address="t1", created_ms=1, state="live")
        with patch("agent_panes.ui.panels.card_panel.inspect", return_value={"entry": None}), \
                patch("agent_panes.settings.mail.inventory", return_value=([term], {}, {})), \
                patch("agent_panes.agents.profiles.load", return_value={}):
            card = CardPanel(term, asyncio.Queue())
            child = navigation.related(card, "\x02")
            await self.load(child)
            self.assertEqual(child.handle("\033"), "back")
            navigation.resume(card)
            await self.load(card)
            self.assertIsNone(card.task)
            self.assertEqual(card.data, {"entry": None})
