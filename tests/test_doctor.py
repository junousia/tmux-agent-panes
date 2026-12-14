"""Tests for read-only hr doctor reporting."""
import io
import json
import os
import sys
import subprocess
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))

from agent_panes.cli import doctor


class DoctorTest(unittest.TestCase):
    def test_version_without_tmux_or_git(self):
        for command in ("hr", "tmux-agent-panes"):
            result = subprocess.check_output([ROOT / "bin" / command, "--version"],
                                             cwd="/", env={"PATH": os.environ["PATH"]}, text=True)
            self.assertEqual(result.strip(), f"tmux-agent-panes v{doctor.VERSION}")

    @patch.dict(os.environ, {"TMUX": "/tmp/tmux-test"})
    @patch.object(doctor, "output", return_value="")
    @patch.object(doctor, "command_version", return_value="3.8")
    @patch.object(doctor, "bridge_request")
    def test_old_bridge_build_comparison(self, bridge, *_):
        for build, expected in (("old", False), (None, None)):
            bridge.side_effect = [{"version": 1}, {"build": build}]
            report = doctor.collect()
            self.assertIs(report["bridge"]["build_matches"], expected)
            self.assertEqual("Reload the plugin" in doctor.render(report), expected is False)
            self.assertNotIn("inbox wakeups", doctor.render(report))

    @patch.dict(os.environ, {"TMUX": "/tmp/tmux-test"})
    @patch.object(doctor, "output")
    @patch.object(doctor, "bridge_request")
    @patch.object(doctor.shutil, "which")
    def test_reports_tools_picker_and_versioned_bridge_metrics(self, which, bridge, output):
        which.side_effect = lambda name: "/bin/" + name
        output.side_effect = lambda *args: {
            ("/bin/tmux", "-V"): "tmux 3.8",
            ("/bin/hc", "--version"): "hc 0.1.20",
            ("/bin/fzf", "--version"): "0.74.5",
            ("tmux", "show-option", "-gqv", "@agent-panes-picker-live"): "",
        }[args]
        bridge.return_value = {
            "version": 1, "ready": True, "terminals": 5, "attached": 3,
            "subscribers": 2, "frames": 10, "preview_requests": 20,
            "title_events": 30, "title_updates": 4, "uptime_seconds": 60,
        }
        result = doctor.collect()
        self.assertEqual(result["tools"]["tmux"], "tmux 3.8")
        self.assertTrue(result["picker_live"])
        self.assertEqual(result["bridge"]["preview_requests"], 20)
        self.assertTrue(result["bridge"]["available"])

    @patch.dict(os.environ, {}, clear=True)
    @patch.object(doctor, "command_version", return_value=None)
    def test_outside_tmux_reports_missing_tools_and_json_is_valid(self, _version):
        result = doctor.collect()
        self.assertFalse(result["inside_tmux"])
        self.assertIsNone(result["bridge"])
        stream = io.StringIO()
        with redirect_stdout(stream):
            doctor.main(json_output=True)
        self.assertEqual(json.loads(stream.getvalue())["version"], 1)

    @patch.dict(os.environ, {"TMUX": "/tmp/tmux-test"})
    @patch.object(doctor, "output", return_value="")
    @patch.object(doctor, "bridge_request", return_value=None)
    @patch.object(doctor.shutil, "which", return_value="/bin/tmux")
    def test_old_or_unavailable_bridge_is_reported_without_failure(self, *_):
        report = doctor.collect()
        self.assertFalse(report["bridge"]["available"])
        self.assertTrue(report["picker_live"])


if __name__ == "__main__":
    unittest.main()
