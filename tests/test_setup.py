import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class SetupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "tmux-agent-panes/agents.toml"

    def hr(self, *args):
        return subprocess.run([Path(__file__).resolve().parents[1] / "bin/hr", "setup", *args],
                              env=dict(os.environ, HOME=str(self.root), XDG_CONFIG_HOME=str(self.root)),
                              text=True, capture_output=True)

    def test_preview_and_init(self):
        args = ["--agent", "kiro", "--agent", "codex"]
        preview = self.hr("example", *args)
        self.assertFalse(self.path.exists())
        self.assertIn('args = ["chat"]', preview.stdout)
        self.assertEqual(self.hr("init", *args).returncode, 0)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.hr("init").returncode, 2)
        self.assertEqual(self.path.read_text(), preview.stdout)
        self.assertEqual(set(json.loads(self.hr("--json").stdout)["profiles"]), {"kiro-worker", "codex-worker"})

    def test_existing_link_and_bad_config(self):
        self.path.parent.mkdir()
        target = self.root / "other"
        self.path.symlink_to(target)
        self.assertEqual(self.hr("init").returncode, 2)
        self.assertFalse(target.exists())
        target.write_text("[bad")
        result = self.hr("check", "--json")
        self.assertEqual(result.returncode, 1)
        self.assertIn(str(self.path), str(json.loads(result.stdout)["errors"]))
