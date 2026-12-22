"""Settings flows in private XDG, Core and tmux instances."""
import asyncio
import json
import os
import shlex
import tempfile
import unittest
from unittest.mock import patch

from integration import test_attention
from agent_panes.agents import profiles, profile_launch
from agent_panes.communication import mailbox
from agent_panes.settings import profile_file, mail, tmux_options
from agent_panes.shared.errors import Failure
from agent_panes.storage.task_store import ledger


class SettingsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, XDG_CONFIG_HOME=tmp.name, XDG_STATE_HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("HC_TERMINAL_ID", None)

    def test_edit(self):
        path = profiles.config_path()
        path.parent.mkdir()
        original = b'# comment\n[agents.lead]\ncommand="codex"\n\n[agents.qa]\ncommand="claude"\n'
        path.write_bytes(original)
        before, data = profile_file.load()
        profile_file.save(before, "qa", dict(data["qa"], args=["one two", "testing"], team="dev"), False)
        self.assertTrue(path.read_bytes().startswith(original.split(b"[agents.qa]")[0]))
        self.assertEqual(path.with_suffix(".toml.bak").read_bytes(), original)
        self.assertEqual(profiles.load()["qa"]["team"], "dev")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with self.assertRaisesRegex(ValueError, "changed"):
            profile_file.save(before, "other", dict(command="kiro-cli"), True)
        path.unlink()
        path.symlink_to(path.with_suffix(".toml.bak"))
        with self.assertRaisesRegex(ValueError, "symlink"):
            profile_file.load()

    def test_environment_and_profile_edits_preserve_each_other(self):
        path = profiles.config_path()
        path.parent.mkdir(exist_ok=True)
        for before in (True, False):
            env = b'[environment]\nforward = ["PROJECT"]\n'
            agent = b'[agents.dev]\ncommand = "codex"\n[[agents.dev.skills]]\nid="check"\nname="Check"\ndescription="Tests"\ntags=["test"]\n'
            path.write_bytes(env + agent if before else agent + env)
            raw, data = profile_file.load()
            profile_file.save(raw, "dev", dict(data["dev"], team="dev"), False)
            self.assertIn(env, path.read_bytes())
            profile_file.save_forward(path.read_bytes(), ["REGION"])
            self.assertEqual(profiles.configuration()["environment"]["forward"], ["REGION"])
            self.assertEqual(profiles.load()["dev"]["card"]["skills"][0]["id"], "check")
            self.assertEqual(profiles.load()["dev"]["team"], "dev")
            with self.assertRaisesRegex(ValueError, "changed"):
                profile_file.save_forward(raw, [])

    def test_invalid_global_configuration(self):
        for body in ('forward = "REGION"', 'forward = ["HC_SESSION"]',
                     'forward = ["NAME=value"]', 'forwad = ["REGION"]'):
            with self.subTest(body=body), self.assertRaises(ValueError):
                profiles.document(("[environment]\n" + body).encode())

    def test_mailbox(self):
        term = dict(address="t1", created_ms=123, state="live")
        with patch.object(mail, "execute", return_value=term):
            asyncio.run(mail.change("dev", None, "bind", term))
            with self.assertRaises(Failure):
                asyncio.run(mail.change("qa", None, "bind", dict(term, created_ms=1)))
        with ledger(mailbox=True) as store:
            previous = mailbox.identity(store.db, "dev")
        asyncio.run(mail.change("dev", previous, "team", dict(team="app", role="worker", daily=50)))
        with self.assertRaises(Failure):
            asyncio.run(mail.change("dev", previous, "unbind", {}))
        with ledger(mailbox=True) as store:
            current = mailbox.identity(store.db, "dev")
        asyncio.run(mail.change("dev", current, "wake", dict(mode="auto", sender="operator")))
        with patch.dict(os.environ, HC_TERMINAL_ID="t1"), self.assertRaises(Failure):
            asyncio.run(mail.change("dev", current, "unbind", {}))

    def test_relaunch(self):
        p = profiles.parse("dev", dict(command="codex"))
        term = dict(address="t1", created_ms=123, state="live")
        with ledger(mailbox=True) as store, store.db:
            mailbox.bind(store.db, "bind", p, term)
        with patch("sys.stdin.isatty", return_value=True), patch("sys.stdout.isatty", return_value=True), \
                patch.object(profile_launch, "execute", return_value=[term]) as live, patch("builtins.input") as answer:
            with self.assertRaisesRegex(ValueError, "already bound"):
                profile_launch.prepare(p, ["codex"])
            answer.assert_not_called()
            live.return_value = []
            answer.return_value = "n"
            with self.assertRaisesRegex(ValueError, "cancelled"):
                profile_launch.prepare(p, ["codex"])
            answer.return_value = "y"
            argv = profile_launch.prepare(p, ["codex"])
        with ledger(mailbox=True) as store:
            self.assertEqual(mailbox.identity(store.db, "dev")["address"], "t1")
            profile_launch.claim(store.db, argv[-2], dict(address="t2", created_ms=124))
            self.assertEqual(mailbox.identity(store.db, "dev")["address"], "t2")


