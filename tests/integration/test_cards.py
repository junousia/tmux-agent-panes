"""Profiles, bindings, delegation and local metadata exchange with isolated mail."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from integration import test_attention
from agent_panes.agents import cards, profiles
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

    async def test_ambiguous_skill(self):
        cards.store("lead", profiles.load()["dev"]["card"])
        with self.assertRaisesRegex(Failure, "Several"):
            await execute("agent.delegate", dict(skill="review", text="test"))

    async def test_exchange(self):
        card = profiles.load()["dev"]["card"]
        self.assertEqual(cards.store("qa", dict(card, command="evil", supportedInterfaces=[{"url": "https://example.invalid"}])), card)
        self.assertEqual(cards.imported(), {"qa": card})
        with self.assertRaises(ValueError):
            cards.store("qa", card)
        with self.assertRaises(ValueError):
            cards.store("../qa", card)
        with self.assertRaises(ValueError):
            cards.metadata(dict(skills=card["skills"] * 2), "dev")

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
        self.assertEqual(set(doc), {"name", "description", "version", "skills"})
        listing = json.loads(tm.hr("agent", "find", "--skill", "review"))
        self.assertEqual(listing["result"][0]["alias"], "dev")
        tm.key(b"A")
        tm.wait_for_text(b"AGENT-READY")
        os.write(tm.client, b"\x0b")
        tm.wait_for_text(b"Platform Architect", b"WORKSPACE", b"Code review")
