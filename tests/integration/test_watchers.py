"""Real probes with scratch mailboxes. Unexpected Core calls fail quiet-path tests."""
import asyncio
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from integration import test_attention
from agent_panes.api.headless import execute
from agent_panes.automation.watchers import config
from agent_panes.agents import profiles
from agent_panes.settings import watcher_file
from agent_panes.shared.errors import Failure
from agent_panes.storage.task_store import ledger

ALERT = dict(fingerprint="payments", severity="warning", title="Latency")
NAME = "production"


class Watchers(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, XDG_STATE_HOME=temp.name, XDG_CONFIG_HOME=temp.name)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("HC_TERMINAL_ID", None)
        self.term = dict(address="t1", created_ms=1, cwd=temp.name, state="live",
                         status=dict(app="codex", state="idle"))
        async def rpc(method, params):
            return dict(terminals=[self.term]) if method == "terminal.list" else self.term
        mock = patch("agent_panes.integrations.herdr.rpc.CoreRPC.call", side_effect=rpc)
        self.rpc = mock.start()
        self.addCleanup(mock.stop)
        await execute("message.bind", dict(name="sre", address="t1"))
        await execute("wake.set", dict(name="sre", mode="auto", sender="operator"))
        self.rpc.reset_mock()
        self.write()

    def write(self, code=None, **options):
        rule = {"recipient":"sre"} if "skill" not in options else {}
        if code is not None:
            rule["command"] = [sys.executable, "-c", code]
        path = config.path()
        watcher_file.save(path.read_bytes() if path.exists() else None, NAME, dict(rule, **options), not path.exists())

    async def ingest(self, *events, **kw):
        return await execute("watcher.ingest", dict(name=NAME, events=list(events), **kw))

    async def test_quiet_and_bad_output(self):
        self.write('print(\'{"events":[]}\')')
        self.assertEqual((await execute("watcher.tick", {}))[0]["state"], "quiet")
        self.assertEqual(await execute("watcher.tick", {}), [])
        for code, kind in (('print("junk")', "invalid_output"), ('exit(3)', "check_failed"),
                           ('import time; time.sleep(20)', "timeout"), ('print("a"*500000)', "output_limit")):
            self.write(code, timeout="1s")
            with self.assertRaises(Failure) as error:
                await execute("watcher.run", {"name": NAME})
            self.assertEqual(error.exception.kind, kind)
        with self.assertRaises(Failure):
            await self.ingest(ALERT, {})
        self.rpc.assert_not_called()
        self.assertFalse(await execute("message.sent", {}))
        self.assertFalse(await execute("wake.history", {}))

    async def test_offline_preview_and_guard(self):
        self.write('print(\'{"events":[]}\')')
        await execute("message.unbind", dict(name="sre"))
        report = await self.ingest(ALERT, dry_run=True)
        self.assertEqual(report["routing_error"]["kind"], "stale_target")
        self.assertEqual(report["preview"][0]["event"], ALERT)
        await execute("guard.set", dict(cwd=str(config.path().parent), mode="deny"))
        with self.assertRaises(Failure) as denied:
            await execute("watcher.run", dict(name=NAME, dry_run=True))
        self.assertEqual(denied.exception.kind, "policy_denied")

    async def test_lifecycle(self):
        self.write(wake=True, notify_resolved=True, cooldown="10s")
        self.assertEqual((await self.ingest(ALERT, dry_run=True))["preview"][0]["event"], ALERT)
        self.assertFalse(await execute("watcher.history", dict(name=NAME)))
        self.assertFalse(await execute("message.sent", {}))
        self.assertEqual((await self.ingest(ALERT))["sent"], 1)
        self.rpc.reset_mock()
        self.assertEqual((await self.ingest())["sent"], 0)
        self.assertEqual((await self.ingest(ALERT))["suppressed"], 1)
        self.rpc.assert_not_called()
        self.assertEqual((await self.ingest(dict(ALERT, severity="critical")))["sent"], 1)
        resolved = dict(ALERT, status="resolved")
        self.assertEqual((await self.ingest(resolved))["sent"], 1)
        self.assertEqual((await self.ingest(resolved))["sent"], 0)
        self.assertEqual((await self.ingest(ALERT))["sent"], 0)
        self.write(cooldown="0s")
        self.assertEqual((await self.ingest(ALERT))["sent"], 1)
        self.assertEqual(len(await execute("wake.history", {})), 3)
        messages = await execute("message.sent", {})
        self.assertEqual([m["data"]["reason"] for m in messages], ["new", "resolved", "escalated", "new"])
        self.assertNotIn("Latency", messages[0]["text"])

    async def test_limit_pause_and_rebinding(self):
        self.write(daily_limit=1, min_severity="warning")
        result = await self.ingest(dict(ALERT, severity="info"), dict(ALERT,fingerprint="b"), dict(ALERT,fingerprint="c"))
        self.assertEqual((result["sent"],result["limited"],result["suppressed"]), (1,1,1))
        await execute("watcher.pause", dict(name=NAME))
        with self.assertRaises(Failure):
            await self.ingest(ALERT)
        await execute("watcher.resume", dict(name=NAME))
        await execute("message.unbind", dict(name="sre"))
        self.term["created_ms"] = 2
        await execute("message.bind", dict(name="sre", address="t1"))
        self.write()
        with self.assertRaisesRegex(Failure, "Binding changed"):
            await self.ingest(ALERT)
        await execute("watcher.retarget", dict(name=NAME, address="t1", created_ms=2))
        self.assertEqual((await self.ingest(ALERT))["sent"], 1)

    async def test_atomic_batch(self):
        with ledger(mailbox=True) as store:
            store.db.execute("""CREATE TRIGGER stop_batch BEFORE INSERT ON messages
              WHEN (SELECT count(*) FROM messages)>0 BEGIN SELECT raise(ABORT,'full'); END""")
        with self.assertRaises(Failure):
            await self.ingest(ALERT, dict(ALERT,fingerprint="next"))
        self.assertFalse(await execute("message.sent", {}))
        self.assertEqual((await self.ingest(ALERT))["sent"], 1)

    async def test_skill_and_operator(self):
        self.write(skill="alerts", team="default")
        profiles.config_path().write_text("""[agents.sre]
command="codex"
[[agents.sre.skills]]
id="triage"
name="Triage"
description="Check services"
tags=["alerts"]
""")
        self.term["status"]["state"] = "working"
        with self.assertRaisesRegex(Failure, "eligible"):
            await self.ingest(ALERT)
        self.term["status"]["state"] = "idle"
        self.assertEqual((await self.ingest(ALERT))["recipient"], "sre")
        os.environ["HC_TERMINAL_ID"] = "t1"
        with self.assertRaises(Failure):
            await self.ingest(ALERT)


