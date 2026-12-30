"""Build plan check 27: the go-live guide names checks 7, 9, 10, 11, 14, 18 and 21, and every step has its
changes outside the folder and its undo filled in."""

import re
import unittest

from tests.support import ROOT

GUIDE = ROOT / "docs" / "GO-LIVE.md"
GO_LIVE_CHECKS = ("7", "9", "10", "11", "14", "18", "21")


def table_rows(text: str, heading: str) -> tuple[list[str], list[list[str]]]:
    part = text.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]
    lines = [ln for ln in part.splitlines() if ln.startswith("|")]
    cells = [[c.strip() for c in ln.strip("|").split("|")] for ln in lines]
    return cells[0], [row for row in cells[2:] if row and row[0].isdigit()]


class TestGoLiveGuide(unittest.TestCase):
    def setUp(self):
        self.text = GUIDE.read_text(encoding="utf-8")

    def test_every_step_names_its_changes_and_its_undo(self):
        for heading in ("1. Before the first step", "2. The steps", "3. Go-live checks"):
            header, rows = table_rows(self.text, heading)
            self.assertIn("Changes outside the folder", header, heading)
            self.assertEqual(header[-1], "Undo", heading)
            self.assertTrue(rows, heading)
            changes = header.index("Changes outside the folder")
            for row in rows:
                self.assertEqual(len(row), len(header), f"{heading} row {row[0]}")
                self.assertTrue(row[changes] and row[-1], f"{heading} row {row[0]} has an empty cell")

    def test_the_go_live_checks_are_all_named_in_order(self):
        _, rows = table_rows(self.text, "3. Go-live checks")
        named = [re.match(r"(\d+):", row[1]).group(1) for row in rows]
        self.assertEqual(tuple(named), GO_LIVE_CHECKS)
        self.assertEqual([row[0] for row in rows], [str(n) for n in range(1, len(rows) + 1)])


if __name__ == "__main__":
    unittest.main()
