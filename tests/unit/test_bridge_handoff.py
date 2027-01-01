"""A retiring bridge may lose its socket while the replacement checks it."""
import json
import unittest
from unittest.mock import patch

from agent_panes.bridge import lifecycle


@patch.object(lifecycle, "output", return_value="bridge.sock")
@patch.object(lifecycle, "request")
@patch.object(lifecycle, "acquire", side_effect=[False, True])
class HandoffTest(unittest.TestCase):
    def test_disconnect_retries_the_lock(self, acquire, request, output):
        request.side_effect = json.JSONDecodeError("empty", "", 0)
        self.assertTrue(lifecycle.take_ownership(None, ("tmux",), "new", False))
        self.assertEqual(acquire.call_count, 2)
        request.assert_called_once_with("bridge.sock", "capabilities")

    def test_legacy_endpoint_is_never_detached(self, acquire, request, output):
        request.return_value = {}
        with self.assertRaisesRegex(ValueError, "Stop the old watcher"):
            lifecycle.take_ownership(None, ("tmux",), "new", False)
        request.assert_called_once_with("bridge.sock", "capabilities")
        output.assert_called_once_with("tmux", "show-option", "-gqv", "@agent-panes-bridge")
