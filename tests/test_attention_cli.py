"""Tests for the attention CLI. All bridge and tmux requests are mocked."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
from agent_panes.cli import attention_cli as cli


def item(address, id_, *, state="pending", live=True):
    return {"address": address, "id": id_, "state": state, "live": live,
            "name": "Probe", "cwd": "/work", "time_ms": 1000,
            "kind": "permission", "message": "Needs approval"}


@patch.dict(os.environ, {"TMUX": "test,1,0", "TMUX_PANE": "%4"})
class AttentionCliTest(unittest.TestCase):
    def test_next_cycles_live_pending_agents_and_passes_item_id(self):
        items = [item("t1", "a"), item("t1", "b"), item("t2", "c", state="snoozed"),
                 item("t3", "d", live=False), item("t4", "e")]
        with patch.object(cli, "output", side_effect=["0 10 %4 /dev/pts/4", "t1"]), \
                patch.object(cli.ipc, "bridge_request",
                             side_effect=[{"version": 1, "items": items}, True]) as request:
            cli.main(["next"])
        request.assert_called_with("focus", client="/dev/pts/4", pid="10", source="%4",
                                   address="t4", item_id="e")
        self.assertEqual(cli.next_item(items, "t4")["id"], "a")

    def test_navigation_refuses_an_ambiguous_client(self):
        clients = "0 10 %4 /dev/pts/4\n0 20 %4 /dev/pts/7\n1 30 %4 control\n0 40 %9 other"
        with patch.object(cli, "output", return_value=clients), \
                patch.object(cli.ipc, "bridge_request", return_value=True) as request:
            with self.assertRaisesRegex(ValueError, "Multiple clients"):
                cli.main(["back"])
            with self.assertRaisesRegex(ValueError, "No matching"):
                cli.main(["back", "--client", "other"])
            request.assert_not_called()
            cli.main(["back", "--client", "/dev/pts/7"])
        request.assert_called_once_with("back", client="/dev/pts/7", pid="20", source="%4")

    def test_dnd_snooze_and_workspace_policy_requests(self):
        result = {"version": 1, "dnd_until": -1, "policies": {"agent": {}, "workspace": {}}}
        with patch.object(cli.ipc, "bridge_request", return_value=result) as request, \
                redirect_stdout(io.StringIO()):
            cli.main(["dnd", "on"])
            request.assert_called_with("attention", version=1, action="dnd", seconds=-1)
            cli.main(["snooze", "a", "5m"])
            request.assert_called_with("attention", version=1, action="snooze", id="a", seconds=300)
            cli.main(["snooze", "a", "off"])
            request.assert_called_with("attention", version=1, action="snooze", id="a", seconds=0)
            cli.main(["policy", "workspace", ".", "input"])
            request.assert_called_with("attention", version=1, action="policy", scope="workspace",
                                       target=os.getcwd(), mode="input")

    def test_inbox_json_keeps_version_and_item_ids(self):
        result = {"version": 1, "items": [item("t1", "a")]}
        with patch.object(cli.ipc, "bridge_request", return_value=result), redirect_stdout(io.StringIO()) as out:
            cli.main(["inbox", "--json"])
        self.assertEqual(json.loads(out.getvalue()), result)

    def test_available_agent_list(self):
        term = {"address": "t1", "name": "Probe", "cwd": "/work",
                "status": {"state": "blocked"}, "attached": True}
        result = {"ready": True, "terminals": [term]}
        with patch.object(cli.ipc, "bridge_request", return_value=result) as request, \
                redirect_stdout(io.StringIO()) as out:
            cli.main(["list", "--json"])
        request.assert_called_once_with("snapshot")
        self.assertEqual(json.loads(out.getvalue()), [
            {"address": "t1", "name": "Probe", "cwd": "/work", "state": "blocked", "attached": True}
        ])


if __name__ == "__main__":
    unittest.main()
