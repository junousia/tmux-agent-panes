import json
import unittest

from integration import test_attention
from agent_panes.agents import profiles


class ProfilesTest(unittest.TestCase):
    def test_scoped_mcp(self):
        for command in ("codex", "claude"):
            p = profiles.parse("review", dict(command=command, mcp=True, tools=["inbox", "reply"]))
            server = profiles.server(p)
            self.assertIn("review", server["args"])
            self.assertIn("message.inbox", server["args"])
            self.assertNotIn("message.bind", server["args"])
            argv = profiles.command(p, [])
            self.assertIn("--mcp-config" if command == "claude" else "-c", argv)
        for fields in (dict(command="codex", tools=["sendkeys"]), dict(command="codex", daily=0),
                       dict(command="codex", role="root"), dict(command="echo", typo=True)):
            with self.assertRaises(ValueError):
                profiles.parse("agent1", fields)

    def test_real_foreground(self):
        tm = test_attention.AttentionTest()
        tm.setUp()
        self.addCleanup(tm.doCleanups)
        config = tm.root / "tmux-agent-panes/agents.toml"
        config.parent.mkdir(exist_ok=True)
        probe = tm.root / "worker-probe"
        probe.write_text('#!/bin/sh\nhr message whoami\necho "PROFILE-READY $1 $2"\nread done\n')
        probe.chmod(0o755)
        config.write_text(f"""[agents.reviewer]
command = "{probe}"
args = ["hello world"]
role = "worker"
team = "app"
""")
        self.assertEqual(json.loads(tm.hr("profile", "list"))[0]["name"], "reviewer")
        pane = tm.active()
        tm.command(pane, "hr reviewer extra")
        tm.wait(lambda: "PROFILE-READY hello world extra" in tm.tmux("capture-pane", "-p", "-t", pane))
        self.assertEqual(pane, tm.active())
        addr = tm.tmux("display", "-p", "-t", pane, "#{@agent-panes-terminal}")
        item = next(i for i in json.loads(tm.hr("message", "list"))["result"] if i["name"] == "reviewer")
        self.assertEqual((item["address"], item["role"], item["team"]), (addr, "worker", "app"))
        self.assertIn('"name": "reviewer"', tm.tmux("capture-pane", "-p", "-t", pane))

    def test_one_use_and_bound_mailbox(self):
        import os
        import tempfile
        from unittest.mock import patch
        from agent_panes.agents.profile_launch import prepare, claim
        from agent_panes.storage.task_store import ledger

        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, XDG_STATE_HOME=root):
            os.environ.pop("HC_TERMINAL_ID", None)
            p = profiles.parse("arch", dict(command="codex", role="coordinator"))
            argv = prepare(p, ["codex"])
            token = argv[argv.index("profile-exec") + 1]
            with self.assertRaisesRegex(ValueError, "pending"):
                prepare(p, ["codex"])
            with ledger(mailbox=True) as store:
                claim(store.db, token, dict(address="t1", created_ms=123))
                with self.assertRaisesRegex(ValueError, "expired"):
                    claim(store.db, token, dict(address="t2", created_ms=124))
            with self.assertRaisesRegex(ValueError, "already bound"):
                prepare(p, ["codex"])
