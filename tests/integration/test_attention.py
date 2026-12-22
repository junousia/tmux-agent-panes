"""Integration test using private tmux and Core servers and a real terminal client."""
import asyncio
import fcntl
import json
import os
from pathlib import Path
import pty
import re
import shlex
import shutil
import signal
import struct
import subprocess as sp
import sys
import termios
import tempfile
import errno
import time
import unittest
from unittest.mock import AsyncMock, Mock


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "bin"))

from agent_panes.bridge.server import Bridge
from agent_panes.integrations.workspaces.checkouts import CheckoutIndex, checkout_id, in_checkout
from agent_panes.integrations.tmux.control import has_floating_panes
from agent_panes.shared.ipc import request
from agent_panes.ui.monitor import frame_update, supports_monitor
from agent_panes.ui.picker import queue_row, supports_live_picker

# Use Kiro's OSC 7501 wire format. Reading stdin also exercises hc attach.
PROBE = r'''#!/usr/bin/env python3
import sys
def report(state):
    print("\033]7501;state=" + state + ":app=kiro-cli\007", flush=True)
if sys.argv[1:] != ["chat", "--agent", "two words"]:
    sys.exit(22)
report("working")
print("AGENT-READY", flush=True)
for line in sys.stdin:
    if line.strip() == "block":
        report("blocked:kind=permission")
    elif line.strip() == "pages":
        print("\033[2J\033[H" + "\n".join(f"preview-row-{i}" for i in range(32)), flush=True)
    elif line.strip() == "paint":
        print("\033[31mCOLOR-LINE" + "." * 180 + "END-OF-LINE\033[0m", flush=True)
    elif line.strip() == "first-mark":
        print("FIRST-AGENT-MARK", flush=True)
    elif line.strip() == "second-mark":
        print("SECOND-AGENT-MARK", flush=True)
    elif line.strip() == "title":
        print("\033]0;agent-busy-title\007TITLE-REPORTED", flush=True)
    elif line.strip() == "title-burst":
        import time
        for i in range(40):
            print(f"\033]0;Working {i}\007", flush=True)
            time.sleep(.025)
        print("\033[2J\033[H\033]0;LATEST-TITLE\007PREVIEW-UPDATED", flush=True)
    elif line.strip() == "title-churn":
        import time
        for i in range(160):
            print(f"\033]0;Working {i}\007", flush=True)
            time.sleep(.025)
        print("\033]0;LATEST-CHURN-TITLE\007TITLE-CHURN-DONE", flush=True)
    elif line.strip() == "auth":
        report("blocked:kind=auth")
    elif line.strip() == "answer":
        report("working")
    elif line.strip() == "done":
        report("done")
    elif line.strip() == "fail":
        sys.exit(5)
'''


class SnapshotTest(unittest.TestCase):
    def test_nested_repository_uses_exact_checkout_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            outer = Path(directory)
            inner = outer / "nested"
            for path in (outer, inner):
                sp.run(["git", "init", "-q", str(path)], check=True)
            alias = outer / "alias"
            alias.symlink_to(inner, target_is_directory=True)
            term, = CheckoutIndex().decorate([{"cwd": str(alias)}])
            self.assertFalse(in_checkout(term, str(outer)))
            self.assertTrue(in_checkout(term, str(inner)))
            self.assertEqual(checkout_id(str(alias)), str(inner))

    def test_monitor_only_rewrites_changed_rows_and_clears_old_text(self):
        before = ["Agents", "working long name", "working stable"]
        after = ["Agents", "working x", "working stable"]
        self.assertEqual(frame_update(before, before), "")
        self.assertEqual(frame_update(before, after), "\x1b[2;1H\x1b[2Kworking x")
        self.assertEqual(frame_update(before, after[:2]), frame_update(None, after[:2]))

    def test_state_colors_preserve_addresses_and_plain_text(self):
        for state, sgr in (("blocked", "1;33"), ("working", "36"), ("error", "1;31"),
                           ("done", "32"), ("idle", None), ("live", None)):
            term = {"address": "t3", "cwd": "/work/plugin", "name": "\x1b[2Jprobe",
                    "status": {"state": state} if state != "live" else {}}
            plain = queue_row(term, 0)
            colored = queue_row(term, 0, color=True)
            self.assertTrue(plain.startswith("t3\t" + state))
            self.assertNotIn("\x1b", plain)
            self.assertEqual(re.sub(r"\x1b\[[0-9;]*m", "", colored), plain)
            self.assertIn("\x1b[2mplugin · /work/plugin\x1b[0m", colored)
            if sgr:
                self.assertIn(f"\x1b[{sgr}m{state:<8}\x1b[0m", colored)

    def test_reconnect_recovers_waiters_without_replaying_toasts(self):
        status = {"state": "blocked", "msg": "Approve deployment?", "kind": "permission"}
        waiting = {"address": "t1", "state": "live", "status": status, "status_ms": 1000,
                   "cwd": "/work/example", "name": "reviewer"}
        events = [
            {"seq": 7, "terminals": [waiting, dict(waiting, address="remote/t2"),
                                     dict(waiting, address="t3", state="finished")]},
            {"seq": 7, "type": "removed", "terminal": "t1"},
            {"seq": 8, "type": "status", "terminal": "t1", "data": {"status": {"state": "working"}}},
        ]
        row = queue_row(waiting, 65000)
        for part in ("waiting 1m", "Approve deployment?", "permission", "reviewer", "example"):
            self.assertIn(part, row)
        async def replay():
            control = AsyncMock()
            state = Bridge(control)
            state.toast = AsyncMock()
            for event in events:
                await state.event(event)
            state.toast.assert_not_called()
            self.assertEqual(list(state.core.terminals), ["t1"])
            self.assertEqual(state.count, 0)
            self.assertEqual(state.revision, 2)
            self.assertIsNotNone(state.core.terminals["t1"]["status_ms"])
        asyncio.run(replay())

    def test_toast_failure_keeps_published_agent_state(self):
        async def run():
            state = Bridge(AsyncMock())
            state.toast = AsyncMock(side_effect=ValueError("toast window closed"))
            worker = asyncio.create_task(state.deliver_notifications())
            try:
                await state.event({"seq": 1, "terminals": [{"address": "t1", "state": "live"}]})
                await state.event({"seq": 2, "type": "status", "terminal": "t1",
                                   "data": {"status": {"state": "blocked"}}})
                await asyncio.sleep(0)
                state.toast.assert_awaited_once()
                self.assertFalse(worker.done())
                self.assertEqual(state.count, 1)
                self.assertEqual(state.revision, 2)
            finally:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)
        asyncio.run(run())

    def test_title_changes_update_the_picker_without_waking_the_monitor(self):
        async def run():
            state = Bridge(AsyncMock())
            await state.event({"seq": 0, "terminals": [{"address": "t1", "state": "live"}]})
            state.monitors.dirty.clear()
            cursor = state.cursor
            event = {"terminal": "t1", "type": "title", "data": {"title": "Kiro"}}
            for seq in (1, 2):
                await state.event(dict(event, seq=seq))
            self.assertEqual(state.core.terminals["t1"]["title"], "Kiro")
            self.assertEqual(state.revision, 1)
            await asyncio.wait_for(state.titles.pending["t1"], 2)
            self.assertEqual(state.titles.visible["t1"], "Kiro")
            self.assertEqual(state.cursor, cursor)
            self.assertEqual(state.revision, 2)
            self.assertFalse(state.monitors.dirty.is_set())
        asyncio.run(run())

    def test_other_agent_can_block_while_a_title_is_pending(self):
        async def run():
            state = Bridge(AsyncMock())
            terms = [{"address": key, "state": "live", "cwd": "/nonexistent", "title": key}
                     for key in ("t1", "t2")]
            await state.event({"seq": 0, "terminals": terms})
            await state.event({"seq": 1, "type": "title", "terminal": "t1",
                               "data": {"title": "spinner"}})
            await state.event({"seq": 2, "type": "status", "terminal": "t2",
                               "data": {"status": {"state": "blocked"}}})
            first, second = (await state.snapshot())["terminals"]
            self.assertEqual(first["title"], "t1")
            self.assertEqual(second["status"]["state"], "blocked")
            self.assertEqual(state.count, 1)
            await state.event({"seq": 3, "type": "removed", "terminal": "t1"})
            self.assertFalse(state.titles.pending)
            self.assertNotIn("t1", state.titles.visible)
        asyncio.run(run())

    def test_picker_subscription_rejects_unknown_versions_and_drops_stalled_writers(self):
        async def run():
            state = Bridge(AsyncMock())
            feed = state.picker_feed
            reader = asyncio.StreamReader()
            writer = AsyncMock()
            with self.assertRaisesRegex(ValueError, "version"):
                await feed.serve(reader, writer, 999)
            self.assertEqual(feed.subscribers, 0)
            writer.write = Mock()
            writer.transport = Mock()
            writer.drain.side_effect = asyncio.TimeoutError
            await asyncio.wait_for(feed.serve(reader, writer, 1), 2)
            writer.transport.abort.assert_called_once()
            self.assertEqual(feed.subscribers, 0)
            self.assertEqual(feed.frames, 0)
        asyncio.run(run())


