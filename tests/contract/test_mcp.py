import asyncio
import unittest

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

    def test_operator_methods_private(self):
        from agent_panes.api.registry import OPT_IN
        for method in ("message.team", "message.bind", "message.unbind", "message.overview",
                       "message.inspect", "guard.reset"):
            self.assertNotIn(method, READ | OPT_IN)

    def test_stdio_error(self):
        import importlib.util
        if not importlib.util.find_spec("mcp"):
            self.skipTest("optional MCP SDK")
        import json
        from importlib.metadata import version
        from pathlib import Path
        import sys
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def check():
            launcher = Path(__file__).resolve().parents[2] / "bin/tmux-agent-panes"
            config = StdioServerParameters(command=sys.executable, args=[str(launcher), "headless", "mcp"])
            async with stdio_client(config) as streams:
                async with ClientSession(*streams) as session:
                    await session.initialize()
                    result = await session.call_tool("hr_get", {"params": {"address": "invalid"}})
                    self.assertTrue(result.isError)
                    if tuple(map(int, version("mcp").split(".")[:2])) >= (1, 19):
                        self.assertEqual(result.structuredContent["error"]["kind"], "invalid_request")
                        self.assertEqual(json.loads(result.content[0].text), result.structuredContent)
                    else:
                        self.assertIn('"kind": "invalid_request"', result.content[0].text)
                    ok = await session.call_tool("hr_capabilities", {})
                    self.assertFalse(ok.isError)
                    self.assertTrue(ok.structuredContent["ok"])

        asyncio.run(check())

    def test_check_does_not_start_stdio(self):
        from contextlib import redirect_stdout, redirect_stderr
        import io
        import json
        from unittest.mock import patch
        from agent_panes.api.mcp_server import main
        output = io.StringIO()
        with patch("agent_panes.api.mcp_server.build") as build, redirect_stdout(output):
            self.assertEqual(main(["--check", "--mail-only", "--mailbox", "dev", "--allow", "message.inbox"]), 0)
            build.return_value.run.assert_not_called()
        self.assertEqual(json.loads(output.getvalue())["methods"], ["message.inbox"])
        for name in ("Bad_Name", "operator"):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(["--check", "--mailbox", name])
