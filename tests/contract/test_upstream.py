"""Offline checks for the wiki tracker and the tagged RPC gate."""
from pathlib import Path
import re
import runpy
import unittest

ROOT = Path(__file__).resolve().parents[2]
TRACKER = runpy.run_path(str(ROOT / "tools/check_upstream.py"))


class UpstreamTest(unittest.TestCase):
    def setUp(self):
        self.merged = None
        self.states = ["working", "idle"]
        self.sha = "b" * 40

    def fake(self, endpoint):
        if endpoint.startswith("tags?"):
            return [dict(name=v, commit=dict(sha=self.sha)) for v in ("v1.9.9", "v2.0.0-rc1", "v1.10.0")]
        if endpoint.startswith("contents/"):
            self.assertTrue(endpoint.endswith("?ref=" + self.sha))
            schema = {"anyOf": [{"type":"null"}, {"$ref":"#/components/schemas/Condition"}]}
            return {"methods":[{"name":"terminal.send","params":[{"name":"if","schema":schema}]}],
                    "components":{"schemas":{"Condition":{"enum":self.states}}}}
        if endpoint == "pulls/401" and self.merged:
            return dict(state="closed", merged_at=self.merged)
        return dict(state="closed" if endpoint == "pulls/164" else "open", merged_at=None,
                    title="Untrusted text")

    def test_merge_and_tag_are_independent(self):
        render = TRACKER["snapshot"]
        page = render(self.fake)
        self.assertIn("v1.10.0", page)
        self.assertIn("closed unmerged", page)
        self.assertNotIn("Untrusted text", page)
        self.merged = "yes"
        page = render(self.fake)
        self.assertIn("| merged |", page)
        self.assertIn("Waiting for a Core tag", page)
        self.states.append("done")
        self.assertIn("Ready for integration testing", render(self.fake))

    def test_fail_closed(self):
        self.states = ["idle", "done\n# bad"]
        with self.assertRaises(ValueError):
            TRACKER["snapshot"](self.fake)
        with self.assertRaises(ValueError):
            TRACKER["latest_tag"](lambda _: [])

    def test_wiki_links(self):
        for page in (ROOT / "docs/wiki").glob("*.md"):
            for link in re.findall(r'\]\(([^)]+)\)', page.read_text()):
                if link.startswith("https://"):
                    continue
                target, _, anchor = link.partition("#")
                path = page.parent / target
                self.assertTrue(path.exists(), f"{page.name} → {link}")
                if anchor:
                    headings = re.findall(r"^#+ (.+)$", path.read_text(), re.M)
                    self.assertIn(anchor, [s.lower().replace(" ", "-") for s in headings])
