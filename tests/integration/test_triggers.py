import asyncio
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch

from integration import test_attention
from agent_panes.bridge.server import Bridge
from agent_panes.forge.discovery import ReviewKey
from agent_panes.api.headless import execute
from agent_panes.shared.errors import Failure
from agent_panes.shared.ipc import core_route
from agent_panes.storage.task_store import ledger
from agent_panes.automation.trigger_forge import Monitor, comment_ids
from agent_panes.automation.trigger_runner import CoreEvents, fire


SOURCE = dict(provider="github", host="github.com", project="owner/repo", branch="topic")


class TriggerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, XDG_STATE_HOME=temp.name)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("HC_TERMINAL_ID", None)
        self.term = dict(address="t1", created_ms=12, state="live", status=dict(state="working"), cwd=temp.name)
        self.output = patch("agent_panes.automation.trigger_runner.report").start()
        self.addCleanup(patch.stopall)

    async def test_core_events(self):
        emit = Mock()
        rules = [dict(event="agent." + kind, trigger_id=kind, address="t1", created_ms=12, after=.01)
                 for kind in ("done", "blocked", "exited")]
        stream = CoreEvents(rules, emit)
        await stream.observe(dict(seq=0, terminals=[self.term]))

        async def change(seq, state):
            await stream.observe(dict(type="status", seq=seq, terminal="t1", data=dict(status=dict(state=state))))

        await change(1, "blocked")
        await change(2, "working")
        await asyncio.sleep(.03)
        emit.assert_not_called()
        await change(3, "blocked")
        await asyncio.sleep(.03)
        await change(4, "done")
        await change(4, "done")
        await stream.observe(dict(seq=5, terminal="t1", type="finished", data=dict(exit_code=1)))
        await stream.observe(dict(seq=6, terminals=[dict(self.term, created_ms=99)]))
        await change(7, "working")
        await change(8, "done")
        self.assertEqual([call.args[0]["event"] for call in emit.call_args_list], ["agent.blocked", "agent.done"])
        await stream.reset()

    async def test_reminder_requires_pending_same_terminal(self):
        bridge = Bridge(None)
        term = dict(self.term, status=dict(state="blocked"))
        bridge.core.terminals["t1"] = term
        item = bridge.attention.inbox.add(term, "input", "Waiting")
        args = dict(version=1, action="trigger-reminder", address="t1", route=core_route(), created_ms=12)
        self.assertFalse(await bridge.attention.request(dict(args, created_ms=99)))
        self.assertTrue(await bridge.attention.request(args))
        self.assertEqual(bridge.notices.get_nowait()[-1], item["id"])
        item["state"] = "dismissed"
        self.assertFalse(await bridge.attention.request(args))

    async def test_forge_transitions(self):
        rules = [dict(event=kind, remote="origin", source=SOURCE)
                 for kind in ("ci.failed", "review.opened", "review.comment")]
        found = []
        watcher = Monitor(rules, lambda r, ctx: found.append((r["event"], ctx)))

        def row(n, state):
            return dict(number=n, ci=dict(state=state, revision="abc"), url="https://github.com/",
                        title="untrusted")

        with patch("agent_panes.automation.trigger_forge.comment_ids", side_effect=[{1}, {1, 2}, set(), {1, 2}, set()]):
            await watcher.observe(dict(SOURCE, reviews=[row(1, "running")]))
            self.assertFalse(found)
            for _ in range(2):
                await watcher.observe(dict(SOURCE, reviews=[row(1, "failed"), row(2, "passed")]))
        self.assertEqual(found, [("ci.failed", dict(number=1, revision="abc")),
                                 ("review.opened", dict(number=2)),
                                 ("review.comment", dict(number=1, comment_id=2))])
        key = ReviewKey("gitlab", "gitlab.com", "org/project", "topic")
        with patch("agent_panes.automation.trigger_forge.download", return_value='[{"id":1,"system":true},{"id":2}]'):
            self.assertEqual(await comment_ids(key, 9), {2})

    async def test_dedup_remove_and_limits(self):
        task = await execute("task.create", dict(argv=["echo"]))
        params = dict(event="agent.done", address="t1", daily=1, task_id=task["task_id"])
        with patch("agent_panes.integrations.herdr.rpc.CoreRPC.call", return_value=self.term):
            rule = await execute("trigger.add", params)
            with self.assertRaises(Failure):
                await execute("trigger.add", params)
        action = AsyncMock(return_value=dict(state="running", run_id="abc"))
        with ledger() as store:
            await fire(store.db, rule, dict(seq=1), True, action)
            action.assert_not_awaited()
            for seq in (1, 1, 2):
                await fire(store.db, rule, dict(seq=seq), False, action)
            await execute("trigger.remove", dict(trigger_id=rule["trigger_id"]))
            await fire(store.db, rule, dict(seq=3), False, action)
        self.assertEqual(action.await_count, 1)
        self.assertTrue(action.await_args.args[1]["key"].startswith("trigger."))
        self.assertEqual([r["state"] for r in await execute("trigger.history", {})], ["limited", "running"])

    async def test_forge_request_pins_checkout_and_recipient(self):
        with patch("agent_panes.integrations.herdr.rpc.CoreRPC.call", return_value=self.term):
            await execute("message.bind", dict(name="review", address="t1"))
        with patch("agent_panes.automation.trigger_rules.run", return_value="/repo"), patch(
                "agent_panes.automation.trigger_rules.discover", return_value=ReviewKey(**SOURCE)):
            rule = await execute("trigger.add", dict(event="review.opened", to="review"))
        with ledger() as store, patch("agent_panes.automation.trigger_runner.discover", return_value=ReviewKey(**SOURCE)) as lookup:
            await fire(store.db, rule, dict(number=1), False, execute)
            await execute("message.unbind", dict(name="review"))
            await fire(store.db, rule, dict(number=2), False, execute)
            lookup.return_value = ReviewKey(**dict(SOURCE, branch="other"))
            await fire(store.db, rule, dict(number=3), False, execute)
        self.assertEqual([r["state"] for r in await execute("trigger.history", {})],
                         ["checkout_changed", "stale_target", "requested"])
        items = await execute("message.sent", {})
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["data"]["number"], 1)

    async def test_interruption_never_replays(self):
        task = await execute("task.create", dict(argv=["echo"]))
        with patch("agent_panes.integrations.herdr.rpc.CoreRPC.call", return_value=self.term):
            rule = await execute("trigger.add", dict(event="agent.exited", address="t1", task_id=task["task_id"]))
        action = AsyncMock(side_effect=asyncio.CancelledError)
        with ledger() as store:
            with self.assertRaises(asyncio.CancelledError):
                await fire(store.db, rule, dict(address="t1"), False, action)
        with ledger() as store:
            await fire(store.db, rule, dict(address="t1"), False, action)
        self.assertEqual(action.await_count, 1)
        self.assertEqual((await execute("trigger.history", {}))[0]["state"], "uncertain")

    async def test_runner_is_operator_only(self):
        from agent_panes.automation.runners import worker
        with patch.dict(os.environ, HC_TERMINAL_ID="t1"), self.assertRaises(Failure) as failure:
            await worker("trigger", {"dry_run": False})
        self.assertEqual(failure.exception.kind, "forbidden")

    async def test_controls_are_operator_only(self):
        with self.assertRaisesRegex(Failure, "cannot use --to"):
            await execute("trigger.add", dict(event="agent.done", address="t1", to="worker"))
        with patch.dict(os.environ, HC_TERMINAL_ID="t1"):
            with self.assertRaises(Failure) as failure:
                await execute("trigger.list", {})
            self.assertEqual(failure.exception.kind, "forbidden")