class AttentionTest(unittest.TestCase):
    def setUp(self):
        # Leave room for the detached badge after long checkout and branch names.
        if self._testMethodName == "test_selecting_a_detached_agent_from_workspace_details":
            self.client_width = 300
        tmp = tempfile.TemporaryDirectory()
        def cleanup():
            # A stopping daemon can still write its last state file.
            for attempt in range(6):
                try:
                    return tmp.cleanup()
                except OSError as exc:
                    if exc.errno != errno.ENOTEMPTY or attempt == 5:
                        raise
                    time.sleep(0.05)

        self.addCleanup(cleanup)
        self.root = Path(tmp.name)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("HC_", "TMUX"))}
        for key in ("RUNTIME_DIR", "STATE_HOME", "CACHE_HOME", "CONFIG_HOME", "DATA_HOME"):
            self.env["XDG_" + key] = tmp.name
        self.env.update(TERM="xterm-256color", HC_SESSION="test", SHELL="/bin/sh",
                        PATH=os.pathsep.join([tmp.name, str(ROOT / "bin"), self.env["PATH"]]))
        self.cmd = ["tmux", "-S", str(self.root / "tmux.sock")]
        probe = self.root / "kiro-cli"
        probe.write_text(PROBE)
        probe.chmod(0o755)
        self.addCleanup(sp.run, ["hc", "server", "stop"], env=self.env, capture_output=True)
        self.tmux("-f", "/dev/null", "new-session", "-ds", "work", "-c", str(ROOT), "/bin/sh")
        self.addCleanup(sp.run, self.cmd + ["kill-server"], env=self.env, capture_output=True)
        self.client = self.attach_client("work")
        self.wait(lambda: self.tmux("list-clients"))
        self.tmux("run-shell", shlex.quote(str(ROOT / "tmux-agent-panes.tmux")))
        self.tmux("set-option", "-g", "display-time", "50")
        self.tmux("set-option", "-g", "@agent-panes-toast-style", "status")

    def attach_client(self, session):
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, getattr(self, "client_width", 160), 0, 0))
        os.set_blocking(master, False)
        self.addCleanup(os.close, master)
        try:
            client = sp.Popen(self.cmd + ["attach", "-t", session], stdin=slave, stdout=slave,
                              stderr=slave, env=self.env, start_new_session=True)
        finally:
            os.close(slave)
        self.addCleanup(client.wait, 4)
        self.addCleanup(client.kill)
        return master

    def tmux(self, *args):
        return sp.check_output(self.cmd + list(args), env=self.env, text=True, timeout=6).rstrip("\n")

    def wait(self, check):
        until = time.monotonic() + 6
        while time.monotonic() < until:
            if check():
                return
            time.sleep(.04)
        self.fail("Timed out. tmux messages:\n" + self.tmux("show-messages"))

    def active(self):
        return self.tmux("display", "-p", "-t", "work:", "#{pane_id}")

    def command(self, pane, line):
        self.tmux("send-keys", "-t", pane, "-l", line)
        self.tmux("send-keys", "-t", pane, "Enter")

    def key(self, key):
        os.write(self.client, b"\x02" + key)

    def start_agent(self):
        pane = self.tmux("new-window", "-dP", "-F", "#{pane_id}", "-t", "work:", "/bin/sh")
        self.command(pane, "hr kiro --agent 'two words'")
        self.wait(lambda: self.tmux("display", "-p", "-t", pane, "#{@agent-panes-terminal}"))
        return pane

    def wait_for_text(self, *texts):
        screen = bytearray()

        def rendered():
            try:
                screen.extend(os.read(self.client, 65536))
            except BlockingIOError:
                pass
            return all(text in screen for text in texts)

        self.wait(rendered)

    def hr(self, *args):
        env = {**self.env, "TMUX": self.tmux("display", "-p", "#{socket_path},#{pid},0"),
               "TMUX_PANE": self.active()}
        return sp.check_output(["hr", *args], env=env, text=True, timeout=6)

    def test_filtered_inbox_dismisses_only_the_selected_item(self):
        self.tmux("set-option", "-g", "@agent-panes-toasts", "off")
        first, second = self.start_agent(), self.start_agent()
        self.command(first, "block")
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-status") == "1 needs input")
        self.command(second, "block")
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-status") == "2 need input")
        items = json.loads(self.hr("inbox", "--json"))["items"]
        self.key(b"\x1bi")
        self.wait_for_text(b"Inbox", b"2/2")
        os.write(self.client, ("id:" + items[1]["address"]).encode())
        self.wait_for_text(b"1/2")
        os.write(self.client, b"\x18")
        self.wait_for_text(b"Dismissed")
        remaining, = json.loads(self.hr("inbox", "--json"))["items"]
        self.assertEqual(remaining["id"], items[0]["id"])

    def test_native_inbox_follows_other_clients_and_bridge_restart(self):
        self.tmux("set-option", "-g", "@agent-panes-toasts", "off")
        pane = self.start_agent()
        self.key(b"\x1bi")
        self.wait_for_text(b"caught up")
        endpoint = self.tmux("show-option", "-gqv", "@agent-panes-bridge")
        self.wait(lambda: request(endpoint, "diagnostics")["inbox_wakeups"] >= 1)
        report = json.loads(self.hr("doctor", "--json"))
        core = report["bridge"]["core"]
        self.assertIn("terminal.send", core["methods"])
        self.assertIn("idle", core["send_guards"])
        self.assertNotIn("core", request(endpoint, "diagnostics"))
        self.assertTrue(report["bridge"]["build_matches"])
        self.assertEqual(report["bridge"]["plugin_version"], report["plugin_version"])
        self.assertEqual(report["bridge"]["inbox_subscribers"], 1)
        self.assertEqual(report["bridge"]["subscribers"], 0)
        self.command(pane, "block")
        self.wait_for_text(b"permission")
        item, = json.loads(self.hr("inbox", "--json"))["items"]
        self.hr("ack", item["id"])
        self.wait_for_text(b"caught up")
        old = self.tmux("show-option", "-gqv", "@agent-panes-bridge")
        self.tmux("run-shell", "tmux-agent-panes restart")
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-bridge") != old)
        self.command(pane, "answer")
        self.wait(lambda: not self.tmux("show-option", "-gqv", "@agent-panes-status"))
        self.command(pane, "block")
        self.wait_for_text(b"permission")
        os.write(self.client, b"\r")
        self.wait(lambda: self.active() == pane)

    def test_inbox_shortcuts_history_and_navigation(self):
        self.tmux("set-option", "-g", "@agent-panes-toasts", "off")
        source = self.active()
        pane = self.start_agent()
        self.command(pane, "block")
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-status") == "1 needs input")
        item, = json.loads(self.hr("inbox", "--json"))["items"]
        self.assertEqual(item["kind"], "permission")
        self.assertEqual(json.loads(self.hr("list", "--json"))[0]["address"], item["address"])
        self.hr("next")
        self.wait(lambda: self.active() == pane)
        self.hr("back")
        self.wait(lambda: self.active() == source)
        self.key(b"\x1bi")
        self.wait_for_text(b"Inbox", b"permission")
        os.write(self.client, b"\x13")
        self.wait_for_text(b"Snoozed")
        self.assertFalse(json.loads(self.hr("inbox", "--json"))["items"])
        os.write(self.client, b"\x08")
        self.wait_for_text(b"History", b"snoozed")
        os.write(self.client, b"\x13")
        self.wait_for_text(b"Snooze cleared")
        os.write(self.client, b"\x01")
        self.wait_for_text(b"Acknowledged")
        os.write(self.client, b"\x1b")
        self.assertEqual(json.loads(self.hr("history", "--json"))["items"][0]["state"], "acknowledged")
        self.assertEqual(self.tmux("show-option", "-gqv", "@agent-panes-status"), "1 needs input")
        self.command(pane, "answer")
        self.wait(lambda: not self.tmux("show-option", "-gqv", "@agent-panes-status"))
        self.command(pane, "block")
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-status"))
        fresh, = json.loads(self.hr("inbox", "--json"))["items"]
        self.assertNotEqual(fresh["id"], item["id"])
        self.hr("dismiss", fresh["id"])
        self.assertFalse(json.loads(self.hr("inbox", "--json"))["items"])

    def test_inbox_reminds_only_for_a_still_pending_request(self):
        agent = self.start_agent()
        self.command(agent, "block")
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-status"))
        item, = json.loads(self.hr("inbox", "--json"))["items"]
        self.hr("snooze", item["id"], "1s")
        self.assertFalse(json.loads(self.hr("inbox", "--json"))["items"])
        def reminders():
            return [line for line in self.tmux("show-messages").splitlines()
                    if " message: " in line and "kiro-cli snooze ended" in line]

        self.wait(reminders)
        self.assertEqual(json.loads(self.hr("inbox", "--json"))["items"][0]["id"], item["id"])
        self.hr("snooze", item["id"], "1s")
        self.command(agent, "answer")
        self.wait(lambda: not self.tmux("show-option", "-gqv", "@agent-panes-status"))
        time.sleep(1.2)
        self.assertEqual(len(reminders()), 1)
        self.assertFalse(json.loads(self.hr("inbox", "--json"))["items"])

    def test_inbox_policy_and_restart(self):
        pane = self.start_agent()
        self.hr("dnd", "on")
        self.hr("policy", "workspace", str(ROOT), "off")
        self.command(pane, "block")
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-status"))
        item, = json.loads(self.hr("inbox", "--json"))["items"]
        self.hr("snooze", item["id"], "10m")
        endpoint = lambda: self.tmux("show-option", "-gqv", "@agent-panes-bridge")
        old = endpoint()
        self.tmux("run-shell", "tmux-agent-panes restart")
        self.wait(lambda: endpoint() and endpoint() != old)
        self.wait(lambda: request(endpoint(), "diagnostics")["ready"])
        history = json.loads(self.hr("history", "--json"))
        self.assertEqual(history["dnd_until"], -1)
        self.assertEqual(history["policies"]["workspace"][str(ROOT)], "off")
        self.assertEqual(history["items"][0]["id"], item["id"])
        self.assertEqual(history["items"][0]["state"], "snoozed")
        self.hr("dnd", "off")
        self.hr("snooze", item["id"], "off")
        self.command(pane, "answer")
        self.wait(lambda: not self.tmux("show-option", "-gqv", "@agent-panes-status"))
        self.command(pane, "block")
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-status"))
        self.hr("policy", "agent", item["address"], "input")
        self.assertNotIn("kiro-cli needs input", self.tmux("show-messages"))
        self.command(pane, "answer")
        self.wait(lambda: not self.tmux("show-option", "-gqv", "@agent-panes-status"))
        self.command(pane, "block")
        self.wait(lambda: "kiro-cli needs input" in self.tmux("show-messages"))

    def test_core_error_stays_visible_until_dismissed(self):
        checker = self.root / "hc"
        checker.write_text("#!/bin/sh\necho 'test Core socket is unavailable' >&2\nexit 1\n")
        checker.chmod(0o755)
        self.addCleanup(checker.unlink)
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-bridge"))
        self.tmux("set-option", "-gu", "@agent-panes-bridge")
        source = self.active()
        self.key(b"\x1ba")
        self.wait(lambda: "test Core socket is unavailable" in self.tmux("show-messages"))
        self.key(b"A")
        self.wait_for_text(b"Press Enter to return to tmux.")
        os.write(self.client, b"\r")
        self.assertEqual(self.active(), source)
        self.assertEqual(self.tmux("display", "-p", "#{pane_in_mode}"), "0")

    def test_launch_uses_bridge_and_native_attachment(self):
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-bridge"))
        core = self.root / "hc"
        real_core = shlex.quote(shutil.which("hc"))
        core.write_text("#!/bin/sh\n"
                        'if [ "$1" = run ]; then exit 42; fi\n'
                        f'exec {real_core} "$@"\n')
        core.chmod(0o755)
        pane = self.start_agent()
        tty = self.tmux("display", "-p", "-t", pane, "#{pane_tty}")[len("/dev/"):]

        def processes():
            return sp.check_output(["ps", "-o", "args=", "-t", tty], text=True)

        self.wait(lambda: " attach t" in processes())
        self.assertIn("attach-agent", processes())
        self.assertNotIn("python", processes())

    def test_launch_and_cleanup_work_without_bridge(self):
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-bridge"))
        self.tmux("set-option", "-gu", "@agent-panes-bridge")
        pane = self.start_agent()
        self.wait(lambda: "AGENT-READY" in self.tmux("capture-pane", "-p", "-t", pane))
        flags = "#{@agent-panes-view} #{@agent-panes-terminal}"
        self.assertRegex(self.tmux("display", "-p", "-t", pane, flags), r"^[a-f0-9]{32} t")
        self.assertEqual(self.tmux("show-options", "-pqv", "-t", pane, "allow-set-title"), "off")
        self.tmux("send-keys", "-t", pane, "-H", "1c")
        self.wait(lambda: self.tmux("display", "-p", "-t", pane, flags) == " ")
        self.assertEqual(self.tmux("show-options", "-pqv", "-t", pane, "allow-set-title"), "")

    def test_old_attachment_cleanup_cannot_clear_a_new_view(self):
        pane = self.start_agent()
        address = self.tmux("display", "-p", "-t", pane, "#{@agent-panes-terminal}")

        def token():
            return self.tmux("display", "-p", "-t", pane, "#{@agent-panes-view}")

        first = token()
        self.assertRegex(first, r"^[a-f0-9]{32}$")
        self.wait(lambda: "AGENT-READY" in self.tmux("capture-pane", "-p", "-t", pane))
        self.tmux("send-keys", "-t", pane, "-H", "1c")
        self.wait(lambda: not token())
        self.command(pane, "tmux-agent-panes attach " + shlex.quote(address))
        self.wait(token)
        second = token()
        self.assertNotEqual(first, second)
        endpoint = self.tmux("show-option", "-gqv", "@agent-panes-bridge")
        request(endpoint, "detach-view", pane=pane, token=first)
        self.assertEqual(token(), second)
        self.assertEqual(self.tmux("display", "-p", "-t", pane, "#{@agent-panes-terminal}"), address)
        self.assertEqual(self.tmux("show-options", "-pqv", "-t", pane, "allow-set-title"), "off")

    def test_attachment_mutes_tmux_title_churn_and_restores_inheritance(self):
        pane = self.start_agent()
        flags = lambda: self.tmux("display", "-p", "-t", pane, "#{@agent-panes-view}")
        title_option = lambda: self.tmux("show-options", "-pqv", "-t", pane, "allow-set-title")
        self.wait(lambda: "AGENT-READY" in self.tmux("capture-pane", "-p", "-t", pane))
        self.assertEqual(title_option(), "off")
        self.tmux("select-pane", "-t", pane, "-T", "before-agent-title")
        self.command(pane, "title")
        self.wait(lambda: "TITLE-REPORTED" in self.tmux("capture-pane", "-p", "-t", pane))
        self.assertEqual(self.tmux("display", "-p", "-t", pane, "#{pane_title}"), "before-agent-title")

        self.tmux("send-keys", "-t", pane, "-H", "1c")
        self.wait(lambda: not flags())
        self.assertEqual(title_option(), "")
        self.command(pane, "printf '\\033]0;shell-title\\007'")
        self.wait(lambda: self.tmux("display", "-p", "-t", pane, "#{pane_title}") == "shell-title")

    def test_agent_terminal_titles_can_be_enabled(self):
        self.tmux("set-option", "-g", "@agent-panes-terminal-titles", "on")
        pane = self.start_agent()
        self.wait(lambda: "AGENT-READY" in self.tmux("capture-pane", "-p", "-t", pane))
        self.command(pane, "title")
        self.wait(lambda: self.tmux("display", "-p", "-t", pane, "#{pane_title}") == "agent-busy-title")

    def test_bridge_restart_keeps_existing_attachment(self):
        pane = self.start_agent()
        self.wait(lambda: "AGENT-READY" in self.tmux("capture-pane", "-p", "-t", pane))
        view_format = "#{@agent-panes-view} #{@agent-panes-terminal}"
        view = self.tmux("display", "-p", "-t", pane, view_format)
        core_terminal = view.split()[1]
        endpoint = self.tmux("show-option", "-gqv", "@agent-panes-bridge")
        previous_cursor = request(endpoint, "workspace-feed")["cursor"]
        self.tmux("run-shell", "tmux-agent-panes restart")
        self.wait(lambda: not Path(endpoint).exists())
        current = lambda: self.tmux("show-option", "-gqv", "@agent-panes-bridge")
        self.wait(lambda: current() != endpoint)
        self.wait(lambda: any(t["address"] == core_terminal
                              for t in request(current(), "snapshot")["terminals"]))
        self.assertNotEqual(request(current(), "workspace-feed", cursor=previous_cursor)["cursor"],
                            previous_cursor)
        self.assertEqual(self.tmux("display", "-p", "-t", pane, view_format), view)
        self.tmux("send-keys", "-t", pane, "-H", "1c")
        self.wait(lambda: self.tmux("display", "-p", "-t", pane, view_format) == " ")

    def test_plugin_reload_replaces_an_updated_bridge_only_once(self):
        plugin = self.root / "updated-plugin"
        shutil.copytree(ROOT / "bin", plugin / "bin", ignore=shutil.ignore_patterns("__pycache__"))
        loader = plugin / "tmux-agent-panes.tmux"
        shutil.copy2(ROOT / loader.name, loader)
        command = shlex.quote(str(loader))
        current = lambda: self.tmux("show-option", "-gqv", "@agent-panes-bridge")
        self.wait(current)
        original = current()
        self.tmux("run-shell", command)
        self.wait(lambda: current() != original)
        previous = current()
        build = request(previous, "capabilities")["build"]
        launcher = shlex.quote(str(plugin / "bin/tmux-agent-panes"))
        self.tmux("run-shell", launcher + " watch")
        self.assertEqual(current(), previous)

        with (plugin / "bin/agent_panes/bridge/server.py").open("a") as source:
            source.write("\n# Simulate updated bridge code.\n")
        self.tmux("run-shell", command, ";", "run-shell", command)
        self.wait(lambda: current() != previous and not Path(previous).exists())
        updated = current()
        self.tmux("run-shell", launcher + " watch")
        self.assertEqual(current(), updated)
        self.assertNotEqual(request(updated, "capabilities")["build"], build)
        self.assertEqual(len(self.tmux("list-clients", "-f", "#{client_control_mode}").splitlines()), 1)

    def test_preview_and_focus_prefer_the_invoking_session(self):
        first = self.start_agent()
        address = self.tmux("display", "-p", "-t", first, "#{@agent-panes-terminal}")
        source = self.active()
        self.tmux("new-session", "-ds", "other", "/bin/sh")
        self.attach_client("other")
        second = self.tmux("new-window", "-dP", "-F", "#{pane_id}", "-t", "other:",
                           str(ROOT / "bin/tmux-agent-panes"), "attach", address)
        self.wait(lambda: self.tmux("display", "-p", "-t", second, "#{@agent-panes-terminal}") == address)
        endpoint = self.tmux("show-option", "-gqv", "@agent-panes-bridge")
        rows = self.tmux("list-clients", "-f", "#{!=:#{client_control_mode},1}",
                         "-F", "#{session_name} #{client_name} #{client_pid} #{pane_id}").splitlines()
        clients = {session: (name, pid, pane) for session, name, pid, pane in map(str.split, rows)}
        for session, pane in (("other", second), ("work", first)):
            client, pid, origin = clients[session]
            self.assertEqual(request(endpoint, "resolve-view", client=client, address=address)["pane"], pane)
            self.assertTrue(request(endpoint, "focus", client=client, pid=pid, source=origin, address=address))
            self.assertIn(f"{client} {session} {pane}",
                          self.tmux("list-clients", "-F", "#{client_name} #{session_name} #{pane_id}").splitlines())
        client, pid, _ = clients["work"]
        request(endpoint, "back", client=client, pid=pid, source=first)
        self.assertEqual(self.active(), source)

    def test_a_slow_opening_view_is_reused_until_it_registers(self):
        address = self.start_detached_agent()
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-bridge"))
        endpoint = self.tmux("show-option", "-gqv", "@agent-panes-bridge")
        self.wait(lambda: any(t["address"] == address for t in request(endpoint, "snapshot")["terminals"]))
        gate = self.root / "allow-attach"
        shim = self.root / "python3"
        shim.write_text("#!/bin/sh\n"
                        f'if [ "$2" = attach-view ]; then until [ -e {shlex.quote(str(gate))} ]; '
                        'do sleep .05; done; fi\n'
                        f'exec {shlex.quote(sys.executable)} "$@"\n')
        shim.chmod(0o755)
        client, pid = self.tmux("list-clients", "-f", "#{!=:#{client_control_mode},1}",
                                "-F", "#{client_name} #{client_pid}").split()
        request(endpoint, "focus", client=client, pid=pid, source=self.active(), address=address)
        pane = self.active()
        marker = lambda: self.tmux("display", "-p", "-t", pane, "#{@agent-panes-opening}")
        self.assertTrue(marker().startswith(address + ":"))
        request(endpoint, "fail-view", pane=pane, token="0" * 32)
        self.assertTrue(marker())
        time.sleep(3.1)  # The old three-second opening heuristic would create a duplicate.
        request(endpoint, "focus", client=client, pid=pid, source=pane, address=address)
        self.assertEqual(self.active(), pane)
        gate.touch()
        self.wait(lambda: not marker())
        self.assertEqual(self.tmux("display", "-p", "-t", pane, "#{@agent-panes-terminal}"), address)

    @unittest.skipUnless(os.environ.get("TEST_TMUX_WORKSPACES"), "set TEST_TMUX_WORKSPACES to its checkout")
    def test_workspaces_launches_follows_and_resumes_an_agent(self):
        workspaces = Path(os.environ["TEST_TMUX_WORKSPACES"]).resolve()
        self.tmux("setenv", "-g", "TMPDIR", str(self.root))
        self.tmux("run-shell", shlex.quote(str(workspaces / "tmux-git-workspaces.tmux")))
        self.tmux("set-option", "-g", "@workspaces-agent-program", "kiro --agent 'two words'")
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-bridge"))
        endpoint = self.tmux("show-option", "-gqv", "@agent-panes-bridge")
        self.wait(lambda: request(endpoint, "workspace-feed")["state"] == "live")
        source = self.active()
        window = self.tmux("display", "-p", "-t", source, "#{window_id}")
        self.key(b"w")
        self.wait_for_text(b"Ctrl-L launch kiro")
        os.write(self.client, b"\x0c")
        self.wait(lambda: self.active() != source)
        agent = self.active()
        self.assertEqual(self.tmux("display", "-p", "-t", agent, "#{window_id}"), window)
        self.wait(lambda: "AGENT-READY" in self.tmux("capture-pane", "-p", "-t", agent))
        feed = request(endpoint, "workspace-feed")
        self.assertEqual(feed["agents"][0]["checkout"], str(ROOT))
        self.key(b"\x1bb")
        self.wait(lambda: self.active() == source)
        self.key(b"w")
        self.wait_for_text(b"working")
        self.command(agent, "block")

        def live_rows():
            return any("1 waiting" in path.read_text() for path in self.root.glob("tmux-workspaces-*/*/base"))

        self.wait(live_rows)
        os.write(self.client, b"\x0f")
        self.wait_for_text(b"permission", b"Terminal")
        self.wait(lambda: any("capture-pane -J" in line for line in self.tmux("show-messages").splitlines()))
        os.write(self.client, b"\r")
        self.wait(lambda: self.active() == agent)

        # A remembered checkout may have lost its window since the picker opened.
        checkout = self.root / "other-checkout"
        sp.run(["git", "init", "-q", str(checkout)], check=True)
        client, pid = self.tmux("list-clients", "-f", "#{!=:#{client_control_mode},1}",
                                "-F", "#{client_name} #{client_pid}").split()
        request(endpoint, "workspace-launch", client=client, pid=pid, window="@999999",
                cwd=str(checkout), program=["kiro", "--agent", "two words"])
        other = self.active()
        self.assertNotEqual(self.tmux("display", "-p", "-t", other, "#{window_id}"), window)
        self.wait(lambda: any(t["checkout"] == str(checkout)
                              for t in request(endpoint, "workspace-feed")["agents"]))

    @unittest.skipUnless(os.environ.get("TEST_TMUX_WORKSPACES"), "set TEST_TMUX_WORKSPACES to its checkout")
    def test_selecting_a_detached_agent_from_workspace_details(self):
        workspaces = Path(os.environ["TEST_TMUX_WORKSPACES"]).resolve()
        self.tmux("run-shell", shlex.quote(str(workspaces / "tmux-git-workspaces.tmux")))
        source = self.active()
        agent = self.start_agent()
        address = self.tmux("display", "-p", "-t", agent, "#{@agent-panes-terminal}")
        endpoint = self.tmux("show-option", "-gqv", "@agent-panes-bridge")
        self.tmux("kill-pane", "-t", agent)
        self.wait(lambda: any(t["address"] == address and not t["attached"]
                              for t in request(endpoint, "workspace-feed")["agents"]))
        self.key(b"w")
        self.wait_for_text(b"Tab details", b"Recent")
        os.write(self.client, b"\t")
        # A recent commit in the initial preview may itself mention detached.
        self.wait_for_text(b"kiro-cli", b"detached", b"Checkouts")
        os.write(self.client, b"\x1b[B")
        self.wait_for_text(b"Terminal")
        os.write(self.client, b"\r")
        self.wait(lambda: self.tmux("display", "-p", "-t", self.active(), "#{@agent-panes-terminal}") == address)
        client, pid = self.tmux("list-clients", "-f", "#{!=:#{client_control_mode},1}",
                                "-F", "#{client_name} #{client_pid}").split()
        request(endpoint, "back", client=client, pid=pid, source=self.active())
        self.assertEqual(self.active(), source)

    def test_popup_finds_core_in_user_bin_missing_from_tmux_path(self):
        home = self.root / "home"
        local = home / ".local" / "bin"
        local.mkdir(parents=True)
        core = local / "hc"
        core.write_text("#!/bin/sh\necho 'reached the user-local hc' >&2\nexit 1\n")
        core.chmod(0o755)
        bins = self.root / "path"
        bins.mkdir()
        for cmd in ("tmux", "python3"):
            (bins / cmd).symlink_to(shutil.which(cmd))
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-bridge"))
        self.tmux("set-option", "-gu", "@agent-panes-bridge")
        self.tmux("setenv", "-t", "work", "HOME", str(home))
        self.tmux("setenv", "-t", "work", "PATH", str(bins))
        self.key(b"A")
        self.wait_for_text(b"reached the user-local hc")
        os.write(self.client, b"\r")

    def test_live_picker_keeps_selection_when_an_agent_moves_above_it(self):
        if not supports_live_picker():
            self.skipTest("live reload requires fzf 0.73+")
        first = self.start_agent()
        second = self.start_agent()
        self.tmux("set-option", "-g", "@agent-panes-toasts", "off")
        self.key(b"A")
        self.wait_for_text(b"Search")
        os.write(self.client, b"kiro")
        self.wait_for_text(b"kiro")
        self.command(second, "block")
        self.wait_for_text(b"permission")
        os.write(self.client, b"\r")
        self.wait(lambda: self.active() == first)

    def test_live_picker_coalesces_title_updates_and_updates_the_preview(self):
        if not supports_live_picker():
            self.skipTest("live reload requires fzf 0.73+")
        pane = self.start_agent()
        self.wait(lambda: "AGENT-READY" in self.tmux("capture-pane", "-p", "-t", pane))
        self.tmux("set-option", "-s", "message-limit", "1000")

        def captures():
            return self.tmux("show-messages").count("capture-pane -J")

        self.key(b"A")
        self.wait_for_text(b"Terminal")
        self.wait(lambda: captures() > 0)
        before = captures()
        self.command(pane, "title-burst")
        self.wait_for_text(b"LATEST-TITLE", b"PREVIEW-UPDATED")
        self.assertLessEqual(captures() - before, 4)

    def test_live_picker_debounces_four_seconds_of_title_churn_and_keeps_blocked_updates(self):
        if not supports_live_picker():
            self.skipTest("live reload requires fzf 0.73+")
        pane = self.start_agent()
        self.wait(lambda: "AGENT-READY" in self.tmux("capture-pane", "-p", "-t", pane))
        self.tmux("set-option", "-s", "message-limit", "1000")

        def captures():
            return self.tmux("show-messages").count("capture-pane -J")

        self.key(b"A")
        self.wait_for_text(b"Terminal")
        self.wait(lambda: captures() > 0)
        before = captures()
        endpoint = self.tmux("show-option", "-gqv", "@agent-panes-bridge")
        self.wait(lambda: request(endpoint, "diagnostics")["frames"] >= 1)
        baseline = request(endpoint, "diagnostics")
        started = time.monotonic()
        self.command(pane, "title-churn")
        self.wait(lambda: "TITLE-CHURN-DONE" in self.tmux("capture-pane", "-p", "-t", pane))
        elapsed = time.monotonic() - started
        self.assertGreaterEqual(elapsed, 3.8, "the churn fixture should exercise a sustained update stream")

        # A trailing update is useful for a fresh preview, while intermediate
        # OSC title changes should be folded into one final preview capture.
        self.wait_for_text(b"LATEST-CHURN-TITLE")
        self.wait(lambda: captures() > before)
        after_quiet = captures()
        time.sleep(1.0)
        self.assertEqual(captures(), after_quiet, "picker preview should settle after title churn stops")
        self.assertLessEqual(after_quiet - before, 2, "title churn triggered repeated preview captures")
        metrics = request(endpoint, "diagnostics")
        self.assertEqual(metrics["subscribers"], 1)
        self.assertEqual(metrics["frames"] - baseline["frames"], 1)
        self.assertEqual(metrics["title_updates"] - baseline["title_updates"], 1)
        self.assertGreater(metrics["title_events"], baseline["title_events"])

        self.command(pane, "block")
        self.wait_for_text(b"permission")
        self.wait(lambda: captures() > after_quiet)

    def test_live_picker_reconnects_after_bridge_restart_and_unsubscribes_on_close(self):
        if not supports_live_picker():
            self.skipTest("live reload requires fzf 0.73+")
        pane = self.start_agent()
        self.wait(lambda: "AGENT-READY" in self.tmux("capture-pane", "-p", "-t", pane))
        self.tmux("set-option", "-g", "@agent-panes-toasts", "off")
        current = lambda: self.tmux("show-option", "-gqv", "@agent-panes-bridge")

        self.key(b"A")
        self.wait_for_text(b"Search")
        self.wait(lambda: request(current(), "diagnostics")["subscribers"] == 1)
        old_endpoint = current()

        self.tmux("run-shell", "tmux-agent-panes restart")
        self.wait(lambda: not Path(old_endpoint).exists())
        self.wait(lambda: current() != old_endpoint)
        self.wait(lambda: request(current(), "diagnostics")["subscribers"] == 1)
        env = {**self.env, "TMUX": self.tmux("display", "-p", "#{socket_path},#{pid},0")}
        report = json.loads(sp.check_output(["hr", "doctor", "--json"], env=env, timeout=5))
        self.assertTrue(report["bridge"]["available"])
        self.assertEqual(report["bridge"]["subscribers"], 1)
        frames = report["bridge"]["frames"]

        # A status transition after the handoff must still reach the open UI.
        self.command(pane, "block")
        self.wait_for_text(b"permission")
        self.wait(lambda: request(current(), "diagnostics")["frames"] > frames)

        os.write(self.client, b"\x1b")
        self.wait(lambda: request(current(), "diagnostics")["subscribers"] == 0)

    def test_live_picker_reuses_selected_preview_for_other_agent_changes(self):
        if not supports_live_picker():
            self.skipTest("live reload requires fzf 0.73+")
        self.tmux("set-option", "-g", "@agent-panes-ui", "fzf")
        self.tmux("setenv", "-t", "work", "TMPDIR", str(self.root))
        first = self.start_agent()
        second = self.start_agent()
        self.tmux("set-option", "-g", "@agent-panes-toasts", "off")
        self.command(first, "first-mark")
        self.wait(lambda: "FIRST-AGENT-MARK" in self.tmux("capture-pane", "-p", "-t", first))
        endpoint = self.tmux("show-option", "-gqv", "@agent-panes-bridge")

        self.key(b"A")
        self.wait_for_text(b"Search", b"FIRST-AGENT-MARK")
        self.wait(lambda: request(endpoint, "diagnostics")["subscribers"] == 1)
        self.wait(lambda: request(endpoint, "diagnostics")["preview_requests"] >= 1)
        cache, = self.root.glob("agent-panes-*/preview")
        self.assertEqual(cache.stat().st_mode & 0o077, 0)
        self.assertEqual(cache.parent.stat().st_mode & 0o077, 0)
        initial = request(endpoint, "diagnostics")["preview_requests"]

        # A change to the other row should update the list without rerunning
        # the selected agent's preview command.
        before_frames = request(endpoint, "diagnostics")["frames"]
        self.command(second, "block")
        self.wait_for_text(b"permission")
        self.wait(lambda: request(endpoint, "diagnostics")["frames"] > before_frames)
        time.sleep(.75)
        self.assertEqual(request(endpoint, "diagnostics")["preview_requests"], initial)

        # Ctrl-R invalidates the cached preview after the selected pane changes.
        self.command(first, "paint")
        self.wait(lambda: "COLOR-LINE" in self.tmux("capture-pane", "-p", "-t", first))
        os.write(self.client, b"\x12")
        self.wait_for_text(b"COLOR-LINE")
        self.wait(lambda: request(endpoint, "diagnostics")["preview_requests"] > initial)
        refreshed = request(endpoint, "diagnostics")["preview_requests"]

        # A newly selected row must render its own current terminal contents.
        self.command(second, "second-mark")
        self.wait(lambda: "SECOND-AGENT-MARK" in self.tmux("capture-pane", "-p", "-t", second))
        # The blocked row moves ahead of the selected first agent, so move up
        # to select that newly inserted row.
        os.write(self.client, b"\x1b[A")
        self.wait_for_text(b"SECOND-AGENT-MARK")
        self.wait(lambda: request(endpoint, "diagnostics")["preview_requests"] > refreshed)
        os.write(self.client, b"\x1b")
        self.wait(lambda: request(endpoint, "diagnostics")["subscribers"] == 0)
        self.wait(lambda: not cache.parent.exists())

    def test_empty_attention_picker_refills(self):
        self.tmux("set-option", "-g", "@agent-panes-toasts", "off")
        first = self.start_agent()
        second = self.start_agent()
        self.command(first, "block")
        self.command(second, "block")
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-status") == "2 need input")
        self.key(b"\x1ba")
        self.wait_for_text(b"permission", b"Search", b"2/2")
        self.command(first, "answer")
        self.command(second, "answer")
        self.wait_for_text(b"0/0")
        self.command(second, "auth")
        self.wait_for_text(b"auth")
        os.write(self.client, b"\r")
        self.wait(lambda: self.active() == second)

    def test_picker_order_and_nested_return(self):
        source = self.active()
        self.tmux("set-option", "-g", "@agent-panes-toasts", "off")
        first = self.start_agent()
        second = self.start_agent()
        self.command(second, "block")
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-status") == "1 needs input")
        self.command(first, "block")
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-status") == "2 need input")
        self.key(b"\x1ba")
        self.wait_for_text(b"permission")
        os.write(self.client, b"\r")
        self.wait(lambda: self.active() == second)
        self.command(second, "answer")
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-status") == "1 needs input")
        self.key(b"\x1ba")
        self.wait(lambda: self.active() == first)
        self.key(b"\x1bb")
        self.wait(lambda: self.active() == second)
        self.key(b"\x1bb")
        self.wait(lambda: self.active() == source)

    def test_visible_client(self):
        agent = self.start_agent()
        # A second client watches the agent through a linked window.
        self.tmux("new-session", "-ds", "monitor", "/bin/sh")
        self.tmux("link-window", "-s", agent, "-t", "monitor:")
        self.attach_client("monitor")
        self.wait(lambda: len(self.tmux("list-clients", "-f", "#{!=:#{client_control_mode},1}").splitlines()) == 2)
        clients = dict(row.split(" ", 1) for row in
                       self.tmux("list-clients", "-f", "#{!=:#{client_control_mode},1}",
                                 "-F", "#{session_name} #{client_name}").splitlines())
        self.command(agent, "block")
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-status") == "1 needs input")
        messages = self.tmux("show-messages")
        notice = " message: " + ROOT.name + " · kiro-cli needs input"
        self.assertIn(clients["work"] + notice, messages)
        self.assertNotIn(clients["monitor"] + notice, messages)

    def test_manual_preview_refresh_in_snapshot_mode(self):
        self.tmux("set-option", "-g", "@agent-panes-picker-live", "off")
        agent = self.start_agent()
        self.wait(lambda: "AGENT-READY" in self.tmux("capture-pane", "-p", "-t", agent))
        self.key(b"A")
        self.wait_for_text(b"AGENT-READY")
        self.command(agent, "paint")
        self.wait(lambda: "COLOR-LINE" in self.tmux("capture-pane", "-p", "-t", agent))
        os.write(self.client, b"\x12")
        self.wait_for_text(b"COLOR-LINE")

    def test_preview_keeps_colors_from_an_attached_pane(self):
        agent = self.start_agent()
        address = self.tmux("display", "-p", "-t", agent, "#{@agent-panes-terminal}")
        self.command(agent, "paint")
        self.wait(lambda: "COLOR-LINE" in self.tmux("capture-pane", "-p", "-t", agent))
        env = {**self.env, "TMUX": self.tmux("display", "-p", "#{socket_path},#{pid},0")}
        env.pop("NO_COLOR", None)
        args = [ROOT / "bin/tmux-agent-panes", "preview-agent", address]
        color = sp.check_output(args, env=env, text=True, timeout=5)
        plain = sp.check_output(args, env={**env, "NO_COLOR": "1"}, text=True, timeout=5)
        self.assertRegex(color, r"\x1b\[31mCOLOR-LINE")
        self.assertIn("COLOR-LINE" + "." * 180 + "END-OF-LINE", plain)
        self.assertNotIn("\x1b", plain)

    def test_picker_opens_same_terminal_in_new_split(self):
        source = self.active()
        agent = self.start_agent()
        address = self.tmux("display", "-p", "-t", agent, "#{@agent-panes-terminal}")
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-bridge"))
        self.key(b"A")
        self.wait_for_text(b"Ctrl-S split")
        os.write(self.client, b"\x13")
        self.wait(lambda: self.active() not in (source, agent))
        target = self.active()
        self.wait(lambda: self.tmux("display", "-p", "-t", target,
                                    "#{@agent-panes-terminal}") == address)
        for pane in (agent, target):
            self.assertEqual(self.tmux("display", "-p", "-t", pane, "#{@agent-panes-terminal}"), address)
        self.assertEqual(self.tmux("display", "-p", "-t", target, "#{window_id}"),
                         self.tmux("display", "-p", "-t", source, "#{window_id}"))
        self.key(b"\x1bb")
        self.wait(lambda: self.active() == source)

    def test_corner_toast_delivers_keys_to_the_original_pane(self):
        if not has_floating_panes(self.tmux("list-commands").splitlines()):
            self.skipTest("floating panes require tmux 3.8")
        self.tmux("set-option", "-gu", "@agent-panes-toast-style")
        source = self.active()
        agent = self.start_agent()
        self.command(agent, "block")

        def toast_pane():
            return self.tmux("list-panes", "-f", "#{@agent-panes-toast}", "-F", "#{pane_id}")

        self.wait(toast_pane)
        toast = toast_pane()
        self.assertEqual(self.active(), source)
        self.wait(lambda: "needs input" in self.tmux("capture-pane", "-p", "-t", toast))
        right, top, window_width = map(int, self.tmux(
            "display", "-p", "-t", toast, "#{pane_right} #{pane_top} #{window_width}").split())
        self.assertGreater(right, window_width - 5)
        self.assertLessEqual(top, 2)
        os.write(self.client, b"echo TOAST-KEPT-FOCUS\r")
        self.wait(lambda: "\nTOAST-KEPT-FOCUS" in self.tmux("capture-pane", "-p", "-t", source))
        self.wait(lambda: not toast_pane())
        self.assertEqual(self.active(), source)

    def test_monitor_updates_above_zoom_and_clicks_the_waiting_agent(self):
        if not supports_monitor(self.tmux("list-commands").splitlines()):
            self.skipTest("the Agents monitor requires tmux 3.8 floating panes")
        self.tmux("set-option", "-g", "mouse", "on")
        for option, color in (("@axolotl-pal-rgb-surface", "#282727"),
                              ("@axolotl-pal-rgb-active", "#393836"),
                              ("@axolotl-pal-rgb-accent", "#8ba4b0"),
                              ("@axolotl-pal-rgb-muted", "#7a8382"),
                              ("@agent-panes-monitor-waiting-color", "#ffba73"),
                              ("@agent-panes-monitor-working-color", "colour116")):
            self.tmux("set-option", "-g", option, color)
        source = self.active()
        self.tmux("split-window", "-hd", "-t", source, "/bin/sh")
        self.tmux("resize-pane", "-Z", "-t", source)
        busy = self.start_agent()
        waiting = self.start_agent()
        for pane in (busy, waiting):
            self.wait(lambda: "AGENT-READY" in self.tmux("capture-pane", "-p", "-t", pane))

        def monitor():
            return self.tmux("list-panes", "-t", source, "-f", "#{@agent-panes-monitor}", "-F", "#{pane_id}")

        self.key(b"W")
        self.wait(monitor)
        panel = monitor()
        screen = lambda: self.tmux("capture-pane", "-p", "-t", panel)
        self.wait(lambda: "0 waiting · 2 working" in screen())
        self.assertIn("bg=#282727", self.tmux("show-options", "-pqv", "-t", panel, "window-style"))
        self.assertIn("fg=#8ba4b0", self.tmux("show-options", "-pqv", "-t", panel, "pane-border-style"))
        self.assertEqual(self.tmux("display", "-p", "-t", panel, "#{pane_height}"), "3")
        self.assertEqual(self.tmux("display", "-p", "-t", panel, "#{pane_pid}"), "")
        self.assertEqual(self.active(), source)
        self.assertEqual(self.tmux("display", "-p", "-t", source, "#{window_zoomed_flag}"), "1")
        os.write(self.client, b"echo MONITOR-KEPT-FOCUS\r")
        self.wait(lambda: "\nMONITOR-KEPT-FOCUS" in self.tmux("capture-pane", "-p", "-t", source))
        self.command(waiting, "block")
        self.wait(lambda: "1 waiting · 1 working" in screen())
        self.assertIn("● waiting  kiro-cli", screen().splitlines()[1])
        colored = self.tmux("capture-pane", "-ep", "-t", panel)
        for code in ("48;2;57;56;54", "38;2;255;186;115", "38;5;116"):
            self.assertIn(code, colored)
        x, y = map(int, self.tmux("display", "-p", "-t", panel, "#{pane_left} #{pane_top}").split())
        os.write(self.client, f"\x1b[<0;{x+2};{y+2}M\x1b[<0;{x+2};{y+2}m".encode())
        self.wait(lambda: self.active() == waiting)
        self.key(b"\x1bb")
        self.wait(lambda: self.active() == source)
        self.command(busy, "done")
        self.wait(lambda: "1 waiting · 0 working" in screen())
        self.assertEqual(self.tmux("display", "-p", "-t", panel, "#{pane_height}"), "2")
        self.key(b"W")
        self.wait(lambda: not monitor())
        self.assertEqual(self.active(), source)
        self.assertEqual(self.tmux("display", "-p", "-t", source, "#{window_zoomed_flag}"), "1")
        self.assertTrue(self.tmux("display", "-p", "-t", waiting, "#{@agent-panes-terminal}"))

    def test_monitor_reanchors_after_resize_and_repaints_after_bridge_restart(self):
        if not supports_monitor(self.tmux("list-commands").splitlines()):
            self.skipTest("the Agents monitor requires tmux 3.8 floating panes")
        agent = self.start_agent()
        self.wait(lambda: "AGENT-READY" in self.tmux("capture-pane", "-p", "-t", agent))
        self.key(b"W")
        find = lambda: self.tmux("list-panes", "-f", "#{@agent-panes-monitor}", "-F", "#{pane_id}")
        self.wait(find)
        panel = find()
        screen = lambda: self.tmux("capture-pane", "-p", "-t", panel)
        self.wait(lambda: "1 working" in screen())
        fcntl.ioctl(self.client, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 115, 0, 0))
        pid = self.tmux("list-clients", "-f", "#{!=:#{client_control_mode},1}", "-F", "#{client_pid}")
        os.kill(int(pid), signal.SIGWINCH)

        def corner():
            fields = "#{pane_left} #{pane_top} #{pane_width} #{pane_height} #{window_width} #{window_height}"
            x, y, w, h, cols, rows = map(int, self.tmux("display", "-p", "-t", panel, fields).split())
            return cols == 115 and x + w == cols - 2 and y + h == rows - 2

        self.wait(corner)
        endpoint = self.tmux("show-option", "-gqv", "@agent-panes-bridge")
        control = self.tmux("list-clients", "-f", "#{client_control_mode}", "-F", "#{client_name}")
        self.tmux("detach-client", "-t", control)
        self.wait(lambda: not Path(endpoint).exists())
        self.tmux("run-shell", shlex.quote(str(ROOT / "tmux-agent-panes.tmux")))
        current = lambda: self.tmux("show-option", "-gqv", "@agent-panes-bridge")
        self.wait(lambda: current() != endpoint)
        self.command(agent, "block")
        self.wait(lambda: "1 waiting" in screen())
        self.assertEqual(find(), panel)

    def test_clicking_a_toast_opens_the_agent_and_saves_the_source(self):
        if not has_floating_panes(self.tmux("list-commands").splitlines()):
            self.skipTest("floating panes require tmux 3.8")
        self.tmux("set-option", "-g", "mouse", "on")
        self.tmux("set-option", "-gu", "@agent-panes-toast-style")
        left = self.active()
        self.tmux("split-window", "-h", "-t", left, "/bin/sh")
        source = self.active()
        agent = self.start_agent()
        self.command(agent, "block")

        def clickable_toast():
            return self.tmux("list-panes", "-f", "#{@agent-panes-toast-agent}", "-F", "#{pane_id}")

        self.wait(clickable_toast)
        toast = clickable_toast()
        self.wait(lambda: "Click to open" in self.tmux("capture-pane", "-p", "-t", toast))

        def click(pane):
            x, y = map(int, self.tmux("display", "-p", "-t", pane, "#{pane_left} #{pane_top}").split())
            os.write(self.client, f"\x1b[<0;{x+2};{y+2}M\x1b[<0;{x+2};{y+2}m".encode())

        click(toast)
        self.wait(lambda: self.active() == agent)
        self.wait(lambda: toast not in self.tmux("list-panes", "-a", "-F", "#{pane_id}").splitlines())
        self.key(b"\x1bb")
        self.wait(lambda: self.active() == source)
        click(left)
        self.wait(lambda: self.active() == left)

    def start_detached_agent(self):
        result = sp.check_output(["hc", "run", "--bg", "--json", "--", "/bin/sh", "-c",
                                  "sleep 30"], env=self.env, cwd=ROOT, text=True, timeout=5)
        return json.loads(result)["address"]

    def test_attachment_error_stays_in_the_new_pane(self):
        source = self.active()
        self.start_detached_agent()
        core = self.root / "hc"
        real_core = shlex.quote(shutil.which("hc"))
        core.write_text("#!/bin/sh\n"
                        'if [ "$1" = attach ]; then echo "test attachment failed" >&2; exit 42; fi\n'
                        f'exec {real_core} "$@"\n')
        core.chmod(0o755)
        self.addCleanup(core.unlink)
        self.key(b"A")
        self.wait_for_text(b"Search")
        os.write(self.client, b"\r")
        self.wait(lambda: self.active() != source)
        destination = self.active()
        self.wait(lambda: "Press Enter to close this pane" in self.tmux("capture-pane", "-p", "-t", destination))
        self.assertIn("test attachment failed", self.tmux("capture-pane", "-p", "-t", destination))
        os.write(self.client, b"\r")
        self.wait(lambda: self.active() == source)

    def test_open_recovers_when_the_original_picker_pane_is_closed(self):
        source = self.active()
        remaining = self.tmux("split-window", "-hdP", "-F", "#{pane_id}", "-t", source, "/bin/sh")
        address = self.start_detached_agent()
        self.wait(lambda: self.tmux("show-option", "-gqv", "@agent-panes-bridge"))
        endpoint = self.tmux("show-option", "-gqv", "@agent-panes-bridge")
        client, pid = self.tmux("list-clients", "-f", "#{!=:#{client_control_mode},1}",
                                 "-F", "#{client_name} #{client_pid}").split()
        self.wait(lambda: any(t["address"] == address for t in request(endpoint, "snapshot")["terminals"]))
        self.tmux("kill-pane", "-t", source)
        self.assertEqual(self.active(), remaining)
        self.assertTrue(request(endpoint, "focus", client=client, pid=pid, source=source, address=address))
        self.wait(lambda: self.tmux("display", "-p", "-t", self.active(), "#{@agent-panes-terminal}") == address)
        self.key(b"\x1bb")
        self.wait(lambda: self.active() == remaining)

    def test_attention_round_trip(self):
        source = self.active()
        self.tmux("split-window", "-t", source, "/bin/sh")
        source = self.active()  # The exact split we want back.
        agent = self.start_agent()
        self.command(agent, "block")
        status = lambda: self.tmux("show-option", "-gqv", "@agent-panes-status")
        self.wait(lambda: status() == "1 needs input")
        self.wait(lambda: "kiro-cli needs input" in self.tmux("show-messages"))
        self.assertEqual(self.active(), source)
        self.key(b"\x1ba")
        self.wait(lambda: self.active() == agent)
        self.command(agent, "answer")
        self.wait(lambda: status() == "")

        # A visible agent can become blocked again without notifying this client.
        self.command(agent, "block")
        self.wait(lambda: status() == "1 needs input")
        self.assertEqual(self.tmux("show-messages").count("message: " + ROOT.name
                         + " · kiro-cli needs input"), 1)
        self.command(agent, "answer")
        self.wait(lambda: status() == "")
        self.key(b"\x1bb")
        self.wait(lambda: self.active() == source)
        self.tmux("set-option", "-g", "@agent-panes-toast-turn", "off")
        self.command(agent, "done")
        self.command(agent, "fail")
        self.wait(lambda: "kiro-cli exited (code 5)" in self.tmux("show-messages"))
        self.assertNotIn("finished a turn", self.tmux("show-messages"))


if __name__ == "__main__":
    unittest.main()
