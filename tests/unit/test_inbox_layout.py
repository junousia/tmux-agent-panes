"""Rendering, filtering, and action targets for the native inbox."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin"))
from agent_panes.ui.dashboard.inbox_layout import layout
from agent_panes.shared.formatting import text_width


def item(id, address, name, kind, message, *, state="pending", cwd="/work/api", live=True, time_ms=1000):
    return dict(id=id, address=address, name=name, kind=kind, message=message,
                state=state, cwd=cwd, live=live, time_ms=time_ms)


class InboxLayoutTest(unittest.TestCase):
    def setUp(self):
        self.items = [item("aa11", "t1", "Reviewer", "permission", "Approve deploy?"),
                      item("bb22", "t2", "Builder", "completion", "finished", state="resolved", live=False)]

    def test_exact_filters_combine_with_fuzzy_search(self):
        def search(query):
            return layout(self.items, query, None, 4, 60, 2000)[2]
        self.assertEqual(search("kind:permission id:t1 state:pending apprv"), ["aa11"])
        for query in ("id:aa", "kind:perm", "state:resolved id:t1", "kind:question"):
            self.assertEqual(search(query), [])

    def test_fuzzy_search_and_selection_window(self):
        lines, ids, ordered = layout(self.items, "rvwr aprv", "bb22", 1, 50, 2000)
        self.assertEqual((ids, ordered), (["aa11"], ["aa11"]))
        lines, ids, ordered = layout(self.items, "", "bb22", 1, 50, 2000, color=True)
        self.assertEqual((ids, ordered), (["bb22"], ["aa11", "bb22"]))
        self.assertIn("\x1b[7m", lines[0])

    def test_rows_fit_unicode_widths_and_tiny_heights(self):
        self.items[0].update(name="界面", message="Unsafe\x1b[0m\nmessage")
        for width in (0, 1, 2, 5, 25, 50):
            lines, ids, ordered = layout(self.items, "", "aa11", 2, width, 2000, color=False)
            self.assertEqual(ordered, ["aa11", "bb22"])
            self.assertTrue(all(text_width(line) <= width for line in lines))
            self.assertTrue(all(line.isprintable() for line in lines))
        self.assertEqual(layout(self.items, "", None, 0, 50, 2000), ([], [], ["aa11", "bb22"]))
        self.assertEqual(layout([], "", None, 2, 50, 2000, color=False), (["No inbox items"], [None], []))


if __name__ == "__main__":
    unittest.main()
