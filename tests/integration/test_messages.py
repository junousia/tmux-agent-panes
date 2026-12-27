import asyncio
import os
import tempfile
import unittest
from unittest.mock import patch

from integration import test_attention
from agent_panes.api.headless import execute
from agent_panes.shared.errors import Failure


class MailTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, XDG_STATE_HOME=temp.name, HC_SESSION="mailtest")
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("HC_TERMINAL_ID", None)
        self.stamps = {"t1": 10, "t2": 20, "t3": 30}

        async def rpc(_, params):
            addr = params["terminal"]
            return dict(address=addr, cwd="/", created_ms=self.stamps[addr], state="live")

        mock = patch("agent_panes.integrations.herdr.rpc.CoreRPC.call", side_effect=rpc)
        mock.start()
        self.addCleanup(mock.stop)
        for i, name in enumerate(("codex", "claude", "kiro"), 1):
            self.mail("bind", name=name, address=f"t{i}")

    def mail(self, action, **params):
        return asyncio.run(execute("message." + action, params))

    def test_restore_peer_and_bound_filter(self):
        self.mail("team", name="codex", team="dev", role="observer")
        restored = self.mail("team", name="codex", team="default", role="peer")
        self.assertEqual(restored["role"], "peer")
        self.mail("unbind", name="kiro")
        self.assertEqual([x["name"] for x in self.mail("list", bound=True)], ["claude", "codex"])
        self.assertIn("kiro", [x["name"] for x in self.mail("list")])

    def test_invalid_messages(self):
        for text, reason in [(" ", "empty"), ("a"*16001, "16,000"), ("a\x1b", "control")]:
            with self.assertRaisesRegex(Failure, reason):
                self.mail("send", to="claude", text=text)
        note = self.mail("send", to="claude", text="note")
        with patch.dict(os.environ, HC_TERMINAL_ID="t2"):
            with self.assertRaisesRegex(Failure, "request ID"):
                self.mail("delegate", message_id=note["message_id"], to="kiro", text="review")

    def test_stale_session_hint(self):
        with patch.dict(os.environ, HC_TERMINAL_ID="t1"):
            with patch("agent_panes.integrations.herdr.rpc.CoreRPC.call", side_effect=Failure("core_error", "missing")):
                with self.assertRaisesRegex(Failure, "HC_TERMINAL_ID"):
                    self.mail("inbox")

    def test_delivery(self):
        msg = self.mail("send", to="claude", text="hello")
        with patch.dict(os.environ, HC_TERMINAL_ID="t2", HC_TERMINAL_SOCKET="/tmp/test"):
            self.assertEqual(self.mail("inbox", unread=True), [msg])
            self.mail("ack", message_id=msg["message_id"])
            self.assertFalse(self.mail("inbox", unread=True))
            with self.assertRaises(Failure):
                self.mail("unbind", name="codex")
            self.stamps["t2"] += 1
            with self.assertRaises(Failure):
                self.mail("inbox")
        self.mail("unbind", name="claude")
        self.mail("bind", name="claude", address="t2")
        with patch.dict(os.environ, HC_TERMINAL_ID="t2"):
            self.assertEqual(self.mail("inbox")[0]["text"], "hello")
        with patch.dict(os.environ, HC_SESSION="other"):
            self.assertEqual(self.mail("sent"), [])

    def test_request_result(self):
        req = self.mail("request", to="claude", text="Review", data={"branch": "main"})
        mid = req["message_id"]
        with patch.dict(os.environ, HC_TERMINAL_ID="t1"):
            with self.assertRaises(Failure):
                self.mail("thread", message_id=mid)
        with patch.dict(os.environ, HC_TERMINAL_ID="t2"):
            self.mail("reply", message_id=mid, text="Working")
            self.assertEqual(self.mail("status", message_id=mid)["state"], "open")
            self.mail("result", message_id=mid, status="done", text="Reviewed", data={"count": 3})
            from agent_panes.shared.errors import error_body
            with self.assertRaises(Failure) as failure:
                self.mail("result", message_id=mid, status="failed", text="Again")
            self.assertFalse(error_body(failure.exception)["retryable"])
        status = self.mail("status", message_id=mid)
        self.assertEqual(status["result"]["data"]["output"]["count"], 3)
        self.assertEqual(status["receipt"]["result_ms"], status["result"]["sent_ms"])
        self.assertIsNone(status["receipt"]["acknowledged_ms"])
        self.assertIsNone(status["receipt"]["wake_state"])
        self.assertEqual([m["kind"] for m in self.mail("thread", message_id=mid)], ["request", "reply", "result"])

    def test_delegation(self):
        for name in ("claude", "kiro"):
            self.mail("team", name=name, team="dev", role="worker")
        root = self.mail("request", to="claude", text="Review")["message_id"]
        with patch.dict(os.environ, HC_TERMINAL_ID="t2"):
            with self.assertRaises(Failure):
                self.mail("request", to="kiro", text="Root")
            child = self.mail("delegate", message_id=root, to="kiro", text="Run tests")["message_id"]
        with patch.dict(os.environ, HC_TERMINAL_ID="t3"):
            with self.assertRaises(Failure):
                self.mail("delegate", message_id=child, to="claude", text="Cycle")
            self.mail("result", message_id=child, status="done", text="Green", data={"passed": 10})
        with patch.dict(os.environ, HC_TERMINAL_ID="t2"):
            self.mail("forward", message_id=child)
        self.assertEqual(self.mail("status", message_id=root)["result"]["data"]["output"], {"passed": 10})
        self.assertEqual(len(self.mail("thread", message_id=root)), 2)

    def test_permissions_budget(self):
        self.mail("team", name="codex", team="dev", role="coordinator", daily=1)
        self.mail("team", name="kiro", team="dev", role="observer")
        with patch.dict(os.environ, HC_TERMINAL_ID="t1"):
            with self.assertRaises(Failure):
                self.mail("send", to="claude", text="Other team")
            self.assertEqual(len(self.mail("broadcast", text="Hello")), 1)
            with self.assertRaisesRegex(Failure, "budget"):
                self.mail("send", to="operator", text="Again")
        with patch.dict(os.environ, HC_TERMINAL_ID="t3"):
            with self.assertRaises(Failure):
                self.mail("send", to="operator", text="No")

    def test_operator_overview(self):
        with patch.dict(os.environ, HC_TERMINAL_ID="t1"):
            req = self.mail("request", to="claude", text="Review")
            with self.assertRaises(Failure):
                self.mail("overview")
        with patch.dict(os.environ, HC_TERMINAL_ID="t2"):
            self.mail("result", message_id=req["message_id"], status="done", text="Reviewed")
        row = self.mail("overview")[0]
        self.assertEqual((row["state"], row["entries"]), ("done", 2))
        self.assertEqual(len(self.mail("inspect", message_id=row["message_id"])), 2)


    def test_depth_and_atomic_broadcast(self):
        for i in (4, 5):
            self.stamps[f"t{i}"] = i * 10
            self.mail("bind", name=f"agent{i}", address=f"t{i}")
        mid = self.mail("request", to="codex", text="Root")["message_id"]
        for i, name in enumerate(("claude", "kiro", "agent4"), 1):
            with patch.dict(os.environ, HC_TERMINAL_ID=f"t{i}"):
                mid = self.mail("delegate", message_id=mid, to=name, text="Next")["message_id"]
        with patch.dict(os.environ, HC_TERMINAL_ID="t4"):
            with self.assertRaisesRegex(Failure, "depth"):
                self.mail("delegate", message_id=mid, to="agent5", text="Too far")
        self.mail("team", name="agent5", team="default", role="coordinator", daily=2)
        with patch.dict(os.environ, HC_TERMINAL_ID="t5"):
            with self.assertRaisesRegex(Failure, "budget"):
                self.mail("broadcast", text="Too many")
            self.assertEqual(self.mail("sent"), [])


