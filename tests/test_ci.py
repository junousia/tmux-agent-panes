"""Provider status mapping and bridge-local checkout watch lifetime."""
import asyncio
import json
import unittest
from unittest.mock import AsyncMock, patch

import test_attention
from agent_panes.forge.ci import github, gitlab, enrich
from agent_panes.forge.discovery import identify
from agent_panes.forge.service import Forge
from agent_panes.forge.watch import Watches, CheckoutChanged, interval


class ChecksTest(unittest.IsolatedAsyncioTestCase):
    async def test_github_mix(self):
        key = identify("git@github.com:org/api.git", "topic")
        checks = [dict(context="external", state="PENDING"),
                  dict(name="build", status="COMPLETED", conclusion="FAILURE")]
        run = AsyncMock(return_value=json.dumps(dict(headRefName="topic", state="OPEN", statusCheckRollup=checks)))
        result = await github(run, key, 7)
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["jobs"][0], dict(name="external", state="running"))
        run.return_value = None
        rows = await enrich(run, key, [{"number": 7}])
        self.assertEqual(rows[0]["ci"]["state"], "unavailable")

    async def test_gitlab_pipeline_authoritative_and_missing_jobs(self):
        key = identify("git@gitlab.com:org/team/api.git", "topic")
        data = json.dumps(dict(source_branch="topic", state="opened", head_pipeline=dict(id=14, status="success")))
        run = AsyncMock(side_effect=[data, None, '[{"name":"optional","status":"failed"}]', data, None, None])
        result = await gitlab(run, key, 7)
        self.assertEqual(result["state"], "passed")
        self.assertEqual(result["jobs"][0]["state"], "failed")
        self.assertIn("org%2Fteam%2Fapi/pipelines/14/jobs", run.call_args.args[-1])
        self.assertTrue((await gitlab(run, key, 7))["jobs_unavailable"])

    async def test_branch_change_stops_before_provider_call(self):
        key = identify("git@github.com:org/api.git", "topic")
        run = AsyncMock(side_effect=["git@github.com:org/api.git", "refs/heads/another"])
        with self.assertRaises(CheckoutChanged):
            await Forge(run).lookup("/repo", ci=True, expected=key)
        self.assertEqual(run.await_count, 2)

    async def test_stale_recovery_and_stop(self):
        result = dict(provider="github", host="github.com", project="org/api", branch="topic",
                      reviews=[dict(number=9, ci=dict(state="running"))])
        self.assertEqual(interval([{"state": "running"}], 0), 30)
        self.assertEqual(interval([], 10), 900)
        changes = []
        async def publish():
            changes.append(watches.values.get("/repo"))
        lookup = AsyncMock(side_effect=[ValueError(), result, result, CheckoutChanged()])
        watches = Watches(lookup, publish)
        with patch("agent_panes.forge.watch.interval", return_value=0):
            await watches.start("/repo", "origin", None, result)
            await asyncio.wait_for(watches.tasks["/repo"], 1)
        self.assertEqual([x and x["stale"] for x in changes], [False, True, False, None])
        self.assertFalse(watches.tasks)
