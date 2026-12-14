"""Verify floating monitor configuration using a private tmux/Core server."""
import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from integration import test_attention
from agent_panes.ui.monitor import MonitorSettings, Monitors, supports_monitor


class HandoffTest(unittest.IsolatedAsyncioTestCase):
    async def test_core_becomes_ready_while_reading_monitor_options(self):
        core = SimpleNamespace(ready=False, terminals={})
        monitor = Monitors(AsyncMock())
        observed = asyncio.Event()

        async def reconnect():
            core.terminals["t1"] = {"status": {"state": "blocked"}}
            core.ready = True
            monitor.settings = MonitorSettings(auto=True)

        async def targets(ready):
            observed.set()
            return {}

        monitor.read_settings = reconnect
        monitor.auto_targets = AsyncMock(side_effect=targets)
        monitor.tmux.command.return_value = []
        task = asyncio.create_task(monitor.run(core))
        try:
            await asyncio.wait_for(observed.wait(), 1)
            monitor.auto_targets.assert_awaited_once_with(False)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


class MonitorSettingsTest(unittest.TestCase):
    def test_defaults_and_invalid_options(self):
        self.assertEqual(MonitorSettings.parse("||||"), MonitorSettings())
        self.assertEqual(MonitorSettings.parse("unknown|middle|-1|2|yes"), MonitorSettings())

    def test_geometry_clamps_dimensions_and_keeps_a_margin(self):
        settings = MonitorSettings.parse("expanded|top-left|50|14|on")
        self.assertEqual(settings.geometry(45, 12, 14), (43, 10, 1, 1))
        self.assertTrue(settings.auto)
        settings = MonitorSettings.parse("attention|bottom-left|30|4|off")
        self.assertEqual(settings.geometry(100, 25, 4), (30, 4, 1, 20))


class MonitorOptionsTest(unittest.TestCase):
    def setUp(self):
        self.tm = test_attention.AttentionTest()
        self.addCleanup(self.tm.doCleanups)
        self.tm.setUp()
        if not supports_monitor(self.tm.tmux("list-commands").splitlines()):
            self.skipTest("floating panes require tmux 3.8")
        self.tm.tmux("set-option", "-g", "@agent-panes-toasts", "off")

    def set_option(self, name, value):
        self.tm.tmux("set-option", "-g", "@agent-panes-monitor-" + name, value)

    def panel(self, target):
        return self.tm.tmux("list-panes", "-t", target, "-f", "#{@agent-panes-monitor}",
                            "-F", "#{pane_id}")

    def screen(self, panel):
        return self.tm.tmux("capture-pane", "-p", "-t", panel)

    def test_manual_modes_and_top_left_geometry(self):
        self.set_option("position", "top-left")
        self.set_option("width", "38")
        self.set_option("height", "6")
        tm = self.tm
        source = tm.active()
        agent = tm.start_agent()
        tm.wait(lambda: "AGENT-READY" in self.screen(agent))
        second = tm.start_agent()
        tm.wait(lambda: "AGENT-READY" in self.screen(second))
        tm.command(second, "done")

        self.set_option("mode", "compact")
        tm.key(b"W")
        tm.wait(lambda: self.panel(source))
        panel = self.panel(source)
        tm.wait(lambda: "1 working" in self.screen(panel))
        self.assertNotIn("kiro", self.screen(panel))
        self.assertEqual(tm.tmux("display", "-p", "-t", panel,
                                 "#{pane_left} #{pane_top} #{pane_width} #{pane_height}"), "2 2 36 1")
        tm.key(b"W")
        tm.wait(lambda: not self.panel(source))

        self.set_option("mode", "expanded")
        tm.key(b"W")
        tm.wait(lambda: self.panel(source))
        panel = self.panel(source)
        tm.wait(lambda: "✓ done" in self.screen(panel))
        self.assertIn("○ working", self.screen(panel))
        tm.key(b"W")
        tm.wait(lambda: not self.panel(source))

        self.set_option("mode", "attention")
        tm.key(b"W")
        tm.wait(lambda: self.panel(source))
        panel = self.panel(source)
        tm.wait(lambda: "No agents waiting" in self.screen(panel))
        tm.command(second, "block")
        tm.wait(lambda: "● waiting" in self.screen(panel))
        self.assertNotIn("working", self.screen(panel))
        self.assertEqual(tm.active(), source)

    def test_auto_follows_current_window_and_manual_hide_is_respected(self):
        self.set_option("auto", "on")
        tm = self.tm
        source = tm.active()
        other = tm.tmux("new-window", "-dP", "-F", "#{pane_id}", "/bin/sh")
        agent = tm.start_agent()
        tm.wait(lambda: "AGENT-READY" in self.screen(agent))
        self.assertEqual(self.panel(source), "")
        tm.command(agent, "block")

        def shown(target):
            pane = self.panel(target)
            return pane and "● waiting" in self.screen(pane)

        tm.wait(lambda: shown(source))
        self.assertEqual(tm.active(), source)
        self.assertEqual(tm.tmux("show-options", "-pqv", "-t", self.panel(source),
                                 "@agent-panes-monitor"), "auto")

        tm.tmux("select-window", "-t", other)
        tm.wait(lambda: not self.panel(source) and shown(other))
        existing = self.panel(other)
        endpoint = lambda: tm.tmux("show-option", "-gqv", "@agent-panes-bridge")
        previous = endpoint()
        tm.tmux("run-shell", "tmux-agent-panes restart")
        tm.wait(lambda: endpoint() and endpoint() != previous and shown(other))
        self.assertEqual(self.panel(other), existing)
        tm.key(b"W")
        tm.wait(lambda: not self.panel(other))
        tm.tmux("select-window", "-t", source)
        tm.wait(lambda: shown(source))
        tm.tmux("select-window", "-t", other)
        tm.wait(lambda: not self.panel(source))
        self.assertEqual(self.panel(other), "")

        tm.command(agent, "answer")
        tm.wait(lambda: not tm.tmux("show-options", "-gqv", "@agent-panes-status"))
        tm.command(agent, "block")
        tm.wait(lambda: shown(other))
        tm.command(agent, "answer")
        tm.wait(lambda: not self.panel(other))


if __name__ == "__main__":
    unittest.main()
