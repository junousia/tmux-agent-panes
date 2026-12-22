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
        self.busy_status = "working"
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
                        status=dict(app="probe", state="idle" if self.idle else self.busy_status))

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

    def test_done_hold_and_delivery_receipt(self):
        self.busy_status = "done"
        mid = self.request()
        self.assertEqual(self.call("wake.tick")[0]["state"], "waiting")
        self.assertEqual(self.calls, 0)
        self.assertEqual(self.call("wake.history")[0]["detail"], "waiting_done")
        from agent_panes.ui.panels.message_panel import details
        thread = self.call("message.inspect", message_id=mid)
        self.assertIn("waiting for idle", str(list(details(thread))))
        self.idle = True
        self.call("wake.tick")
        with patch.dict(os.environ, HC_TERMINAL_ID="t1"):
            receipt = self.call("message.status", message_id=mid)["receipt"]
            self.assertEqual(receipt["wake_state"], "submitted")
            self.assertGreaterEqual(receipt["submitted_ms"], receipt["saved_ms"])
            self.assertIsNone(receipt["acknowledged_ms"])
            self.assertIsNone(receipt["result_ms"])
        with patch.dict(os.environ, HC_TERMINAL_ID="t2"):
            self.call("message.ack", message_id=mid)
            status = self.call("message.status", message_id=mid)
            self.assertEqual(status["state"], "open")
            self.assertIsNotNone(status["receipt"]["acknowledged_ms"])
        self.assertIn("Acknowledged", str(list(details(self.call("message.inspect", message_id=mid)))))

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

    def test_route_changes_and_history(self):
        mid = self.request()
        pending = self.call("message.request", to="worker", text="approval")["message_id"]
        route = self.call("wake.set", name="worker", mode="auto", sender="lead", daily=2)
        self.assertEqual(route["cancelled"], 0)
        self.call("wake.tick")
        history = {r["message_id"]: r for r in self.call("wake.history")}
        self.assertEqual(history[mid]["detail"], "waiting")
        self.assertEqual(history[pending]["state"], "pending")
        self.call("wake.tick")
        self.assertEqual(self.call("wake.history")[0]["updated_ms"], history[mid]["updated_ms"])
        changed = self.call("wake.set", name="worker", mode="approval")
        self.assertEqual(changed["cancelled"], 2)
        self.assertEqual({r["detail"] for r in self.call("wake.history")}, {"route_changed"})

    def test_scheduled_approval(self):
        self.idle = True
        mid = self.call("message.request", to="worker", text="test")["message_id"]
        with self.assertRaises(Failure):
            self.call("wake.approve", message_id=mid, not_before="2099-01-01T04:00")
        scheduled = self.call("wake.approve", message_id=mid, not_before="2099-01-01T04:00+02:00")
        self.assertEqual(scheduled["not_before"], "2099-01-01T02:00:00.000000+00:00")
        self.assertEqual(self.call("wake.tick"), [])
        self.assertEqual(self.calls, 0)
        with patch("agent_panes.communication.wake_policy.utc_stamp", return_value=scheduled["not_before"]):
            self.assertEqual(self.call("wake.tick")[0]["state"], "submitted")
            self.assertEqual(self.call("wake.tick"), [])
        self.assertEqual(self.calls, 1)

    def test_delayed_request_and_cancellation(self):
        args = dict(to="worker", text="test", wake_not_before="2099-01-01T02:00Z")
        with self.assertRaises(Failure):
            self.call("message.request", **args)
        self.assertEqual(self.call("message.sent"), [])
        with patch.dict(os.environ, HC_TERMINAL_ID="t1"):
            mid = self.call("message.request", **args)["message_id"]
        with patch.dict(os.environ, HC_TERMINAL_ID="t2"):
            self.assertEqual(self.call("message.inbox")[0]["message_id"], mid)
        self.assertEqual(self.call("wake.history")[0]["state"], "scheduled")
        self.call("wake.cancel", message_id=mid)
        self.assertEqual(self.call("wake.history")[0]["detail"], "operator_cancelled")

    def test_guard_reset_preserves_audit(self):
        self.call("guard.set", cwd=self.cwd, mode="deny")
        with patch.dict(os.environ, HC_TERMINAL_ID="t1"):
            with self.assertRaises(Failure):
                self.call("guard.reset", cwd=self.cwd)
        self.assertTrue(self.call("guard.reset", cwd=self.cwd)["removed"])
        self.assertEqual(self.call("guard.list"), [])
        self.assertEqual([x["event"] for x in self.call("guard.audit")], ["reset", "deny"])

    def test_runner_conflict_names_service(self):
        from agent_panes.storage.task_store import ledger
        with ledger() as store, store.lock("trigger-runner"):
            with self.assertRaisesRegex(Failure, "trigger runner"):
                with store.lock("trigger-runner"):
                    self.fail("duplicate runner")
