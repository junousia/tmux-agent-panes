"""Automation is scoped to one watch, terminal incarnation and matching commit."""
import asyncio
import time
import unittest
from unittest.mock import AsyncMock, patch

import test_attention
from agent_panes.bridge.server import Bridge
from agent_panes.forge.events import Changes
from agent_panes.forge.watch import identity
from test_forge_events import sample


class AutomationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.b = b = Bridge(None)
        self.auto = b.automation
        self.watch = asyncio.create_task(asyncio.sleep(600))
        self.addAsyncCleanup(b.forge.watches.close)
        self.addAsyncCleanup(self.auto.close)
        b.forge.watches.tasks["/repo"] = self.watch
        b.forge.watches.bindings["/repo"] = ("t2", identity(sample()))
        self.term = dict(address="t2", state="live", status=dict(state="idle", app="kiro-cli"),
                         cwd="/repo", created_ms=100)
        b.core.ready = True
        b.core.terminals["t2"] = self.term
        b.forge.run = AsyncMock(return_value="/repo")
        b.attention.investigations.revision = AsyncMock(return_value="a")
        self.sent = []

        async def rpc(method, params, before_write=None):
            if method == "terminal.get":
                return self.term
            self.assertEqual(method, "terminal.send")
            before_write()
            self.sent.append(params)

        b.rpc.call = rpc
        changes = Changes()
        changes.observe(sample())
        failed = sample("failed")
        failed["reviews"][0]["ci"]["jobs"] = [dict(id=11, state="failed", name="untrusted")]
        self.events = changes.observe(failed)

    async def run_poll(self):
        self.auto.poll(self.watch, self.events)
        await self.auto.worker

    async def test_opt_in_and_dry_run(self):
        self.auto.poll(self.watch, self.events)
        self.assertIsNone(self.auto.worker)
        self.auto.arm("dry-run-ci", "t2")
        with self.assertRaises(ValueError):
            self.auto.arm("auto-ci", "t2")
        self.auto.poll(None, self.events)
        self.assertIsNone(self.auto.worker)
        await self.run_poll()
        self.assertIn("would send", self.b.attention.audit[-1]["decision"])
        self.assertEqual(self.sent, [])
        self.watch.cancel()
        await asyncio.gather(self.watch, return_exceptions=True)
        self.assertIsNone(self.auto.rule)

    async def test_one_guarded_send_and_rate_limits(self):
        self.auto.arm("auto-ci", "t2")
        await self.run_poll()
        await self.run_poll()
        self.assertIn("already attempted", self.b.attention.audit[-1]["decision"])
        self.events[0].source.jobs[0]["id"] = 12
        await self.run_poll()
        self.assertIn("rate limit", self.b.attention.audit[-1]["decision"])
        self.b.attention.auto_attempts = [dict(time=time.time()-900, job=str(i)) for i in range(3)]
        await self.run_poll()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0]["if"], "idle")
        self.assertNotIn("untrusted", self.sent[0]["text"].split("Use read-only")[0])
        self.assertIn("job 11", self.sent[0]["text"])

    async def test_stopped_before_rpc_write(self):
        self.auto.arm("auto-ci", "t2")
        original = self.b.rpc.call

        async def queued(method, params, **kwargs):
            if method == "terminal.send":
                self.auto.stop()
            return await original(method, params, **kwargs)
        self.b.rpc.call = queued
        await self.run_poll()
        self.assertFalse(self.sent)
        self.assertFalse(self.b.attention.auto_attempts)

    async def test_declines_stale_busy_or_wrong_commit(self):
        self.auto.arm("auto-ci", "t2")
        for state in ("working", "done", "blocked"):
            self.term["status"]["state"] = state
            await self.run_poll()
        self.term["status"]["state"] = "idle"
        self.term["created_ms"] += 1
        await self.run_poll()
        self.term["created_ms"] -= 1
        self.b.attention.investigations.revision.return_value = "b"
        await self.run_poll()
        self.auto.rule.expires = 0
        await self.run_poll()
        self.assertFalse(self.sent)

    async def test_unwritable_audit_disarms(self):
        self.auto.arm("auto-ci", "t2")
        with patch.object(self.b.attention, "save", return_value=False):
            await self.run_poll()
        self.assertFalse(self.sent)
        self.assertIsNone(self.auto.rule)

    async def test_handoff_preserves_budget_without_authorization(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            path = directory + "/server"
            self.b.attention.load(path, "same")
            self.auto.arm("auto-ci", "t2")
            await self.run_poll()
            self.auto.stop()
            other = Bridge(None)
            other.attention.load(path, "same")
            self.assertIsNone(other.automation.rule)
            self.assertEqual(other.attention.auto_attempts, self.b.attention.auto_attempts)
            self.assertEqual(other.attention.audit[-1]["decision"], "stopped")
            fresh = Bridge(None)
            fresh.attention.load(path, "different")
            self.assertFalse(fresh.attention.auto_attempts)
            self.assertFalse(fresh.attention.audit)
