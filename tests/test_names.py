"""Display-name validation and usage in the shared agent label."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))

from agent_panes.integrations.herdr.core import agent_name, attachment_name
from agent_panes.cli import attention_cli
from agent_panes.agents.names import MAX_NAME_LENGTH, Names


class NamesTest(unittest.TestCase):
    def setUp(self):
        self.names = Names()

    def test_apply_prefers_display_name_without_changing_attachment_label(self):
        terminal = {"address": "t4", "name": "session-name", "agent": "codex"}
        self.names.set("t4", "  API   review  ")
        self.assertEqual(self.names.apply(terminal)["display_name"], "API review")
        self.assertEqual(agent_name(terminal), "API review")
        self.assertEqual(attachment_name(terminal), "session-name")

    def test_clear_restores_core_name_and_removes_display_field(self):
        terminal = {"address": "t4", "name": "session-name", "display_name": "Old"}
        self.names.set("t4", "Current")
        self.names.set("t4", None)
        self.assertEqual(self.names.apply(terminal)["name"], "session-name")
        self.assertNotIn("display_name", terminal)
        self.assertNotIn("t4", self.names.aliases)
        self.assertEqual(agent_name(terminal), "session-name")

    def test_valid_alias_survives_serialization(self):
        configured = Names({"t1": "Reviewer"})
        recovered = Names(configured.aliases)
        self.assertEqual(recovered.aliases, {"t1": "Reviewer"})
        self.assertEqual(recovered.apply({"address": "t1"})["display_name"], "Reviewer")

    def test_terminal_controls_and_formatting_are_removed(self):
        alias = self.names.set("t1", "Deploy\x1b[31m  approver\x1b[0m\n")
        self.assertEqual(alias, "Deploy approver")
        self.assertNotIn("\x1b", alias)
        self.assertNotIn("\n", alias)

    def test_empty_oversized_and_non_text_names_are_rejected(self):
        for value in ("  \x1b\x00", "x" * (MAX_NAME_LENGTH + 1), 42):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.names.set("t1", value)

    def test_hr_name_sets_and_clears_through_bridge(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from unittest.mock import patch

        with patch.dict("os.environ", {"TMUX": "test,1,0"}), \
             patch.object(attention_cli.ipc, "bridge_request", return_value=True) as request, \
             redirect_stdout(StringIO()):
            attention_cli.main(["name", "t4", "API review"])
            request.assert_called_with("name", address="t4", name="API review")
            attention_cli.main(["name", "t4"])
            request.assert_called_with("name", address="t4", name=None)

    def test_nonlocal_and_control_addresses_are_rejected(self):
        for address in ("", "remote/t1", "t1\nignored"):
            with self.subTest(address=address), self.assertRaises(ValueError):
                self.names.set(address, "Reviewer")


if __name__ == "__main__":
    unittest.main()
