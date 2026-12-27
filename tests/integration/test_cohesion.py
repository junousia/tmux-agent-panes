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