class RealWatcher(unittest.TestCase):
    def test_scheduled_script(self):
        tm = test_attention.AttentionTest()
        tm.setUp()
        self.addCleanup(tm.doCleanups)
        pane = tm.start_agent()
        addr = tm.tmux("display", "-p", "-t", pane, "#{@agent-panes-terminal}")
        tm.hr("message", "bind", "sre", addr)
        path = tm.root / "tmux-agent-panes/watchers.toml"
        path.parent.mkdir(exist_ok=True)
        path.write_text("""[watchers.production]
recipient="sre"
command=["/bin/echo", '{"events":[{"fingerprint":"alert1","title":"Alert"}]}']
""")
        def call(*args):
            return json.loads(tm.hr(*args))["result"]
        self.assertEqual(call("watcher", "tick")[0]["sent"], 1)
        self.assertEqual(call("watcher", "run", NAME)["suppressed"], 1)
        self.assertEqual(call("message","sent")[0]["data"]["event"]["title"], "Alert")
        tm.key(b"A")
        tm.wait_for_text(b"AGENT-READY")
        os.write(tm.client, b"\x05")
        tm.wait_for_text(b"Ctrl-W watchers")
        os.write(tm.client, b"\x17")
        tm.wait_for_text(b"production", b"skipped")

    def test_foreground_runner_without_tmux(self):
        import select
        import subprocess
        from integration.test_headless import HeadlessTest

        h = HeadlessTest()
        h.setUp()
        self.addCleanup(h.doCleanups)
        app = h.root / "agent.py"
        app.write_text(r'''
import sys
print("\033]7501;state=idle:app=probe\007", flush=True)
for line in sys.stdin:
    print("NOTICE-" + line, flush=True)
''')
        addr = h.invoke("agent", "start", "--cwd", str(h.root), "--", sys.executable, str(app))["address"]
        h.invoke("message", "bind", "sre", addr)
        h.invoke("wake", "set", "sre", "auto", "--sender", "operator")
        folder = h.root / "tmux-agent-panes"
        folder.mkdir(exist_ok=True)
        payload = folder / "response.json"
        payload.write_text('{"events":[]}')
        (folder / "watchers.toml").write_text("""[watchers.production]
recipient="sre"
wake=true
every="1s"
command=["/bin/cat", "response.json"]
""")
        runner = subprocess.Popen([h.hr, "watcher", "serve"], env=h.env, stdout=subprocess.PIPE,
                                  text=True)
        def result():
            self.assertTrue(select.select([runner.stdout], [], [], 6)[0])
            return json.loads(runner.stdout.readline())["result"][0]
        try:
            self.assertEqual(result()["state"], "quiet")
            self.assertEqual(h.invoke("wake", "tick"), [])
            payload.write_text(json.dumps({"events":[ALERT]}))
            self.assertEqual(result()["sent"], 1)
            self.assertEqual(result()["suppressed"], 1)
        finally:
            runner.terminate()
            runner.wait(timeout=5)
            runner.stdout.close()
        self.assertEqual(h.invoke("wake", "tick")[0]["state"], "submitted")
        self.assertEqual(h.invoke("wake", "tick"), [])
        text = h.invoke("agent", "read", addr)["text"]
        self.assertIn("NOTICE-Mailbox request", text)
        self.assertNotIn("Latency", text)
        self.assertEqual(h.invoke("watcher", "ingest", NAME, data=json.dumps({"events":[ALERT]}))["sent"], 0)
