"""Rendering and action targets for the native Agents dashboard."""
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin"))
from agent_panes.ui.dashboard.dashboard_layout import layout
from agent_panes.shared.formatting import text_width


def agent(address, name, state, *, checkout="/work/api", repository="/work/api",
          status_ms=1000, message=""):
    return {"address": address, "name": name, "cwd": checkout, "checkout": checkout,
            "repository": repository, "status": {"state": state, "msg": message},
            "status_ms": status_ms}


class DashboardLayoutTest(unittest.TestCase):
    def test_exact_filters_combine_with_fuzzy_search(self):
        term = agent("t11", "Review API", "blocked")
        term["status"].update(kind="permission", app="kiro-cli")
        def search(query):
            return layout([term], "none", query, None, 4, 60, 2000)[2]
        self.assertEqual(search("state:Waiting kind:permission agent:kiro-cli id:t11 rvw"), ["t11"])
        for query in ("id:t1", "state:working", "kind:perm", "agent:kiro", "state:blocked xyz"):
            self.assertEqual(search(query), [])

    def setUp(self):
        self.terms = [
            agent("t1", "Builder", "working"),
            agent("t2", "Reviewer", "blocked", status_ms=3000),
            agent("t3", "Planner", "blocked", checkout="/work/feature", status_ms=2000),
            agent("t4", "Docs", "done", checkout="/work/docs", repository="/work/docs"),
        ]

    def render(self, group="status", query="", selected="t1", height=12, width=80, color=False):
        return layout(self.terms, group, query, selected, height, width, 64000, color)

    def test_waiting_group_orders_oldest_before_newer_requests(self):
        lines, rows, ordered = self.render()
        self.assertEqual(ordered, ["t3", "t2", "t1", "t4"])
        self.assertEqual(rows, [None, "t3", "t2", None, "t1", None, "t4"])
        self.assertIn("Needs input 2", lines[0])
        self.assertIn("● Waiting", lines[1])
        self.assertIn("feature · 1m", lines[1])

    def test_checkout_and_repository_grouping_separates_worktrees(self):
        lines, rows, ordered = self.render("workspace")
        self.assertEqual(ordered, ["t1", "t2", "t3", "t4"])
        self.assertEqual(rows, [None, "t1", "t2", None, "t3", None, "t4"])
        self.assertIn("api 2", lines[0])
        self.assertIn("feature 1", lines[3])

        lines, rows, ordered = self.render("repository")
        self.assertEqual(rows, [None, "t1", "t2", "t3", None, "t4"])
        self.assertEqual(rows.count(None), 2)
        self.assertEqual(ordered, ["t1", "t2", "t3", "t4"])

    def test_repository_groups_distinguish_duplicate_directory_names(self):
        self.terms[3]["repository"] = "/other/api"
        lines, _, _ = self.render("repository")
        self.assertIn("/work/api", lines[0])
        self.assertIn("/other/api", lines[4])

    def test_fuzzy_search_checks_name_path_and_status(self):
        _, _, ordered = self.render("none", "RVWR blck api")
        self.assertEqual(ordered, ["t2"])
        _, _, ordered = self.render("none", "featre waiting")
        self.assertEqual(ordered, ["t3"])
        lines, rows, ordered = self.render(query="no match")
        self.assertEqual((lines, rows, ordered), (["No matching agents"], [None], []))

    def test_custom_name_is_displayed_and_searchable(self):
        self.terms[0]["display_name"] = "Build monitor"
        lines, rows, ordered = self.render(query="bldmntr")
        self.assertEqual(rows, [None, "t1"])
        self.assertEqual(ordered, ["t1"])
        self.assertIn("Build monitor", lines[1])

    def test_selected_address_remains_visible_with_limited_height(self):
        lines, rows, ordered = self.render(selected="t4", height=2, color=True)
        self.assertEqual(rows, [None, "t4"])
        self.assertIn("▌", lines[-1])
        self.assertIn("\x1b[7m", lines[-1])
        self.assertEqual(ordered, ["t3", "t2", "t1", "t4"])

    def test_plain_rows_sanitize_control_characters_and_fit_unicode_widths(self):
        self.terms[0].update(name="界面\x1b[0m\nreview", checkout="/work/工具")
        self.terms[0]["status"]["msg"] = "Unsafe\x07\talert"
        for width in (1, 2, 3, 10, 25, 30, 45, 50, 80):
            with self.subTest(width=width):
                lines, rows, _ = self.render("none", width=width)
                self.assertEqual(rows[0], "t1")
                self.assertEqual(len(lines), len(rows))
                self.assertTrue(all(line.isprintable() for line in lines))
                self.assertTrue(all(text_width(line) <= width for line in lines))
        self.assertIn("界面", lines[0])
        self.assertIn("工具", lines[0])
        self.assertIn("Unsafe alert", lines[0])

    def test_empty_and_tiny_views(self):
        self.assertEqual(self.render(height=0), ([], [], ["t3", "t2", "t1", "t4"]))
        self.terms = []
        self.assertEqual(self.render(), (["No agents"], [None], []))
        self.assertEqual(self.render(width=0), ([], [], []))

    def test_styles_fit_raw_terminal_columns(self):
        lines, _, _ = self.render(width=42, color=True)
        self.assertTrue(all(text_width(re.sub(r"\x1b\[[0-9;]*m", "", line)) <= 42 for line in lines))


if __name__ == "__main__":
    unittest.main()
