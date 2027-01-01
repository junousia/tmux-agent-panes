import json
import shlex
import unittest

from integration import test_attention
from agent_panes.agents import profiles


class ProfilesTest(unittest.TestCase):
    def test_retired_tools_do_not_expand_mcp_permissions(self):
        profile = profiles.parse("dev", dict(command="codex", mcp=True, tools=["artifact.put", "inbox"]))
        args = profiles.server(profile)["args"]
        self.assertEqual(args[args.index("--allow"):], ["--allow", "message.inbox"])
        profile["tools"] = ["mission.create"]
        with self.assertRaisesRegex(ValueError, "retired"):
            profiles.server(profile)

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

    def test_provider_resume_restores_mailbox(self):
        tm = test_attention.AttentionTest()
        tm.setUp()
        self.addCleanup(tm.doCleanups)
        probe = tm.root / "kiro-cli"
        # A plain Core launch may inherit a different installed hr on PATH.
        hr = shlex.quote(str(test_attention.ROOT / "bin/hr"))
        probe.write_text(f'#!/bin/sh\necho "READY $*"\n{hr} message whoami\n{hr} message inbox\nread done\n')
        pane = tm.active()
        def screen():
            return tm.tmux("capture-pane", "-p", "-t", pane)
        def address():
            return tm.tmux("display", "-p", "-t", pane, "#{@agent-panes-terminal}")
        tm.command(pane, "hr kiro")
        tm.wait(lambda: address() and "READY chat" in screen())
        old = address()
        tm.hr("message", "bind", "reviewer", old)
        tm.hr("message", "send", "reviewer", "earlier-mail")
        tm.hr("wake", "set", "reviewer", "approval")
        tm.command(pane, "quit")
        tm.wait(lambda: not address())
        tm.command(pane, "hr kiro-cli chat --resume")
        tm.wait(lambda: "reconnect on launch" in screen())
        tm.command(pane, "1")
        tm.wait(lambda: "previous mail" in screen())
        tm.command(pane, "y")
        tm.wait(lambda: address() and "earlier-mail" in screen())
        self.assertIn("READY chat --resume", screen())
        self.assertNotEqual(old, address())
        self.assertEqual(json.loads(tm.hr("wake", "list"))["result"], [])
        current = address()
        second = tm.tmux("new-window", "-P", "-F", "#{pane_id}", "-c", str(test_attention.ROOT), "/bin/sh")
        tm.command(second, "hr kiro --resume")
        tm.wait(lambda: "attach to running agent" in tm.tmux("capture-pane", "-p", "-t", second))
        tm.command(second, "1")
        tm.wait(lambda: tm.tmux("display", "-p", "-t", second, "#{@agent-panes-terminal}") == current)

    def test_environment_bridge_and_direct(self):
        tm = test_attention.AttentionTest()
        tm.setUp()
        self.addCleanup(tm.doCleanups)
        probe = tm.root / "claude"
        probe.write_text("""#!/bin/sh
printf 'RECEIVED <%s> <%s> <%s> <%s>\\n' "$ANTHROPIC_BASE_URL" "$EXTRA_A" "$EXTRA_B" "${UNRELATED-unset}"
read done
""")
        probe.chmod(0o755)
        config = tm.root / "tmux-agent-panes/agents.toml"
        config.parent.mkdir(exist_ok=True)
        config.write_text(f'[agents.reviewer]\ncommand = "{probe}"\nenv = ["EXTRA_A"]\n'
                          '[environment]\nforward = ["ANTHROPIC_BASE_URL", "OPTIONAL_TEST"]\n')
        tm.wait(lambda: tm.tmux("show-option", "-gqv", "@agent-panes-bridge"))
        bridge = tm.tmux("show-option", "-gqv", "@agent-panes-bridge")
        self.assertTrue(test_attention.request(bridge, "capabilities")["launch_env"])

        def launch(command, expected):
            pane = tm.tmux("new-window", "-dP", "-F", "#{pane_id}", "/bin/sh")
            tm.command(pane, command)
            tm.wait(lambda: "RECEIVED " + expected in tm.tmux("capture-pane", "-p", "-t", pane))
            return tm.tmux("display", "-p", "-t", pane, "#{@agent-panes-terminal}")

        first = launch("ANTHROPIC_BASE_URL=https://one.invalid EXTRA_A='x = y' EXTRA_B=one UNRELATED=secret "
                       "hr --env EXTRA_B reviewer", "<https://one.invalid> <x = y> <one> <unset>")
        self.assertTrue(first)
        self.assertNotIn("one.invalid", tm.hr("profile", "show", "reviewer"))
        self.assertNotIn("one.invalid", str(test_attention.request(bridge, "snapshot")))
        tm.tmux("set-option", "-gu", "@agent-panes-bridge")
        program = shlex.quote(str(probe))
        second = launch("ANTHROPIC_BASE_URL=https://two.invalid EXTRA_A=two EXTRA_B='' "
                        "hr --env EXTRA_A --env EXTRA_B -- " + program,
                        "<https://two.invalid> <two> <> <unset>")
        self.assertNotEqual(first, second)
        other = tm.root / "other-program"
        other.symlink_to(probe)
        launch("ANTHROPIC_BASE_URL=https://three.invalid hr " + shlex.quote(str(other)),
               "<https://three.invalid> <> <> <unset>")
        config.write_text('[environment]\nforward = []\n')
        launch("ANTHROPIC_BASE_URL=https://ignore.invalid hr " + program, "<> <> <> <unset>")
