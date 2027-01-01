import os
import unittest
from unittest.mock import patch

from agent_panes.agents import environment, profiles
from agent_panes.cli.routes import launch_options
from agent_panes.shared import ipc


class EnvironmentTest(unittest.TestCase):
    def test_options_stop_at_command_or_escape(self):
        self.assertEqual(launch_options(["--env", "A", "--env", "B", "demo", "--env", "C"]),
                         (["run-alias", "demo", "--env", "C"], ["A", "B"]))
        self.assertEqual(launch_options(["--env", "A", "--", "agent"]),
                         (["run", "agent"], ["A"]))
        self.assertEqual(launch_options(["--env=VAR", "demo"]), (["run-alias", "demo"], ["VAR"]))
        self.assertEqual(launch_options(["--", "--env", "X"]), (["run", "--env", "X"], []))
        for args in (["--env"], ["--env", "A", "doctor"]):
            with self.assertRaises(ValueError):
                launch_options(args)

    @patch.dict(os.environ, {"ANTHROPIC_BASE_URL": "https://gateway.invalid/api",
                            "ANTHROPIC_API_KEY": "private", "AWS_REGION": "", "PROBE": "abc = $HOME"}, clear=True)
    def test_defaults_and_profile(self):
        self.assertEqual(environment.resolve([], None, ()), {})
        self.assertEqual(environment.resolve(["ANTHROPIC_BASE_URL", "MISSING"], None, ()),
                         {"ANTHROPIC_BASE_URL": "https://gateway.invalid/api"})
        p = profiles.parse("dev", dict(command="kiro-cli", env=["AWS_REGION"]))
        self.assertNotIn("env", p["card"])
        self.assertEqual(environment.resolve(["PROBE", "AWS_REGION"], p, ["PROBE", "PROBE"]),
                         {"AWS_REGION": "", "PROBE": "abc = $HOME"})
        with self.assertRaisesRegex(ValueError, "Export MISSING"):
            environment.resolve(["MISSING"], p, ["MISSING"])

    def test_invalid_values_do_not_appear_in_errors(self):
        for names in ("NAME", [True], ["A=private"], ["HC_TERMINAL_ID"], ["TMUX_PANE"],
                      ["ANTHROPIC_API_KEY"], ["AWS_SECRET_ACCESS_KEY"]):
            with self.assertRaises(ValueError) as failure:
                profiles.parse("dev", dict(command="claude", env=names))
            self.assertNotIn("private", str(failure.exception))
        for url in ("https://user:private@host", "https://host?token=private", "https://[private"):
            with patch.dict(os.environ, SERVICE_ENDPOINT=url), self.assertRaises(ValueError) as failure:
                environment.resolve(["SERVICE_ENDPOINT"], None, ())
            self.assertNotIn("private", str(failure.exception))

    @patch.object(ipc, "socket_path", return_value="test")
    @patch.object(ipc, "request")
    def test_old_bridge_declines_before_dispatch(self, request, _):
        request.return_value = dict(view_api=ipc.VIEW_API, dashboard_api=1, inbox_stream=1, core_route=ipc.core_route())
        with self.assertRaisesRegex(ValueError, "restart"):
            ipc.view_request("launch", env={"AWS_REGION": "test"})
        request.assert_called_once_with("test", "capabilities")
        request.reset_mock()
        request.side_effect = [dict(request.return_value, launch_env=True), OSError()]
        with self.assertRaisesRegex(ValueError, "did not confirm"):
            ipc.view_request("launch", env={"AWS_REGION": "test"})
        self.assertEqual(request.call_count, 2)