class SettingsTerminalTest(unittest.TestCase):
    def setUp(self):
        self.tm = test_attention.AttentionTest()
        self.tm.setUp()
        self.addCleanup(self.tm.doCleanups)

    def test_settings_popup(self):
        tm = self.tm
        tm.start_agent()
        tm.key(b"A")
        tm.wait_for_text(b"AGENT-READY")
        os.write(tm.client, b"\x02")
        tm.wait_for_text(b"Selected agent", b"Keyboard shortcuts")
        os.write(tm.client, b"jj\r")
        tm.wait_for_text(b"+ Bind")
        os.write(tm.client, b"\r\rtester\r")
        tm.wait_for_text(b"Bind this terminal?")
        os.write(tm.client, b"j\r")
        tm.wait_for_text(b"Updated tester")
        self.assertIn("tester", tm.hr("message", "list"))

    def test_selected_agent(self):
        tm = self.tm
        tm.start_agent()
        tm.key(b"A")
        tm.wait_for_text(b"AGENT-READY")
        os.write(tm.client, b"\x02")
        tm.wait_for_text(b"Selected agent")
        os.write(tm.client, b"\r\r\rreviewer\r")
        tm.wait_for_text(b"reviewer", b"kiro-cli")
        os.write(tm.client, b"\x13")
        tm.wait_for_text(b"Bind this terminal?")
        os.write(tm.client, b"j\r")
        tm.wait_for_text(b"Updated reviewer")
        profile = json.loads(tm.hr("profile", "show", "reviewer"))
        self.assertEqual(profile["args"], ["chat"])
        rows = json.loads(tm.hr("message", "list"))["result"]
        self.assertTrue(any(row["name"] == "reviewer" and row["role"] == "worker" for row in rows))

    def test_global_environment_editor(self):
        tm = self.tm
        pane = tm.active()
        tm.command(pane, "hr setup")
        def see(text):
            tm.wait(lambda: text in tm.tmux("capture-pane", "-p", "-t", pane))
        see("Agents & profiles")
        tm.tmux("send-keys", *["Down"]*9, "Enter")
        see("Forward names")
        tm.tmux("send-keys", "Enter", "REGION,PROJECT,REGION", "Enter")
        see("REGION, PROJECT")
        tm.tmux("send-keys", "C-s")
        see("Saved global forwarding")
        self.assertEqual(json.loads(tm.hr("profile", "list")), [])
        self.assertIn('forward = ["REGION", "PROJECT"]',
                      (tm.root / "tmux-agent-panes/agents.toml").read_text())

    def test_editor(self):
        tm = self.tm
        pane = tm.active()
        tm.command(pane, "hr setup")
        def see(text):
            tm.wait(lambda: text in tm.tmux("capture-pane", "-p", "-t", pane))
        see("Agents & profiles")
        tm.tmux("send-keys", "Enter", "Enter", "Enter", "Enter", "reviewer", "Enter")
        see("reviewer")
        tm.tmux("send-keys", *["Down"]*9, "Enter", "Down", "Enter", "Escape")
        see("Skills                           python")
        tm.tmux("send-keys", "Down", "Down", "Enter", "AWS_PROFILE,AWS_REGION", "Enter")
        see("AWS_PROFILE, AWS_REGION")
        tm.tmux("send-keys", "Down", "Enter")
        see("Saved. Run hr reviewer")
        result = json.loads(tm.hr("profile", "show", "reviewer"))
        self.assertEqual(result["card"]["skills"][0]["id"], "python")
        self.assertEqual(result["env"], ["AWS_PROFILE", "AWS_REGION"])
        tm.tmux("send-keys", "Down", "Down", "Down", "Enter", "Enter", "C-u", "F", "9", "Enter")
        see("F9")
        tm.tmux("send-keys", *["Down"]*5, "Enter")
        see("Saved tmux preferences")
        self.assertIn("agents ", tm.tmux("list-keys", "-T", "prefix", "F9"))
        tm.tmux("run-shell", shlex.quote(str(test_attention.ROOT / "tmux-agent-panes.tmux")))
        self.assertIn("agents ", tm.tmux("list-keys", "-T", "prefix", "F9"))

    def test_conflict(self):
        tm = self.tm
        tm.tmux("bind-key", "F8", "display-message", "keep")
        with patch.dict(os.environ, {**tm.env, "TMUX":tm.tmux("display", "-p", "#{socket_path},#{pid},0")}):
            with self.assertRaisesRegex(ValueError, "already in use"):
                tmux_options.save(*tmux_options.load(), {"agents-key":"F8"})
            self.assertFalse(tmux_options.path().exists())
            tmux_options.save(*tmux_options.load(), {"agents-key":"off", "toasts":"off"})
            self.assertEqual(tm.tmux("show-options", "-gv", "@agent-panes-toasts"), "off")
            self.assertNotIn(" agents #{q:client_name}", tm.tmux("list-keys", "-T", "prefix"))
            self.assertIn("keep", tm.tmux("list-keys", "-T", "prefix", "F8"))
