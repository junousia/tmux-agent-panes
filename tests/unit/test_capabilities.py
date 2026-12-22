import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from agent_panes.integrations.herdr.capabilities import probe


class CapabilityTest(unittest.TestCase):
    def inspect(self, *replies):
        rpc = AsyncMock()
        rpc.call.side_effect = replies
        with patch("agent_panes.integrations.herdr.capabilities.CoreRPC", return_value=rpc):
            report = asyncio.run(probe())
        rpc.close.assert_awaited_once()
        self.assertEqual(rpc.call.await_count, len(replies))
        return report

    def test_unavailable_or_legacy(self):
        for error in (ValueError(), OSError(), asyncio.TimeoutError()):
            self.assertIsNone(self.inspect(error)["version"])
        legacy = self.inspect({"version": "0.1.20", "methods": ["terminal.send"]})
        self.assertEqual(legacy["version"], "0.1.20")
        self.assertIsNone(legacy["send_guards"])

    def test_schema_failure_preserves_hello(self):
        hello = dict(version="0.1.23", methods=["rpc.discover"], features=["events", "attach"])
        for bad in ({"methods": []}, {}, None, ValueError()):
            report = self.inspect(hello, bad)
            self.assertEqual(report["features"], ["attach", "events"])
            self.assertIsNone(report["send_guards"])

    def test_advertised_done_does_not_change_send_policy(self):
        from agent_panes.integrations.herdr.core import eligible
        schema = {"methods": [{"name": "terminal.send", "params": [
            {"name": "if", "schema": {"enum": ["idle", "done"]}}]}]}
        report = self.inspect({"methods": ["rpc.discover"]}, schema)
        self.assertEqual(report["send_guards"], ["done", "idle"])
        self.assertFalse(eligible(dict(state="live", created_ms=42,
                                       status=dict(app="kiro-cli", state="done"))))
