"""Profile, binding and optional A2A interoperability tests with isolated mail."""
import asyncio
import importlib.util
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from integration import test_attention
from agent_panes.agents import cards, profiles, gateway_mail
from agent_panes.api.headless import execute
from agent_panes.cli.headless_cli import parse
from agent_panes.communication import mailbox
from agent_panes.shared.errors import Failure
from agent_panes.ui.dashboard.dashboard_layout import searchable


PROFILE = """
[agents.dev]
command = "codex"
name = "Platform Architect"
description = "Reviews changes"
version = "1.2"
tools = ["agent.find", "agent.delegate", "agent.card"]
[[agents.dev.skills]]
id = "review"
name = "Code review"
description = "Reviews code"
tags = ["python", "git"]
"""


class CardsTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, XDG_STATE_HOME=temp.name, XDG_CONFIG_HOME=temp.name)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("HC_TERMINAL_ID", None)
        profiles.config_path().parent.mkdir()
        profiles.config_path().write_text(PROFILE)
        self.terms = {a: dict(address=a, created_ms=1, state="live", cwd=os.getcwd(),
                              status=dict(state="idle", app="codex")) for a in ("t1", "t2")}

        async def rpc(method, p):
            if method == "terminal.list":
                return dict(terminals=list(self.terms.values()))
            return self.terms[p["terminal"]]

        mock = patch("agent_panes.integrations.herdr.rpc.CoreRPC.call", side_effect=rpc)
        mock.start()
        self.addCleanup(mock.stop)
        for i, name in enumerate(("lead", "dev"), 1):
            await execute("message.bind", dict(name=name, address=f"t{i}"))
            await execute("message.team", dict(name=name, team="app", role="worker" if i == 2 else "coordinator"))

    async def test_directory(self):
        rows = await execute(*parse("agent find --skill Python --capability review --idle --workspace .".split()))
        self.assertEqual([r["alias"] for r in rows], ["dev"])
        self.assertNotIn("command", rows[0]["card"])
        self.assertIn("python", searchable(dict(self.terms["t2"], card_entry=rows[0])))
        self.terms["t2"]["status"]["state"] = "working"
        self.assertFalse(await execute("agent.find", dict(skill="python", idle=True)))
        self.terms["t2"]["created_ms"] = 2
        self.assertFalse(await execute("agent.find", dict(skill="python")))
        with self.assertRaises(Failure):
            await execute("agent.delegate", dict(skill="python", text="test"))

    async def test_permissions(self):
        os.environ["HC_TERMINAL_ID"] = "t1"
        with self.assertRaises(Failure):
            await execute("agent.find", dict(team="other"))
        token = mailbox.EXPECTED.set("dev")
        try:
            with self.assertRaises(Failure):
                await execute("agent.delegate", dict(skill="review", text="test"))
        finally:
            mailbox.EXPECTED.reset(token)
        msg = await execute(*parse(["agent", "delegate", "python", "test"]))
        self.assertEqual(msg["recipient"], "dev")
        card = await execute(*parse(["agent", "card", "dev"]))
        self.assertNotIn("unread", card)
        os.environ["HC_TERMINAL_ID"] = "t2"
        self.assertEqual((await execute("agent.card", dict(name="dev")))["unread"], 1)

    async def test_mission(self):
        p = dict(title="Review", team="app", nodes={"check": dict(skill="python", text="test")})
        m = await execute("mission.create", p)
        self.assertEqual(m["nodes"]["check"]["target"], ["t2", 1])
        await execute("mission.step", dict(team="app", mission_id=m["mission_id"]))
        self.assertEqual((await execute("agent.card", dict(name="dev")))["assignments"][0]["node"], "check")
        cards.store("lead", profiles.load()["dev"]["card"])
        with self.assertRaisesRegex(Failure, "Several"):
            await execute("mission.create", p)
        with self.assertRaisesRegex(Failure, "Several"):
            await execute("agent.delegate", dict(skill="review", text="test"))

    async def test_exchange(self):
        card = profiles.load()["dev"]["card"]
        self.assertEqual(cards.store("qa", dict(cards.export(card, 8765), command="evil")), card)
        self.assertEqual(cards.imported(), {"qa": card})
        with self.assertRaises(ValueError):
            cards.store("qa", card)
        with self.assertRaises(ValueError):
            cards.store("../qa", card)
        with self.assertRaises(ValueError):
            cards.metadata(dict(skills=card["skills"] * 2), "dev")

    async def test_gateway_never_wakes(self):
        await execute("wake.set", dict(name="dev", mode="auto", sender="operator"))
        entry = await execute("agent.card", dict(name="dev"))
        await gateway_mail.deliver(entry, "review", execute)
        self.assertFalse(await execute("wake.history", {}))
        await execute("agent.delegate", dict(skill="python", text="review"))
        self.assertEqual(len(await execute("wake.history", {})), 1)

    async def test_worker_delegation(self):
        cards.store("lead", profiles.load()["dev"]["card"])
        request = await execute("message.request", dict(to="dev", text="Investigate"))
        os.environ["HC_TERMINAL_ID"] = "t2"
        with self.assertRaisesRegex(Failure, "Workers"):
            await execute("agent.delegate", dict(skill="python", text="Review"))
        delegated = await execute("agent.delegate", dict(skill="python", text="Review",
                                                         parent=request["message_id"]))
        self.assertEqual(delegated["recipient"], "lead")
        self.assertEqual(delegated["thread_id"], request["thread_id"])

    async def test_pin(self):
        entry = await execute("agent.card", dict(name="dev"))
        await execute("message.unbind", dict(name="dev"))
        with self.assertRaises(Failure):
            await gateway_mail.deliver(entry, "test", execute)

    @unittest.skipUnless(importlib.util.find_spec("a2a"), "Optional A2A SDK")
    async def test_sdk(self):
        import httpx
        from a2a.client import ClientFactory, ClientConfig
        from a2a.helpers.proto_helpers import new_text_message
        from a2a.types import AgentCard, Role, SendMessageRequest, TaskState
        from google.protobuf.json_format import ParseDict
        from agent_panes.agents.gateway import application

        entry = await execute("agent.card", dict(name="dev"))
        app = application(entry, cards.export(entry["card"], 8765), "secret", execute)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://127.0.0.1:8765") as http:
            self.assertEqual((await http.post("/a2a", json={})).status_code, 401)
            doc = (await http.get("/.well-known/agent-card.json")).json()
            card = ParseDict(doc, AgentCard())
            http.headers["Authorization"] = "Bearer secret"
            client = ClientFactory(ClientConfig(streaming=False, httpx_client=http)).create(card)

            async def respond():
                for _ in range(50):
                    await asyncio.sleep(.05)
                    sent = await execute("message.sent", {})
                    if sent:
                        self.assertEqual(sent[0]["data"], {"source": "a2a"})
                        with patch.dict(os.environ, HC_TERMINAL_ID="t2"):
                            await execute("message.result", dict(message_id=sent[0]["message_id"],
                                                                status="done", text="Reviewed"))
                        return
                self.fail("No delivery")

            async def send():
                request = SendMessageRequest(message=new_text_message("Review", role=Role.ROLE_USER))
                return [item async for item in client.send_message(request)]

            _, events = await asyncio.wait_for(asyncio.gather(respond(), send()), 8)
            task = events[-1].task
            self.assertEqual(task.status.state, TaskState.TASK_STATE_COMPLETED)
            self.assertEqual(task.artifacts[0].parts[0].text, "Reviewed")


class PanelTest(unittest.TestCase):
    def test_real_card(self):
        tm = test_attention.AttentionTest()
        tm.setUp()
        self.addCleanup(tm.doCleanups)
        pane = tm.start_agent()
        address = tm.tmux("display", "-p", "-t", pane, "#{@agent-panes-terminal}")
        config = tm.root / "tmux-agent-panes/agents.toml"
        config.parent.mkdir(exist_ok=True)
        config.write_text(PROFILE)
        tm.hr("message", "bind", "dev", address)
        doc = json.loads(tm.hr("agent", "export", "dev"))
        self.assertNotIn("command", doc)
        listing = json.loads(tm.hr("agent", "find", "--skill", "review"))
        self.assertEqual(listing["result"][0]["alias"], "dev")
        tm.key(b"A")
        tm.wait_for_text(b"AGENT-READY")
        os.write(tm.client, b"\x0b")
        tm.wait_for_text(b"Platform Architect", b"WORKSPACE", b"Code review")
