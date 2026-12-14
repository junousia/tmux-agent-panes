"""Review notifications keep their own identity and never answer the agent."""
import json
import unittest
from unittest.mock import AsyncMock

import test_attention
from agent_panes.bridge.server import Bridge
from agent_panes.forge.events import Changes, Event
from agent_panes.forge.reviews import github_review, gitlab_review
from agent_panes.forge.watch import Watches


def sample(ci="running", decision="pending", count=0, revision="a"):
    return dict(provider="github", host="github.com", project="org/api", branch="topic",
                reviews=[dict(number=15, url="https://github.com/org/api/pull/15",
                              ci=dict(state=ci, revision=revision),
                              review=dict(decision=decision, approvals=count))])


class EventTest(unittest.IsolatedAsyncioTestCase):
    def test_new_review_after_empty_baseline(self):
        changes = Changes()
        changes.observe(dict(sample(), reviews=[]))
        events = changes.observe(sample("failed"))
        self.assertEqual([e.message for e in events], ["#15 opened", "#15 CI failed"])
        self.assertFalse(changes.observe(sample("failed")))

    def test_silent_initial_snapshot_and_retries(self):
        changes = Changes()
        self.assertEqual(changes.observe(sample("failed")), [])
        self.assertEqual(changes.observe(sample("unavailable")), [])
        self.assertEqual(changes.observe(sample("failed")), [])
        self.assertEqual(changes.observe(sample("failed", revision="b"))[0].message, "#15 CI failed")
        self.assertEqual(changes.observe(sample()), [])
        self.assertEqual(changes.observe(sample("passed"))[0].message, "#15 CI recovered")
        self.assertEqual(changes.observe(sample("passed")), [])

    def test_review_and_ci_independent(self):
        changes = Changes()
        changes.observe(sample())
        events = changes.observe(sample("failed", "changes requested"))
        self.assertEqual([e.kind for e in events], ["ci", "review"])
        self.assertEqual(changes.observe(sample("failed", None, None)), [])
        self.assertEqual(changes.observe(sample("failed", "changes requested")), [])
        self.assertEqual(changes.observe(sample("failed", "approved", 1))[0].kind, "approval")
        self.assertEqual(changes.observe(sample("failed", "approved", 2))[0].message, "#15 2 approvals")

    async def test_providers(self):
        self.assertEqual(github_review(dict(reviewDecision="CHANGES_REQUESTED",
                                            latestReviews=[]))["decision"], "changes requested")
        run = AsyncMock(return_value=json.dumps(dict(approved=True, approved_by=[])))
        self.assertEqual((await gitlab_review(run, (), "mr", {}))["decision"], "pending")
        run.return_value = None
        mr = {"detailed_merge_status": "requested_changes"}
        self.assertEqual((await gitlab_review(run, (), "mr", mr))["decision"], "changes requested")

    async def test_watches_share_transitions(self):
        notify = AsyncMock()
        watches = Watches(AsyncMock(), AsyncMock(), notify)
        self.addAsyncCleanup(watches.close)
        for state in ("running", "failed", "failed"):
            for root in ("/a", "/b"):
                await watches.start(root, "origin", None, sample(state))
        self.assertEqual(notify.await_count, 1)

    async def test_no_agent_and_ambiguous_checkout(self):
        bridge = Bridge(None)
        bridge.core.ready = True
        bridge.core.terminals = {a: dict(address=a, cwd="/project") for a in ("t1", "t2")}
        event = Event("ci", "#15 CI failed", "#15", "https://github.com/org/api/pull/15")
        await bridge.attention.forge_events("/project", None, [event])
        item = bridge.attention.inbox.items[-1]
        self.assertFalse(item["address"])
        self.assertTrue(item["closed"])
        bridge.attention.policies.set_dnd(-1)
        self.assertFalse(await bridge.attention.allows({"address": "", "cwd": "/project"}, "forge", item["id"]))
        bridge.attention.inbox.act("ack", item["id"])
        self.assertEqual(item["state"], "acknowledged")
        bridge.core.terminals.clear()
        await bridge.attention.forge_events("/project", "t1", [event])
        self.assertFalse(bridge.attention.inbox.items[-1]["address"])
