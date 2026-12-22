import unittest
from unittest.mock import patch

from agent_panes.agents import resume


class ResumeTest(unittest.TestCase):
    def test_interactive_commands(self):
        for command, name in (("claude --resume", "claude"), ("codex resume abc", "codex"),
                              ("kiro --resume", "kiro-cli"), ("kiro-cli chat --resume-id abc", "kiro-cli")):
            self.assertEqual(resume.provider(command.split()), name)
        for command in ("codex exec resume", "claude -- --resume", "kiro-cli login", "other --resume"):
            self.assertIsNone(resume.provider(command.split()))

    def test_pin_directory_provider_and_state(self):
        item = dict(name="dev", address="t1", created_ms=10)
        term = dict(address="t1", created_ms=10, state="finished", cwd="/repo",
                    labels={"tmux-agent-panes-program": "codex"})
        def matches(**changes):
            return list(resume.candidates({("t1", 10): item}, [dict(term, **changes)], "codex", "/repo"))
        self.assertEqual(matches(), [(item, "finished")])
        for change in (dict(address="remote/t1"), dict(created_ms=11), dict(cwd="/repo/sub"),
                       dict(labels={}), dict(state="lost")):
            self.assertFalse(matches(**change))

    def test_noninteractive_skip(self):
        with patch("sys.stdin.isatty", return_value=False), patch.object(resume, "terminals") as rpc:
            self.assertIsNone(resume.choose(["claude", "--resume"]))
            rpc.assert_not_called()
