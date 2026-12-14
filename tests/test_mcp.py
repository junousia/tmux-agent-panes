import asyncio
import unittest

import test_attention
from agent_panes.api.mcp_server import READ, invoke


class MCPTest(unittest.TestCase):
    def test_scoped_capabilities(self):
        result = asyncio.run(invoke("capabilities", {}, READ))
        self.assertEqual(set(result["result"]["methods"]), READ)
        for method in ("start", "send", "task.run", "schedule.approve", "workflow.step"):
            with self.assertRaises(ValueError):
                asyncio.run(invoke(method, {}, READ))
        bad = asyncio.run(invoke("read", {"address": "remote/t1"}, READ))
        self.assertEqual(bad["error"]["kind"], "invalid_request")
