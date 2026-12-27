"""Cross-panel paths in disposable tmux and Core sessions."""
import json
import os
import unittest

from integration import test_attention


class CohesionTest(unittest.TestCase):
    def session(self, width):
        tm = test_attention.AttentionTest()
        tm.client_width = width
        tm.setUp()
        self.addCleanup(tm.doCleanups)
        return tm

    def test_detach_then_split(self):
        for width in (80, 120):
            with self.subTest(width=width):
                tm = self.session(width)
                source = tm.active()
                tm.command(source, "hr kiro --agent 'two words'")
                tm.wait_for_text(b"AGENT-READY")

                def address(pane):
                    return tm.tmux("display", "-p", "-t", pane, "#{@agent-panes-terminal}")

                tm.wait(lambda: address(source))
                original = address(source)
                os.write(tm.client, b"\x1c")
                tm.wait(lambda: not address(source))
                tm.key(b"A")
                tm.wait_for_text(b"Ctrl-S split")
                os.write(tm.client, b"\x13")
                tm.wait(lambda: tm.active() != source and address(tm.active()) == original)
                self.assertEqual(tm.tmux("display", "-p", "#{window_panes}"), "2")

    def dashboard(self, width):
        tm = self.session(width)
        tm.start_agent()
        tm.key(b"A")
        tm.wait_for_text(b"AGENT-READY")
        return tm

    def test_runner_inventory(self):
        tm = self.dashboard(120)
        os.write(tm.client, b"\x05")
        tm.wait_for_text(b"Saved tasks", b"No saved tasks")
        for text in (b"No triggers", b"No workflows", b"hr watcher serve"):
            os.write(tm.client, b"\t")
            tm.wait_for_text(text)
        rows = json.loads(tm.hr("ops"))["result"]["rows"]
        health = json.loads(tm.hr("health"))["result"]
        actual = {r["name"]: r["state"] for r in rows if r["group"] == "Runners"}
        self.assertEqual(actual, {**health["automation"]["runners"], **health["mail"]["runners"]})
        self.assertEqual(actual["watcher"], "stopped")

    def test_connect_from_wakes(self):
        tm = self.dashboard(80)
        os.write(tm.client, b"\x02")
        tm.wait_for_text(b"Selected agent")
        os.write(tm.client, b"\rjjj\r")
        tm.wait_for_text(b"No mailboxes connected", b"+ Bind")
        os.write(tm.client, b"\r\rreviewer\r")
        tm.wait_for_text(b"Bind this terminal?")
        os.write(tm.client, b"j\r")
        tm.wait_for_text(b"Updated reviewer", b"manual")
        os.write(tm.client, b"\r")
        tm.wait_for_text(b"Daily wake limit")

    def test_find_actions_and_keep_search(self):
        tm = self.dashboard(80)
        os.write(tm.client, b"kiro\x0f")
        tm.wait_for_text(b"Find action")
        os.write(tm.client, b"zzz\r")
        tm.wait_for_text(b"No matching actions")
        os.write(tm.client, b"\x15schedule")
        tm.wait_for_text(b"Inspect schedules")
        os.write(tm.client, b"\r")
        tm.wait_for_text(b"Saved tasks")
        os.write(tm.client, b"\x1b")
        tm.wait_for_text(b"kiro", b"Ctrl-S split")

    def test_mailbox_from_card(self):
        tm = self.dashboard(120)
        os.write(tm.client, b"\x0b")
        tm.wait_for_text(b"No mailbox bound")
        os.write(tm.client, b"\x02")
        tm.wait_for_text(b"Bind mailbox", b"New mailbox")
        os.write(tm.client, b"\rcardtest\r")
        tm.wait_for_text(b"Bind this terminal?")
        os.write(tm.client, b"j\r")
        tm.wait_for_text(b"Updated cardtest", b"Wake-ups", b"manual")
        os.write(tm.client, b"j\r\r")
        tm.wait_for_text(b"Save mail without waking", b"trusted sender")
        for expected in (b"Daily wake limit", b"Mailbox settings"):
            os.write(tm.client, b"\x1b")
            tm.wait_for_text(expected)
        os.write(tm.client, b"\x1b")
        tm.wait_for_text(b"Agent card", b"cardtest")
        self.assertEqual(json.loads(tm.hr("wake", "list"))["result"], [])

    def test_operations_wake_round_trip(self):
        tm = self.dashboard(120)
        tm.hr("message", "bind", "reviewer", "t1")
        tm.hr("wake", "set", "reviewer", "approval")
        tm.hr("message", "request", "reviewer", "Review this change")
        os.write(tm.client, b"\x10")
        tm.wait_for_text(b"Operations", b"Wakes")
        os.write(tm.client, b"\x0b")
        tm.wait_for_text(b"Agent card", b"reviewer")
        os.write(tm.client, b"\x1b")
        tm.wait_for_text(b"Operations", b"Ctrl-K card")
        os.write(tm.client, b"\t" * 4)
        tm.wait_for_text(b"Ctrl-F delivery")
        os.write(tm.client, b"\r")
        tm.wait_for_text(b"Recorded details")
        os.write(tm.client, b"\x06")
        tm.wait_for_text(b"Review this change", b"Ctrl-Y approve")
        os.write(tm.client, b"\x19")
        tm.wait_for_text(b"queued")
        os.write(tm.client, b"\x1b")
        tm.wait_for_text(b"Recorded details", b"queued", b"Ctrl-F delivery")

    def test_operations_schedule_round_trip(self):
        tm = self.dashboard(120)
        task = json.loads(tm.hr("task", "create", "--", "/bin/echo", "specific-task"))["result"]
        tm.hr("schedule", "create", task["task_id"], "--every", "3600", "--approval")
        tm.hr("task", "create", "--", "/bin/true")
        os.write(tm.client, b"\x10")
        tm.wait_for_text(b"Operations", b"Schedules")
        os.write(tm.client, b"\t" * 3)
        tm.wait_for_text(b"Ctrl-E schedule")
        os.write(tm.client, b"\x05")
        tm.wait_for_text(b"specific-task", b"Ctrl-Y approve")
        os.write(tm.client, b"\x19")
        tm.wait_for_text(b"Approved")
        os.write(tm.client, b"\x1b")
        tm.wait_for_text(b"Ctrl-E schedule", b"scheduled")

    def test_card_conversation_round_trip(self):
        tm = self.dashboard(80)
        tm.hr("message", "bind", "reviewer", "t1")
        tm.hr("wake", "set", "reviewer", "approval")
        tm.hr("message", "request", "reviewer", "Check retries")
        os.write(tm.client, b"\x0b")
        tm.wait_for_text(b"Ctrl-F Mail", b"1 unread")
        os.write(tm.client, b"\x06")
        tm.wait_for_text(b"Latest exchange", b"Check retries")
        os.write(tm.client, b"\r")
        tm.wait_for_text(b"Ctrl-Y approve")
        os.write(tm.client, b"\x1b")
        tm.wait_for_text(b"Latest exchange", b"Check retries")
        os.write(tm.client, b"\x1b")
        tm.wait_for_text(b"Ctrl-F Mail", b"1 unread")
        self.assertEqual(json.loads(tm.hr("wake", "history"))["result"][0]["state"], "pending")
