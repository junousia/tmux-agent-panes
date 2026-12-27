import asyncio
import os
import tempfile
import unittest
from unittest.mock import patch

from integration import test_attention
from agent_panes.api.headless import execute
from agent_panes.shared.errors import Failure


class TeamTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, XDG_STATE_HOME=temp.name)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("HC_TERMINAL_ID", None)
        async def rpc(method, p):
            return dict(address=p["terminal"], created_ms=1, state="live", cwd=os.getcwd())
        mock = patch("agent_panes.integrations.herdr.rpc.CoreRPC.call", side_effect=rpc)
        mock.start()
        self.addCleanup(mock.stop)
        for i, name in enumerate(("lead", "dev", "qa"), 1):
            self.call("message.bind", name=name, address=f"t{i}")
            self.call("message.team", name=name, team="app", role="coordinator" if i == 1 else "worker")

    def call(self, method, **kw):
        return asyncio.run(execute(method, kw))

    def test_artifacts(self):
        with self.assertRaisesRegex(Failure, "Check --team"):
            self.call("artifact.get", team="misspelled", name="plan")
        with self.assertRaisesRegex(Failure, "empty"):
            self.call("artifact.put", team="app", name="blank", text=" ")
        p = dict(team="app", name="plan")
        self.call("artifact.put", **p, text="first")
        with self.assertRaisesRegex(Failure, "No revision 2"):
            self.call("artifact.get", **p, revision=2)
        with patch.dict(os.environ, HC_TERMINAL_ID="t2"):
            with self.assertRaises(Failure):
                self.call("artifact.put", **p, text="lost")
            self.call("artifact.put", **p, text="second", expected=1)
            self.assertEqual(self.call("artifact.get", name="plan", revision=1)["text"], "first")
            self.assertEqual(self.call("artifact.list")[0]["author"], "dev")
            with self.assertRaises(Failure):
                self.call("artifact.list", team="other")
        self.call("message.team", name="qa", team="app", role="observer")
        with patch.dict(os.environ, HC_TERMINAL_ID="t3"):
            with self.assertRaises(Failure):
                self.call("artifact.put", name="new", text="no")

    def test_supervisor(self):
        nodes = {"build": {"to":"dev", "text":"Build"},
                 "test": {"to":"qa", "text":"Test", "after":["build"]}}
        with patch.dict(os.environ, HC_TERMINAL_ID="t1"):
            mid = self.call("mission.create", title="Ship", nodes=nodes)["mission_id"]
            first = self.call("mission.step", mission_id=mid)
            self.assertEqual(first["nodes"]["test"]["state"], "waiting")
            self.call("mission.step", mission_id=mid)
            self.assertEqual(len(self.call("message.sent")), 1)
        for i in ("t2", "t3"):
            with patch.dict(os.environ, HC_TERMINAL_ID=i):
                request = self.call("message.inbox")[0]
                if i == "t3":
                    self.assertEqual(request["data"]["inputs"]["build"]["summary"], "Green")
                self.call("message.result", message_id=request["message_id"], status="done", text="Green")
            with patch.dict(os.environ, HC_TERMINAL_ID="t1"):
                result = self.call("mission.step", mission_id=mid)
        self.assertEqual(result["state"], "review")
        self.assertEqual(self.call("mission.accept", team="app", mission_id=mid)["state"], "accepted")

        with self.assertRaisesRegex(Failure, "already accepted"):
            self.call("mission.accept", team="app", mission_id=mid)

    def test_atomic_stale(self):
        nodes = {"a": {"to":"dev", "text":"A"}, "b": {"to":"qa", "text":"B"}}
        mid = self.call("mission.create", title="Check", team="app", nodes=nodes)["mission_id"]
        self.call("message.unbind", name="qa")
        with self.assertRaises(Failure):
            self.call("mission.step", team="app", mission_id=mid)
        self.assertEqual(self.call("message.sent"), [])
        self.call("mission.cancel", team="app", mission_id=mid)

    def test_snapshot_redacts(self):
        self.call("message.send", to="dev", text="private-body")
        task = self.call("task.create", argv=["echo", "private-argument"])
        self.call("schedule.create", task_id=task["task_id"], every=3600, approval=True)
        data = self.call("ops")
        self.assertNotIn("private-", str(data))
        self.assertEqual({row["group"] for row in data["rows"]}, {"Threads","Agents","Tasks","Schedules","Runners"})
        with patch.dict(os.environ, HC_TERMINAL_ID="t2"):
            with self.assertRaises(Failure):
                self.call("ops")


class OperationsTest(unittest.TestCase):
    def test_real_panel(self):
        tm = test_attention.AttentionTest()
        tm.setUp()
        self.addCleanup(tm.doCleanups)
        tm.start_agent()
        tm.hr("task", "create", "--", "/bin/true")
        tm.key(b"A")
        tm.wait_for_text(b"AGENT-READY")
        os.write(tm.client, b"\x10")
        tm.wait_for_text(b"Operations", b"Tasks")
        os.write(tm.client, b"\r")
        tm.wait_for_text(b"Recorded", b"created_ms")
