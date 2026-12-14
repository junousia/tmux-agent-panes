"""Attention inbox event semantics and reminder scheduling."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "bin"))

from agent_panes.attention.service import Attention
from agent_panes.attention.inbox import Inbox


def terminal(address="t1", state="blocked", kind="permission", message="Approve deploy?"):
    return {
        "address": address,
        "name": "reviewer",
        "cwd": "/work/api",
        "status": {"state": state, "kind": kind, "msg": message},
        "status_ms": 1000,
    }


class InboxTest(unittest.TestCase):
    def setUp(self):
        self.inbox = Inbox()
        self.terminals = {}

    def observe(self, event, notice=None):
        return self.inbox.observe(event, self.terminals, notice)

    def test_permission_question_and_generic_input_are_classified(self):
        cases = (("permission", "permission"), ("approval", "permission"),
                 ("question", "question"), ("ask", "question"), ("prompt", "question"),
                 ("text", "input"), (None, "input"))
        for index, (reported, expected) in enumerate(cases, 1):
            with self.subTest(reported=reported):
                agent = terminal(f"t{index}", kind=reported)
                self.terminals[agent["address"]] = agent
                item = self.observe({"type": "status", "terminal": agent["address"],
                                     "data": {"status": agent["status"]}})
                self.assertEqual(item["kind"], expected)

    def test_repeated_same_request_is_one_episode_and_changed_request_is_new(self):
        agent = terminal()
        self.terminals[agent["address"]] = agent
        first = self.observe({"type": "status", "terminal": "t1",
                              "data": {"status": agent["status"]}})
        self.assertIsNone(self.observe({"type": "status", "terminal": "t1",
                                        "data": {"status": agent["status"]}}))
        agent = terminal(message="Approve staging?")
        self.terminals["t1"] = agent
        second = self.observe({"type": "status", "terminal": "t1",
                               "data": {"status": agent["status"]}})
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(first["state"], "resolved")
        self.assertEqual(second["state"], "pending")

    def test_status_question_text_is_preserved(self):
        agent = terminal(kind="question", message="Which database should I use?")
        self.terminals["t1"] = agent
        item = self.observe({"type": "status", "terminal": "t1",
                             "data": {"status": agent["status"]}})
        self.assertEqual(item["kind"], "question")
        self.assertEqual(item["message"], "Which database should I use?")

    def test_completion_error_and_clean_exit_have_distinct_history_entries(self):
        agent = terminal(state="working", kind=None, message="")
        self.terminals["t1"] = agent
        agent["status"] = {"state": "done"}
        completed = self.observe({"type": "status", "terminal": "t1",
                                  "data": {"status": agent["status"]}},
                                 (agent, "turn", "finished a turn"))
        self.assertEqual(completed["kind"], "completion")
        agent["status"] = {"state": "working"}
        self.observe({"type": "status", "terminal": "t1",
                      "data": {"status": agent["status"]}})
        agent = terminal(state="working", kind=None, message="")
        failed = self.observe({"type": "finished", "terminal": "t1",
                               "data": {"exit_code": 2}},
                              (agent, "error", "exited (code 2)"))
        self.assertEqual(failed["kind"], "error")
        clean = terminal("t2", state="working", kind=None, message="")
        self.terminals["t2"] = clean
        self.observe({"type": "created", "terminal": "t2"})
        exited = self.observe({"type": "finished", "terminal": "t2", "data": {}},
                              (clean, "exit", "exited"))
        self.assertEqual(exited["kind"], "exit")
        history = self.inbox.rows(self.terminals, history=True)
        self.assertEqual([item["kind"] for item in history],
                         ["exit", "error", "completion"])
        self.assertTrue(all(not item["current"] for item in history))

    def test_turn_completion_and_done_status_do_not_duplicate(self):
        agent = terminal(state="working", kind=None, message="")
        self.terminals["t1"] = agent
        first = self.observe({"type": "turn", "terminal": "t1",
                              "data": {"state": "done"}},
                             (agent, "turn", "finished a turn"))
        self.assertEqual(first["kind"], "completion")
        second = self.observe({"type": "status", "terminal": "t1",
                               "data": {"status": {"state": "done"}}},
                              (agent, "turn", "finished a turn"))
        self.assertIsNone(second)
        self.assertEqual(len(self.inbox.items), 1)

    def test_snapshot_recovers_waiters_without_creating_toast_events(self):
        agent = terminal()
        self.terminals["t1"] = agent
        event = {"type": "snapshot", "terminals": [agent]}
        self.assertIsNone(self.observe(event))
        first = self.inbox.current("t1")
        self.assertIsNotNone(first)
        self.assertIsNone(self.observe(event))
        self.assertEqual(len(self.inbox.items), 1)
        self.assertEqual(first["state"], "pending")

    def test_pending_items_sort_by_attention_priority_then_request_age(self):
        old = terminal("old", kind="question")
        old["status_ms"] = 900
        recent = terminal("recent", kind="permission")
        err = terminal("err", state="error", kind=None)
        done = terminal("done", state="done", kind=None)
        clean = terminal("exit", state="working", kind=None)
        for agent, kind, message, closed in (
            (done, "completion", "done", True), (err, "error", "error", True),
            (old, "question", "old question", False),
            (clean, "exit", "clean exit", True), (recent, "permission", "permission", False),
        ):
            self.inbox.add(agent, kind, message, closed=closed)
        rows = self.inbox.rows({})
        self.assertEqual([item["kind"] for item in rows],
                         ["question", "permission", "error", "completion", "exit"])

    def test_stale_ids_and_invalid_actions_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "expired"):
            self.inbox.find("stale")
        item = self.inbox.add(terminal(), "permission", "approve")
        with self.assertRaisesRegex(ValueError, "pending"):
            self.inbox.act("unknown", item["id"])
        self.inbox.act("dismiss", item["id"])
        with self.assertRaisesRegex(ValueError, "pending"):
            self.inbox.act("ack", item["id"])

    def test_ack_and_dismiss_preserve_history_and_new_request_gets_new_id(self):
        agent = terminal()
        self.terminals["t1"] = agent
        first = self.observe({"type": "status", "terminal": "t1",
                              "data": {"status": agent["status"]}})
        self.inbox.act("ack", first["id"])
        self.observe({"type": "status", "terminal": "t1",
                      "data": {"status": {"state": "working"}}})
        fresh_agent = terminal(message="A new approval?")
        self.terminals["t1"] = fresh_agent
        fresh = self.observe({"type": "status", "terminal": "t1",
                              "data": {"status": fresh_agent["status"]}})
        self.assertNotEqual(first["id"], fresh["id"])
        self.assertEqual(first["state"], "acknowledged")
        self.assertEqual(fresh["state"], "pending")
        self.inbox.act("dismiss", fresh["id"])
        self.assertEqual(fresh["state"], "dismissed")
        self.assertEqual([item["state"] for item in self.inbox.rows({}, history=True)],
                         ["dismissed", "acknowledged"])

    def test_completion_leaves_inbox_when_agent_resumes(self):
        agent = terminal(state="done", kind=None, message="")
        self.inbox.sync_status(agent)
        agent["status"] = {"state": "working"}
        self.inbox.sync_status(agent)
        self.assertEqual(self.inbox.rows({"t1": agent}), [])
        self.assertEqual(self.inbox.items[0]["state"], "resolved")

    def test_handoff_is_private_and_scoped_to_one_server(self):
        with tempfile.TemporaryDirectory() as directory:
            socket = str(Path(directory) / "tmux.sock")
            state = Attention(None)
            state.load(socket, "server-one")
            state.inbox.add(terminal(), "permission", "approve")
            state.save()
            self.assertEqual(state.path.stat().st_mode & 0o077, 0)
            replacement = Attention(None)
            replacement.load(socket, "server-one")
            self.assertEqual(replacement.inbox.items, state.inbox.items)
            other = Attention(None)
            other.load(socket, "server-two")
            self.assertEqual(other.inbox.items, [])
            state.close(socket)
            self.assertFalse(state.path.exists())

    def test_snooze_timer_wakes_once_at_deadline_without_polling(self):
        now = [1000.0]
        callbacks = []

        class FakeLoop:
            def call_later(self, delay, callback):
                callbacks.append((delay, callback))
                return SimpleNamespace(cancel=lambda: None)

        agent = terminal()
        bridge = SimpleNamespace(core=SimpleNamespace(terminals={"t1": agent}),
                                 enqueue=lambda *args: enqueued.append(args))
        enqueued = []
        attention = Attention(bridge)
        attention.inbox.items.append(dict(id="item1", address="t1", name="reviewer",
                                          cwd="/work/api", kind="permission",
                                          message="Approve deploy?", time_ms=1000,
                                          state="pending", current=True, closed=False))
        attention.inbox.snoozed["t1"] = now[0] + 30
        with patch("agent_panes.attention.service.time.time", side_effect=lambda: now[0]), \
             patch("agent_panes.attention.service.asyncio.get_running_loop", return_value=FakeLoop()):
            attention.schedule()
            self.assertEqual(callbacks[-1][0], 30)
            self.assertEqual(enqueued, [])
            now[0] += 29
            self.assertEqual(enqueued, [])
            now[0] += 1
            callbacks[-1][1]()
        self.assertEqual(len(enqueued), 1)
        self.assertEqual(enqueued[0][1:], ("input", "snooze ended", "item1"))
        self.assertNotIn("t1", attention.inbox.snoozed)
        self.assertTrue(callbacks[-1][0] >= 0)


if __name__ == "__main__":
    unittest.main()
