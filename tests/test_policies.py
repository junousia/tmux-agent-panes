"""Notification policy behavior and precedence."""
import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))

from agent_panes.attention.policies import Policies


class PolicyTest(unittest.TestCase):
    def setUp(self):
        self.now = 1_000.0
        self.policies = Policies(clock=lambda: self.now)

    def test_default_allows_supported_categories(self):
        for category in ("input", "turn", "error", "exit"):
            self.assertTrue(self.policies.allows("t1", "/work/a", category))
        self.assertFalse(self.policies.allows("t1", "/work/a", "unknown"))

    def test_dnd_duration_indefinite_and_expiry(self):
        until = self.policies.set_dnd(60)
        self.assertEqual(until, 1060)
        self.assertFalse(self.policies.allows("t1", "/work/a", "input"))
        self.policies.set_dnd(-1)
        self.assertEqual(self.policies.dnd_until, -1)
        self.policies.set_dnd(0)
        self.now = 1060
        self.assertTrue(self.policies.allows("t1", "/work/a", "input"))

    def test_agent_rule_overrides_workspace_and_default(self):
        self.policies.set_rule("workspace", "/work/a", "off")
        self.assertFalse(self.policies.allows("t1", "/work/a", "input"))
        self.policies.set_rule("agent", "t1", "all")
        self.assertTrue(self.policies.allows("t1", "/work/a", "turn"))
        self.policies.set_rule("agent", "t1", "default")
        self.assertFalse(self.policies.allows("t1", "/work/a", "turn"))

    def test_input_mode_only_permits_input_category(self):
        self.policies.set_rule("agent", "t1", "input")
        self.assertTrue(self.policies.allows("t1", "/work/a", "input"))
        for category in ("turn", "error", "exit"):
            self.assertFalse(self.policies.allows("t1", "/work/a", category))

    def test_workspace_rule_uses_canonical_git_checkout(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp, "repo")
            nested = root / "sub"
            nested.mkdir(parents=True)
            import subprocess
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            subprocess.run(["git", "init", "-q", str(nested)], check=True)
            self.policies.set_rule("workspace", str(nested), "off")
            self.assertFalse(self.policies.allows("t1", str(nested), "input"))
            self.assertTrue(self.policies.allows("t1", str(root), "input"))

    def test_clear_rule_restores_inheritance(self):
        self.policies.set_rule("workspace", "/work/a", "off")
        self.policies.set_rule("agent", "t1", "input")
        self.policies.set_rule("agent", "t1", "default")
        self.assertFalse(self.policies.allows("t1", "/work/a", "turn"))
        self.policies.set_rule("workspace", "/work/a", "default")
        self.assertTrue(self.policies.allows("t1", "/work/a", "turn"))

    def test_invalid_rules_and_durations_are_rejected(self):
        for scope, target, mode in (
            ("other", "x", "off"), ("agent", "", "off"),
            ("agent", "remote/t1", "off"), ("workspace", "/work", "muted"),
        ):
            with self.subTest(scope=scope, target=target, mode=mode):
                with self.assertRaises(ValueError):
                    self.policies.set_rule(scope, target, mode)
        for seconds in (-2, float("inf"), float("nan"), True, "60"):
            with self.subTest(seconds=seconds):
                with self.assertRaises(ValueError):
                    self.policies.set_dnd(seconds)

    def test_load_validates_and_copies_input(self):
        rules = {"agent": {"t1": "off"}, "workspace": {"/work/a": "input"}}
        loaded = Policies(rules=rules, clock=lambda: self.now)
        rules["agent"]["t2"] = "off"
        self.assertNotIn("t2", loaded.rules["agent"])
        self.assertFalse(loaded.allows("t1", "/work/a", "input"))
        with self.assertRaises(ValueError):
            Policies(rules={"unknown": {}})


if __name__ == "__main__":
    unittest.main()
