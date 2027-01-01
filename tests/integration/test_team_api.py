import asyncio
import json
from pathlib import Path
import runpy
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

    def test_retired_records_are_private_and_exportable(self):
        from agent_panes.storage.task_store import ledger, ledger_path
        export = runpy.run_path(str(test_attention.ROOT / "tools/export_team_history.py"))["export"]
        path = ledger_path(True)
        with ledger(mailbox=True) as store, store.db as db:
            db.execute("INSERT INTO missions VALUES (?,?,?,?,?)",
                       ("id", "app", "/work", "lead", '{"state":"running","title":"private-title"}'))
            for revision in (2, 1):
                db.execute("INSERT INTO artifacts VALUES (?,?,?,?,?,?,?,?,?,?)",
                           ("app", "/work", "note", revision, "plan", "dev", 1, "/work", "hash", "private-text"))
        self.call("message.send", to="dev", text="unrelated")
        before = path.read_bytes()
        destination = path.parent / "archive.jsonl"
        with patch.dict(os.environ, HC_TERMINAL_ID="t2"), self.assertRaises(ValueError):
            export(destination)
        self.assertFalse(destination.exists())
        self.assertEqual(export(destination), {"missions": 1, "artifacts": 2})
        self.assertEqual(destination.stat().st_mode & 0o077, 0)
        rows = [json.loads(line)["record"] for line in destination.read_text().splitlines()]
        self.assertEqual(rows[0]["data"]["title"], "private-title")
        self.assertEqual([r["revision"] for r in rows[1:]], [1, 2])
        self.assertNotIn("unrelated", destination.read_text())
        self.assertNotIn("private-", str(self.call("ops")))
        with self.assertRaises(FileExistsError):
            export(destination)
        self.assertEqual(before, path.read_bytes())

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
        tm.wait_for_text(b"Health", b"Tasks")
        os.write(tm.client, b"\r")
        tm.wait_for_text(b"Recorded", b"created_ms")
