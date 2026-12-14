"""Read-only forge discovery, matching, cache and isolated shell/bridge tests."""
import asyncio
import json
import os
import tempfile
from pathlib import Path
import subprocess as sp
import unittest
from unittest.mock import AsyncMock, patch

from integration import test_attention
from agent_panes.forge.discovery import discover, identify
from agent_panes.forge.providers import normalize, github, gitlab
from agent_panes.forge.service import Forge, run


REMOTE = "https://github.com/acme/api.git"


class DiscoveryTest(unittest.TestCase):
    def test_remotes_and_credentials(self):
        key = identify(REMOTE, "a/b+1")
        self.assertEqual(key, identify("git@github.com:acme/api.git", key.branch))
        self.assertEqual(key, identify("https://user:secret@github.com/acme/api", key.branch))
        self.assertNotIn("secret", str(key))
        self.assertIn("head=acme%3Aa%2Fb%2B1", github(key)[1])
        for url in ("file:///tmp/git", "https://gitlab.com.evil.example/a/b", "git@github.com:a/../b"):
            with self.assertRaises(ValueError):
                identify(url, "main")

    def test_explicit_self_managed_gitlab(self):
        remote = "ssh://git@code.example:2222/group/team/repo.git"
        for host in (None, "other.example"):
            with self.assertRaises(ValueError):
                identify(remote, "main", host)
        key = identify(remote, "topic/test", "code.example")
        self.assertEqual(gitlab(key), ("glab", "projects/group%2Fteam%2Frepo/merge_requests?"
                                       "state=opened&source_branch=topic%2Ftest&per_page=100"))

    def test_exclude_forks_but_keep_multiple_targets(self):
        key = identify(REMOTE, "change")
        row = dict(number=4, head=dict(ref="change", repo=dict(full_name="acme/api")),
                   base=dict(ref="main"), html_url="https://github.com/acme/api/pull/4", title="Fix\033[2J")
        fork = dict(row, head=dict(ref="change", repo=dict(full_name="other/api")))
        other = dict(row, number=6, base=dict(ref="stable"), draft=True)
        result = normalize(key, [row, fork, other])
        self.assertEqual([r["target"] for r in result], ["main", "stable"])
        self.assertTrue(result[1]["draft"])
        self.assertNotIn("\033", result[0]["title"])


class ServiceTest(unittest.IsolatedAsyncioTestCase):
    async def test_linked_worktree_branch_with_matching_tag(self):
        with tempfile.TemporaryDirectory() as root:
            main = Path(root) / "main"
            work = Path(root) / "linked"
            sp.run(["git", "init", "-q", "-b", "main", main], check=True)
            git = ["git", "-C", main]
            sp.run([*git, "-c", "user.name=Test", "-c", "user.email=test@example.org",
                    "commit", "-qm", "base", "--allow-empty"], check=True)
            sp.run([*git, "remote", "add", "upstream", REMOTE], check=True)
            sp.run([*git, "worktree", "add", "-qb", "feature/api", work], check=True)
            sp.run([*git, "tag", "feature/api"], check=True)
            with patch.dict(os.environ, GIT_DIR=str(main / ".git")):
                key = await discover(run, str(work), "upstream", None)
                self.assertEqual(key.branch, "feature/api")
                self.assertEqual((await discover(run, str(main), "upstream", None)).branch, "main")

    async def test_missing_tool_and_malformed_response(self):
        with self.assertRaisesRegex(ValueError, "tmux server PATH"):
            await run("agent-panes-missing-forge-tool")
        service = Forge(AsyncMock(side_effect=[REMOTE, "refs/heads/main", "bad response"]))
        with self.assertRaisesRegex(ValueError, "Unexpected gh"):
            await service.lookup("/api")
        self.assertFalse(service.cache)

    async def test_cache_coalesces_and_refresh_bypasses(self):
        calls = []
        async def run(*args):
            if args[0] == "git":
                return REMOTE if "remote" in args else "refs/heads/topic"
            calls.append(args)
            await asyncio.sleep(.01)
            return "[]"
        service = Forge(run)
        results = await asyncio.gather(*(service.lookup("/api") for _ in range(5)))
        self.assertEqual(len(calls), 1)
        self.assertEqual(sum(r["cached"] for r in results), 4)
        self.assertTrue((await service.lookup("/api"))["cached"])
        await service.lookup("/api", refresh=True)
        self.assertEqual(len(calls), 2)

    async def test_changed_branch_and_detached_head(self):
        runner = AsyncMock(side_effect=[REMOTE, "refs/heads/a", "[]", REMOTE, "refs/heads/b", REMOTE, None])
        service = Forge(runner)
        with self.assertRaisesRegex(ValueError, "changed"):
            await service.lookup("/api")
        with self.assertRaisesRegex(ValueError, "detached"):
            await service.lookup("/api")

    async def test_auth_failure_does_not_cache_or_leak_details(self):
        runner = AsyncMock(side_effect=[REMOTE, "refs/heads/a", None, None, REMOTE, "refs/heads/a", None, "logged in"])
        service = Forge(runner)
        for expected in ("gh auth login", "project access"):
            with self.assertRaisesRegex(ValueError, expected):
                await service.lookup("/api")
        self.assertFalse(service.cache)


