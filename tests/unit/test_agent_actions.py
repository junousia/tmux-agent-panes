import asyncio
import unittest
from unittest.mock import patch

from agent_panes.ui.dashboard.actions import ACTIONS, SERVER, matches
from agent_panes.ui.panels.mail_editor import CardMailbox


class ActionsTest(unittest.TestCase):
    def test_destinations_and_old_search_terms(self):
        self.assertEqual([a[1] for a in ACTIONS], [
            "Delegate", "Repository", "Agent card", "Conversations", "Automation", "Health", "Settings"])
        for query, label in (("tasks", "Delegate"), ("git & ci", "Repository"), ("operations", "Health")):
            self.assertEqual(next(matches(ACTIONS, query, True))[1], label)

    def test_old_bridge_has_recovery_instead_of_a_second_picker(self):
        from agent_panes.shared import ipc
        with patch.object(ipc, "request", return_value={"dashboard_api": 0}) as request:
            with self.assertRaisesRegex(ValueError, "tmux-agent-panes restart"):
                ipc.capabilities("test")
            request.assert_called_once_with("test", "capabilities")

    def test_filter(self):
        self.assertEqual(list(matches(ACTIONS, "", None)), list(SERVER))
        self.assertEqual([a[1] for a in matches(ACTIONS, "approve WAKE", True)], ["Conversations"])
        self.assertEqual([a[1] for a in matches(ACTIONS, "ctrl-b", True)], ["Settings"])


class MailboxTest(unittest.IsolatedAsyncioTestCase):
    async def test_closed_or_replaced_terminal(self):
        original = dict(address="t1", created_ms=1, state="live")
        for live in ([], [dict(original, created_ms=2)], [dict(original, state="finished")]):
            with self.subTest(live=live), patch("agent_panes.settings.mail.inventory",
                                                return_value=(live, {}, {})):
                events = asyncio.Queue()
                menu = CardMailbox(events, original)
                _, task, data = await asyncio.wait_for(events.get(), 2)
                menu.loaded(task, data)
                self.assertIn("changed or closed", menu.stack[-1].hint)
                self.assertFalse(menu.stack[-1].items())
                self.assertEqual(menu.handle("\033"), "back")
