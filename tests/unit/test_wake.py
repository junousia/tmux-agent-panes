import asyncio
import os
import tempfile
import unittest
from unittest.mock import patch

from agent_panes.api.headless import execute
from agent_panes.shared.errors import Failure


class WakeTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cwd = directory.name
        env = patch.dict(os.environ, XDG_STATE_HOME=self.cwd)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("HC_TERMINAL_ID", None)
        self.idle = False
        self.lost = False
        self.calls = 0

        async def rpc(method, params, **kwargs):
            if method == "terminal.send":
                self.calls += 1
                kwargs["before_write"]()
                if self.lost:
                    raise ValueError("lost reply")
                return dict(turn=1)
            return dict(address=params["terminal"], created_ms=1, state="live", cwd=self.cwd,
                        status=dict(app="probe", state="idle" if self.idle else "working"))

        mock = patch("agent_panes.api.headless.CoreRPC.call", side_effect=rpc)
        mock.start()
        self.addCleanup(mock.stop)
        self.call("message.bind", name="lead", address="t1")
        self.call("message.bind", name="worker", address="t2")
        self.call("wake.set", name="worker", mode="auto", sender="lead", daily=1)

    def call(self, method, **params):
        return asyncio.run(execute(method, params))

    def request(self):
        with patch.dict(os.environ, HC_TERMINAL_ID="t1"):
            return self.call("message.request", to="worker", text="test")["message_id"]

    def test_limits_and_recovery(self):
        self.request()
        self.assertEqual(self.call("wake.tick")[0]["state"], "waiting")
        with patch("agent_panes.communication.wake_policy.quiet_now", return_value=True):
            self.assertEqual(self.call("wake.tick")[0]["state"], "quiet")
        self.idle = self.lost = True
        self.assertEqual(self.call("wake.tick")[0]["state"], "uncertain")
        self.assertEqual(self.call("wake.tick"), [])
        self.request()
        self.assertEqual(self.call("wake.tick")[0]["state"], "daily_limit")
        self.assertEqual(self.calls, 1)

    def test_policy_and_transfer(self):
        with self.assertRaises(Failure):
            self.call("wake.set", name="lead", mode="auto", sender="worker")
        self.request()
        self.call("message.unbind", name="lead")
        self.assertEqual(self.call("wake.history")[0]["state"], "cancelled")
        self.assertEqual(self.call("wake.list"), [])

    def test_guard_and_approval(self):
        self.idle = True
        mid = self.call("message.request", to="worker", text="test")["message_id"]
        self.assertEqual(self.call("wake.tick"), [])
        self.call("wake.approve", message_id=mid)
        self.call("guard.set", cwd=self.cwd, mode="deny")
        self.assertEqual(self.call("wake.tick")[0]["state"], "blocked")
        self.assertEqual(self.calls, 0)

    def test_batch_and_empty_queue(self):
        from benchmark_wake import sample
        for size in (0, 1, 10, 50):
            self.assertEqual(asyncio.run(sample(size, repeats=2))["calls_per_tick"], int(size > 0))

    def test_health_and_recovery(self):
        from agent_panes.storage.task_store import ledger
        self.request()
        with ledger(mailbox=True) as store, store.lock("wake-runner"):
            with store.db:
                store.db.execute("UPDATE wakes SET state='sending'")
            report = self.call("health", verify=True)["mail"]
            self.assertEqual(report["integrity"], "ok")
            self.assertEqual(report["runners"]["wake"], "running")
        self.assertEqual(self.call("wake.tick"), [])
        report = self.call("health")["mail"]
        self.assertEqual(report["runners"]["wake"], "stopped")
        self.assertEqual(report["counts"]["wakes"]["uncertain"], 1)
        self.assertEqual(self.calls, 0)