class ShellTest(unittest.TestCase):
    def test_gitlab_worktree_through_real_bridge(self):
        tm = test_attention.AttentionTest()
        self.addCleanup(tm.doCleanups)
        tm.setUp()
        checkout = tm.root / "project"
        sp.run(["git", "init", "-q", "-b", "feature/test", checkout], check=True)
        sp.run(["git", "-C", checkout, "remote", "add", "origin",
                "git@gitlab.com:team/sub/repo.git"], check=True)
        sp.run(["git", "-C", checkout, "-c", "user.name=Test", "-c", "user.email=t@example.org",
                "commit", "-q", "--allow-empty", "-m", "fixture"], check=True)
        (tm.root / "kiro-cli").write_text(test_attention.PROBE.replace('report("done")', 'report("idle")'))
        glab = tm.root / "glab"
        glab.write_text("""#!/bin/sh
test "$1 $2 $3 $4 $5" = "api --hostname gitlab.com --method GET" || exit 1
echo '[{"iid":19,"source_branch":"feature/test","source_project_id":3,"target_project_id":3,
"web_url":"https://gitlab.com/team/sub/repo/-/merge_requests/19","target_branch":"main",
"title":"Update tests"},{"iid":18,"source_branch":"feature/test","source_project_id":9,"target_project_id":3}]'
""")
        glab.chmod(0o755)
        pane = tm.tmux("new-window", "-dP", "-F", "#{pane_id}", "-c", str(checkout), "/bin/sh")
        tm.command(pane, "hr kiro --agent 'two words'")
        tm.wait(lambda: tm.tmux("display", "-p", "-t", pane, "#{@agent-panes-terminal}"))
        address = tm.tmux("display", "-p", "-t", pane, "#{@agent-panes-terminal}")
        data = json.loads(tm.hr("forge", address, "--json"))
        self.assertEqual(data["address"], address)
        self.assertEqual(data["project"], "team/sub/repo")
        self.assertEqual([r["number"] for r in data["reviews"]], [19])
        self.assertIn("!19  Update tests", tm.hr("forge", address))

        glab.write_text("""#!/bin/sh
case "$6" in
  */merge_requests/19) echo '{"source_branch":"feature/test","state":"opened","head_pipeline":{"id":12,"status":"failed"}}' ;;
  */discussions*) echo '[{"notes":[{"id":123,"author":{"username":"alice"},"body":"Please check expiry"},
    {"id":124,"author":{"username":"bob"},"body":"second-comment"}]}]' ;;
  */jobs/913/trace) echo "diagnostic-line"; echo "TOKEN=do-not-display" ;;
  */pipelines/12/jobs*) echo '[{"id":913,"name":"unit tests","status":"failed"}]' ;;
  *) echo '[{"iid":19,"source_branch":"feature/test","source_project_id":3,"target_project_id":3,
"web_url":"https://gitlab.com/team/sub/repo/-/merge_requests/19","target_branch":"main","title":"Update tests"}]' ;;
esac
""")
        self.assertIn("unit tests", tm.hr("forge", address, "--watch"))
        endpoint = tm.tmux("show-option", "-gqv", "@agent-panes-bridge")
        feed = test_attention.request(endpoint, "workspace-feed")
        self.assertEqual(feed["forge"][str(checkout)]["label"], "!19 failed")
        self.assertIn("!19 failed", tm.hr("forge", "--watches"))
        tm.key(b"A")
        tm.wait_for_text(b"!19 failed")
        os.write(tm.client, b"\x1b")
        self.assertFalse(json.loads(tm.hr("inbox", "--json"))["items"])
        tm.command(pane, "block")
        tm.wait(lambda: tm.tmux("show-option", "-gqv", "@agent-panes-status") == "1 needs input")
        prompt, = json.loads(tm.hr("inbox", "--json"))["items"]
        script = glab.read_text().replace('case "$6" in', 'case "$6" in\n  */approvals) echo \'{"approved":false,"approved_by":[]}\' ;;')
        glab.write_text(script.replace('"status":"failed"', '"status":"running"'))
        tm.hr("forge", address, "--watch", "--refresh")
        glab.write_text(script.replace('"state":"opened"', '"state":"opened","detailed_merge_status":"requested_changes"'))
        tm.hr("forge", address, "--watch", "--refresh")
        tm.wait(lambda: "!19 CI failed" in tm.tmux("show-messages"))
        tm.hr("forge", address, "--watch", "--refresh")
        items = json.loads(tm.hr("inbox", "--json"))["items"]
        self.assertEqual(items[0]["id"], prompt["id"])
        self.assertCountEqual([item["kind"] for item in items], ["permission", "ci", "review"])
        self.assertTrue(all(item["address"] == address for item in items))
        ci = next(item for item in items if item["kind"] == "ci")
        self.assertIn("913", tm.hr("jobs", ci["id"]))
        self.assertNotIn("do-not-display", tm.hr("jobs", ci["id"], "--log", "913"))
        tm.key(b"\x1bi")
        tm.wait_for_text(b"CI failed")
        os.write(tm.client, b"kind:ci\x0f")
        tm.wait_for_text(b"Inspect CI jobs")
        os.write(tm.client, b"\r")
        tm.wait_for_text(b"unit tests")
        os.write(tm.client, b"\r")
        tm.wait_for_text(b"diagnostic-line", b"[redacted]")
        os.write(tm.client, b"\x04")
        tm.wait_for_text(b"Destination")
        os.write(tm.client, b"\r")
        tm.wait_for_text(b"Exact prompt", b"CI job 913")
        os.write(tm.client, b"\x1b")
        tm.wait_for_text(b"Destination")
        for label in (b"Log tail", b"CI jobs", b"Inspect review threads"):
            os.write(tm.client, b"\x1b")
            tm.wait_for_text(label)
        os.write(tm.client, b"\x1b[B\r")
        tm.wait_for_text(b"@alice")
        os.write(tm.client, b"\r")
        tm.wait_for_text(b"second-comment")
        os.write(tm.client, b"\x03")

        tm.hr("ack", ci["id"])
        glab.write_text(script.replace('"approved":false,"approved_by":[]', '"approved":true,"approved_by":[{}]'))
        tm.hr("forge", address, "--watch", "--refresh")
        items = json.loads(tm.hr("inbox", "--json"))["items"]
        self.assertCountEqual([item["kind"] for item in items], ["permission", "approval"])
        self.assertEqual(tm.tmux("show-option", "-gqv", "@agent-panes-status"), "1 needs input")

        def investigate(action, **params):
            return test_attention.request(endpoint, "attention", version=1, action=action,
                                          id=ci["id"], **params)

        self.assertFalse(any(t.startswith(address + "/") for t, _ in investigate("destinations")["targets"]))
        tm.command(pane, "done")
        tm.wait(lambda: any(t.startswith(address + "/") for t, _ in investigate("destinations")["targets"]))
        self.assertIn("dry-run-ci", tm.hr("forge", address, "--dry-run-ci"))
        self.assertEqual(json.loads(tm.hr("forge", "--automation", "--json"))["rule"]["mode"], "dry-run-ci")
        self.assertIn("Automation off", tm.hr("forge", "--stop-auto"))
        existing = investigate("destinations")["targets"][0][0]
        preview = investigate("prepare", target=existing, comment=123)
        self.assertIn("review comment 123", preview["preview"][-1])
        self.assertNotIn("Please check", str(preview))
        sent = investigate("confirm", token=preview["token"])
        self.assertIn(address, sent["result"])
        with self.assertRaises(ValueError):
            investigate("confirm", token=preview["token"])

        with self.assertRaises(ValueError):
            investigate("prepare", target="tree/kiro-cli", comment=999)
        stale = investigate("prepare", target="new/kiro-cli", job_id=913)
        sp.run(["git", "-C", checkout, "switch", "-q", "-c", "another"], check=True)
        with self.assertRaisesRegex(ValueError, "checkout changed"):
            investigate("confirm", token=stale["token"])
        sp.run(["git", "-C", checkout, "switch", "-q", "feature/test"], check=True)
        probe = tm.root / "kiro-cli"
        probe.write_text("#!/bin/sh\nprintf '%s' \"$2\" > received\n")
        plan = investigate("prepare", target="tree/kiro-cli", job_id=913)
        dest = Path(plan["preview"][1])
        self.assertFalse(dest.exists())
        investigate("confirm", token=plan["token"])
        tm.wait(lambda: (dest / "received").exists())
        self.assertEqual((dest / "received").read_text(), plan["preview"][-1])
        self.assertTrue((dest / ".git").is_file())
        self.assertIn("Stopped watching", tm.hr("forge", address, "--unwatch"))
        self.assertFalse(test_attention.request(endpoint, "workspace-feed")["forge"])
