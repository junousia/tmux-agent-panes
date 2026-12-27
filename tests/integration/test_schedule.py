import asyncio
from datetime import datetime
import os
import tempfile
import unittest
from unittest.mock import patch, AsyncMock

from integration import test_attention
from agent_panes.api.headless import execute
from agent_panes.shared.errors import Failure
from agent_panes.automation.schedule import next_time


class AutomationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, XDG_STATE_HOME=temp.name)
        env.start()
        self.addCleanup(env.stop)
        clock = patch("agent_panes.automation.schedule.now", return_value=1000)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.tid = self.call("task.create", argv=["/bin/true"])["task_id"]

    def call(self, method, **params):
        return asyncio.run(execute(method, params))

    def test_calendar(self):
        spec = dict(daily="03:30", zone="Europe/Helsinki")
        for start, expected in (("2026-03-28T22:00+00:00", "2026-03-30T00:30+00:00"),
                                ("2026-10-24T21:00+00:00", "2026-10-25T00:30+00:00")):
            self.assertEqual(next_time(spec, datetime.fromisoformat(start).timestamp()*1000),
                             datetime.fromisoformat(expected).timestamp()*1000)
        with self.assertRaises(Failure):
            self.call("schedule.create", task_id=self.tid, daily="25:10")

    def test_approval_and_control(self):
        from agent_panes.shared.errors import Conflict
        row = self.call("schedule.create", task_id=self.tid, every=10, approval=True, missed="once")
        with self.assertRaises(Conflict):
            self.call("schedule.create", task_id=self.tid, every=10)
        sid = row["schedule_id"]
        self.clock.return_value = 42000
        self.assertEqual(self.call("schedule.tick")[0]["result"], "approval")
        with self.assertRaises(Failure):
            self.call("schedule.approve", schedule_id=sid, next_ms=2)
        self.call("schedule.approve", schedule_id=sid, next_ms=11000)
        with patch("agent_panes.integrations.herdr.rpc.CoreRPC.call", new=AsyncMock(return_value=dict(
                address="t1", created_ms=1, cwd="/", state="finished", exit_code=0))):
            self.assertEqual(self.call("schedule.tick")[0]["result"], "exited")
        self.assertEqual(self.call("schedule.list")[0]["next_ms"], 51000)
        self.call("schedule.pause", schedule_id=sid)
        self.clock.return_value = 80000
        self.assertEqual(self.call("schedule.tick"), [])
        self.assertEqual(self.call("schedule.resume", schedule_id=sid)["next_ms"], 90000)
        self.call("schedule.remove", schedule_id=sid)
        self.assertEqual(self.call("schedule.list"), [])

    def test_skip_and_capacity(self):
        for tid in (self.tid, self.call("task.create", argv=["echo"])["task_id"]):
            self.call("schedule.create", task_id=tid, every=1)
        self.clock.return_value = 4000
        self.assertEqual([x["result"] for x in self.call("schedule.tick")], ["skipped"]*2)
        self.clock.return_value = 5000
        with patch("agent_panes.integrations.herdr.rpc.CoreRPC.call", new=AsyncMock(return_value=dict(
                address="t1", created_ms=1, cwd="/", state="live"))):
            self.assertEqual([x["result"] for x in self.call("schedule.tick", limit=1)], ["running", "capacity"])

    def test_graph(self):
        second, third = [self.call("task.create", argv=["echo"])["task_id"] for _ in range(2)]
        with self.assertRaises(Failure):
            self.call("workflow.create", nodes={self.tid: [second], second: [self.tid]})
        wid = self.call("workflow.create", nodes={self.tid: [], second: [], third: [second]})["workflow_id"]
        with patch("agent_panes.integrations.herdr.rpc.CoreRPC.call", new=AsyncMock(return_value=dict(
                address="t1", created_ms=1, cwd="/", state="finished", exit_code=7))) as rpc:
            self.assertEqual(len(self.call("workflow.step", workflow_id=wid)["results"]), 2)
            result = self.call("workflow.step", workflow_id=wid)
            self.assertEqual(result["state"], "failed")
            self.assertEqual(result["results"][third]["state"], "skipped")
            self.assertEqual(rpc.await_count, 2)


class PanelTest(unittest.TestCase):
    def test_dashboard_approval(self):
        import json
        tm = test_attention.AttentionTest()
        tm.setUp()
        self.addCleanup(tm.doCleanups)
        tm.start_agent()
        tid = json.loads(tm.hr("task", "create", "--", "/bin/true"))["result"]["task_id"]
        tm.hr("schedule", "create", tid, "--every", "3600", "--approval")
        tm.key(b"A")
        tm.wait_for_text(b"AGENT-READY")
        os.write(tm.client, b"\x05")
        tm.wait_for_text(b"Review")
        os.write(tm.client, b"\r")
        tm.wait_for_text(b"Arguments", b"Occurrence")
        os.write(tm.client, b"\x19")
        tm.wait_for_text(b"Approved")
        row = json.loads(tm.hr("schedule", "list"))["result"][0]
        self.assertEqual(row["next_ms"], row["approved_ms"])


class GuardTest(unittest.TestCase):
    def test_budget_and_audit(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, XDG_STATE_HOME=d):
            def call(method, **params):
                return asyncio.run(execute(method, params))
            tid = call("task.create", argv=["/bin/true"], cwd=d)["task_id"]
            call("guard.set", cwd=d, mode="deny")
            with self.assertRaises(Failure) as denied:
                call("task.run", task_id=tid)
            self.assertEqual(denied.exception.kind, "policy_denied")
            self.assertIn("denies", str(denied.exception))
            call("guard.set", cwd=d, mode="allow", daily=1)
            with patch("agent_panes.integrations.herdr.rpc.CoreRPC.call", new=AsyncMock(return_value=dict(
                    address="t1", created_ms=1, cwd=d, state="finished", exit_code=0))) as rpc:
                call("task.run", task_id=tid, key="once")
                call("task.run", task_id=tid, key="once")
                wid = call("workflow.create", nodes={tid: []})["workflow_id"]
                flow = call("workflow.step", workflow_id=wid)
                self.assertEqual(flow["results"][tid]["error"], "budget_exhausted")
                self.assertEqual(rpc.await_count, 1)
            self.assertEqual([r["event"] for r in call("guard.audit", cwd=d)],
                             ["budget_exhausted", "exited", "reserved", "allow", "policy_denied", "deny"])
