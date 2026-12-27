import asyncio
import os
from pathlib import Path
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
        env = patch.dict(os.environ, XDG_STATE_HOME=self.cwd, XDG_CONFIG_HOME=self.cwd, XDG_RUNTIME_DIR=self.cwd)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("HC_TERMINAL_ID", None)
        self.idle = False
        self.busy_status = "working"
        self.lost = False
        self.calls = 0
        self.done_sample = None
        self.sent = []

        async def rpc(method, params, **kwargs):
            if method == "terminal.list":
                return {"terminals": [await rpc("terminal.get", dict(terminal=a)) for a in ("t1", "t2")]}
            if method == "terminal.send":
                self.calls += 1
                self.sent.append(params)
                kwargs["before_write"]()
                if self.lost:
                    raise ValueError("lost reply")
                return dict(turn=1)
            if self.done_sample:
                return self.done_sample()
            return dict(address=params["terminal"], created_ms=1, state="live", cwd=self.cwd,
                        status=dict(app="probe", state="idle" if self.idle else self.busy_status))

        mock = patch("agent_panes.integrations.herdr.rpc.CoreRPC.call", side_effect=rpc)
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

    def done_agent(self):
        path = Path(self.cwd) / "tmux-agent-panes/agents.toml"
        path.parent.mkdir(exist_ok=True)
        path.write_text("[wake]\nallow_unguarded_done = true\n")
        term = dict(address="t2", created_ms=1, state="live", cwd=self.cwd, pid=42, turn=1,
                    foreground=dict(pid=42, name="kiro-cli"), status=dict(app="kiro-cli", state="done"))
        self.done_sample = lambda: term
        return path, term

    def test_card_mail_scopes_delegation_and_rechecks_binding(self):
        from agent_panes.api.mail_dispatch import card_mail
        from agent_panes.communication.mailbox import EXPECTED
        from agent_panes.ui.panels.message_panel import MessagePanel

        binding = ("worker", "t2", 1)
        self.call("wake.set", name="lead", mode="approval")
        self.call("wake.set", name="worker", mode="approval")
        root = self.call("message.request", to="lead", text="Review")["message_id"]
        with patch.dict(os.environ, HC_TERMINAL_ID="t1"):
            child = self.call("message.delegate", message_id=root, to="worker", text="Check")["message_id"]
            with self.assertRaises(Failure):
                card_mail(binding)
        for i in range(101):
            self.call("message.send", to="lead", text=f"Unrelated {i}")
        self.assertNotIn(root, [r["message_id"] for r in self.call("message.overview", limit=100)])
        with self.assertRaises(Failure):
            card_mail(("worker", "t2", 2))

        async def exercise():
            events = asyncio.Queue()
            panel = MessagePanel(events, binding=binding)

            async def loaded():
                _, task, data = await asyncio.wait_for(events.get(), 2)
                panel.loaded(task, data)

            await loaded()
            self.assertEqual(len(panel.options), 1)
            thread, row = panel.options[0]
            self.assertEqual((thread, row["message_id"], row["unread"]), (root, child, 1))
            panel.handle("\r")
            await loaded()
            self.assertEqual([r["message_id"] for r in panel.thread], [root, child])
            panel.handle("\t")
            self.assertEqual(panel.active, child)
            panel.handle("\x19")
            await loaded()
            self.assertEqual(panel.target()["wake_state"], "queued")
            await execute("message.unbind", dict(name="worker"))
            panel.handle("\x12")
            await loaded()
            self.assertIn("Mailbox changed", panel.notice)
            self.assertFalse(panel.options or panel.lines or panel.active)
            panel.handle("\x19")
            self.assertIsNone(panel.task)

        token = EXPECTED.set("worker")
        try:
            with self.assertRaises(Failure):
                card_mail(binding)
        finally:
            EXPECTED.reset(token)
        asyncio.run(exercise())
        states = {r["message_id"]: r["state"] for r in self.call("wake.history")}
        self.assertEqual(states, {root: "pending", child: "cancelled"})
        self.assertEqual(self.calls, 0)

    def test_select_delegated_wake(self):
        from agent_panes.ui.panels.message_panel import MessagePanel
        self.call("wake.set", name="lead", mode="approval")
        self.call("wake.set", name="worker", mode="approval")
        root = self.call("message.request", to="lead", text="Review")["message_id"]
        with patch.dict(os.environ, HC_TERMINAL_ID="t1"):
            child = self.call("message.delegate", message_id=root, to="worker", text="Check")["message_id"]

        async def exercise():
            events = asyncio.Queue()
            panel = MessagePanel(events)

            async def loaded():
                _, task, data = await asyncio.wait_for(events.get(), 2)
                panel.loaded(task, data)
                self.assertFalse(panel.notice)

            await loaded()
            panel.handle("\r")
            await loaded()
            self.assertEqual(panel.active, root)
            panel.handle("\t")
            self.assertEqual(panel.active, child)
            panel.handle("\x19")
            await loaded()
            self.assertEqual(panel.selected, root)
            self.assertEqual(panel.target()["wake_state"], "queued")
            panel.handle("\x18")
            await loaded()
            self.assertIsNone(panel.active)
            panel.handle("\x19")
            self.assertIsNone(panel.task)

        asyncio.run(exercise())
        states = {r["message_id"]: r["state"] for r in self.call("wake.history")}
        self.assertEqual(states, {root: "pending", child: "cancelled"})
        self.assertEqual(self.calls, 0)

    def test_done_opt_in(self):
        mid = self.request()
        path, term = self.done_agent()
        with self.assertRaises(Failure) as err:
            self.call("send", address="t2", created_ms=1, text="manual")
        self.assertEqual(err.exception.kind, "not_idle")
        self.assertEqual(self.call("wake.tick")[0]["state"], "submitted")
        self.assertEqual(self.call("wake.history")[0]["detail"], "unguarded_done")
        self.assertEqual(self.call("wake.tick"), [])
        self.assertEqual(self.calls, 1)
        self.assertEqual(set(self.sent[0]), {"terminal", "text"})
        self.assertIn(mid, self.sent[0]["text"])
        self.assertNotIn("test", self.sent[0]["text"])

    def test_done_requires_matching_process_and_boolean(self):
        self.request()
        path, term = self.done_agent()
        for change in (dict(foreground=None), dict(foreground=dict(pid=42, name="bash")),
                       dict(pid=77), dict(status=dict(app="other", state="done")),
                       dict(status=dict(app="kiro-cli", state="blocked"))):
            self.done_sample = lambda: dict(term, **change)
            self.assertEqual(self.call("wake.tick")[0]["state"], "waiting")
        self.done_sample = lambda: term
        path.write_text('[wake]\nallow_unguarded_done = "false"\n')
        self.assertEqual(self.call("wake.tick")[0]["state"], "wake_config_error")
        path.write_text("[wake]\nallow_unguarded_done = false\n")
        self.assertEqual(self.call("wake.tick")[0]["state"], "waiting")
        self.assertEqual(self.calls, 0)

    def test_done_recheck(self):
        self.request()
        _, term = self.done_agent()
        self.call("wake.set", name="worker", mode="auto", sender="lead", daily=10)
        for change in (dict(pid=44, foreground=dict(pid=44, name="kiro-cli")),
                       dict(status=dict(app="kiro-cli", state="working")), dict(turn=2),
                       dict(state="finished"), dict(status=dict(app="kiro", state="done")),
                       dict(foreground=dict(pid=42, name="zsh"))):
            self.done_sample = iter([term, dict(term, **change)]).__next__
            self.assertEqual(self.call("wake.tick")[0]["state"], "queued")
            self.assertEqual(self.call("wake.history")[0]["detail"], "changed_agent")
        self.done_sample = iter([term, dict(term, created_ms=2)]).__next__
        self.assertEqual(self.call("wake.tick")[0]["state"], "failed")
        self.assertEqual(self.calls, 0)

    def test_done_uncertain_never_replayed(self):
        from agent_panes.automation.operations import snapshot
        from agent_panes.ui.panels.message_panel import decisions, details
        from agent_panes.ui.panels.operations_panel import recorded
        mid = self.request()
        self.done_agent()
        self.lost = True
        self.assertEqual(self.call("wake.tick")[0]["state"], "uncertain")
        thread = self.call("message.inspect", message_id=mid)
        self.assertFalse(decisions(thread))
        self.assertIn("no automatic replay", str(list(details(thread))))
        wake = next(r for r in snapshot([])["rows"] if r["group"] == "Wakes")
        self.assertIn("no automatic replay", recorded(wake)[0].lower())
        self.assertEqual(self.call("health")["mail"]["counts"]["wakes"]["uncertain"], 1)
        self.assertEqual(self.call("wake.tick"), [])
        self.assertEqual(self.calls, 1)

    def test_wake_section_survives_settings_edits(self):
        from agent_panes.settings import profile_file
        path, _ = self.done_agent()
        path.write_text('[environment]\nforward = []\n' + path.read_text() + '[agents.one]\ncommand = "a"\n')
        profile_file.save_forward(path.read_bytes(), ["REGION"])
        profile_file.save(path.read_bytes(), "one", {"command": "b"}, False)
        self.assertTrue(profile_file.decode(path.read_bytes())["wake"]["allow_unguarded_done"])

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

    def test_batch_missing_terminal_needs_confirmation(self):
        from agent_panes.communication import wake

        self.call("wake.set", name="lead", mode="approval", allow_results=True)
        request = self.follow()
        self.call("wake.cancel", message_id=request)
        rid = self.complete(request)
        mid = self.request()
        calls = []
        replacement = None

        async def sample(method, params):
            calls.append((method, params))
            if method == "list":
                return [dict(address="t2", state="live", status="working", created_ms=1, can_send=False)]
            self.assertEqual((method, params), ("get", {"address": "t1"}))
            if replacement is None:
                raise Failure("unavailable", "Cannot reach Core")
            return replacement

        def tick():
            calls.clear()
            result = asyncio.run(wake.dispatch("tick", {}, sample))
            self.assertEqual([method for method, _ in calls], ["list", "get"])
            return {r["message_id"]: r["state"] for r in result}

        self.assertEqual(tick(), {rid: "unavailable", mid: "waiting"})
        self.assertEqual(self.call("health")["mail"]["counts"]["wakes"]["queued"], 2)
        replacement = dict(address="t1", state="live", status="idle", can_send=True, created_ms=2)
        self.assertEqual(tick(), {rid: "cancelled", mid: "waiting"})
        rows = {r["message_id"]: r for r in self.call("wake.history")}
        self.assertEqual(rows[rid]["detail"], "stale_target")
        self.assertIsNone(rows[rid]["attempted_ms"])

    def test_blocked_wake_explains_hold_and_recovers(self):
        from agent_panes.automation.operations import snapshot
        from agent_panes.ui.panels.message_panel import details
        from agent_panes.ui.panels.operations_panel import recorded

        self.busy_status = "blocked"
        mid = self.request()
        self.assertEqual(self.call("wake.tick")[0]["state"], "waiting")
        row = next(r for r in snapshot([])["rows"] if r["group"] == "Wakes")
        self.assertIn("needs input", recorded(row)[0])
        thread = self.call("message.inspect", message_id=mid)
        self.assertIn("needs input", str(list(details(thread))))
        self.assertEqual(self.calls, 0)
        self.idle = True
        self.assertEqual(self.call("wake.tick")[0]["state"], "submitted")
        self.assertEqual(self.call("wake.tick"), [])
        self.assertEqual(self.calls, 1)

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

    def mail(self, address, action, **params):
        with patch.dict(os.environ, HC_TERMINAL_ID=address):
            return self.call("message." + action, **params)

    def follow(self):
        return self.mail("t1", "request", to="worker", text="test", wake_on_result=True)["message_id"]

    def complete(self, mid, status="done"):
        return self.mail("t2", "result", message_id=mid, status=status, text="PRIVATE")["message_id"]

    def test_result_requires_both_opt_ins(self):
        with self.assertRaises(Failure):
            self.follow()
        self.assertEqual(self.call("message.overview"), [])
        with self.assertRaises(Failure):
            self.call("wake.set", name="lead", mode="manual", allow_results=True)
        self.call("wake.set", name="lead", mode="approval", allow_results=True)
        with self.assertRaises(Failure):
            self.mail("t1", "request", to="worker", text="test", wake_on_result="true")
        self.complete(self.request())
        self.assertEqual(len(self.call("wake.history")), 1)

    def test_result_wakes_once(self):
        self.call("wake.set", name="lead", mode="approval", allow_results=True)
        mid = self.follow()
        def receipt():
            return self.mail("t1", "status", message_id=mid)["receipt"]["result_wake_state"]
        self.mail("t2", "reply", message_id=mid, text="progress")
        self.assertEqual(receipt(), "awaiting_result")
        self.assertEqual(len(self.call("wake.history")), 1)
        rid = self.complete(mid)
        with self.assertRaises(Failure):
            self.complete(mid)
        self.assertEqual(receipt(), "queued")
        self.idle = True
        self.call("wake.tick")
        self.assertEqual(self.call("wake.tick"), [])
        self.assertEqual(receipt(), "submitted")
        self.assertEqual(self.calls, 1)
        self.assertEqual(self.sent[0]["terminal"], "t1")
        self.assertEqual(self.sent[0]["if"], "idle")
        self.assertIn("hr message status " + mid, self.sent[0]["text"])
        self.assertNotIn("PRIVATE", self.sent[0]["text"])
        self.assertNotIn(rid, self.sent[0]["text"])

    def test_ack_and_revoke_result(self):
        self.call("wake.set", name="lead", mode="approval", allow_results=True)
        pending = self.call("message.request", to="lead", text="other")["message_id"]
        rid = self.complete(self.follow(), "declined")
        self.mail("t1", "ack", message_id=rid)
        self.idle = True
        self.call("wake.tick")
        other = self.complete(self.follow(), "failed")
        late = self.follow()
        self.call("wake.set", name="lead", mode="approval")
        self.call("wake.set", name="lead", mode="approval", allow_results=True)
        missing = self.complete(late)
        rows = {r["message_id"]:r for r in self.call("wake.history")}
        self.assertEqual(rows[pending]["state"], "pending")
        self.assertEqual(rows[rid]["detail"], "read_or_completed")
        self.assertEqual(rows[other]["state"], "cancelled")
        self.assertNotIn(missing, rows)
        self.assertEqual(self.calls, 0)

    def test_result_never_follows_rebind(self):
        self.call("wake.set", name="lead", mode="approval", allow_results=True)
        mid = self.follow()
        self.call("message.unbind", name="lead")
        self.call("message.bind", name="lead", address="t3")
        self.call("wake.set", name="lead", mode="approval", allow_results=True)
        rid = self.complete(mid)
        self.assertNotIn(rid, [x["message_id"] for x in self.call("wake.history")])

    def test_delegated_result_and_budget(self):
        self.call("wake.set", name="lead", mode="approval", allow_results=True, daily=1)
        root = self.call("message.request", to="lead", text="root")["message_id"]
        child = self.mail("t1", "delegate", message_id=root, to="worker", text="child", wake_on_result=True)
        self.complete(child["message_id"])
        self.idle = True
        self.call("wake.tick")
        self.assertIn(child["message_id"], self.sent[0]["text"])
        self.complete(self.follow())
        self.assertIn("daily_limit", [r["state"] for r in self.call("wake.tick")])
        self.assertEqual(self.calls, 1)
