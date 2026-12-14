"""Checkout task delivery and isolated Core tests."""
import asyncio
import os
import unittest
from unittest.mock import patch

from integration import test_attention
from agent_panes.bridge.server import Bridge


class TaskTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.b = Bridge(None)
        self.b.core.ready = True
        self.b.core.terminals = {addr: dict(address=addr, cwd="/project", state="live", created_ms=1,
                                           status=dict(app="test", state="idle"))
                                 for addr in ("t1", "t2", "t3", "t4")}
        self.b.core.terminals["t3"]["cwd"] = "/another"
        self.b.core.terminals["t4"]["status"]["state"] = "blocked"
        self.outbox = self.b.outbox
        self.ident = (await self.request("save", text="Investigate the flaky test"))["saved"]
        self.targets = (await self.request("targets", id=self.ident))["targets"]

    async def request(self, action, **params):
        return await self.outbox.request(dict(version=1, address="t1", created_ms=1, root="/project",
                                              action=action, **params))

    async def prepare(self):
        return (await self.request("prepare", id=self.ident, targets=self.targets))["token"]

    async def test_target_identity_and_expiry(self):
        self.assertEqual([row["address"] for row in self.targets], ["t1", "t2"])
        for addr in ("t3", "t4"):
            with self.assertRaises(ValueError):
                await self.request("prepare", id=self.ident, targets=[dict(address=addr, created=1)])
        token = await self.prepare()
        self.b.core.terminals["t2"]["created_ms"] = 2
        with self.assertRaises(ValueError):
            await self.request("send", id=self.ident, token=token)
        self.b.core.terminals["t2"]["created_ms"] = 1
        with patch("agent_panes.bridge.outbox.time.monotonic", return_value=0):
            token = await self.prepare()
        with self.assertRaises(ValueError):
            await self.request("send", id=self.ident, token=token)
        self.assertIn(self.ident, self.outbox.drafts)

    async def test_parallel_send_and_lost_reply(self):
        sent = []
        both = asyncio.Event()
        async def rpc(method, params, before_write=None):
            if method == "terminal.get":
                return self.b.core.terminals[params["terminal"]]
            self.assertEqual(params["if"], "idle")
            before_write()
            sent.append(params)
            if len(sent) == 2:
                both.set()
            await asyncio.wait_for(both.wait(), 1)
            if params["terminal"] == "t2":
                raise ValueError("lost reply")
        first, second = await self.prepare(), await self.prepare()
        with patch("agent_panes.bridge.outbox.CoreRPC.call", side_effect=rpc):
            result = await self.request("send", id=self.ident, token=first)
            for token in (first, second):
                with self.assertRaises(ValueError):
                    await self.request("send", id=self.ident, token=token)
        self.assertEqual(result["receipt"]["results"], {"t1": "submitted", "t2": "unconfirmed"})
        self.assertEqual(len(sent), 2)
        self.assertNotIn("flaky", str(result))
        self.assertFalse(self.outbox.busy)

    async def test_edit_invalidates_other_previews(self):
        token = await self.prepare()
        result = await self.request("save", text="revised", replace=self.ident)
        self.assertNotEqual(result["saved"], self.ident)
        with self.assertRaises(ValueError):
            await self.request("save", text="stale", replace=self.ident)
        with self.assertRaises(ValueError):
            await self.request("send", id=self.ident, token=token)
        self.assertEqual(len(self.outbox.drafts), 1)

    async def test_discard_and_validation(self):
        for text in ("", "a\nb", "\x1b[2J", "x"*2001):
            with self.assertRaises(ValueError):
                await self.request("save", text=text)
        token = await self.prepare()
        await self.request("discard", id=self.ident)
        with self.assertRaises(ValueError):
            await self.request("send", id=self.ident, token=token)


class NativeTaskTest(unittest.TestCase):
    def test_ctrl_t_queue_and_confirm(self):
        tm = test_attention.AttentionTest()
        tm.setUp()
        self.addCleanup(tm.doCleanups)
        (tm.root / "kiro-cli").write_text(test_attention.PROBE.replace('report("working")', 'report("idle")'))
        panes = [tm.start_agent(), tm.start_agent()]
        for pane in panes:
            tm.wait(lambda: "AGENT-READY" in tm.tmux("capture-pane", "-p", "-t", pane))
        tm.key(b"A")
        tm.wait_for_text(b"AGENT-READY")

        def press(keys, text):
            os.write(tm.client, keys)
            tm.wait_for_text(text)

        press(b"\x14", b"Compose task")
        press(b"\r", b"Enter save draft")
        press(b"Review retry behavio\r", b"Draft saved")
        press(b"\x05", b"Enter save draft")
        press(b"r\r", b"Draft saved")
        press(b"\r", b"Choose recipients")
        press(b" \x1b[B \r", b"Exact prompt")
        for pane in panes:
            self.assertNotIn("Review retry behavior", tm.tmux("capture-pane", "-p", "-t", pane))
        press(b"\x19", b"submitted")
        for pane in panes:
            self.assertIn("Review retry behavior", tm.tmux("capture-pane", "-p", "-t", pane))
        press(b"\x1b", b"Delivery history")
        os.write(tm.client, b"\x03")