class PanelTest(unittest.TestCase):
    def test_conversations_panel(self):
        tm = test_attention.AttentionTest()
        tm.setUp()
        self.addCleanup(tm.doCleanups)
        pane = tm.start_agent()
        addr = tm.tmux("display", "-p", "-t", pane, "#{@agent-panes-terminal}")
        tm.hr("message", "bind", "kiro", addr)
        tm.hr("wake", "set", "kiro", "approval")
        tm.hr("message", "request", "kiro", "Verify retries", "--data", '{"branch":"topic-32"}')
        tm.key(b"A")
        tm.wait_for_text(b"AGENT-READY")
        os.write(tm.client, b"\x06")
        tm.wait_for_text(b"Conversations", b"Verify")
        os.write(tm.client, b"\r")
        tm.wait_for_text(b"Thread", b"topic-32")
        os.write(tm.client, b"\x19")
        tm.wait_for_text(b"queued")


class PinnedTest(unittest.TestCase):
    def test_no_operator_fallback(self):
        from agent_panes.communication.mailbox import EXPECTED
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, XDG_STATE_HOME=d):
            os.environ.pop("HC_TERMINAL_ID", None)
            token = EXPECTED.set("claude")
            try:
                with self.assertRaisesRegex(Failure, "Unknown mailbox"):
                    asyncio.run(execute("message.inbox", {}))
                from agent_panes.storage.task_store import ledger
                with ledger(mailbox=True) as store, store.db:
                    store.db.execute("INSERT INTO identities VALUES ('claude','t1',1)")
                with self.assertRaisesRegex(Failure, "does not match"):
                    asyncio.run(execute("message.inbox", {}))
            finally:
                EXPECTED.reset(token)
