import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import test_attention
from agent_panes.headless import Failure, execute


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

        mock = patch("agent_panes.headless.CoreRPC.call", side_effect=rpc)
        mock.start()
        self.addCleanup(mock.stop)
        for i, name in enumerate(("codex", "claude", "kiro"), 1):
            self.mail("bind", name=name, address=f"t{i}")

    def mail(self, action, **params):
        return asyncio.run(execute("message." + action, params))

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
            with self.assertRaises(Failure):
                self.mail("result", message_id=mid, status="failed", text="Again")
        self.assertEqual(self.mail("status", message_id=mid)["result"]["data"]["output"]["count"], 3)
        self.assertEqual([m["kind"] for m in self.mail("thread", message_id=mid)], ["request", "reply", "result"])
