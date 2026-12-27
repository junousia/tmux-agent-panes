"""Settings flows in private XDG, Core and tmux instances."""
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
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

    def test_passive_views_leave_mail_alone(self):
        from agent_panes.agents import directory
        from agent_panes.api.headless import execute
        from agent_panes.storage import migrations
        import sqlite3
        term = dict(address="t1", created_ms=123, cwd=os.environ["XDG_STATE_HOME"])
        def read_views():
            cards = directory.for_dashboard([term], detail=True)
            for method in ("message.list", "wake.list", "wake.history", "ops", "health", "watcher.list"):
                asyncio.run(execute(method, {}))
            return cards

        self.assertEqual(read_views(), {})
        self.assertFalse(list(Path(os.environ["XDG_STATE_HOME"]).glob("tmux-agent-panes/*/tasks.sqlite3")))
        with patch.dict(migrations.STEPS, mail=migrations.STEPS["mail"][:2]), ledger(mailbox=True) as store:
            with store.db:
                store.db.execute("INSERT INTO identities VALUES ('lead','t1',123)")
                store.db.execute("INSERT INTO wake_routes VALUES ('lead','approval',NULL,NULL,8)")
            path = store.directory / "tasks.sqlite3"
        self.assertEqual(read_views()[("t1", 123)]["alias"], "lead")
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(migrations.revision(db, "mail"), 2)
        with self.assertRaisesRegex(Failure, "upgrade-mail"):
            asyncio.run(execute("wake.tick", {}))

        from agent_panes.cli import setup
        with patch.dict(os.environ, HC_TERMINAL_ID="t1"), self.assertRaises(SystemExit), patch("sys.stderr"):
            setup.main(["upgrade-mail"])
        with patch.dict(migrations.STEPS, mail=migrations.STEPS["mail"][:2]):
            with ledger(mailbox=True) as store:
                self.assertEqual(migrations.revision(store.db, "mail"), 2)
        with patch("sys.stdout"):
            self.assertEqual(setup.main(["upgrade-mail"]), 0)
            self.assertEqual(setup.main(["upgrade-mail"]), 0)
        with ledger(mailbox=True, readonly=True) as store:
            self.assertEqual(migrations.revision(store.db, "mail"), 3)
            with self.assertRaises(sqlite3.OperationalError):
                store.db.execute("DELETE FROM identities")
        self.assertEqual(read_views()[("t1", 123)]["alias"], "lead")
        self.assertFalse(asyncio.run(execute("wake.list", {}))[0]["allow_results"])

    def test_older_client_can_still_write_after_viewing(self):
        from agent_panes.api.headless import execute
        from agent_panes.storage import migrations
        legacy = migrations.STEPS["mail"][:1]
        with patch.dict(migrations.STEPS, mail=legacy), ledger(mailbox=True) as store:
            self.assertEqual(migrations.revision(store.db, "mail"), 1)
        self.assertEqual(asyncio.run(execute("wake.list", {})), [])
        with self.assertRaisesRegex(Failure, "upgrade-mail"):
            asyncio.run(execute("watcher.list", {}))
        with self.assertRaisesRegex(Failure, "upgrade-mail"):
            with ledger(mailbox=True):
                self.fail("A mixed-version writer must not silently upgrade mail")
        with patch.dict(migrations.STEPS, mail=legacy), ledger(mailbox=True) as store, store.db as db:
            db.execute("INSERT INTO identities VALUES ('legacy','t1',123)")
        self.assertIn("legacy", [r["name"] for r in asyncio.run(execute("message.list", {}))])

    def test_stale_wake_route(self):
        from agent_panes.api.headless import execute
        with ledger(mailbox=True) as store, store.db as db:
            db.execute("INSERT INTO identities VALUES ('lead','t1',123)")
            previous = mailbox.identity(db, "lead")
        values = dict(mode="approval", allow_results=True)
        asyncio.run(mail.change("lead", previous, "wake", values))
        route = asyncio.run(execute("wake.list", {}))[0]
        asyncio.run(execute("wake.set", dict(name="lead", daily=9, **values)))
        with self.assertRaisesRegex(Failure, "route changed"):
            asyncio.run(mail.change("lead", previous, "wake", values, previous_route=route))
        self.assertEqual(asyncio.run(execute("wake.list", {}))[0]["daily"], 9)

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

    def test_wake_route_round_trip(self):
        tm = self.tm
        pane = tm.active()
        tm.start_agent()
        tm.start_agent()
        def cmd(*args):
            return json.loads(tm.hr(*args))["result"]
        def see(text):
            tm.wait(lambda: text in tm.tmux("capture-pane", "-p", "-t", pane))
        def send(*keys):
            tm.tmux("send-keys", "-t", pane, *keys)
        def agent(address, action, **params):
            from agent_panes.api.headless import execute
            with patch.dict(os.environ, dict(tm.env, HC_TERMINAL_ID=address), clear=True):
                return asyncio.run(execute("message." + action, params))
        cmd("message", "bind", "lead", "t1")
        cmd("message", "bind", "worker", "t2")
        cmd("wake", "set", "lead", "approval", "--allow-results")
        mid = agent("t1", "request", to="worker", text="demo", wake_on_result=True)["message_id"]
        tm.command(pane, "hr setup")
        see("Agents & profiles")
        send(*["Down"]*5, "Enter")
        see("approval")
        send("Enter")
        see("Daily wake limit")
        send("C-s")
        see("Save wake route?")
        send("Down", "Enter")
        see("Updated lead")
        self.assertTrue(cmd("wake", "list")[0]["allow_results"])
        send("Enter")
        see("Result wakes")
        send("Down", "Down", "Enter", "22:00-07:00", "Enter", "C-s")
        see("Save wake route?")
        send("Down", "Enter")
        see("Updated lead")
        route = cmd("wake", "list")[0]
        self.assertTrue(route["allow_results"])
        self.assertEqual(route["quiet"], "22:00-07:00")
        agent("t2", "result", message_id=mid, status="done", text="test")
        self.assertEqual(cmd("wake", "history")[0]["state"], "queued")
        agent("t1", "request", to="worker", text="second", wake_on_result=True)
        send("Enter")
        see("Result wakes")
        send("Down", "Down", "Down", "Enter", "C-s")
        see("Revoke result wakes")
        send("Down", "Enter")
        see("1 subscription")
        self.assertEqual(cmd("wake", "history")[0]["state"], "cancelled")
        self.assertFalse(cmd("wake", "list")[0]["allow_results"])

    def test_agent_card_preserves_previous_mail_revision(self):
        from agent_panes.storage import migrations
        tm = self.tm
        tm.start_agent()
        term = json.loads(tm.hr("agent", "get", "t1"))["result"]
        with patch.dict(os.environ, tm.env, clear=True), patch.dict(migrations.STEPS, mail=migrations.STEPS["mail"][:2]):
            with ledger(mailbox=True) as store, store.db as db:
                db.execute("INSERT INTO identities VALUES ('audit-lead','t1',?)", (term["created_ms"],))
                path = store.directory / "tasks.sqlite3"
        before = path.read_bytes()
        tm.key(b"A")
        tm.wait_for_text(b"AGENT-READY")
        os.write(tm.client, b"\x0b")
        tm.wait_for_text(b"audit-lead")
        self.assertEqual(path.read_bytes(), before)

    def test_selected_agent_preserves_result_wakes(self):
        tm = self.tm
        tm.start_agent()
        tm.hr("message", "bind", "lead", "t1")
        tm.hr("wake", "set", "lead", "approval", "--allow-results")
        tm.key(b"A")
        tm.wait_for_text(b"AGENT-READY")
        os.write(tm.client, b"\x02")
        tm.wait_for_text(b"Selected agent")
        os.write(tm.client, b"\r")
        tm.wait_for_text(b"Bind or update permissions")
        os.write(tm.client, b"j\r")
        tm.wait_for_text(b"lead")
        os.write(tm.client, b"\r")
        tm.wait_for_text(b"Mailbox settings")
        os.write(tm.client, b"j\r")
        tm.wait_for_text(b"Result wakes")
        os.write(tm.client, b"\x13")
        tm.wait_for_text(b"Save wake route?")
        os.write(tm.client, b"j\r")
        tm.wait_for_text(b"Updated lead")
        self.assertTrue(json.loads(tm.hr("wake", "list"))["result"][0]["allow_results"])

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
